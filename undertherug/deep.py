"""Deep transfer scan for busy targets.

An active trader can burn `target_max_txs` in a week of swaps, so older funding and side-wallet
transfers never get fetched. This pass pages on through plain transfers only (no swaps) and keeps
the ones worth >= `deep_min_usd`, the way one would filter a wallet's transfer history by hand.

Valuing transfers (no price feed yet):
  stablecoins (USDC, USDT, USD1)  amount = dollars (exact)
  SOL / wSOL                      amount x `sol_usd` (one fixed price from config; approximate)
  any other token                 value unknown: KEPT and counted, never silently dropped
Dust, rent and spam are dropped later by the normal filters; this only decides what to fetch.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .collect import BudgetExceeded
from .config import Config
from .models import LAMPORTS_PER_SOL, WSOL_MINT, History, Tx

STABLES = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB",   # USD1
}


@dataclass
class DeepScan:
    api_calls: int = 0
    scanned: int = 0            # transfer txs returned by the source
    kept: int = 0
    kept_unknown_value: int = 0  # kept because the token has no price (memecoins etc.)
    dropped_small: int = 0
    oldest_ts: int | None = None
    stop_reason: str = ""        # exhausted | window | max_calls | budget
    sol_threshold: float | None = None  # SOL amount that counted as >= deep_min_usd (None: sol_usd unset)

    def to_dict(self) -> dict:
        return asdict(self)


def classify(tx: Tx, wallet: str, cfg: Config) -> str:
    """'keep' | 'unknown' (kept, no price) | 'small'."""
    c = cfg.collect
    min_sol = (c.deep_min_usd / c.sol_usd) if c.sol_usd > 0 else cfg.filters.min_funding_sol
    unknown = False
    for n in tx.native:
        if wallet in (n.src, n.dst) and n.src != n.dst and n.lamports / LAMPORTS_PER_SOL >= min_sol:
            return "keep"
    for t in tx.tokens:
        if wallet not in (t.src, t.dst) or t.src == t.dst:
            continue
        if t.mint in STABLES:
            if t.amount >= c.deep_min_usd:
                return "keep"
        elif t.mint == WSOL_MINT:
            if t.amount >= min_sol:
                return "keep"
        elif t.amount > 0:
            unknown = True
    return "unknown" if unknown else "small"


def deep_transfer_scan(source, hist: History, cfg: Config, budget, *, now_ts: int, from_now: bool = False,
                       max_calls: int | None = None, since_ts: int | None = None) -> tuple[History, DeepScan]:
    """Continue `hist` (newest-first, cut short) with transfers older than its oldest tx, or (`from_now`)
    scan transfers from the newest, running alongside the full-history fetch (duplicates merge later).
    Returns the merged history (still marked incomplete) and what the scan did."""
    c = cfg.collect
    cap = c.deep_max_calls if max_calls is None else max_calls
    scan = DeepScan(sol_threshold=round(c.deep_min_usd / c.sol_usd, 4) if c.sol_usd > 0 else None)
    since = now_ts - c.deep_window_days * 86_400 if c.deep_window_days > 0 else None
    if since_ts is not None:  # incremental re-run: only the period since the cached scan
        since = since_ts if since is None else max(since, since_ts)
    have = {t.signature for t in hist.txs}
    kept: list[Tx] = []
    cursor = None if from_now else (hist.txs[-1].signature if hist.txs else None)
    while True:
        if scan.api_calls >= cap:
            scan.stop_reason = "max_calls"
            break
        try:
            budget.take()
        except BudgetExceeded:
            scan.stop_reason = "budget"
            break
        scan.api_calls += 1
        page, cursor = source.get_transfers(hist.address, before=cursor, limit=c.page_size)
        out_of_window = False
        for tx in page:
            if since is not None and tx.ts < since:
                out_of_window = True
                break
            scan.scanned += 1
            scan.oldest_ts = tx.ts
            if tx.signature in have or tx.failed:
                continue
            verdict = classify(tx, hist.address, cfg)
            if verdict == "small":
                scan.dropped_small += 1
                continue
            scan.kept += 1
            scan.kept_unknown_value += verdict == "unknown"
            have.add(tx.signature)
            kept.append(tx)
        if out_of_window:
            scan.stop_reason = "window"
            break
        if cursor is None:
            scan.stop_reason = "exhausted"
            break
    merged = sorted(hist.txs + kept, key=lambda t: (t.ts, t.slot, t.signature), reverse=True)
    return History(hist.address, merged, complete=False, stop_reason=hist.stop_reason,
                   api_calls=hist.api_calls + scan.api_calls), scan
