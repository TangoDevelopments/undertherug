"""Per-lookup state shared by every signal family: one API budget, one history cache.

Speed: Helius takes ~3 s per call but answers several calls at once as fast as one, so independent
fetches run in parallel (`prefetch`, `fetch_workers`), and a busy target's scans run side by side.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .collect import Budget, fetch_history, top_up
from .config import Config
from .filters import is_trade, unique_counterparties
from .hubs import HubRegistry
from .models import FilterStats, History
from .sources.base import DataSource, SourceError


@dataclass
class LookupContext:
    source: DataSource
    cfg: Config
    hubs: HubRegistry
    now_ts: int = field(default_factory=lambda: int(time.time()))
    budget: Budget | None = None
    histories: dict[str, History] = field(default_factory=dict)
    stats: FilterStats = field(default_factory=FilterStats)
    truncated: list[str] = field(default_factory=list)
    _degree: dict[str, int] = field(default_factory=dict)
    deep: dict = field(default_factory=dict)  # target -> DeepScan, when the deep transfer scan ran
    solscan: object | None = None             # SolscanSource (or a fixture) for the year scan
    year: dict = field(default_factory=dict)  # target -> YearScan
    recent: dict = field(default_factory=dict)  # target -> RecentScan
    busy: dict = field(default_factory=dict)  # target -> how it was judged busy ("first_page" | "tx_cap")
    year_cut: set = field(default_factory=set)  # targets that got the year scan because history stopped at the window
    timings: dict = field(default_factory=dict)  # phase -> seconds
    cache: object | None = None               # cache.Cache: histories and scans kept between lookups
    cache_stats: dict = field(default_factory=lambda: {"hit": 0, "hub_hit": 0, "topup": 0, "miss": 0, "refetch": 0,
                                                       "scans_reused": [], "scans_incremental": []})
    service_like: set = field(default_factory=set)  # wallets judged service-like during the lookup
    _scan_prev: dict = field(default_factory=dict)   # kind -> cached scan txs (reuse / incremental)
    _scan_since: dict = field(default_factory=dict)  # kind -> start of the period this run scanned
    progress: object | None = None                   # progress.Progress when someone watches the lookup

    def __post_init__(self) -> None:
        if self.budget is None:
            self.budget = Budget(self.cfg.collect.max_api_calls)

    # --- fetching

    def _fetch(self, address: str) -> tuple[History | None, str | None]:
        """Fetch a non-target wallet (thread-safe: no shared writes). Returns (history, truncation note)."""
        if self.cache is not None:
            got = self._from_cache(address, target=False)
            if got is not None:
                if self.progress is not None:
                    self.progress.checked(address, got, cached=True)
                return got, None
        if self.budget.remaining <= 0:
            return None, f"budget: {address} not fetched"
        c = self.cfg.collect
        try:
            h = fetch_history(self.source, address, c, self.budget, now_ts=self.now_ts,
                              degree_cap=self.cfg.filters.degree_cap, window_min_txs=c.window_min_txs,
                              skip_for_degree=lambda tx: is_trade(tx, self.hubs))
        except SourceError as e:  # one counterparty failing must not sink the lookup
            return None, f"fetch failed: {address} ({e})"
        if self.cache is not None:  # a budget-cut history is saved too and continued by a later lookup
            self.cache.save_history(h, fetched_at=self.now_ts)
            self._count("miss")
        note = f"budget: {address} history cut at {len(h.txs)} txs" if h.stop_reason == "budget" else None
        if self.progress is not None:
            self.progress.checked(address, h)
        return h, note

    def light(self, address: str) -> History | None:
        """Quick profile: the newest page of a wallet (1 call), cached with stop_reason "light". A later full
        `history()` call continues it. Uses extra budget granted by the caller."""
        if address in self.histories:
            return self.histories[address]
        if self.cache is not None:
            m = self.cache.meta(address)
            if m is not None:
                h = self.cache.history(address)
                self._count("hit")
                return h
        c = self.cfg.collect
        try:
            h = fetch_history(self.source, address, c, self.budget, now_ts=self.now_ts, max_txs=c.page_size,
                              use_window=False)
        except SourceError:
            return None
        if h.stop_reason == "budget" and not h.txs:
            return None
        if not h.complete:
            h.stop_reason = "light"
        if self.cache is not None:
            self.cache.save_history(h, fetched_at=self.now_ts)
            self._count("miss")
        if self.progress is not None:
            self.progress.checked(address, h)
        return h

    def extend_until(self, addresses, start_ts: int, max_pages: int) -> int:
        """Make each wallet's history reach back to start_ts (at most max_pages more pages each, in parallel).
        Returns how many were extended."""
        c = self.cfg.collect

        def one(a: str):
            h = self.histories.get(a)
            if h is None and self.cache is not None and self.cache.meta(a) is not None:
                h = self.cache.history(a)
            if h is not None and (h.complete or (h.txs and h.txs[-1].ts <= start_ts)):
                return a, h, False  # already reaches back far enough
            try:
                more = fetch_history(self.source, a, c, self.budget, now_ts=self.now_ts, use_window=False,
                                     max_txs=max_pages * c.page_size, since_ts=start_ts,
                                     before=h.txs[-1].signature if h and h.txs else None)
            except SourceError:
                return a, h, False
            if h is None:
                # only reaches back to start_ts: a later lookup must continue it, not take it as the wallet's history
                # (a 1-tx stub of a 300-counterparty hub, cached as "window", passed as a whole profile; 2026-12-04)
                if not more.complete:
                    more.stop_reason = "light"
                return a, more, True
            return a, History(a, h.txs + more.txs, complete=more.complete, stop_reason=more.stop_reason), True

        n = 0
        with ThreadPoolExecutor(max(1, c.fetch_workers)) as ex:
            for a, h, changed in ex.map(one, list(addresses)):
                if h is None:
                    continue
                self.histories[a] = h
                if changed:
                    n += 1
                    if self.cache is not None:
                        self.cache.save_history(h, fetched_at=self.now_ts)
        self._degree.clear()
        return n

    def prefetch_light(self, addresses) -> dict:
        todo = [a for a in dict.fromkeys(addresses)]
        out: dict = {}
        with ThreadPoolExecutor(max(1, self.cfg.collect.fetch_workers)) as ex:
            for a, h in zip(todo, ex.map(self.light, todo)):
                if h is not None:
                    out[a] = h
        return out

    def _count(self, key: str) -> None:
        self.cache_stats[key] += 1  # small races between fetch threads only skew the counts

    def _from_cache(self, address: str, *, target: bool) -> History | None:
        """Cached history, reused as is if recent (or a hub), else topped up with only the newer txs.
        None: not cached, or the gap since the cached copy can't be closed (caller fetches afresh)."""
        m = self.cache.meta(address)
        if m is None:
            return None
        hist = self.cache.history(address)
        c = self.cfg.collect
        age_h = (self.now_ts - m.fetched_at) / 3600
        if m.stop_reason == "degree_cap" and age_h < c.hub_max_age_days * 24:
            self._count("hub_hit")
            return hist
        if m.stop_reason in ("budget", "light") and hist.txs and self.budget.remaining > 0:
            # cut short by a previous lookup's budget: continue where it stopped
            try:
                more = fetch_history(self.source, address, c, self.budget, now_ts=self.now_ts,
                                     degree_cap=None if target else self.cfg.filters.degree_cap,
                                     window_min_txs=max(c.window_min_txs - len(hist.txs), 0),
                                     use_window=not target, before=hist.txs[-1].signature,
                                     skip_for_degree=lambda tx: is_trade(tx, self.hubs))
            except SourceError:
                more = None
            if more is not None and more.txs:
                hist = History(address, hist.txs + more.txs, complete=more.complete, stop_reason=more.stop_reason)
                if not target and unique_counterparties(hist.txs, address, self.hubs) > self.cfg.filters.degree_cap:
                    hist.stop_reason = "degree_cap"
                self.cache.save_history(hist, fetched_at=m.fetched_at, busy=m.busy)
                self._count("topup")
        if age_h < c.cache_max_age_hours:
            self._count("hit")
            return hist
        cap = (c.busy_target_max_txs if m.busy else c.target_max_txs) if target else c.max_txs_per_wallet
        try:
            new, calls, met = top_up(self.source, hist, c, self.budget, max_pages=max(1, cap // c.page_size))
        except SourceError:
            self._count("hit")
            return hist  # stale but usable; the next lookup tries again
        if not met:
            if target and len(new) >= cap:
                # more new activity than the target keeps (a busy trader, days since the last lookup): the pages
                # just fetched ARE its newest `cap` txs, exactly what a fresh fetch would get, so keep them
                # instead of fetching the same pages again
                h = History(address, new[:cap], complete=False, stop_reason="max_txs", api_calls=calls)
                self.cache.save_history(h, fetched_at=self.now_ts, busy=m.busy)
                self._count("topup")
                return h
            self._count("refetch")
            return None
        txs = new + hist.txs
        complete = hist.complete and len(txs) <= cap
        stop = hist.stop_reason if len(txs) <= cap else "max_txs"
        h = History(address, txs[:cap], complete=complete, stop_reason=stop, api_calls=calls)
        if not target and not complete and unique_counterparties(h.txs, address, self.hubs) > self.cfg.filters.degree_cap:
            h.stop_reason = "degree_cap"
        self.cache.save_history(h, fetched_at=self.now_ts, busy=m.busy)
        self._count("topup")
        return h

    def history(self, address: str, *, target: bool = False) -> History | None:
        """Cached, budget-bounded history. None if the budget is already gone.
        Non-target wallets stop paging as soon as they exceed the degree cap; the target is never cut short
        by the degree cap or the time window (see `_fetch_target`)."""
        if address in self.histories:
            return self.histories[address]
        if target:
            t0 = time.time()
            p = self.progress
            if p is not None:
                p.start("history")
            h = self._fetch_target(address)
            self.timings["target"] = round(time.time() - t0, 1)
            if p is not None:
                n = len(h.txs) if h is not None else 0
                p.done("history", f"{n:,} transactions" + (" · busy trader" if self.busy.get(address) else ""))
                reused = self.cache_stats["scans_reused"]
                scanned = self.busy.get(address) or address in self.year_cut
                if scanned and reused:  # cached scans run no hooks
                    p.done("scans", "reused from the cache: " + ", ".join(reused))
                elif not scanned:
                    p.skip("scans", "Not needed: the wallet's whole history is already in" if h is not None and h.complete
                           else "Skipped: needs a Solscan key" if self.solscan is None
                           else "Not needed for this wallet")
                p.start("funding")
        else:
            h, note = self._fetch(address)
            if note:
                self.truncated.append(note)
            if h is None:
                return None
        self.histories[address] = h
        return h

    def prefetch(self, addresses) -> None:
        """Fetch several wallets at once (in priority order; already-cached ones skipped)."""
        todo = [a for a in dict.fromkeys(addresses) if a not in self.histories]
        if not todo:
            return
        workers = max(1, self.cfg.collect.fetch_workers)
        if workers == 1 or len(todo) == 1:
            for a in todo:
                self.history(a)
            return
        with ThreadPoolExecutor(workers) as ex:
            for a, (h, note) in zip(todo, ex.map(self._fetch, todo)):
                if note:
                    self.truncated.append(note)
                if h is not None:
                    self.histories.setdefault(a, h)

    # --- the target

    def _fetch_target(self, address: str) -> History:
        """Page 1 first. If 100 txs span less than `busy_first_page_days`, the target is busy: cap its full
        history at `busy_target_max_txs` (mostly trades) and start the deep scan (from now) and the year
        scan at once, alongside the rest of the full history. A target that only turns out busy by hitting
        the tx cap gets the scans afterwards. The target keeps at least its newest `target_window_min_txs`
        txs however old (so a dormant wallet still has a history), then the time window applies."""
        c = self.cfg.collect
        always = "always" in (c.deep_transfers, c.year_scan, c.recent_scan)
        if self.cache is not None and self.cache.meta(address) is not None:
            cached = self._from_cache(address, target=True)
            if cached is not None:
                return self._target_from_cache(cached, self.cache.meta(address).busy, always)
        first = fetch_history(self.source, address, c, self.budget, now_ts=self.now_ts,
                              max_txs=min(c.page_size, c.target_max_txs), use_window=False)
        if first.complete or not first.txs or first.stop_reason == "budget":
            self._save_target(first)
            return self._extend_target(first, from_now=False) if (always and first.txs) else first
        span_days = (first.txs[0].ts - first.txs[-1].ts) / 86_400
        early = span_days < c.busy_first_page_days
        if early:
            self.busy[address] = "first_page"
            self.budget.max_api_calls += c.busy_extra_calls
        cap = c.busy_target_max_txs if early else c.target_max_txs

        def rest() -> History:
            if len(first.txs) >= cap:
                return History(address, first.txs, complete=False, stop_reason="max_txs", api_calls=first.api_calls)
            r = fetch_history(self.source, address, c, self.budget, now_ts=self.now_ts,
                              window_min_txs=max(c.target_window_min_txs - len(first.txs), 0),
                              max_txs=cap - len(first.txs), before=first.txs[-1].signature)
            return History(address, first.txs + r.txs, complete=r.complete,
                           stop_reason=r.stop_reason, api_calls=first.api_calls + r.api_calls)

        if not early:
            full = rest()
            if full.stop_reason == "budget":
                self.truncated.append(f"budget: {address} history cut at {len(full.txs)} txs")
            if full.stop_reason != "max_txs":
                self._save_target(full)
                if always:
                    return self._extend_target(full, from_now=False)
                return self._year_for_cut(full)
            self.busy[address] = "tx_cap"
            self._save_target(full)
            return self._extend_target(full, from_now=False)
        with ThreadPoolExecutor(4) as ex:
            f_rest = ex.submit(rest)
            ext = self._start_scans(ex, first, from_now=True)
            full = f_rest.result()
            self._save_target(full)
            return self._merge(full, ext)

    def _save_target(self, full: History) -> None:
        if self.cache is not None:
            self.cache.save_history(full, fetched_at=self.now_ts, busy=self.busy.get(full.address))
            self._count("miss")

    def _target_from_cache(self, full: History, busy: str | None, always: bool) -> History:
        """Target found in the cache (topped up). Deepen it if it was cached as a counterparty (windowed),
        re-judge busyness if unknown, then run the scans (incrementally, from their own cache)."""
        c = self.cfg.collect
        address = full.address
        cap = c.busy_target_max_txs if busy else c.target_max_txs
        if (not full.complete and full.stop_reason in ("window", "degree_cap", "budget", "light") and full.txs
                and len(full.txs) < min(cap, c.target_window_min_txs)):
            more = fetch_history(self.source, address, c, self.budget, now_ts=self.now_ts,
                                 window_min_txs=max(c.target_window_min_txs - len(full.txs), 0),
                                 max_txs=cap - len(full.txs), before=full.txs[-1].signature)
            full = History(address, full.txs + more.txs, complete=more.complete, stop_reason=more.stop_reason,
                           api_calls=full.api_calls + more.api_calls)
        if busy is None and not full.complete and len(full.txs) >= c.page_size:
            page = full.txs[: c.page_size]
            if (page[0].ts - page[-1].ts) / 86_400 < c.busy_first_page_days:
                busy = "first_page"
            elif full.stop_reason == "max_txs":
                busy = "tx_cap"
        if busy:
            self.busy[address] = busy
            self.budget.max_api_calls += c.busy_extra_calls
        self.cache.save_history(full, fetched_at=self.now_ts, busy=busy)
        if busy or always:
            return self._extend_target(full, from_now=True)
        return self._year_for_cut(full)

    def _year_for_cut(self, full: History) -> History:
        """Not busy, but the history stopped at the time window: add the year scan alone (older large transfers),
        with its own few Helius calls. A history that is complete, or cut for another reason, is returned as is."""
        c = self.cfg.collect
        if not (c.year_scan_window_cut and c.year_scan != "never" and self.solscan is not None and full.txs
                and not full.complete and full.stop_reason == "window"):
            return full
        self.year_cut.add(full.address)
        self.budget.max_api_calls += c.year_cut_parse_calls
        with ThreadPoolExecutor(1) as ex:
            return self._merge(full, self._start_scans(ex, full, from_now=False, only_year=True))

    def _start_scans(self, ex, h: History, *, from_now: bool, only_year: bool = False) -> list:
        from .deep import deep_transfer_scan
        from .recentscan import recent_scan
        from .yearscan import year_scan

        c = self.cfg.collect
        want = lambda mode: mode in ("always", "busy")  # only called for busy targets, or when a mode is "always"
        run_year = want(c.year_scan) and self.solscan is not None
        if want(c.year_scan) and self.solscan is None:
            self.truncated.append("year scan skipped: no Solscan source (set SOLSCAN_API_KEY)")
        def timed(kind, fn, *a, **kw):
            t0 = time.time()
            if self.progress is not None:
                self.progress.scan_start(kind)
            try:
                return fn(*a, **kw)
            finally:
                self.timings[f"{kind}_scan"] = round(time.time() - t0, 1)
                if self.progress is not None:
                    self.progress.scan_done(kind)

        def plan(kind: str, window_days: int):
            """('run', None) | ('reuse', cached txs) | ('incremental', since_ts), from the scan cache."""
            if self.cache is None:
                return "run", None
            sm = self.cache.scan_meta(h.address, kind)
            start = self.now_ts - window_days * 86_400
            if sm is None or sm.covered_from > start + 86_400:  # never ran, or covered a shorter window
                return "run", None
            self._scan_prev[kind] = self.cache.scan_txs(h.address, kind, start)
            if (self.now_ts - sm.ran_at) / 3600 < c.cache_max_age_hours:
                return "reuse", self._scan_prev[kind]
            return "incremental", sm.ran_at - 86_400  # one day of overlap

        def add(kind: str, window_days: int, submit):
            mode, arg = plan(kind, window_days)
            if mode == "reuse":
                jobs.append((kind, _Done((arg, None))))
                self.cache_stats["scans_reused"].append(kind)
                return
            if mode == "incremental":
                self.cache_stats["scans_incremental"].append(kind)
            since = arg if mode == "incremental" else None
            self._scan_since[kind] = since if since is not None else self.now_ts - window_days * 86_400
            jobs.append((kind, submit(since)))

        jobs = []
        if only_year:
            add("year", c.year_window_days,
                lambda since: ex.submit(timed, "year", year_scan, self, h, self.solscan, since, c.year_cut_parse_calls))
            return jobs
        run_recent = want(c.recent_scan) and self.solscan is not None
        if run_recent:  # parallel pages: does the deep scan's job in a fraction of the time
            add("recent", c.recent_window_days,
                lambda since: ex.submit(timed, "recent", recent_scan, self, h, self.solscan, since))
        if want(c.deep_transfers) and (not run_recent or c.deep_max_calls_with_recent > 0):
            # beside the recent scan, a short deep scan cross-checks Solscan's index (hidden behind the year scan)
            cap = (c.deep_max_calls_with_recent if run_recent else
                   c.deep_max_calls_with_year if run_year else c.deep_max_calls)
            add("deep", c.deep_window_days,
                lambda since: ex.submit(timed, "deep", deep_transfer_scan, self.source, h, self.cfg, self.budget,
                                        now_ts=self.now_ts, from_now=from_now, max_calls=cap, since_ts=since))
        if run_year:
            add("year", c.year_window_days,
                lambda since: ex.submit(timed, "year", year_scan, self, h, self.solscan, since))
        return jobs

    def _extend_target(self, h: History, *, from_now: bool) -> History:
        with ThreadPoolExecutor(3) as ex:
            return self._merge(h, self._start_scans(ex, h, from_now=from_now))

    def _merge(self, full: History, jobs: list) -> History:
        by_sig = {t.signature: t for t in full.txs}
        calls = full.api_calls
        for kind, fut in jobs:
            res, scan = fut.result()
            if scan is None:  # reused from the cache
                for t in res:
                    by_sig.setdefault(t.signature, t)
                continue
            if kind == "deep":
                self.deep[full.address] = scan
                extra, calls = res.txs, calls + scan.api_calls
            elif kind == "recent":
                self.recent[full.address] = scan
                extra, calls = res, calls + scan.helius_calls
            else:
                self.year[full.address] = scan
                extra, calls = res, calls + scan.helius_calls
            prev = self._scan_prev.get(kind, [])
            for t in list(extra) + prev:
                by_sig.setdefault(t.signature, t)
            if self.cache is not None:
                base = {t.signature for t in full.txs}
                kept = [t for t in extra if t.signature not in base] + prev
                self.cache.save_scan(full.address, kind, kept, ran_at=self.now_ts,
                                     covered_from=self._scan_since.get(kind, self.now_ts))
        txs = sorted(by_sig.values(), key=lambda t: (t.ts, t.slot, t.signature), reverse=True)
        return History(full.address, txs, complete=False, stop_reason=full.stop_reason, api_calls=calls)

    # --- derived

    def degree(self, address: str) -> int | None:
        h = self.histories.get(address)
        if h is None:
            return None
        if address not in self._degree:
            self._degree[address] = unique_counterparties(h.txs, address, self.hubs)
        return self._degree[address]

    def is_degree_hub(self, address: str) -> bool:
        d = self.degree(address)
        return d is not None and d > self.cfg.filters.degree_cap

    def is_hub(self, address: str) -> bool:
        return self.hubs.is_hub(address) or self.is_degree_hub(address)


class _Done:
    """A finished 'future' for scan results reused from the cache."""

    def __init__(self, value):
        self._value = value

    def result(self):
        return self._value
