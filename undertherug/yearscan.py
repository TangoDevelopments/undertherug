"""Year scan for busy targets: reach a year back in minutes instead of weeks.

1. Solscan lists the target's large movements (SOL / wSOL >= year_min_sol, stablecoins >= deep_min_usd)
   over `year_window_days`, many pages at once. Those rows include trade legs: a swap's SOL leg is an
   ordinary transfer to Solscan.
2. Helius parses those transactions by signature (100 per call, a few calls at once).
3. The normal trade test (`filters.is_trade`: DEX program, SWAP type, or swap-shaped) drops the trades;
   what is left joins the target's history and goes through the usual link finding and scoring.
Memecoin transfers can't be size-filtered (no price), so they are not in this scan; the Helius deep
scan of recent history covers them.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from .addresses import b58decode
from .collect import BudgetExceeded
from .deep import STABLES
from .filters import is_trade
from .models import WSOL_MINT, History, Tx
from .sources.base import SourceError


@dataclass
class YearScan:
    solscan_calls: int = 0
    rows: int = 0                 # large legs Solscan returned (trade legs included)
    candidate_txs: int = 0        # distinct transactions among them, not already fetched
    helius_calls: int = 0
    parsed: int = 0
    kept: int = 0                 # plain transfers added to the target's history
    trades_dropped: int = 0
    failed_dropped: int = 0
    pool_txs_skipped: int = 0     # txs only with pool-like counterparties (many large legs both ways): not parsed
    unparsed: int = 0             # candidates left unparsed (call cap or budget)
    oldest_ts: int | None = None  # oldest transfer kept
    solscan_capped: bool = False
    stop_reason: str = "done"     # done | max_parse_calls | budget
    mins: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def thresholds(cfg) -> dict[str, float]:
    c = cfg.collect
    min_sol = c.deep_min_usd / c.sol_usd if c.sol_usd > 0 else c.year_min_sol
    return {"SOL": round(min_sol, 6), WSOL_MINT: round(min_sol, 6), **{m: c.deep_min_usd for m in sorted(STABLES)}}


def year_scan(ctx, hist: History, solscan, since_ts: int | None = None,
              max_parse_calls: int | None = None) -> tuple[list[Tx], YearScan]:
    """Returns (plain transfers to add, stats). Uses ctx.source for parsing and ctx.budget for Helius calls."""
    c = ctx.cfg.collect
    scan = YearScan(mins={("SOL" if k == "SOL" else k[:4] + "…"): v for k, v in thresholds(ctx.cfg).items()})
    since = ctx.now_ts - c.year_window_days * 86_400
    if since_ts is not None:
        since = max(since, since_ts)
    rows, scan.solscan_calls, scan.solscan_capped = solscan.big_transfers(hist.address, since_ts=since,
                                                                           mins=thresholds(ctx.cfg))
    scan.rows = len(rows)
    have = {t.signature for t in hist.txs}
    other = lambda r: r["to_address"] if r["flow"] == "out" else r["from_address"]
    flows: dict[str, dict[str, int]] = {}
    for r in rows:
        f = flows.setdefault(other(r), {"in": 0, "out": 0})
        f[r["flow"]] = f.get(r["flow"], 0) + 1
    # A trading pool trades both ways with the target thousands of times; a side wallet rarely does.
    pools = {a for a, f in flows.items() if f["in"] + f["out"] >= c.year_pool_min_rows and f["in"] and f["out"]}
    order: dict[str, int] = {}
    pool_only: set[str] = set()
    for r in rows:
        o = other(r)
        if o == hist.address or r["trans_id"] in have:
            continue
        if o in pools:
            pool_only.add(r["trans_id"])
            continue
        order[r["trans_id"]] = max(order.get(r["trans_id"], 0), r["block_time"])
    scan.pool_txs_skipped = len(pool_only - set(order))
    sigs = sorted(order, key=order.get, reverse=True)  # newest first
    scan.candidate_txs = len(sigs)
    kept, st = parse_and_filter(ctx, sigs, c.year_parse_workers,
                                c.year_max_parse_calls if max_parse_calls is None else max_parse_calls)
    scan.helius_calls, scan.parsed, scan.unparsed = st["helius_calls"], st["parsed"], st["unparsed"]
    scan.trades_dropped, scan.failed_dropped, scan.stop_reason = st["trades_dropped"], st["failed_dropped"], st["stop_reason"]
    scan.kept = len(kept)
    scan.oldest_ts = min((t.ts for t in kept), default=None)
    return kept, scan


def is_signature(s) -> bool:
    """A Solana transaction id: base58 that decodes to 64 bytes."""
    if not isinstance(s, str) or not 64 <= len(s) <= 90:
        return False
    try:
        return len(b58decode(s)) == 64
    except ValueError:
        return False


def parse_and_filter(ctx, sigs: list[str], workers: int, max_calls: int) -> tuple[list[Tx], dict]:
    """Parse `sigs` with Helius (100 per call, `workers` at once, at most `max_calls`, from ctx.budget) and
    keep the plain transfers: failed txs and trades (filters.is_trade) are dropped."""
    st = {"helius_calls": 0, "parsed": 0, "unparsed": 0, "trades_dropped": 0, "failed_dropped": 0, "stop_reason": "done",
          "invalid_ids": 0, "rejected_ids": 0, "failed_batches": 0}
    good = [s for s in sigs if is_signature(s)]       # Solscan ids Helius would reject: never send them
    st["invalid_ids"] = len(sigs) - len(good)
    sigs = good
    batches = [sigs[i:i + 100] for i in range(0, len(sigs), 100)]
    if len(batches) > max_calls:
        st["stop_reason"] = "max_parse_calls"
        st["unparsed"] += sum(len(b) for b in batches[max_calls:])
        batches = batches[:max_calls]

    lock = threading.Lock()

    def parse(batch: list[str]) -> list[Tx] | None:
        """One batch; if Helius rejects an id in it, split and retry to isolate it (one bad id must not sink
        the lookup). Other failures skip just this batch. None = budget spent."""
        try:
            ctx.budget.take()
        except BudgetExceeded:
            return None
        try:
            return ctx.source.get_by_signatures(batch)
        except SourceError as e:
            if "HTTP 400" not in str(e):
                with lock:
                    st["failed_batches"] += 1
                    st["unparsed"] += len(batch)
                return []
            if len(batch) == 1:
                with lock:
                    st["rejected_ids"] += 1
                return []
            mid = len(batch) // 2
            out: list[Tx] = []
            for half in (batch[:mid], batch[mid:]):
                got = parse(half)
                if got is None:
                    with lock:
                        st["unparsed"] += len(half)
                    continue
                out += got
            return out

    parsed: list[Tx] = []
    with ThreadPoolExecutor(max(1, workers)) as ex:
        for batch, res in zip(batches, ex.map(parse, batches)):
            if res is None:
                st["stop_reason"] = "budget"
                st["unparsed"] += len(batch)
                continue
            st["helius_calls"] += 1
            parsed += res
    st["parsed"] = len(parsed)
    skipped = st["invalid_ids"] + st["rejected_ids"]
    if skipped or st["failed_batches"]:
        ctx.truncated.append(f"parse: skipped {skipped} transaction ids Helius would not parse"
                             + (f", {st['failed_batches']} batches failed" if st["failed_batches"] else ""))
    kept = []
    for tx in parsed:
        if tx.failed:
            st["failed_dropped"] += 1
        elif is_trade(tx, ctx.hubs):
            st["trades_dropped"] += 1
        else:
            kept.append(tx)
    return kept, st
