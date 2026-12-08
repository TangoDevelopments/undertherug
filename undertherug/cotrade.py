"""Co-trading (build-order step 5): the candidate trades the same tokens as the target, at the same moment.

For each candidate: its swaps are matched to the target's swaps on the same token and side (buy / sell)
within `window_s` seconds. Distinct tokens matched across >= `min_tokens` is the signal (brief: "same-slot or
within-seconds buys, repeated across 3+ tokens"). This is how a person confirms side wallets by hand:
"matching memecoin buys at the same time as the main wallet".

Copy-trading bots are the trap: they buy seconds AFTER a KOL, every time. A side wallet run by the same person
(or the same bundle) trades in the same slot, or first. So when nearly every match lags the target and none
shares a slot, the wallet is flagged copy-trader-like and scores far less.

Only existing candidates are checked (it confirms, it doesn't discover); each candidate's history is extended
just far enough to cover the target's own trading window.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass

from .filters import trades_by
from .models import WSOL_MINT, History

VALUE_MINTS = {WSOL_MINT, "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
               "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB", "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB"}


@dataclass(frozen=True)
class TradeLeg:
    side: str   # "buy" | "sell"
    mint: str
    ts: int
    slot: int
    sig: str


def trade_legs(h: History, wallet: str, hubs) -> list[TradeLeg]:
    """Token bought / sold by `wallet` in its swaps (SOL, wSOL and stablecoins are the money side)."""
    out = []
    for tx in h.txs:
        if tx.failed or not trades_by(tx, wallet, hubs):
            continue
        seen = set()
        for t in tx.tokens:
            if t.mint in VALUE_MINTS or t.src == t.dst:
                continue
            side = "buy" if t.dst == wallet else "sell" if t.src == wallet else None
            if side and (side, t.mint) not in seen:
                seen.add((side, t.mint))
                out.append(TradeLeg(side, t.mint, tx.ts, tx.slot, tx.signature))
    return out


def _index(legs: list[TradeLeg]) -> dict:
    idx: dict[tuple[str, str], list[TradeLeg]] = defaultdict(list)
    for l in legs:
        idx[(l.side, l.mint)].append(l)
    for v in idx.values():
        v.sort(key=lambda l: (l.ts, l.slot))
    return idx


def match(target_idx: dict, legs: list[TradeLeg], window_s: int) -> list[dict]:
    """Best match per (side, token): the candidate leg closest in time to a target leg, within window_s."""
    best: dict[tuple[str, str], dict] = {}
    for l in legs:
        tl = target_idx.get((l.side, l.mint))
        if not tl:
            continue
        times = [x.ts for x in tl]
        i = bisect_left(times, l.ts)
        for j in (i - 1, i):
            if 0 <= j < len(tl):
                t = tl[j]
                d = l.ts - t.ts
                if abs(d) <= window_s:
                    m = {"side": l.side, "token": l.mint, "seconds_delta": d, "slot_delta": l.slot - t.slot,
                         "sig": l.sig, "target_sig": t.sig, "ts": l.ts}
                    k = (l.side, l.mint)
                    if k not in best or abs(d) < abs(best[k]["seconds_delta"]):
                        best[k] = m
    return sorted(best.values(), key=lambda m: m["ts"], reverse=True)


def summarize(matches: list[dict], cfg) -> dict:
    tokens = {m["token"] for m in matches}
    same_slot = {m["token"] for m in matches if m["slot_delta"] == 0}
    after = [m for m in matches if m["seconds_delta"] > 0 and m["slot_delta"] > 0]
    follows = (len(tokens) >= cfg.min_tokens and not same_slot
               and len(after) >= cfg.copy_after_share * len(matches))
    lags = sorted(m["seconds_delta"] for m in after)
    return {"tokens": len(tokens), "same_slot_tokens": len(same_slot), "min_tokens": cfg.min_tokens,
            "buys": sum(m["side"] == "buy" for m in matches), "sells": sum(m["side"] == "sell" for m in matches),
            "follows_target": follows, "median_lag_s": lags[len(lags) // 2] if lags else None,
            "matches": matches, "sigs": sorted({m["sig"] for m in matches} | {m["target_sig"] for m in matches})}


def find_co_trading(ctx, target: str, candidates: list[dict]) -> dict:
    """Adds families["co_trading"] to candidates with >= 1 matched token. Returns a run summary."""
    cc = ctx.cfg.cotrade
    th = ctx.histories.get(target)
    t_legs = trade_legs(th, target, ctx.hubs) if th else []
    summary = {"target_trades": len(t_legs), "window_start": None, "checked": 0, "extended": 0, "with_matches": 0}
    if not t_legs:
        return summary
    start = min(l.ts for l in t_legs)
    summary["window_start"] = start
    idx = _index(t_legs)
    # strongest candidates first: they get the allowance when it can't cover everyone
    order = sorted(candidates, key=lambda c: (len(c["families"]), len(c["signatures"])), reverse=True)
    todo = [c["address"] for c in order][: cc.max_candidates]
    # make sure each candidate's history reaches back to the start of the target's trading window
    need = [a for a in todo if not _covers(ctx.histories.get(a), start)]
    if need and cc.max_calls > 0:
        grant = min(len(need) * cc.max_pages, cc.max_calls)
        ctx.budget.max_api_calls = max(ctx.budget.max_api_calls, ctx.budget.calls) + grant
        summary["extended"] = ctx.extend_until(need, start, cc.max_pages)
    for c in candidates:
        a = c["address"]
        if a not in todo:
            continue
        h = ctx.histories.get(a)
        if h is None:
            continue
        summary["checked"] += 1
        m = match(idx, trade_legs(h, a, ctx.hubs), cc.window_s)
        if m:
            c["families"]["co_trading"] = summarize(m, cc)
            c["signatures"] = sorted(set(c["signatures"]) | set(c["families"]["co_trading"]["sigs"]))
            summary["with_matches"] += 1
    return summary


def _covers(h: History | None, start: int) -> bool:
    return h is not None and (h.complete or (h.txs and h.txs[-1].ts <= start))
