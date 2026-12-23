"""Build-order step 1: the funding tree around a target wallet, with hub filtering.

BFS over SOL funding edges (both directions) up to `max_hops`:
  hop 0  target
  hop 1  wallets that funded the target, and wallets the target funded
  hop 2  their funders / fundees (siblings via a shared parent, grandchildren, co-funders)
Hubs (known labels or degree cap) appear as nodes so the evidence is visible, but are never expanded.
Every edge keeps its signatures; nothing here is inferred without a transaction behind it.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from .context import LookupContext
from .config import Config
from .filters import extract_sol_moves, trades_by, unique_counterparties
from .hubs import HubRegistry
from .models import LAMPORTS_PER_SOL, FilterStats, History, SolMove, sol
from .sources.base import DataSource

EXPLORER_TX = "https://solscan.io/tx/{}"


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Node:
    address: str
    hop: int
    label: str | None = None
    is_hub: bool = False
    hub_reason: str | None = None  # "known_label" | "degree_cap"
    fetched: bool = False
    expanded: bool = False
    tx_count: int | None = None
    history_complete: bool | None = None
    stop_reason: str | None = None
    first_seen_ts: int | None = None
    unique_counterparties: int | None = None
    trade_count: int | None = None


@dataclass
class Transfer:
    sol: float
    ts: int
    slot: int
    signature: str

    def to_dict(self) -> dict:
        return {"sol": self.sol, "ts": iso(self.ts), "slot": self.slot, "sig": self.signature, "url": EXPLORER_TX.format(self.signature)}


@dataclass
class FundingEdge:
    src: str
    dst: str
    transfers: list[Transfer] = field(default_factory=list)
    hub_side: str | None = None  # label of the hub endpoint, if any
    # Annotations about the receiving wallet (dst), filled after BFS when its history is known:
    child_fresh: bool | None = None  # True: this was dst's first funding; None: unknown (incomplete history)
    child_funding_rank: int | None = None  # 1 = first tx dst ever made/received
    minutes_to_first_trade: float | None = None
    seen_in: str | None = None  # set when a transfer came from this wallet's history, not the target's (links.py)

    @property
    def sol_total(self) -> float:
        return round(sum(t.sol for t in self.transfers), 9)

    @property
    def first(self) -> Transfer:
        return min(self.transfers, key=lambda t: (t.ts, t.slot))

    def to_dict(self) -> dict:
        return {
            "src": self.src,
            "dst": self.dst,
            "sol_total": self.sol_total,
            "n_transfers": len(self.transfers),
            "first_ts": iso(self.first.ts),
            "hub_side": self.hub_side,
            "child_fresh": self.child_fresh,
            "child_funding_rank": self.child_funding_rank,
            "minutes_to_first_trade": self.minutes_to_first_trade,
            **({"seen_in": self.seen_in} if self.seen_in else {}),
            "transfers": [t.to_dict() for t in sorted(self.transfers, key=lambda t: (t.ts, t.slot))],
        }


@dataclass
class FundingGraph:
    target: str
    nodes: dict[str, Node]
    edges: list[FundingEdge]
    first_funder: dict | None
    first_non_hub_funder: dict | None
    filtered: dict[str, int]
    truncated: list[str]
    warnings: list[str]
    api_calls: int
    params: dict

    def edges_of(self, address: str) -> list[FundingEdge]:
        return [e for e in self.edges if address in (e.src, e.dst)]

    def funders_of(self, address: str) -> list[FundingEdge]:
        return [e for e in self.edges if e.dst == address]

    def fundees_of(self, address: str) -> list[FundingEdge]:
        return [e for e in self.edges if e.src == address]

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "first_funder": self.first_funder,
            "first_non_hub_funder": self.first_non_hub_funder,
            "nodes": [asdict(n) for n in sorted(self.nodes.values(), key=lambda n: (n.hop, n.address))],
            "edges": [e.to_dict() for e in self.edges],
            "filtered": self.filtered,
            "truncated": self.truncated,
            "warnings": self.warnings,
            "api_calls": self.api_calls,
            "params": self.params,
        }


def build_funding_graph(
    source: DataSource,
    target: str,
    cfg: Config,
    hubs: HubRegistry,
    *,
    now_ts: int | None = None,
    ctx: LookupContext | None = None,
) -> FundingGraph:
    if ctx is None:
        ctx = LookupContext(source, cfg, hubs, now_ts=int(now_ts if now_ts is not None else time.time()))
    now_ts = ctx.now_ts
    g, f = cfg.graph, cfg.filters
    budget = ctx.budget
    min_funding = int(f.min_funding_sol * LAMPORTS_PER_SOL)
    stats = ctx.stats
    truncated = ctx.truncated
    warnings: list[str] = []

    nodes: dict[str, Node] = {target: Node(target, 0, label=hubs.label(target))}
    histories = ctx.histories
    edges: dict[tuple[str, str], FundingEdge] = {}
    queue = deque([target])

    if hubs.is_hub(target):
        warnings.append(f"target is a known hub ({hubs.label(target)}); links through it are not meaningful")

    while queue:
        if queue[0] not in histories and queue[0] != target:
            ctx.prefetch([a for a in queue if a != target])  # whole frontier at once, in BFS order
        addr = queue.popleft()
        node = nodes[addr]
        if node.hop >= g.max_hops and not g.profile_leaves:
            continue
        hist = ctx.history(addr, target=node.hop == 0)
        if hist is None:
            continue
        _profile(node, hist, hubs)

        if node.unique_counterparties is not None and node.unique_counterparties > f.degree_cap:
            if node.hop == 0:
                warnings.append(f"target has {node.unique_counterparties} counterparties (> degree_cap); looks like a hub/bot")
            else:
                node.is_hub, node.hub_reason = True, "degree_cap"
                continue
        if node.hop > 0 and unique_counterparties(hist.txs[:100], addr, hubs) >= cfg.links.light_service_min:
            # exchange / payout-like: many different wallets in its newest 100 txs, though under the cap
            node.is_hub, node.hub_reason = True, "service_like"
            continue
        if node.hop >= g.max_hops:
            continue

        node.expanded = True
        kept: list[SolMove] = []
        for m in extract_sol_moves(hist.txs, addr, f, hubs, stats):
            if m.lamports < min_funding:
                stats.bump("below_min_funding")
            else:
                kept.append(m)

        totals: dict[str, int] = {}
        for m in kept:
            other = m.dst if m.src == addr else m.src
            totals[other] = totals.get(other, 0) + m.lamports
        ranked = sorted(totals, key=lambda a: totals[a], reverse=True)
        expand = ranked
        if len(ranked) > g.max_counterparties_per_node:
            expand = ranked[: g.max_counterparties_per_node]
            if node.hop == 0:
                # The target's own funding edges cost no API calls: keep them all (they are evidence),
                # but only expand (fetch) the top ones. A busy target can have 100+ funding contacts.
                truncated.append(f"fanout: {addr} has {len(ranked)} funding counterparties; all kept as edges, "
                                 f"top {g.max_counterparties_per_node} expanded")
            else:
                truncated.append(f"fanout: {addr} has {len(ranked)} funding counterparties, kept top {g.max_counterparties_per_node}")
                ranked = expand
        keep, expand_set = set(ranked), set(expand)

        for m in kept:
            other = m.dst if m.src == addr else m.src
            if other not in keep:
                continue
            e = edges.setdefault((m.src, m.dst), FundingEdge(m.src, m.dst))
            if all(t.signature != m.signature for t in e.transfers):
                e.transfers.append(Transfer(sol(m.lamports), m.ts, m.slot, m.signature))

        full = False
        for other in ranked:
            if other in nodes:
                continue
            grow = other in expand_set
            if grow and len(nodes) >= g.max_nodes:
                if not full:
                    truncated.append(f"max_nodes: stopped expanding counterparties of {addr}")
                    full = True
                grow = False
            if not grow and other not in keep:
                continue
            label = hubs.label(other)
            n = Node(other, node.hop + 1, label=label, is_hub=label is not None, hub_reason="known_label" if label else None)
            nodes[other] = n
            if grow and not n.is_hub:
                queue.append(other)

    edge_list = list(edges.values())
    for e in edge_list:
        hub = next((nodes[a] for a in (e.src, e.dst) if a in nodes and nodes[a].is_hub), None)
        if hub:
            e.hub_side = hub.label or ("exchange/payout-like" if hub.hub_reason == "service_like" else f"degree>{f.degree_cap}")
        if e.dst in histories and not nodes[e.dst].is_hub:
            _annotate_child(e, histories[e.dst], cfg, hubs)

    edge_list.sort(key=lambda e: (nodes[e.src].hop + nodes[e.dst].hop, e.first.ts))
    first, first_non_hub = _first_funders(edge_list, target, nodes)

    return FundingGraph(
        target=target,
        nodes=nodes,
        edges=edge_list,
        first_funder=first,
        first_non_hub_funder=first_non_hub,
        filtered=dict(stats.counts),
        truncated=list(truncated),
        warnings=warnings,
        api_calls=budget.calls,
        params={
            "now_ts": now_ts,
            "window_days": cfg.collect.window_days,
            "max_txs_per_wallet": cfg.collect.max_txs_per_wallet,
            "max_api_calls": cfg.collect.max_api_calls,
            "max_hops": g.max_hops,
            "min_funding_sol": f.min_funding_sol,
            "dust_sol": f.dust_sol,
            "degree_cap": f.degree_cap,
            "source": getattr(source, "name", "unknown"),
        },
    )


def _profile(node: Node, hist: History, hubs: HubRegistry) -> None:
    node.fetched = True
    node.tx_count = len(hist.txs)
    node.history_complete = hist.complete
    node.stop_reason = hist.stop_reason
    node.first_seen_ts = hist.oldest.ts if hist.oldest else None
    node.unique_counterparties = unique_counterparties(hist.txs, node.address, hubs)
    node.trade_count = sum(1 for t in hist.txs if trades_by(t, node.address, hubs))


def _annotate_child(e: FundingEdge, hist: History, cfg: Config, hubs: HubRegistry) -> None:
    """Was this transfer the receiving wallet's first funding, and how soon did it trade?"""
    first = e.first
    chron = list(reversed(hist.txs))
    rank = next((i + 1 for i, t in enumerate(chron) if t.signature == first.signature), None)
    if hist.complete:
        e.child_funding_rank = rank
    if hist.complete and rank is not None:
        prior = [
            m
            for m in extract_sol_moves(chron[: rank - 1], e.dst, cfg.filters, hubs)
            if m.dst == e.dst and m.lamports >= int(cfg.filters.min_funding_sol * LAMPORTS_PER_SOL)
        ]
        e.child_fresh = not prior and rank <= cfg.filters.fresh_rank
    trade = next(
        (t for t in chron if t.ts >= first.ts and trades_by(t, e.dst, hubs)),
        None,
    )
    if trade:
        e.minutes_to_first_trade = round((trade.ts - first.ts) / 60, 1)


def _first_funders(edges: list[FundingEdge], target: str, nodes: dict[str, Node]):
    inbound = sorted((e for e in edges if e.dst == target), key=lambda e: (e.first.ts, e.first.slot))
    complete = bool(nodes[target].history_complete)

    def pack(e: FundingEdge) -> dict:
        n = nodes[e.src]
        return {
            "address": e.src,
            "label": n.label,
            "is_hub": n.is_hub,
            "first_transfer": e.first.to_dict(),
            "sol_total": e.sol_total,
            # Only claim "first ever" if we saw the target's whole history.
            "is_earliest_in_full_history": complete,
        }

    first = pack(inbound[0]) if inbound else None
    non_hub = next((pack(e) for e in inbound if not nodes[e.src].is_hub), None)
    return first, non_hub
