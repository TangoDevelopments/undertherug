"""Activity labels: what each candidate wallet is doing now. Facts only; shown beside the link score and never
used to compute it (a dead wallet can still be strongly linked on-chain).

  active        traded within `active_days`
  pass-through  never traded, few txs, emptied: funded, then moved on
  empty         not active, balance below max(floor, empty_share x target's balance); the floor is
                empty_min_usd, or empty_min_usd_busy for a busy target (a KOL)
  holding       no recent trades, but recent transfers and still holds more than that
  dormant       nothing for `active_days`, still holds more than that
  unknown       no history or balance available
"Empty" scales with the target: $69 is nothing to a large KOL, but not to a small wallet.
Balances: SOL for every candidate (batched), plus USDC / USDT only where SOL alone is under the bar.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .filters import trades_by
from .models import LAMPORTS_PER_SOL, WSOL_MINT
from .sources.base import SourceError

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"


def _usd(sol_lamports: int, stables: float, sol_usd: float) -> float:
    return sol_lamports / LAMPORTS_PER_SOL * sol_usd + stables


def _moved_on_share(h, a: str, sol_usd: float) -> float | None:
    """Share of what the wallet received (SOL + stablecoins, in $) that it sent out again."""
    got = sent = 0.0
    for tx in h.txs:
        if tx.failed:
            continue
        for n in tx.native:
            v = n.lamports / LAMPORTS_PER_SOL * sol_usd
            got += v if n.dst == a and n.src != a else 0
            sent += v if n.src == a and n.dst != a else 0
        for t in tx.tokens:
            if t.mint in (USDC, USDT, WSOL_MINT):
                v = t.amount * (sol_usd if t.mint == WSOL_MINT else 1)
                got += v if t.dst == a and t.src != a else 0
                sent += v if t.src == a and t.dst != a else 0
    return sent / got if got else None


def trade_sol(tx, a: str) -> float:
    """SOL moved by wallet `a` in one trade: its SOL or wrapped-SOL leg, whichever is larger."""
    sol = sum(n.lamports for n in tx.native if a in (n.src, n.dst) and n.src != n.dst) / LAMPORTS_PER_SOL
    wsol = sum(t.amount for t in tx.tokens if t.mint == WSOL_MINT and a in (t.src, t.dst) and t.src != t.dst)
    return max(sol, wsol)


def label_candidates(ctx, target: str, candidates: list[dict]) -> dict:
    """Adds c["activity"] to each candidate in place. Returns a summary for the report."""
    ac = ctx.cfg.activity
    src = ctx.source
    from .prices import sol_usd as price_of_sol
    sol_usd, price_source = price_of_sol(ctx.cfg, ctx.cache)
    addrs = [c["address"] for c in candidates]

    # histories: most are already fetched; quick-profile the rest (1 call each), strongest candidates first and
    # at most max_profiles of them: labels never change a score, so they don't get an open-ended budget
    strong = sorted(candidates, key=lambda c: (len(c["families"]), len(c["signatures"])), reverse=True)
    missing = [c["address"] for c in strong if c["address"] not in ctx.histories][: ac.max_profiles]
    light: dict = {}
    if missing and ctx.budget.remaining > 0:
        ctx.budget.max_api_calls += len(missing)
        light = ctx.prefetch_light(missing)

    balances_ok = hasattr(src, "sol_balances")
    sol: dict[str, int] = {}
    stables: dict[str, float] = {}
    target_usd = None
    if balances_ok:
        try:
            sol = src.sol_balances(addrs + [target])
            t_st = src.token_balance(target, USDC) + src.token_balance(target, USDT)
            target_usd = _usd(sol.get(target, 0), t_st, sol_usd)
        except SourceError:
            balances_ok = False
    floor = ac.empty_min_usd_busy if ctx.busy.get(target) else ac.empty_min_usd
    bar = max(floor, ac.empty_share * (target_usd or 0))

    # stablecoins only where SOL alone is under the bar (those are the ones the label depends on)
    check = [a for a in addrs if balances_ok and _usd(sol.get(a, 0), 0, sol_usd) < bar][: ac.max_balance_checks]

    def stable_of(a: str) -> float | None:
        try:
            return src.token_balance(a, USDC) + src.token_balance(a, USDT)
        except SourceError:
            return None

    if check:
        with ThreadPoolExecutor(max(1, ctx.cfg.collect.fetch_workers)) as ex:
            for a, v in zip(check, ex.map(stable_of, check)):
                if v is not None:
                    stables[a] = v

    counts: dict[str, int] = {}
    since_active = ctx.now_ts - ac.active_days * 86_400
    for c in candidates:
        a = c["address"]
        h = ctx.histories.get(a) or light.get(a)
        fact: dict = {"label": "unknown", "last_seen": None, "days_since_last": None, "trades_recent": None,
                      "ever_traded": None, "balance_usd": None, "tx_count": None,
                      "volume_sol_recent": None, "volume_covers_window": None}
        if h is not None and h.txs:
            last = h.txs[0].ts
            trades = [t for t in h.txs if trades_by(t, a, ctx.hubs)]
            fact.update(last_seen=datetime.fromtimestamp(last, tz=timezone.utc).strftime("%Y-%m-%d"),
                        days_since_last=round((ctx.now_ts - last) / 86_400, 1),
                        trades_recent=sum(1 for t in trades if t.ts >= since_active),
                        ever_traded=bool(trades), tx_count=len(h.txs),
                        # SOL traded in the window; a lower bound when the fetched history doesn't reach back that far
                        volume_sol_recent=round(sum(trade_sol(t, a) for t in trades if t.ts >= since_active), 2),
                        volume_covers_window=bool(h.complete or h.txs[-1].ts <= since_active))
        if balances_ok and (a in sol):
            fact["balance_usd"] = round(_usd(sol[a], stables.get(a, 0.0), sol_usd), 2) if a in stables or \
                _usd(sol[a], 0, sol_usd) >= bar else None
        bal = fact["balance_usd"]
        if fact["trades_recent"]:
            fact["label"] = "active"
        elif fact["last_seen"] is not None and bal is not None:
            if bal < bar:
                few = fact["tx_count"] is not None and fact["tx_count"] <= ac.pass_through_max_txs
                moved = h is not None and (_moved_on_share(h, a, sol_usd) or 0) >= ac.pass_through_out_share
                fact["label"] = "pass-through" if (few and moved and not fact["ever_traded"]) else "empty"
            elif fact["days_since_last"] is not None and fact["days_since_last"] <= ac.active_days:
                fact["label"] = "holding"
            else:
                fact["label"] = "dormant"
        c["activity"] = fact
        counts[fact["label"]] = counts.get(fact["label"], 0) + 1
    return {"empty_below_usd": round(bar, 2), "target_balance_usd": round(target_usd, 2) if target_usd is not None else None,
            "sol_usd": round(sol_usd, 2), "sol_usd_assumed": price_source == "fallback",
            "sol_usd_source": price_source,
            "busy_target": bool(ctx.busy.get(target)), "labels": counts,
            "stable_checks": len(check)}
