"""Build-order step 2: direct transfers and shared sweep destinations.

Direct transfers  every non-trade SOL/token movement between the target and one counterparty,
                  aggregated; bidirectional and repeated flows are flagged. Unsolicited inbound
                  token transfers (spam airdrops / poisoning) are dropped.
Shared sweeps     a non-hub SINK address that two or more wallets repeatedly or mostly send SOL to
                  (sweep-like), or a shared CEX deposit address (forwards to an exchange). Found two ways:
                  (a) fetch the target's top outbound destinations and list their other senders;
                  (b) overlap of outbound destinations among cluster wallets already fetched.
                  Destinations that forward mostly to a CEX are tagged as likely deposit addresses.
                  v1 sweeps are SOL-only: token "sweeps" can't be told apart from spam airdrops without prices.
                  Sweep transfers must be >= min_funding_sol: many wallets paying the same tiny amount to
                  one address is an app fee, not a sweep.

No scoring here (step 3). `index_candidates` only groups evidence per wallet by signal family.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

from .config import Config
from .context import LookupContext
from .filters import unique_counterparties, extract_sol_moves, extract_token_moves
from .addresses import is_on_curve
from .funding import (EXPLORER_TX, FundingEdge, FundingGraph, Node, Transfer, _annotate_child, _profile,
                      build_funding_graph, iso)
from .hubs import HubRegistry
from .models import LAMPORTS_PER_SOL, FilterStats, sol
from .deposits import DepositAddress, classify_deposit
from .relay import RelayProfile, relay_profile
from .sources.base import DataSource

SOL = "SOL"


@dataclass(frozen=True)
class LinkTransfer:
    src: str
    dst: str
    asset: str  # "SOL" or token mint
    amount: float
    ts: int
    slot: int
    signature: str
    fee_payer: str = ""  # who paid for the tx; a recipient paying to move someone else's funds = custody

    def to_dict(self) -> dict:
        return {"src": self.src, "dst": self.dst, "asset": self.asset, "amount": self.amount, "fee_payer": self.fee_payer,
                "ts": iso(self.ts), "slot": self.slot, "sig": self.signature, "url": EXPLORER_TX.format(self.signature)}


_STABLE_MINTS = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
                 "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB"}


def _dedupe(transfers) -> list[LinkTransfer]:
    seen, out = set(), []
    for t in sorted(transfers, key=lambda t: (t.ts, t.slot, t.signature, t.asset)):
        k = (t.signature, t.src, t.dst, t.asset)
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def _wallet_transfers(ctx: LookupContext, wallet: str, stats: FilterStats) -> tuple[list[LinkTransfer], set[str]]:
    """All filtered SOL + token transfers touching `wallet` (from cache/fetch), plus sigs of
    token transfers the wallet did not sign (candidates for 'unsolicited')."""
    h = ctx.history(wallet)
    if h is None:
        return [], set()
    out = [LinkTransfer(m.src, m.dst, SOL, sol(m.lamports), m.ts, m.slot, m.signature, m.fee_payer)
           for m in extract_sol_moves(h.txs, wallet, ctx.cfg.filters, ctx.hubs, stats)]
    unsigned = set()
    for m in extract_token_moves(h.txs, wallet, ctx.hubs, stats, ctx.cfg.filters.dust_token_amount):
        out.append(LinkTransfer(m.src, m.dst, m.mint, m.amount, m.ts, m.slot, m.signature, m.fee_payer))
        if not m.signed_by_wallet:
            unsigned.add(m.signature)
    return out, unsigned


# ---------------------------------------------------------------- direct transfers

@dataclass
class DirectLink:
    target: str
    counterparty: str
    transfers: list[LinkTransfer]
    counterparty_tx_count: int | None = None
    counterparty_degree: int | None = None
    counterparty_history_complete: bool | None = None
    relay: dict | None = None  # filled by annotate_relays

    @property
    def outbound(self) -> list[LinkTransfer]:
        return [t for t in self.transfers if t.src == self.target]

    @property
    def inbound(self) -> list[LinkTransfer]:
        return [t for t in self.transfers if t.dst == self.target]

    @property
    def bidirectional(self) -> bool:
        return bool(self.outbound) and bool(self.inbound)

    @property
    def repeated(self) -> bool:
        return len(self.transfers) >= 2

    def sol_amount(self, direction: str) -> float:
        ts = self.outbound if direction == "out" else self.inbound
        return round(sum(t.amount for t in ts if t.asset == SOL), 9)

    def to_dict(self) -> dict:
        return {
            "counterparty": self.counterparty,
            "n_out": len(self.outbound), "n_in": len(self.inbound),
            "sol_out": self.sol_amount("out"), "sol_in": self.sol_amount("in"),
            "mints": sorted({t.asset for t in self.transfers if t.asset != SOL}),
            "bidirectional": self.bidirectional, "repeated": self.repeated,
            "counterparty_tx_count": self.counterparty_tx_count,
            "counterparty_degree": self.counterparty_degree,
            "counterparty_history_complete": self.counterparty_history_complete,
            "relay": self.relay,
            "transfers": [t.to_dict() for t in self.transfers],
        }

    def sort_key(self):
        """Two-way first, then size: SOL plus stablecoin dollars at a nominal 1 SOL = $100 (ranking only),
        so one 66 SOL transfer outranks many small repeats. Then count."""
        stable = sum(t.amount for t in self.transfers if t.asset in _STABLE_MINTS)
        size = self.sol_amount("out") + self.sol_amount("in") + stable / 100
        return (self.bidirectional, size >= 5, size, len(self.transfers))


def find_direct_links(ctx: LookupContext, target: str, stats: FilterStats | None = None) -> list[DirectLink]:
    stats = stats if stats is not None else FilterStats()
    lc = ctx.cfg.links
    ctx.history(target, target=True)  # usually cached by the funding pass
    transfers, unsigned = _wallet_transfers(ctx, target, stats)
    by_cp: dict[str, list[LinkTransfer]] = {}
    for t in transfers:
        cp = t.dst if t.src == target else t.src
        by_cp.setdefault(cp, []).append(t)

    links: list[DirectLink] = []
    for cp, ts in by_cp.items():
        if ctx.hubs.is_hub(cp):
            stats.bump("hub")
            continue
        # Unsolicited: counterparty only ever pushed tokens at us in txs we didn't sign. A stablecoin/wSOL
        # payment of real size is value, not spam (e.g. a side wallet sending the target 3,000 USDC).
        lc = ctx.cfg.links
        valuable = any(t.asset in lc.value_mints and t.amount >= lc.min_value_token_amount for t in ts)
        if not valuable and all(t.asset != SOL and t.dst == target and t.signature in unsigned for t in ts):
            stats.bump("unsolicited_token")
            continue
        links.append(DirectLink(target, cp, _dedupe(ts)))

    links.sort(key=DirectLink.sort_key, reverse=True)

    # Profile the strongest counterparties so the degree cap applies (budget-bounded).
    kept: list[DirectLink] = []
    ctx.prefetch([l.counterparty for l in links[: lc.profile_direct_links]])
    for i, link in enumerate(links):
        if i < lc.profile_direct_links:
            ctx.history(link.counterparty)
        if ctx.is_degree_hub(link.counterparty):
            stats.bump("degree_cap")
            continue
        h = ctx.histories.get(link.counterparty)
        if h is not None:
            link.counterparty_tx_count = len(h.txs)
            link.counterparty_degree = ctx.degree(link.counterparty)
            link.counterparty_history_complete = h.complete
        kept.append(link)

    # Quick profile for the rest (1 call each, extra budget): spot exchange / payout-like wallets and fill
    # the profile. Their newest 100 txs only, so the degree cap can't apply; a lower bar does instead.
    rest = [l for l in kept if l.counterparty not in ctx.histories][: lc.light_profile_links]
    if rest and ctx.budget.remaining <= 0:  # the hard cap was already reached: don't grow it
        ctx.truncated.append(f"quick profiles skipped: budget used up ({len(rest)} counterparties unprofiled)")
        rest = []
    if rest:
        ctx.budget.max_api_calls += len(rest)
        light = ctx.prefetch_light([l.counterparty for l in rest])
        for l in rest:
            h = light.get(l.counterparty)
            if h is None:
                continue
            l.counterparty_tx_count = len(h.txs)
            l.counterparty_degree = unique_counterparties(h.txs, l.counterparty, ctx.hubs)
            l.counterparty_history_complete = h.complete
    else:
        light = {}
    # Service-like: many different wallets in its newest 100 txs (trades excluded) = exchange / payout wallet.
    # Applied to every profiled counterparty, fully fetched or quick.
    drop = set()
    for l in kept:
        h = ctx.histories.get(l.counterparty) or light.get(l.counterparty)
        if h is not None and unique_counterparties(h.txs[:100], l.counterparty, ctx.hubs) >= lc.light_service_min:
            drop.add(l.counterparty)
    if drop:
        stats.counts["service_like"] = stats.counts.get("service_like", 0) + len(drop)
        if ctx.progress is not None and hasattr(ctx.progress, "dropped"):
            for a in sorted(drop):
                ctx.progress.dropped(a, "dropped: exchange or payout wallet (50+ different wallets)")
        kept = [l for l in kept if l.counterparty not in drop]
    if len(kept) > lc.max_direct_links:
        ctx.truncated.append(f"direct_links: kept top {lc.max_direct_links} of {len(kept)}")
        kept = kept[: lc.max_direct_links]
    return kept


# ---------------------------------------------------------------- shared sweeps

@dataclass
class SweepMember:
    wallet: str
    transfers: list[LinkTransfer]
    share_of_outbound_sol: float | None = None  # None if the member's own history wasn't fetched

    @property
    def sol_total(self) -> float:
        return round(sum(t.amount for t in self.transfers if t.asset == SOL), 9)

    def sweep_like(self, threshold: float) -> bool:
        return len(self.transfers) >= 2 or (self.share_of_outbound_sol or 0) >= threshold

    def to_dict(self, threshold: float) -> dict:
        assets: dict[str, float] = {}
        for t in self.transfers:
            assets[t.asset] = round(assets.get(t.asset, 0.0) + t.amount, 9)
        return {"wallet": self.wallet, "n": len(self.transfers), "sol_total": self.sol_total, "assets": assets,
                "share_of_outbound_sol": self.share_of_outbound_sol, "sweep_like": self.sweep_like(threshold),
                "transfers": [t.to_dict() for t in self.transfers]}


@dataclass
class SharedSweep:
    destination: str
    members: list[SweepMember]
    includes_target: bool
    discovered_via: list[str]
    destination_tx_count: int | None = None
    destination_degree: int | None = None
    forwards_to_hub: str | None = None  # e.g. "Binance hot wallet" => likely a CEX deposit address
    destination_in_cluster: bool = False
    destination_out_in_ratio: float | None = None
    threshold: float = 0.5

    def to_dict(self) -> dict:
        return {
            "destination": self.destination,
            "includes_target": self.includes_target,
            "discovered_via": self.discovered_via,
            "destination_tx_count": self.destination_tx_count,
            "destination_degree": self.destination_degree,
            "forwards_to_hub": self.forwards_to_hub,
            "destination_in_cluster": self.destination_in_cluster,
            "destination_out_in_ratio": self.destination_out_in_ratio,
            "members": [m.to_dict(self.threshold) for m in self.members],
        }


def _outbound_by_dest(ctx: LookupContext, wallet: str, stats: FilterStats) -> dict[str, list[LinkTransfer]]:
    """Value the wallet itself sent to each non-hub address: SOL >= min_funding_sol, or any token
    (self-initiated token sends can't be spam)."""
    ts, _ = _wallet_transfers(ctx, wallet, stats)
    out: dict[str, list[LinkTransfer]] = {}
    for t in ts:
        if t.src != wallet or ctx.hubs.is_hub(t.dst):
            continue
        if (t.asset == SOL and t.amount >= ctx.cfg.filters.min_funding_sol) or (t.asset != SOL and t.amount > 0):
            out.setdefault(t.dst, []).append(t)
    return out


def _valuable_inflow(ctx: LookupContext, t: LinkTransfer, cluster_mints: set[str]) -> bool:
    """An inflow from some OTHER wallet into a destination: SOL >= min_funding, a value mint
    (stablecoin/wSOL) >= min_value_token_amount, or a mint the cluster itself sent there."""
    lc = ctx.cfg.links
    if t.asset == SOL:
        return t.amount >= ctx.cfg.filters.min_funding_sol
    if t.asset in lc.value_mints:
        return t.amount >= lc.min_value_token_amount
    return t.asset in cluster_mints and t.amount > 0


def _outbound_sol_total(ctx: LookupContext, wallet: str) -> float | None:
    h = ctx.histories.get(wallet)
    if h is None:
        return None
    return sum(sol(m.lamports) for m in extract_sol_moves(h.txs, wallet, ctx.cfg.filters, ctx.hubs) if m.src == wallet)


def find_shared_sweeps(
    ctx: LookupContext, target: str, cluster: set[str], stats: FilterStats | None = None
) -> tuple[list[SharedSweep], list[DepositAddress]]:
    """Shared sweep destinations, plus every checked target destination that is a deposit address."""
    stats = stats if stats is not None else FilterStats()
    lc = ctx.cfg.links
    cluster = set(cluster) | {target}

    # Outbound maps for wallets whose history is already cached (no new fetches here).
    outbound: dict[str, dict[str, list[LinkTransfer]]] = {}
    for w in cluster:
        # the target is never a hub in its own lookup (an old wallet can pass the degree cap over years)
        if w in ctx.histories and (w == target or not ctx.is_hub(w)):
            outbound[w] = _outbound_by_dest(ctx, w, FilterStats())  # don't double-count filter stats

    via: dict[str, set[str]] = {}
    tgt_out = outbound.get(target, {})
    def value(d: str) -> float:  # SOL plus stablecoin dollars at a nominal $100 / SOL (ranking only)
        return sum(t.amount if t.asset == SOL else t.amount / 100 if t.asset in _STABLE_MINTS else 0
                   for t in tgt_out[d])
    # value before count: a deposit gets money, a memecoin giveaway reaches many wallets with none
    ranked = sorted(tgt_out, key=lambda d: (value(d) > 0, len(tgt_out[d]), value(d)), reverse=True)
    for d in ranked[: lc.sweep_dest_fetch]:
        via.setdefault(d, set()).add("target_destination")
    if len(ranked) > lc.sweep_dest_fetch:
        ctx.truncated.append(f"sweeps: checked top {lc.sweep_dest_fetch} of {len(ranked)} target destinations")
    counts: dict[str, int] = {}
    for w, dests in outbound.items():
        for d in dests:
            counts[d] = counts.get(d, 0) + 1
    for d, c in counts.items():
        if c >= 2:
            via.setdefault(d, set()).add("cluster_overlap")

    sweeps: list[SharedSweep] = []
    deposits: list[DepositAddress] = []
    ctx.prefetch([d for d in ranked[: lc.sweep_dest_fetch] if d != target and not ctx.hubs.is_hub(d)] +
                 [d for d in sorted(via) if d != target and not ctx.hubs.is_hub(d)])
    # Pass 1 (no new fetches beyond each destination itself): every destination's senders, and which unknown
    # senders to fetch. The choice is the one the old one-destination-at-a-time loop made (a wallet already picked
    # for an earlier destination counts as fetched), but all of them are then fetched in ONE parallel batch: live
    # (Cooker refresh, 37 h old) this step went one small batch per destination, ~2 calls/s on an 8/s plan.
    pending = []
    planned: set[str] = set()
    to_fetch: list[str] = []
    for d in sorted(via):
        if d == target or ctx.hubs.is_hub(d):
            continue
        members: dict[str, list[LinkTransfer]] = {}
        for w, dests in outbound.items():
            if d in dests:
                members.setdefault(w, []).extend(dests[d])
        cluster_mints = {t.asset for ts in members.values() for t in ts if t.asset != SOL}
        dh = ctx.history(d)
        if dh is None:
            # budget spent before this destination could be checked (sink? service? hub?): not evidence.
            # Live (Cooker, cold lookup): 19 funded wallets paying each other reached likely this way.
            stats.bump("sweep_dest_unchecked")
            continue
        if ctx.is_degree_hub(d):
            stats.bump("sweep_dest_degree_cap")
            continue
        d_ts, _ = _wallet_transfers(ctx, d, FilterStats())
        for t in d_ts:
            if t.dst == d and t.src != d and not ctx.hubs.is_hub(t.src) and _valuable_inflow(ctx, t, cluster_mints):
                members.setdefault(t.src, []).append(t)
        # Other senders are only evidence if they are people, not service/payout wallets:
        # fetch the most active unknown ones (budget-bounded) so the degree cap can apply.
        others = sorted((w for w in members if w != target and w not in ctx.histories and w not in planned),
                        key=lambda w: len(members[w]), reverse=True)[: lc.sweep_member_fetch]
        planned.update(others)
        to_fetch.extend(others)
        pending.append((d, members, dh, d_ts))
    ctx.prefetch(to_fetch)

    # Pass 2: judge each destination with its senders' histories in hand.
    for d, members, dh, d_ts in pending:
        dep, ratio = None, None
        if dh is not None:
            for w in [w for w in members if w != target and ctx.is_hub(w)]:
                stats.bump("sweep_member_hub")
                del members[w]
            if sum(1 for w in members if w != target) >= lc.dest_service_min_senders:
                # many wallets pay into it: a service (payment processor, OTC desk, game), not a shared sweep
                stats.bump("sweep_dest_service_like")
                ctx.service_like.add(d)
                continue
            dep = classify_deposit(ctx, d, d_ts, lambda t: t.src in members)
            sol_in = sum(t.amount for t in d_ts if t.dst == d and t.asset == SOL)
            sol_out = sum(t.amount for t in d_ts if t.src == d and t.asset == SOL)
            ratio = round(sol_out / sol_in, 3) if sol_in else None
        members = {w: _dedupe(ts) for w, ts in members.items() if w == target or not ctx.is_hub(w)}
        if dep is not None and target in members:
            deposits.append(dep)
        if len(members) < 2:
            continue
        ms = []
        for w, ts in members.items():
            total = _outbound_sol_total(ctx, w)
            sent = sum(t.amount for t in ts if t.asset == SOL)
            share = round(sent / total, 3) if total else None
            ms.append(SweepMember(w, ts, share))
        if dep is None:  # not a deposit address: must be a sink with >= 2 sweep-like senders
            if ratio is not None and ratio > lc.sink_max_out_share:
                stats.bump("sweep_dest_not_sink")
                continue
            if sum(m.sweep_like(lc.sweep_share) for m in ms) < 2:
                stats.bump("sweep_too_few_sweepers")
                continue
        ms.sort(key=lambda m: (m.wallet == target, len(m.transfers), m.sol_total), reverse=True)
        if len(ms) > lc.max_sweep_members:
            ctx.truncated.append(f"sweeps: {d} has {len(ms)} senders, kept {lc.max_sweep_members}")
            ms = ms[: lc.max_sweep_members]
        sweeps.append(SharedSweep(
            destination=d, members=ms, includes_target=any(m.wallet == target for m in ms),
            discovered_via=sorted(via[d]),
            destination_tx_count=len(dh.txs) if dh else None,
            destination_degree=ctx.degree(d),
            forwards_to_hub=dep.collector_label if dep else None, destination_in_cluster=d in cluster,
            destination_out_in_ratio=ratio, threshold=lc.sweep_share,
        ))
    sweeps.sort(key=lambda s: (s.includes_target, len(s.members)), reverse=True)
    deposits.sort(key=lambda x: x.senders.get(target, {}).get("n", 0), reverse=True)
    n_unchecked = stats.counts.get("sweep_dest_unchecked", 0)
    if n_unchecked:
        ctx.truncated.append(f"sweeps: {n_unchecked} shared destinations not checked (budget spent): not used as evidence")
    return sweeps, deposits


# ---------------------------------------------------------------- counterparty histories (free check)

# Transfers with the target found in OTHER wallets' histories that this lookup already fetched, but outside the
# target's own (capped) history: a busy target's old transfers (live: DNfu… sent a fresh AXFZ…z24a 251 SOL
# 21 months back; AXFZ was fetched as a co-sender to the same Binance deposit address). No API calls.
# A module constant, not a config field: config fields feed the saved-report cache key (`_config_key`).
COUNTERPARTY_CHECK = True


def add_counterparty_transfers(ctx: LookupContext, target: str, funding: FundingGraph, direct: list[DirectLink],
                               skip: set[str], stats: FilterStats | None = None) -> dict:
    """Read the histories already fetched (ctx.histories: full fetches, not quick profiles) for transfers with the
    target that the target's own history doesn't hold. Each one is a real transaction with its signature, run
    through the same filters as the target's own transfers. Adds them to `direct` (new or existing links) and,
    for SOL >= min_funding_sol, as funding edges, annotated for the receiver's freshness. Returns a summary."""
    stats = stats if stats is not None else FilterStats()
    th = ctx.histories.get(target)
    if not COUNTERPARTY_CHECK or th is None:
        return {"wallets_read": 0, "transfers": 0, "wallets": []}
    own = {t.signature for t in th.txs}
    lc, f = ctx.cfg.links, ctx.cfg.filters
    min_lamports = int(f.min_funding_sol * LAMPORTS_PER_SOL)
    by_cp: dict[str, list[LinkTransfer]] = {}
    read = 0
    for w, h in list(ctx.histories.items()):
        if (w == target or h is None or w in skip or w in ctx.service_like or ctx.is_hub(w)
                or not is_on_curve(w)):
            continue
        read += 1
        ts, unsigned = _wallet_transfers(ctx, w, FilterStats())
        for t in ts:
            if target not in (t.src, t.dst) or t.signature in own:
                continue
            # what the target received from w in tokens must be value (stablecoins), not a pushed airdrop
            if t.dst == target and t.asset != SOL and not (t.asset in lc.value_mints and
                                                           t.amount >= lc.min_value_token_amount):
                stats.bump("counterparty_token_push")
                continue
            by_cp.setdefault(w, []).append(t)
    if not by_cp:
        return {"wallets_read": read, "transfers": 0, "wallets": []}

    links = {d.counterparty: d for d in direct}
    nodes, n_new = funding.nodes, 0
    for w, ts in by_cp.items():
        ts = _dedupe(ts)
        n_new += len(ts)
        d = links.get(w)
        if d is None:
            d = DirectLink(target, w, [])
            h = ctx.histories[w]
            d.counterparty_tx_count, d.counterparty_degree, d.counterparty_history_complete = (
                len(h.txs), ctx.degree(w), h.complete)
            direct.append(d)
            links[w] = d
        d.transfers = _dedupe(d.transfers + ts)
        sol_ts = [t for t in ts if t.asset == SOL and t.amount * LAMPORTS_PER_SOL >= min_lamports]
        if not sol_ts:
            continue
        if w not in nodes:
            n = Node(w, 1)
            _profile(n, ctx.histories[w], ctx.hubs)
            nodes[w] = n
        elif nodes[w].is_hub:
            continue
        for t in sol_ts:
            e = next((e for e in funding.edges if (e.src, e.dst) == (t.src, t.dst)), None)
            if e is None:
                e = FundingEdge(t.src, t.dst)
                funding.edges.append(e)
            if all(x.signature != t.signature for x in e.transfers):
                e.transfers.append(Transfer(t.amount, t.ts, t.slot, t.signature))
                e.seen_in = w
    for e in funding.edges:  # (re)judge freshness of the receivers whose edges were added
        if e.seen_in and e.dst in ctx.histories and not nodes[e.dst].is_hub:
            _annotate_child(e, ctx.histories[e.dst], ctx.cfg, ctx.hubs)
    direct.sort(key=DirectLink.sort_key, reverse=True)
    stats.counts["counterparty_transfers"] = stats.counts.get("counterparty_transfers", 0) + n_new
    return {"wallets_read": read, "transfers": n_new, "wallets": sorted(by_cp)}


# ---------------------------------------------------------------- relays

def annotate_relays(ctx: LookupContext, target: str, direct: list[DirectLink]) -> RelayProfile | None:
    """Relay profile of the target, plus per-counterparty relay facts on each DirectLink:
    target forwarded inflows TO it / FROM it, and it forwarded its own inflows into the target."""
    if ctx.histories.get(target) is None:
        return None
    ts, _ = _wallet_transfers(ctx, target, FilterStats())
    prof = relay_profile(ts, target, ctx.cfg, ctx.hubs)

    def agg(eps, pick) -> dict | None:
        hits = [(e, t) for e in eps for t in pick(e)]
        if not hits:
            return None
        return {"n_episodes": len({id(e) for e, _ in hits}), "sol": round(sum(t.amount for _, t in hits), 9),
                "median_delay_min": round(median(e.delay_min for e, _ in hits), 1),
                "sigs": sorted({t.signature for _, t in hits})}

    for d in direct:
        cp = d.counterparty
        r = {
            "target_forwards_to_it": agg(prof.episodes, lambda e: [t for t in e.outs if t.dst == cp]),
            "target_forwards_from_it": agg(prof.episodes, lambda e: [t for t in e.ins if t.src == cp]),
            "it_forwards_to_target": None,
        }
        if cp in ctx.histories and not ctx.is_hub(cp):
            cts, _ = _wallet_transfers(ctx, cp, FilterStats())
            cprof = relay_profile(cts, cp, ctx.cfg, ctx.hubs)
            r["it_forwards_to_target"] = agg(cprof.episodes, lambda e: [t for t in e.outs if t.dst == target])
        d.relay = r if any(r.values()) else None
    return prof


# ---------------------------------------------------------------- candidates + report

FAMILIES = ("funding", "direct_transfer", "shared_sweep", "co_trading")


def independence(c: dict) -> list[str]:
    """Families backed by the same transaction are one fact, not two (brief: independence matters)."""
    covered: set[str] = set()
    indep = []
    for fam in FAMILIES:
        if fam not in c["families"]:
            continue
        v = c["families"][fam]
        sigs = {s for item in (v if isinstance(v, list) else [v]) for s in item["sigs"]}
        if sigs - covered:
            indep.append(fam)
        covered |= sigs
    return indep


def index_candidates(target: str, funding: FundingGraph, direct: list[DirectLink], sweeps: list[SharedSweep],
                     service_accounts: set[str] | None = None) -> list[dict]:
    """Group evidence per candidate wallet by signal family. No scores yet (step 3).
    Deposit addresses (service accounts) are not side wallets and are left out."""
    cands: dict[str, dict] = {}

    def entry(addr: str) -> dict:
        return cands.setdefault(addr, {"address": addr, "families": {}, "signatures": set()})

    # Funding family = funding of a FRESH receiver only (brief, family 1). Transfers to wallets that
    # already had funding are ordinary transfers and live in the direct_transfer family instead.
    funds_target = {e.src for e in funding.funders_of(target) if e.child_fresh is not False}
    funded_by_target = {e.dst for e in funding.fundees_of(target) if e.child_fresh is not False}
    for e in funding.edges:
        if e.child_fresh is False:
            continue
        if target not in (e.src, e.dst):
            far = e.dst if funding.nodes[e.dst].hop == 2 else e.src if funding.nodes[e.src].hop == 2 else None
            if far is None or funding.nodes[far].is_hub:
                continue
            via = e.src if e.dst == far else e.dst
            if via in (service_accounts or ()):  # custodian pulling its own deposit: not funding
                continue
            if e.dst == far:  # hop-1 wallet funded a fresh hop-2 wallet
                kind = "sibling_via_parent" if via in funds_target else "grandchild_via_child" if via in funded_by_target else None
            else:  # hop-2 wallet funded a fresh hop-1 wallet
                kind = "grandparent" if via in funds_target else None  # co-funder of a child: not funding evidence
            if kind is None:
                continue
            addr = far
        else:
            addr = e.dst if e.src == target else e.src
            if funding.nodes[addr].is_hub:
                continue
            kind, via = ("funded_by_target" if e.src == target else "funded_target"), None
        c = entry(addr)
        c["families"].setdefault("funding", []).append(
            {"kind": kind, "via": via, "sol": e.sol_total, "child_fresh": e.child_fresh,
             "minutes_to_first_trade": e.minutes_to_first_trade, "sigs": [t.signature for t in e.transfers]})
        c["signatures"] |= {t.signature for t in e.transfers}

    for d in direct:
        c = entry(d.counterparty)
        c["families"]["direct_transfer"] = {
            "n_out": len(d.outbound), "n_in": len(d.inbound), "bidirectional": d.bidirectional,
            "sol_out": d.sol_amount("out"), "sol_in": d.sol_amount("in"),
            "relay": d.relay,
            "sigs": [t.signature for t in d.transfers]}
        c["signatures"] |= {t.signature for t in d.transfers}

    for s in sweeps:
        if not s.includes_target:
            continue
        for m in s.members:
            if m.wallet == target:
                continue
            c = entry(m.wallet)
            c["families"].setdefault("shared_sweep", []).append(
                {"destination": s.destination, "forwards_to_hub": s.forwards_to_hub, "n": len(m.transfers),
                 "sweep_like": m.sweep_like(s.threshold), "sigs": [t.signature for t in m.transfers]})
            c["signatures"] |= {t.signature for t in m.transfers}

    cands.pop(target, None)
    for a in service_accounts or ():
        cands.pop(a, None)
    out = []
    for c in cands.values():
        c["signatures"] = sorted(c["signatures"])
        c["n_families"] = len(c["families"])
        c["independent_families"] = independence(c)
        c["in_funding_graph"] = c["address"] in funding.nodes
        out.append(c)
    out.sort(key=lambda c: (len(c["independent_families"]), c["n_families"], len(c["signatures"])), reverse=True)
    return out


@dataclass
class LinkReport:
    target: str
    funding: FundingGraph
    direct_links: list[DirectLink]
    shared_sweeps: list[SharedSweep]
    relay: RelayProfile | None
    deposit_addresses: list[DepositAddress]
    candidates: list[dict]
    filtered: dict[str, int]
    truncated: list[str]
    api_calls: int
    labels: dict[str, str] = field(default_factory=dict)
    deep_scan: dict | None = None
    year_scan: dict | None = None
    recent_scan: dict | None = None
    timings: dict = field(default_factory=dict)
    busy: str | None = None
    cache: dict | None = None
    service_like: list = field(default_factory=list)
    api_calls_by_phase: dict = field(default_factory=dict)
    activity: dict | None = None
    cotrade: dict | None = None
    identities: dict = field(default_factory=dict)
    counterparty_check: dict | None = None  # add_counterparty_transfers summary (free check, no API calls)

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "funding": self.funding.to_dict(),
            "direct_links": [d.to_dict() for d in self.direct_links],
            "shared_sweeps": [s.to_dict() for s in self.shared_sweeps],
            "relay": self.relay.to_dict() if self.relay else None,
            "service_accounts": [x.to_dict() for x in self.deposit_addresses],
            "candidates": self.candidates,
            "filtered_links": self.filtered,
            "truncated": self.truncated,
            "api_calls": self.api_calls,
            "deep_scan": self.deep_scan,
            "year_scan": self.year_scan,
            "recent_scan": self.recent_scan,
            "busy": self.busy,
            "timings": self.timings,
            "cache": self.cache,
            "service_like": self.service_like,
            "api_calls_by_phase": self.api_calls_by_phase,
            "activity": self.activity,
            "co_trading": self.cotrade,
            "identities": self.identities,
            "counterparty_check": self.counterparty_check,
        }


def build_link_report(
    source: DataSource, target: str, cfg: Config, hubs: HubRegistry, *, now_ts: int | None = None,
    solscan=None, cache=None, progress=None,
) -> LinkReport:
    import time
    from .progress import NullProgress
    P = progress if progress is not None else NullProgress()
    ctx = LookupContext(source, cfg, hubs, now_ts=int(now_ts if now_ts is not None else time.time()), solscan=solscan,
                        cache=cache, progress=progress)
    P.attach(ctx)

    def preview(stage: str, direct=(), sweeps=(), deposits=(), cands=None):
        """Wallets found so far, scored on the evidence gathered up to here, and the per-wallet events since the
        last step (never feeds the result). Returns the ranking, or None."""
        if progress is None:
            return None
        try:
            from .explain import explain_all
            from .score import score_report
            import copy
            cs = copy.deepcopy(cands) if cands is not None else index_candidates(
                target, funding, list(direct), list(sweeps), {x.address for x in deposits} | ctx.service_like)
            for c in cs:
                c.setdefault("n_families", len(c["families"]))
                c["independent_families"] = independence(c)
            rep = LinkReport(target=target, funding=funding, direct_links=list(direct), shared_sweeps=list(sweeps),
                             relay=None, deposit_addresses=list(deposits), candidates=cs, filtered={},
                             truncated=[], api_calls=0).to_dict()
            ranked = score_report(rep, cfg.scoring)
            P.set_preview(ranked, stage)
            if hasattr(P, "diff"):
                P.diff(ranked, explain_all(rep, ranked, cfg.scoring, getattr(P, "name", None)), stage)
            return ranked
        except Exception:  # noqa: BLE001 - a preview must never break the lookup
            return None

    def ruled_out(funding=None, deposits=(), service_like=()):
        if progress is None or not hasattr(P, "dropped"):
            return
        for a, n in (funding.nodes.items() if funding is not None else ()):
            if n.is_hub and a != target:
                why = (f"skipped {n.label.replace(' (verify)', '')}: exchange or known service" if n.hub_reason == "known_label" else
                       "skipped: busy hub (200+ counterparties)" if n.hub_reason == "degree_cap" else
                       "skipped: service-like wallet")
                P.dropped(a, why)
        for x in deposits:
            P.dropped(x.address, "a deposit address at an exchange or service, not a person")
        for a in service_like:
            P.dropped(a, "a service many unrelated wallets pay into")
    used = lambda: ctx.budget.calls if ctx.budget is not None else 0
    phase_calls: dict[str, int] = {}
    t0 = time.time()
    funding = build_funding_graph(source, target, cfg, hubs, ctx=ctx)
    phase_calls["funding"] = used()  # includes the target's history and its scans
    P.done("funding", f"{sum(1 for n in funding.nodes.values() if not n.is_hub)} wallets in the tree")
    ruled_out(funding)
    preview("funding")
    t1 = time.time()
    stats = FilterStats()
    P.start("direct")
    direct = find_direct_links(ctx, target, stats)
    phase_calls["direct"] = used() - sum(phase_calls.values())
    P.done("direct", f"{len(direct)} wallets traded money with it")
    preview("direct", direct)
    P.start("sweeps")
    t2 = time.time()
    cluster = {a for a, n in funding.nodes.items() if not n.is_hub}
    sweeps, deposits = find_shared_sweeps(ctx, target, cluster, stats)
    counterparty = add_counterparty_transfers(ctx, target, funding, direct, {x.address for x in deposits}, stats)
    relay = annotate_relays(ctx, target, direct)
    phase_calls["sweeps"] = used() - sum(phase_calls.values())
    P.done("sweeps", f"{len(sweeps)} shared, {len(deposits)} deposit addresses")
    ruled_out(deposits=deposits, service_like=sorted(ctx.service_like))
    t3 = time.time()
    timings = {**ctx.timings, "funding_total": round(t1 - t0, 1), "direct": round(t2 - t1, 1),
               "sweeps": round(t3 - t2, 1), "total": round(t3 - t0, 1)}
    if getattr(source, "throttled", 0):
        timings["helius_429s"] = source.throttled
    candidates = index_candidates(target, funding, direct, sweeps, {x.address for x in deposits} | ctx.service_like)
    from .cotrade import find_co_trading
    preview("sweeps", direct, sweeps, deposits)
    t5 = time.time()
    P.start("co_trading")
    cotrade = find_co_trading(ctx, target, candidates) if cfg.cotrade.min_tokens > 0 else None
    for c in candidates:
        c["n_families"] = len(c["families"])
        c["independent_families"] = independence(c)
    timings["co_trading"] = round(time.time() - t5, 1)
    phase_calls["co_trading"] = used() - sum(phase_calls.values())
    P.done("co_trading", f"{(cotrade or {}).get('with_matches', 0)} wallets trade alongside it" if cotrade else "off")
    preview("co_trading", direct, sweeps, deposits, cands=candidates)
    P.start("activity")
    from .activity import label_candidates
    t4 = time.time()
    activity = label_candidates(ctx, target, candidates) if cfg.activity.active_days > 0 else None
    timings["activity"] = round(time.time() - t4, 1)
    phase_calls["activity"] = used() - sum(phase_calls.values())
    P.done("activity", f"{sum((activity or {}).get('labels', {}).values())} wallets labelled" if activity else "off")
    if progress is not None and hasattr(P, "activity") and activity is not None:
        final = preview("activity", direct, sweeps, deposits, cands=candidates)
        if final:
            P.activity(final)
    P.start("identity")
    from .identity import fetch_identities, is_service
    t6 = time.time()
    try:  # known exchanges / protocols / named people among the candidates (cheap; cached)
        identities = fetch_identities(ctx.source, [c["address"] for c in candidates], cache=ctx.cache, budget=ctx.budget,
                                      now=ctx.now_ts)
    except Exception as e:  # noqa: BLE001 - a missing identity never fails a lookup
        identities = {}
        ctx.truncated.append(f"identity check skipped: {type(e).__name__}")
    timings["identity"] = round(time.time() - t6, 1)
    phase_calls["identity"] = used() - sum(phase_calls.values())
    n_svc = sum(1 for v in identities.values() if is_service(v))
    P.done("identity", f"{len(identities)} known wallets, {n_svc} of them services" if identities else "none known")
    t_hist = ctx.histories.get(target)
    phase_calls["target_and_scans"] = getattr(t_hist, "api_calls", None)
    timings["total"] = round(time.time() - t0, 1)
    return LinkReport(
        target=target, funding=funding, direct_links=direct, shared_sweeps=sweeps, relay=relay,
        deposit_addresses=deposits,
        candidates=candidates, activity=activity, cotrade=cotrade, identities=identities,
        filtered=dict(stats.counts), truncated=list(ctx.truncated), api_calls=ctx.budget.calls,
        deep_scan=ctx.deep[target].to_dict() if target in ctx.deep else None,
        year_scan=ctx.year[target].to_dict() if target in ctx.year else None,
        recent_scan=ctx.recent[target].to_dict() if target in ctx.recent else None,
        timings=timings, busy=ctx.busy.get(target), api_calls_by_phase=phase_calls,
        cache={**ctx.cache_stats, "store": cache.stats()} if cache is not None else None,
        service_like=sorted(ctx.service_like), counterparty_check=counterparty,
    )
