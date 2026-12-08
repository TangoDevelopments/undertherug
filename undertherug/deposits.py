"""Deposit-address detection: per-user addresses at custodial services (exchanges, casinos,
brokers, perp venues). Value sent there is swept on to one collector wallet, which is a hub.

These are not side wallets (the service holds the key), so they are reported as *service accounts*
and kept out of the candidate ranking. They still matter: another wallet paying into the SAME
deposit address is paying into the same account, which is a strong link (see links.find_shared_sweeps).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

from collections import Counter

from .context import LookupContext
from .filters import trades_by
from .models import WSOL_MINT


@dataclass
class DepositAddress:
    address: str
    collector: str
    collector_label: str
    asset: str  # main asset deposited ("SOL" or mint)
    forwarded_share: float  # share of that asset's inflow forwarded to the collector
    median_forward_delay_min: float | None
    tx_count: int
    senders: dict[str, dict] = field(default_factory=dict)  # sender -> {"n", "assets": {asset: amount}, "sigs"}
    reason: str = ""  # "collector_pays_fees" | "known_hub" | "degree_cap" | "fan_in"

    def to_dict(self) -> dict:
        return {"address": self.address, "reason": self.reason,
                "collector": self.collector, "collector_label": self.collector_label,
                "asset": self.asset, "forwarded_share": self.forwarded_share,
                "median_forward_delay_min": self.median_forward_delay_min, "tx_count": self.tx_count,
                "senders": [{"wallet": w, **v} for w, v in sorted(self.senders.items(), key=lambda kv: -kv[1]["n"])]}


def _fan_in(ctx: LookupContext, c: str, asset: str) -> int:
    """Distinct wallets sending `asset` to c in its fetched history (a consolidation wallet gathers
    from many deposit addresses, even if it sends to few and stays under the degree cap)."""
    h = ctx.histories.get(c)
    if h is None:
        return 0
    senders: set[str] = set()
    for tx in h.txs:
        if asset == "SOL":
            senders |= {n.src for n in tx.native if n.dst == c}
            senders |= {t.src for t in tx.tokens if t.dst == c and t.mint == WSOL_MINT}
        else:
            senders |= {t.src for t in tx.tokens if t.dst == c and t.mint == asset}
    senders.discard(c)
    senders.discard("")
    return len(senders)


def classify_deposit(ctx: LookupContext, d: str, d_ts: list, valuable=None) -> DepositAddress | None:
    """`d_ts`: filtered LinkTransfers of d. d is a deposit address if either
      A. a wallet pays the fee to move d's funds to itself (custodian sweeping; the share forwarded
         inside the window doesn't matter, sweeps may be batched weeks apart), or
      B. d forwards >= deposit_forward_share of its main inflow to one collector that is a known hub,
         past the degree cap, or gathers that asset from >= deposit_collector_min_senders wallets.
    `valuable(t)` filters inflows (drops spam airdrops) before picking the main asset and senders.
    A wallet that trades is never a deposit address: the service holds that key and only sweeps it."""
    lc = ctx.cfg.links
    h = ctx.histories.get(d)
    if h is not None and sum(1 for tx in h.txs if trades_by(tx, d, ctx.hubs)) > lc.deposit_max_trades:
        return None
    ins = [t for t in d_ts if t.dst == d and t.src != d and (valuable is None or valuable(t))]
    outs = [t for t in d_ts if t.src == d and t.dst != d]
    if not ins or not outs:
        return None
    n_in: dict[str, int] = {}
    amt_in: dict[str, float] = {}
    for t in ins:
        n_in[t.asset] = n_in.get(t.asset, 0) + 1
        amt_in[t.asset] = amt_in.get(t.asset, 0.0) + t.amount
    asset = max(n_in, key=lambda a: (n_in[a], amt_in[a]))

    def forwarded(c: str) -> float:
        amt = sum(t.amount for t in outs if t.dst == c and t.asset == asset)
        return round(min(amt / amt_in[asset], 1.0), 3) if amt_in[asset] else 0.0

    sponsored = Counter(t.dst for t in outs if t.fee_payer and t.fee_payer == t.dst)
    if sponsored:
        collector = sponsored.most_common(1)[0][0]
        share, reason = forwarded(collector), "collector_pays_fees"
        label = ctx.hubs.label(collector) or "collector pays the sweep fees"
    else:
        to: dict[str, float] = {}
        for t in outs:
            if t.asset == asset:
                to[t.dst] = to.get(t.dst, 0.0) + t.amount
        if not to:
            return None
        collector = max(to, key=to.get)
        share = forwarded(collector)
        if share < lc.deposit_forward_share:
            return None
        label = ctx.hubs.label(collector)
        reason = "known_hub"
        if label is None:
            ctx.history(collector)  # budget-bounded; stops early once past the degree cap
            if ctx.is_degree_hub(collector):
                label, reason = f"unlabeled hub ({ctx.degree(collector)}+ counterparties)", "degree_cap"
            else:
                n = _fan_in(ctx, collector, asset)
                if n < lc.deposit_collector_min_senders:
                    return None
                label, reason = f"collector ({n} wallets send it this asset)", "fan_in"

    delays = []
    sweeps = sorted((t for t in outs if t.dst == collector and t.asset == asset), key=lambda t: t.ts)
    for t in ins:
        if t.asset == asset:
            nxt = next((x for x in sweeps if x.ts >= t.ts), None)
            if nxt:
                delays.append((nxt.ts - t.ts) / 60)
    senders: dict[str, dict] = {}
    for t in ins:
        x = senders.setdefault(t.src, {"n": 0, "assets": {}, "sigs": []})
        x["n"] += 1
        x["assets"][t.asset] = round(x["assets"].get(t.asset, 0.0) + t.amount, 9)
        x["sigs"].append(t.signature)
    return DepositAddress(d, collector, label, asset, share,
                          round(median(delays), 1) if delays else None, len(h.txs) if h else 0, senders, reason)
