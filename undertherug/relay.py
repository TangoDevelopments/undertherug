"""Relay (pass-through) detection: SOL arrives and roughly the same amount leaves within minutes.

An episode is a run of inflows followed, within `window`, by a run of outflows whose total matches
the latest inflows to within max(tol_pct * amount, tol_sol) (fees, rent). This catches
  one in -> one out           (classic forwarder)
  several ins -> one out      (aggregation)
  one in -> several outs      (split)
A wallet that relays most of its inbound SOL is a conduit; its recipients are what it is really
linked to, and its sources (often exchanges) explain where the money came from.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median


@dataclass
class RelayEpisode:
    wallet: str
    ins: list  # LinkTransfer
    outs: list

    @property
    def in_sol(self) -> float:
        return round(sum(t.amount for t in self.ins), 9)

    @property
    def out_sol(self) -> float:
        return round(sum(t.amount for t in self.outs), 9)

    @property
    def delay_min(self) -> float:
        return round((self.outs[0].ts - self.ins[-1].ts) / 60, 1)

    def to_dict(self) -> dict:
        return {"in_sol": self.in_sol, "out_sol": self.out_sol, "delay_min": self.delay_min,
                "ins": [t.to_dict() for t in self.ins], "outs": [t.to_dict() for t in self.outs]}


def _close(a: float, b: float, tol_pct: float, tol_sol: float) -> bool:
    return abs(a - b) <= max(tol_pct * max(a, b), tol_sol)


def detect_relays(transfers: list, wallet: str, *, window_s: int, tol_pct: float, tol_sol: float) -> list[RelayEpisode]:
    """`transfers`: filtered SOL LinkTransfers touching `wallet` (any order)."""
    ev = sorted((t for t in transfers if t.asset == "SOL" and wallet in (t.src, t.dst) and t.src != t.dst),
                key=lambda t: (t.ts, t.slot, t.signature))
    out: list[RelayEpisode] = []
    i = 0
    while i < len(ev):
        if ev[i].dst != wallet:
            i += 1
            continue
        j = i
        while j + 1 < len(ev) and ev[j + 1].dst == wallet and ev[j + 1].ts - ev[j].ts <= window_s:
            j += 1
        ins = ev[i : j + 1]
        k, last, outs = j + 1, ins[-1].ts, []
        while k < len(ev) and ev[k].src == wallet and ev[k].ts - last <= window_s:
            outs.append(ev[k])
            last = ev[k].ts
            k += 1
        match = None
        for a in range(len(ins)):  # prefer explaining as many recent inflows as possible
            s_in = sum(t.amount for t in ins[a:])
            for b in range(1, len(outs) + 1):
                if _close(s_in, sum(t.amount for t in outs[:b]), tol_pct, tol_sol):
                    match = (ins[a:], outs[:b])
                    break
            if match:
                break
        if match:
            out.append(RelayEpisode(wallet, *match))
            i = ev.index(match[1][-1]) + 1
        else:
            i = j + 1
    return out


@dataclass
class RelayProfile:
    wallet: str
    episodes: list[RelayEpisode]
    inbound_sol: float
    labels: dict[str, str | None] = field(default_factory=dict)  # hub labels for sources/recipients

    @property
    def relayed_sol(self) -> float:
        return round(sum(e.in_sol for e in self.episodes), 9)

    @property
    def share(self) -> float | None:
        return round(self.relayed_sol / self.inbound_sol, 3) if self.inbound_sol else None

    def _agg(self, side: str) -> list[dict]:
        acc: dict[str, dict] = {}
        for e in self.episodes:
            for t in (e.outs if side == "out" else e.ins):
                a = t.dst if side == "out" else t.src
                r = acc.setdefault(a, {"address": a, "label": self.labels.get(a), "sol": 0.0, "n": 0})
                r["sol"] = round(r["sol"] + t.amount, 9)
                r["n"] += 1
        return sorted(acc.values(), key=lambda r: r["sol"], reverse=True)

    @property
    def recipients(self) -> list[dict]:
        return self._agg("out")

    @property
    def sources(self) -> list[dict]:
        return self._agg("in")

    @property
    def median_delay_min(self) -> float | None:
        return round(median(e.delay_min for e in self.episodes), 1) if self.episodes else None

    def to_dict(self) -> dict:
        return {"wallet": self.wallet, "n_episodes": len(self.episodes), "inbound_sol": self.inbound_sol,
                "relayed_sol": self.relayed_sol, "share_of_inbound": self.share,
                "median_delay_min": self.median_delay_min, "recipients": self.recipients,
                "sources": self.sources, "episodes": [e.to_dict() for e in self.episodes]}


def relay_profile(transfers: list, wallet: str, cfg, hubs) -> RelayProfile:
    lc = cfg.links
    eps = detect_relays(transfers, wallet, window_s=int(lc.relay_window_min * 60),
                        tol_pct=lc.relay_tolerance_pct, tol_sol=lc.relay_tolerance_sol)
    inbound = round(sum(t.amount for t in transfers if t.asset == "SOL" and t.dst == wallet and t.src != wallet), 9)
    addrs = {t.src for e in eps for t in e.ins} | {t.dst for e in eps for t in e.outs}
    return RelayProfile(wallet, eps, inbound, {a: hubs.label(a) for a in addrs})
