"""Live progress of one lookup, for the local page (`utr view ADDRESS`): which step is running, calls used,
an estimate of what's left, and the wallets found so far (scored on the evidence gathered up to that point).

The lookup calls the hooks; the web server reads `snapshot()` from another thread. Hooks never raise into the
lookup and never change its result: a preview that fails is simply skipped.
"""
from __future__ import annotations

import threading
import time

STEPS = (
    ("history", "Wallet history"),
    ("scans", "A year of large transfers"),
    ("funding", "Funding tree"),
    ("direct", "Direct transfers"),
    ("sweeps", "Shared destinations"),
    ("co_trading", "Matching trades"),
    ("activity", "What each wallet does now"),
    ("identity", "Known exchanges and protocols"),
)
# share of a typical busy lookup's time (live, West and Cooker cold): drives the bar when calls say little
WEIGHTS = {"history": 0.2, "scans": 0.1, "funding": 0.15, "direct": 0.1, "sweeps": 0.15, "co_trading": 0.15,
           "activity": 0.13, "identity": 0.02}
SCAN_NAMES = {"recent": "last 30 days", "deep": "transfers only", "year": "past year"}


class Progress:
    def __init__(self, target: str, cfg=None, name: str | None = None):
        self.target = target
        self.name = name  # how sentences refer to the target ("Cooker"), else its short address
        self.profile: dict | None = None  # name / handle / avatar from CabalSpy, once matched
        self.cfg = cfg
        self._lock = threading.Lock()
        self.started = time.time()
        self.steps = {k: {"key": k, "label": lbl, "status": "pending", "started": None, "ended": None, "detail": None}
                      for k, lbl in STEPS}
        self._scans_running: set[str] = set()
        self._scans_done: list[str] = []
        self.ctx = None
        self.preview: list[dict] = []
        self.preview_counts: dict = {}
        self.preview_stage: str | None = None
        self.finished: float | None = None
        self.error: str | None = None
        self.cached: bool = False
        self.events: list[dict] = []          # per-wallet log; read with snapshot(since=seq)
        self.seq = 0
        self._known: dict[str, dict] = {}     # address -> what the page was last told (score, band, families)
        self._dropped: set[str] = set()

    # --- hooks called by the lookup

    def attach(self, ctx) -> None:
        self.ctx = ctx

    def start(self, key: str, detail: str | None = None) -> None:
        with self._lock:
            s = self.steps[key]
            if s["status"] == "pending":
                s.update(status="running", started=time.time())
            if detail:
                s["detail"] = detail

    def done(self, key: str, detail: str | None = None) -> None:
        with self._lock:
            s = self.steps[key]
            if s["started"] is None:
                s["started"] = time.time()
            s.update(status="done", ended=time.time())
            if detail is not None:
                s["detail"] = detail

    def skip(self, key: str, why: str) -> None:
        with self._lock:
            if self.steps[key]["status"] == "pending":
                self.steps[key].update(status="skipped", detail=why)

    def scan_start(self, kind: str) -> None:
        with self._lock:
            self._scans_running.add(kind)
        self.start("scans", "running: " + ", ".join(SCAN_NAMES.get(k, k) for k in sorted(self._scans_running)))

    def scan_done(self, kind: str) -> None:
        with self._lock:
            self._scans_running.discard(kind)
            self._scans_done.append(kind)
            running = sorted(self._scans_running)
        if running:
            self.start("scans", "running: " + ", ".join(SCAN_NAMES.get(k, k) for k in running))
        else:
            self.done("scans", "done: " + ", ".join(SCAN_NAMES.get(k, k) for k in self._scans_done))

    def set_preview(self, ranked: list[dict], stage: str) -> None:
        rows = [{"address": s["address"], "rank": s["rank"], "score": s["score"], "band": s["band"],
                 "families": [f for f, v in s["families"].items() if v["points"] > 0]}
                for s in ranked if s["band"] != "weak"]
        with self._lock:
            self.preview = rows[:40]
            self.preview_counts = {b: sum(1 for s in ranked if s["band"] == b) for b in ("likely", "possible", "weak")}
            self.preview_stage = stage

    def finish(self, error: str | None = None, cached: bool = False) -> None:
        with self._lock:
            self.finished = time.time()
            self.error = error
            self.cached = cached
            if not error:
                for s in self.steps.values():
                    if s["status"] in ("pending", "running"):
                        s.update(status="done" if s["status"] == "running" else "skipped",
                                 ended=s["ended"] or time.time())

    # --- per-wallet events

    MAX_EVENTS = 4000

    def emit(self, kind: str, text: str, address: str | None = None, **facts) -> None:
        """kind: note | check | found | evidence | drop | activity. Never raises into the lookup."""
        with self._lock:
            self.seq += 1
            e = {"seq": self.seq, "t": round(time.time() - self.started, 2), "kind": kind, "text": text}
            if address:
                e["a"] = address
            e.update({k: v for k, v in facts.items() if v is not None})
            self.events.append(e)
            if len(self.events) > self.MAX_EVENTS:
                del self.events[: len(self.events) - self.MAX_EVENTS]

    def checked(self, address: str, h, cached: bool = False) -> None:
        n = len(h.txs) if h is not None else 0
        note = " · busy, 200+ counterparties" if getattr(h, "stop_reason", None) == "degree_cap" else ""
        self.emit("check", f"read {n:,} transaction{'s' if n != 1 else ''}{note}" + (" (cached)" if cached else ""), address)

    def dropped(self, address: str, why: str) -> None:
        if address in self._dropped:
            return
        self._dropped.add(address)
        self.emit("drop", why, address)

    def diff(self, ranked: list[dict], plain: dict, stage: str) -> None:
        """Turn a fresh scoring of everything found so far into per-wallet events: a wallet seen for the first
        time ("found"), new evidence for one already seen ("evidence"), and its new score / band for the map."""
        from .view import map_point
        for s in ranked:
            a = s["address"]
            fams = {f for f, v in s["families"].items() if v["points"] != 0}
            band = {"likely": "s", "possible": "p"}.get(s["band"], "w")
            prev = self._known.get(a)
            sig = {x["key"]: x["sentence"] for x in plain.get(a, {}).get("signals", [])}
            s = dict(s, plain=plain.get(a, {"why": "", "signals": []}))
            point = map_point(s)
            if prev is None:
                first = next(iter(sig.values()), "")
                self.emit("found", first, a, band=band, score=s["score"], point=point, stage=stage)
            else:
                new = [k for k in fams - prev["fams"] if k in sig]
                for k in new:
                    self.emit("evidence", sig[k], a, band=band, score=s["score"], point=point, stage=stage,
                              promoted=band if band != prev["band"] and band != "w" else None)
                if not new and (s["score"] != prev["score"] or band != prev["band"]):
                    self.emit("evidence", "", a, band=band, score=s["score"], point=point, stage=stage, quiet=True,
                              promoted=band if band != prev["band"] and band != "w" else None)
            self._known[a] = {"score": s["score"], "band": band, "fams": fams, "why": s["plain"].get("why", "")}

    def activity(self, ranked: list[dict]) -> None:
        from .view import map_point
        for s in ranked:
            a, act = s["address"], s.get("activity") or {}
            if s["band"] == "weak" or not act:
                continue
            bits = [act.get("label") or "unknown"]
            v = act.get("volume_sol_recent")
            if v:
                amt = f"{v:,.0f}" if v >= 10 else f"{v:.2g}"
                bits.append(f"{amt}{'' if act.get('volume_covers_window') else '+'} SOL traded in 30 days")
            elif act.get("trades_recent") == 0:
                bits.append("no trades in 30 days")
            if (act.get("balance_usd") or 0) >= 1:  # "holds $0" for a few cents is noise
                bits.append(f"holds ${act['balance_usd']:,.0f}")
            known = self._known.get(a, {})
            point = map_point(dict(s, plain={"why": known.get("why", "")}))
            point.pop("why", None)
            self.emit("activity", ", ".join(bits), a, point=point)

    def matched(self, profile: dict | None, note: str) -> None:
        """The CabalSpy check that opens every scan: name and picture for the page, a line for the feed."""
        with self._lock:
            self.profile = profile or None
            if profile and profile.get("name") and not self.name:
                self.name = profile["name"]
        self.emit("note", note)

    # --- read by the server

    def _calls(self) -> tuple[int, int]:
        b = getattr(self.ctx, "budget", None)
        if b is None:
            return 0, 0
        used, expected = b.calls, b.max_api_calls
        cfg = self.cfg
        if cfg is not None:  # grants not made yet (each step adds its own allowance when it starts)
            st = lambda k: self.steps[k]["status"]
            if st("direct") == "pending":
                expected += cfg.links.light_profile_links
            if st("co_trading") in ("pending",):
                expected += cfg.cotrade.max_calls
            if st("activity") in ("pending",):
                expected += cfg.activity.max_profiles
        return used, max(expected, used)

    def snapshot(self, since: int | None = None) -> dict:
        with self._lock:
            events = [e for e in self.events if since is not None and e["seq"] > since] if since is not None else []
            seq = self.seq
            steps = [dict(s) for s in self.steps.values()]
            preview = list(self.preview)
            counts = dict(self.preview_counts)
            stage, finished, error, cached = self.preview_stage, self.finished, self.error, self.cached
        now = time.time()
        elapsed = (finished or now) - self.started
        for s in steps:
            s["seconds"] = round(((s["ended"] or now) - s["started"]), 1) if s["started"] else None
            s.pop("started"), s.pop("ended")
        used, expected = self._calls()
        by_steps = sum(WEIGHTS[s["key"]] * (1 if s["status"] in ("done", "skipped") else
                                           0.5 if s["status"] == "running" else 0) for s in steps)
        by_calls = used / expected if expected else 0
        frac = 1.0 if finished and not error else min(max(by_steps, by_calls), 0.99)
        eta = None
        if not finished and frac >= 0.08 and elapsed > 5:
            eta = round(elapsed * (1 - frac) / frac)
        return {"target": self.target, "elapsed": round(elapsed, 1), "fraction": round(frac, 3), "eta_s": eta,
                "calls": used, "expected_calls": expected, "steps": steps, "preview": preview,
                "preview_counts": counts, "preview_stage": stage, "done": finished is not None and not error,
                "error": error, "cached": cached, "seq": seq, "events": events,
                "profile": self.profile, "name": self.name}


class NullProgress:
    """Does nothing: the default when nobody is watching."""

    def __getattr__(self, name):
        return lambda *a, **kw: None
