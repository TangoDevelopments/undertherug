"""Human-readable funding tree. Wording rule: 'linked on-chain', never 'same person'."""
from __future__ import annotations

from .funding import FundingEdge, FundingGraph, Node, iso


def short(addr: str) -> str:
    return addr if len(addr) <= 12 else f"{addr[:4]}…{addr[-4:]}"


def _name(n: Node, labels: dict[str, str]) -> str:
    s = short(n.address)
    tag = labels.get(n.address) or n.label
    if tag:
        s += f" ({tag})"
    if n.is_hub:
        s += " [HUB" + {"degree_cap": ": degree cap", "service_like": ": exchange/payout-like"}.get(n.hub_reason, "") + "]"
    return s


def _edge_facts(e: FundingEdge) -> str:
    bits = [f"{e.sol_total:.4f} SOL", f"×{len(e.transfers)}", iso(e.first.ts)]
    if e.child_fresh is True:
        bits.append("receiver FRESH")
    elif e.child_fresh is False:
        bits.append("receiver not fresh")
    if e.minutes_to_first_trade is not None:
        bits.append(f"first trade +{e.minutes_to_first_trade:g}m")
    return ", ".join(bits)


def render_tree(g: FundingGraph, labels: dict[str, str] | None = None, *, links: bool = True) -> str:
    labels = labels or {}
    N = g.nodes
    t = N[g.target]
    out = [f"Target {_name(t, labels)}  —  {t.tx_count} txs fetched, history {'complete' if t.history_complete else 'partial (' + str(t.stop_reason) + ')'}"]

    for key, title in (("first_funder", "first funder seen"), ("first_non_hub_funder", "first non-hub funder")):
        ff = getattr(g, key)
        if ff:
            note = "" if ff["is_earliest_in_full_history"] else "  (target history partial: may not be the true first)"
            out.append(f"  {title}: {short(ff['address'])}{' [HUB ' + ff['label'] + ']' if ff['is_hub'] else ''} "
                       f"{ff['first_transfer']['sol']:.4f} SOL{note}")

    def line(indent: str, arrow: str, e: FundingEdge, other: str) -> None:
        out.append(f"{indent}{arrow} {_name(N[other], labels)}  {_edge_facts(e)}")
        if links and not N[other].is_hub:
            out.append(f"{indent}    {e.first.to_dict()['url']}")

    def section(addr: str, indent: str, exclude: str | None) -> None:
        up = [e for e in g.funders_of(addr) if e.src != exclude]
        down = [e for e in g.fundees_of(addr) if e.dst != exclude]
        for e in sorted(up, key=lambda e: e.first.ts):
            line(indent, "▲ funded by", e, e.src)
            if N[e.src].hop > N[addr].hop and not N[e.src].is_hub:
                section(e.src, indent + "    ", addr)
        for e in sorted(down, key=lambda e: e.first.ts):
            line(indent, "▼ funded   ", e, e.dst)
            if N[e.dst].hop > N[addr].hop and not N[e.dst].is_hub:
                section(e.dst, indent + "    ", addr)

    section(g.target, "  ", None)
    if not g.edges:
        out.append("  (no funding links found in the fetched window)")
    if g.filtered:
        out.append("  filtered out: " + ", ".join(f"{k}={v}" for k, v in sorted(g.filtered.items())))
    for w in g.warnings:
        out.append(f"  WARNING: {w}")
    for tr in g.truncated:
        out.append(f"  truncated: {tr}")
    out.append(f"  api calls: {g.api_calls}")
    out.append("  Links are on-chain evidence only; they do not establish common ownership.")
    return "\n".join(out)


def render_links(r, labels: dict[str, str] | None = None, *, links: bool = True) -> str:
    """Text view of a LinkReport: funding tree, direct transfers, shared sweeps, candidate families."""
    labels = labels or {}

    def nm(a: str) -> str:
        return short(a) + (f" ({labels[a]})" if a in labels else "")

    def url(sig: str) -> str:
        return f"https://solscan.io/tx/{sig}"

    deposits = {x.address: x for x in getattr(r, "deposit_addresses", [])}

    def asset(a: str) -> str:
        return {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
                "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB": "USD1",
                "So11111111111111111111111111111111111111112": "wSOL"}.get(a, a if a == "SOL" else short(a))

    out = [render_tree(r.funding, labels, links=links)]
    if getattr(r, "deep_scan", None):
        out.append("  " + deep_scan_line(r.deep_scan))
    if getattr(r, "recent_scan", None):
        out.append("  " + recent_scan_line(r.recent_scan))
    if getattr(r, "year_scan", None):
        out.append("  " + year_scan_line(r.year_scan))
    out += ["", "Direct transfers (non-trade, hubs excluded)"]
    if not r.direct_links:
        out.append("  (none)")
    for d in r.direct_links:
        rl = d.relay or {}
        flags = [f for f, on in (("DEPOSIT ADDRESS", d.counterparty in deposits),
                                 ("BIDIRECTIONAL", d.bidirectional), ("repeated", d.repeated),
                                 ("RELAY: target forwards here", rl.get("target_forwards_to_it")),
                                 ("RELAY: it forwards to target", rl.get("it_forwards_to_target")),
                                 ("relay source", rl.get("target_forwards_from_it"))) if on]
        mints = sorted({t.asset for t in d.transfers if t.asset != "SOL"})
        out.append(f"  {nm(d.counterparty)}  out {len(d.outbound)}× {d.sol_amount('out'):.4f} SOL, "
                   f"in {len(d.inbound)}× {d.sol_amount('in'):.4f} SOL"
                   + (f", tokens {len(mints)} mint(s)" if mints else "") + (f"  [{', '.join(flags)}]" if flags else ""))
        if links:
            out.append(f"      {url(d.transfers[0].signature)}")

    rp = r.relay
    out += ["", "Relay behaviour of target (SOL in → ~same SOL out within minutes)"]
    if not rp or not rp.episodes:
        out.append("  (no relay episodes)")
    else:
        share = f"{rp.share:.0%}" if rp.share is not None else "?"
        out.append(f"  {len(rp.episodes)} episodes, {rp.relayed_sol:.4f} of {rp.inbound_sol:.4f} SOL inbound forwarded "
                   f"({share}), median delay {rp.median_delay_min:g} min")
        for x in rp.recipients[:5]:
            out.append(f"    → {nm(x['address'])}{' [HUB ' + x['label'] + ']' if x['label'] else ''}  {x['n']}× {x['sol']:.4f} SOL")
        for x in rp.sources[:5]:
            out.append(f"    ← {nm(x['address'])}{' [HUB ' + x['label'] + ']' if x['label'] else ''}  {x['n']}× {x['sol']:.4f} SOL")

    out += ["", "Service accounts (deposit addresses: the service holds the key; not side wallets)"]
    if not deposits:
        out.append("  (none detected)")
    for x in deposits.values():
        mine = x.senders.get(r.target, {})
        amt = ", ".join(f"{v:g} {asset(k)}" for k, v in mine.get("assets", {}).items())
        others = [w for w in x.senders if w != r.target]
        delay = f", swept after ~{x.median_forward_delay_min:g} min" if x.median_forward_delay_min is not None else ""
        out.append(f"  {nm(x.address)}  target deposited {mine.get('n', 0)}× ({amt}); "
                   f"{x.forwarded_share:.0%} of {asset(x.asset)} forwarded to {short(x.collector)} [{x.collector_label}]{delay}")
        if others:
            out.append(f"      ⚠ {len(others)} OTHER wallet(s) deposit here too (same account?): "
                       + ", ".join(nm(w) for w in others[:5]))

    out += ["", "Shared sweep destinations"]
    if not r.shared_sweeps:
        out.append("  (none)")
    for s in r.shared_sweeps:
        tag = f"  [likely deposit address → {s.forwards_to_hub}]" if s.forwards_to_hub else ""
        who = "incl. TARGET" if s.includes_target else "cluster only"
        out.append(f"  → {nm(s.destination)}  {len(s.members)} senders, {who}, via {'+'.join(s.discovered_via)}{tag}")
        for m in s.members:
            sl = " sweep-like" if m.sweep_like(s.threshold) else ""
            share = f", {m.share_of_outbound_sol:.0%} of its outbound SOL" if m.share_of_outbound_sol is not None else ""
            toks = {}
            for t in m.transfers:
                if t.asset != "SOL":
                    toks[asset(t.asset)] = toks.get(asset(t.asset), 0) + t.amount
            tok = "".join(f" + {v:g} {k}" for k, v in toks.items())
            out.append(f"      {nm(m.wallet)}  {len(m.transfers)}× {m.sol_total:.4f} SOL{tok}{share}{sl}")

    out += ["", "Candidates by signal family (unscored; scoring is step 3; (family) = same txs as another family)"]
    for c in r.candidates[:30]:
        fams = ", ".join(f if f in c["independent_families"] else f"({f})" for f in c["families"])
        out.append(f"  {nm(c['address'])}  [{len(c['independent_families'])} indep.] {fams}  ({len(c['signatures'])} sigs)")
    if r.filtered:
        out.append("  link filters: " + ", ".join(f"{k}={v}" for k, v in sorted(r.filtered.items())))
    for t in r.truncated:
        if t not in r.funding.truncated:
            out.append(f"  truncated: {t}")
    out.append(f"  total api calls: {r.api_calls}")
    if getattr(r, "timings", None):
        out.append("  timings (s): " + ", ".join(f"{k}={v:g}" for k, v in r.timings.items()))
    if getattr(r, "cache", None):
        cs = r.cache
        out.append(f"  cache: {cs['hit']} reused, {cs['hub_hit']} hubs reused, {cs['topup']} topped up, "
                   f"{cs['miss']} fetched new, {cs['refetch']} refetched"
                   + (f"; scans reused: {', '.join(cs['scans_reused'])}" if cs["scans_reused"] else "")
                   + (f"; scans incremental: {', '.join(cs['scans_incremental'])}" if cs["scans_incremental"] else ""))
    out.append("  Families are on-chain evidence only; none establishes common ownership.")
    return "\n".join(out)


def deep_scan_line(d: dict) -> str:
    """One line on the transfers-only scan of a busy target."""
    sol = f"SOL >= {d['sol_threshold']:g}" if d.get("sol_threshold") else "SOL: no price set (sol_usd), kept all non-dust"
    reach = f" back to {iso(d['oldest_ts'])[:10]}" if d.get("oldest_ts") else ""
    return (f"deep transfer scan (busy target): {d['api_calls']} calls, {d['scanned']} transfers{reach}, "
            f"kept {d['kept']} ({d['kept_unknown_value']} of unknown value), dropped {d['dropped_small']} small "
            f"[{sol}; stop: {d['stop_reason']}]")


def year_scan_line(y: dict) -> str:
    reach = f" back to {iso(y['oldest_ts'])[:10]}" if y.get("oldest_ts") else ""
    left = f"; {y['unparsed']} left unparsed ({y['stop_reason']})" if y.get("unparsed") else ""
    cap = "; Solscan call cap hit" if y.get("solscan_capped") else ""
    return (f"year scan (Solscan + Helius): {y['rows']} large legs -> {y['candidate_txs']} txs; "
            f"{y['trades_dropped']} trades dropped, kept {y['kept']} transfers{reach} "
            f"[{y['solscan_calls']} Solscan + {y['helius_calls']} Helius calls{left}{cap}]")


def recent_scan_line(r: dict) -> str:
    reach = f" back to {iso(r['oldest_ts'])[:10]}" if r.get("oldest_ts") else ""
    left = f"; {r['unparsed']} left unparsed ({r['stop_reason']})" if r.get("unparsed") else ""
    cap = "; Solscan call cap hit" if r.get("solscan_capped") else ""
    return (f"recent scan (Solscan + Helius): {r['rows']} legs in {r['txs']} txs; dropped {r['swaps_dropped']} swaps, "
            f"{r['small_dropped']} small, {r['spam_dropped']} spam; kept {r['kept']} transfers{reach} "
            f"[{r['solscan_calls']} Solscan + {r['helius_calls']} Helius calls{left}{cap}]")


FAMILY_TITLE = {"funding": "funding", "direct_transfer": "direct", "shared_sweep": "shared dest.",
                "co_trading": "co-trading", "distribution": "batch send"}


def render_scored(target: str, ranked: list[dict], labels: dict[str, str] | None = None, *,
                  links: bool = True, max_sigs: int = 2, deep_scan: dict | None = None,
                  year_scan: dict | None = None, recent_scan: dict | None = None) -> str:
    """Evidence view (step 3): ranked candidates, the points behind each band, and the txs to click."""
    labels = labels or {}

    def nm(a: str) -> str:
        return a + (f" ({labels[a]})" if a in labels else "")

    out = [f"Ranked candidates for {nm(target)}",
           "  Script-only score (0-100). Bands: likely = strongly linked on-chain, possible, weak.",
           "  On-chain evidence only; a high score does not establish common ownership."]
    if deep_scan:
        out.append("  " + deep_scan_line(deep_scan))
    if recent_scan:
        out.append("  " + recent_scan_line(recent_scan))
    if year_scan:
        out.append("  " + year_scan_line(year_scan))
    out.append("")
    if not ranked:
        out.append("  (no candidates)")
    for s in ranked:
        p = s["profile"]
        prof = ", ".join(x for x in (
            f"{p['tx_count']}{'' if p['history_complete'] else '+'} txs" if p["tx_count"] is not None else None,
            f"{p['unique_counterparties']} counterparties" if p["unique_counterparties"] is not None else None,
            f"{p['trade_count']} trades" if p["trade_count"] is not None else None,
            f"{p['age_days']:g}d old" if p["age_days"] is not None else None) if x) or "not profiled"
        out.append(f"{s['rank']:>3}. {s['band'].upper():<8} {s['score']:>5g}  {nm(s['address'])}")
        a = s.get("activity") or {}
        if a:
            bits = [x for x in (
                f"last seen {a['last_seen']} ({a['days_since_last']:g} d ago)" if a.get("last_seen") else None,
                f"{a['trades_recent']} recent trades" if a.get("trades_recent") is not None else None,
                f"${a['balance_usd']:,.0f}" if a.get("balance_usd") is not None else None) if x]
            out.append(f"       {a['label'].upper()}" + (f" — {', '.join(bits)}" if bits else ""))
        out.append(f"       {s['band_text']}; {len(s['independent_families'])} independent famil"
                   f"{'y' if len(s['independent_families']) == 1 else 'ies'}"
                   + (f" (+{s['independence_bonus']:g})" if s["independence_bonus"] else "") + f"; {prof}")
        for fam, f in s["families"].items():
            dep = "" if f["independent"] else f" (same txs as another family: {f['raw_points']:g} x half)"
            out.append(f"       {FAMILY_TITLE[fam]:<12} {f['points']:>4g}{dep}")
            for r in f["reasons"]:
                out.append(f"         - {r['text']}  [{r['points']:g}]")
                if links:
                    for sig in r["sigs"][:max_sigs]:
                        out.append(f"             https://solscan.io/tx/{sig}")
                    if len(r["sigs"]) > max_sigs:
                        out.append(f"             (+{len(r['sigs']) - max_sigs} more in --json)")
        out.append("")
    return "\n".join(out).rstrip() + "\n"
