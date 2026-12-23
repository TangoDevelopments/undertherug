"""Recent scan for busy targets (replaces the Helius deep scan when Solscan is available).

The deep scan pages Helius transfers one page at a time (~3.5 s each), the slowest step of a busy lookup.
Solscan pages are numbered, so the same window is listed in parallel. Then, locally, before any Helius call:
  - swaps are dropped: the target sends one asset and receives another in the same tx (SOL == wSOL);
  - small SOL / stablecoin transfers are dropped (the deep scan's $1k cut);
  - memecoins pushed in by wallets the target never sent anything to are dropped (airdrop spam).
What is left (memecoin bags sent by the target, big SOL/stablecoin transfers, tokens from known contacts)
is parsed by Helius and filtered by the normal trade test, like the year scan.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass

from .deep import STABLES
from .models import WSOL_MINT, History, Tx
from .yearscan import parse_and_filter, thresholds

NATIVE = "So11111111111111111111111111111111111111111"


@dataclass
class RecentScan:
    solscan_calls: int = 0
    rows: int = 0
    txs: int = 0
    swaps_dropped: int = 0      # swap-shaped from the rows: never sent to Helius
    small_dropped: int = 0      # SOL / stablecoin moves under the $ cut
    spam_dropped: int = 0       # tokens pushed in by wallets the target never sent to
    candidate_txs: int = 0
    helius_calls: int = 0
    kept: int = 0
    trades_dropped: int = 0     # trades Helius still found among the candidates
    unparsed: int = 0
    oldest_ts: int | None = None
    solscan_capped: bool = False
    stop_reason: str = "done"

    def to_dict(self) -> dict:
        return asdict(self)


def _asset(r: dict) -> str:
    return "SOL" if r["token_address"] in (NATIVE, WSOL_MINT) else r["token_address"]


def recent_scan(ctx, hist: History, solscan, since_ts: int | None = None) -> tuple[list[Tx], RecentScan]:
    c = ctx.cfg.collect
    scan = RecentScan()
    me = hist.address
    since = ctx.now_ts - c.recent_window_days * 86_400
    if since_ts is not None:
        since = max(since, since_ts)
    rows, scan.solscan_calls, scan.solscan_capped = solscan.all_transfers(me, since_ts=since,
                                                                          max_calls=c.recent_max_solscan_calls)
    scan.rows = len(rows)
    th = thresholds(ctx.cfg)
    min_sol, min_usd = th["SOL"], c.deep_min_usd
    by_tx: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["from_address"] != r["to_address"]:
            by_tx[r["trans_id"]].append(r)
    scan.txs = len(by_tx)

    other = lambda r: r["to_address"] if r["flow"] == "out" else r["from_address"]
    amount = lambda r: r["amount"] / 10 ** r["token_decimals"]
    plain: dict[str, list[dict]] = {}
    for sig, legs in by_tx.items():
        out = {_asset(r) for r in legs if r["flow"] == "out"}
        inn = {_asset(r) for r in legs if r["flow"] == "in"}
        if out and inn and len(out | inn) >= 2:
            scan.swaps_dropped += 1
        else:
            plain[sig] = legs
    contacts = {other(r) for legs in plain.values() for r in legs if r["flow"] == "out"}

    have = {t.signature for t in hist.txs}
    keep: dict[str, int] = {}
    for sig, legs in plain.items():
        verdict = "small"
        for r in legs:
            a = _asset(r)
            if a == "SOL" or a in STABLES:
                if amount(r) >= (min_sol if a == "SOL" else min_usd):
                    verdict = "keep"
            elif r["flow"] == "out" or other(r) in contacts:
                verdict = "keep"
            elif verdict == "small":
                verdict = "spam"
        if verdict == "keep":
            if sig not in have:
                keep[sig] = max(r["block_time"] for r in legs)
        elif verdict == "spam":
            scan.spam_dropped += 1
        else:
            scan.small_dropped += 1
    sigs = sorted(keep, key=keep.get, reverse=True)
    scan.candidate_txs = len(sigs)
    kept, st = parse_and_filter(ctx, sigs, c.year_parse_workers, c.recent_max_parse_calls)
    scan.helius_calls, scan.unparsed = st["helius_calls"], st["unparsed"]
    scan.trades_dropped, scan.stop_reason = st["trades_dropped"], st["stop_reason"]
    scan.kept = len(kept)
    scan.oldest_ts = min((t.ts for t in kept), default=None)
    return kept, scan
