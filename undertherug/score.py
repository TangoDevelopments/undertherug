"""Build-order step 3: deterministic scoring and evidence packets.

Input is the JSON form of a LinkReport (`LinkReport.to_dict()`), so saved lookups can be re-scored
offline. Every point awarded carries the signatures behind it. Nothing here creates a link: it only
weighs the families that `links.index_candidates` already found.

Bands: likely ("strongly linked on-chain"), possible, weak. Never "same person".
"""
from __future__ import annotations

from datetime import datetime, timezone

from .config import ScoringConfig

FAMILIES = ("funding", "direct_transfer", "distribution", "shared_sweep", "co_trading")
BAND_TEXT = {"likely": "strongly linked on-chain", "possible": "possibly linked on-chain", "weak": "weak on-chain link"}
MINT_NAMES = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
    "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB": "USD1",
    "So11111111111111111111111111111111111111112": "wSOL",
}
FUNDING_TEXT = {
    "funded_by_target": "target funded it",
    "funded_target": "it funded the target",
    "sibling_via_parent": "same funder as the target",
    "grandchild_via_child": "funded by a wallet the target funded",
    "grandparent": "funded the target's funder",
}


def short(a: str) -> str:
    return a if len(a) <= 12 else f"{a[:4]}…{a[-4:]}"


def asset_name(a: str) -> str:
    return "SOL" if a == "SOL" else MINT_NAMES.get(a, short(a))


def _amounts(transfers: list[dict]) -> str:
    tot: dict[str, float] = {}
    for t in transfers:
        tot[t["asset"]] = tot.get(t["asset"], 0.0) + t["amount"]
    return ", ".join(f"{v:.4g} {asset_name(k)}" for k, v in sorted(tot.items(), key=lambda kv: -kv[1]))


def _asset_kind(a: str) -> str:
    """SOL and wSOL are one asset; everything else by mint."""
    return "SOL" if a in ("SOL", "So11111111111111111111111111111111111111112") else a


def _iso_to_ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


class _Index:
    """Lookups over the report dict: transfers per signature, profiles, service accounts, sweeps."""

    def __init__(self, rep: dict):
        self.rep = rep
        self.target = rep["target"]
        f = rep["funding"]
        self.now_ts = f.get("params", {}).get("now_ts")
        self.nodes = {n["address"]: n for n in f["nodes"]}
        self.direct = {d["counterparty"]: d for d in rep["direct_links"]}
        self.sweeps = {s["destination"]: s for s in rep["shared_sweeps"]}
        self.service = {x["address"]: x for x in rep.get("service_accounts", [])}
        self.funding_tx: dict[str, list[dict]] = {}
        for e in f["edges"]:
            for t in e["transfers"]:
                self.funding_tx.setdefault(t["sig"], []).append(
                    {"src": e["src"], "dst": e["dst"], "asset": "SOL", "amount": t["sol"], "ts": t["ts"], "sig": t["sig"]})

    def batches(self, sc: ScoringConfig) -> dict[str, list[dict]]:
        """Batch sends: the target sends one token (not SOL / stablecoins) to 2..dist_max_recipients wallets
        within dist_window_min. Returns wallet -> its batches."""
        if hasattr(self, "_batches"):
            return self._batches
        legs = []
        for d in self.direct.values():
            for t in d["transfers"]:
                if t["src"] == self.target and t["dst"] != self.target and t["asset"] != "SOL" \
                        and t["asset"] not in MINT_NAMES:
                    legs.append((t["asset"], _iso_to_ts(t["ts"]), t["dst"], t["sig"]))
        by_mint: dict[str, list] = {}
        for m, ts, dst, sig in legs:
            by_mint.setdefault(m, []).append((ts, dst, sig))
        out: dict[str, list[dict]] = {}
        for mint, xs in by_mint.items():
            xs.sort()
            i = 0
            while i < len(xs):
                j = i
                while j + 1 < len(xs) and xs[j + 1][0] - xs[i][0] <= sc.dist_window_min * 60:
                    j += 1
                group = xs[i:j + 1]
                wallets = {g[1] for g in group}
                if 2 <= len(wallets) <= sc.dist_max_recipients:
                    sig_owners: dict[str, set] = {}
                    for ts, dst, sig in group:
                        sig_owners.setdefault(sig, set()).add(dst)
                    for w in wallets:
                        own = [g for g in group if g[1] == w]
                        out.setdefault(w, []).append({
                            "token": mint, "ts": own[0][0], "recipients": len(wallets),
                            "co_recipients": sorted(wallets - {w}),
                            "same_tx": any(len(sig_owners[g[2]]) > 1 for g in own),
                            "sigs": sorted({g[2] for g in group})})
                i = j + 1
        self._batches = out
        return out

    def profile(self, a: str) -> dict:
        n, d = self.nodes.get(a), self.direct.get(a)
        p = {"tx_count": None, "history_complete": None, "unique_counterparties": None,
             "trade_count": None, "age_days": None, "hub_label": None}
        if n and n.get("fetched"):
            p.update(tx_count=n["tx_count"], history_complete=n["history_complete"],
                     unique_counterparties=n["unique_counterparties"], trade_count=n["trade_count"], hub_label=n["label"])
            if n["history_complete"] and n["first_seen_ts"] and self.now_ts:
                p["age_days"] = round((self.now_ts - n["first_seen_ts"]) / 86400, 1)
        elif d and d.get("counterparty_tx_count") is not None:
            p.update(tx_count=d["counterparty_tx_count"], history_complete=d["counterparty_history_complete"],
                     unique_counterparties=d["counterparty_degree"])
        return p


# --- per-family scoring: each returns (points, reasons); reason = {"text", "points", "sigs"}

def _funding(items: list[dict], service: dict, sc: ScoringConfig) -> tuple[float, list[dict]]:
    reasons = []
    for it in items:
        if it.get("via") in service:  # a custodian pulling its own deposit is not a funding link
            continue
        k = it["kind"]
        pts = sc.fund_direct if k in ("funded_by_target", "funded_target") else \
            sc.fund_sibling if k == "sibling_via_parent" else sc.fund_two_hop
        bits = [FUNDING_TEXT.get(k, k) + f" {it['sol']:.4g} SOL" + (f" (via {short(it['via'])})" if it.get("via") else "")]
        fresh = it.get("child_fresh")
        if fresh is True:
            pts += sc.fund_fresh_bonus
            bits.append("receiver was fresh")
        elif fresh is None:
            pts -= sc.fund_unknown_fresh_penalty
            bits.append("receiver's freshness unknown")
        m = it.get("minutes_to_first_trade")
        if fresh is True and m is not None and m <= sc.fund_quick_trade_min:
            pts += sc.fund_quick_trade_bonus
            bits.append(f"receiver traded {m:g} min later")
        pts = max(pts, 0)
        reasons.append({"text": "; ".join(bits), "points": pts, "sigs": it["sigs"]})
    reasons.sort(key=lambda r: -r["points"])
    total = (reasons[0]["points"] + sc.fund_extra_item * (len(reasons) - 1)) if reasons else 0
    total = min(total, sc.funding_cap)
    if sc.fund_round_trip and {"funded_by_target", "funded_target"} <= round_trip_kinds(items, service):
        # money went both ways as funding: the target paid for it and it paid for the target
        sigs = [x for it in items if it["kind"] in ("funded_by_target", "funded_target") for x in it["sigs"]]
        reasons.insert(0, {"text": "funding both ways: the target funded it and it funded the target",
                           "points": sc.fund_round_trip, "sigs": list(dict.fromkeys(sigs))})
        total += sc.fund_round_trip
    return total, reasons


def round_trip_kinds(items: list[dict], service: dict) -> set[str]:
    return {it["kind"] for it in items if it.get("via") not in service}


def _direct(v: dict, link: dict | None, sc: ScoringConfig) -> tuple[float, list[dict]]:
    n = v["n_out"] + v["n_in"]
    transfers = (link or {}).get("transfers", [])
    out = [t for t in transfers if t["dst"] == link["counterparty"]] if link else []
    inn = [t for t in transfers if t["src"] == link["counterparty"]] if link else []
    swap_like = (v["bidirectional"] and sc.direct_swap_like_one_way and len(out) == 1 and len(inn) == 1
                 and _asset_kind(out[0]["asset"]) != _asset_kind(inn[0]["asset"]))
    if swap_like:
        pts = sc.direct_one_way_base + sc.direct_one_way_step * (n - 1)
        cap = sc.direct_one_way_cap
        text = (f"one exchange each way, in different assets: {_amounts(inn)} from it, {_amounts(out)} back to it"
                f" (a payment and its settlement between two wallets, not money moved around one owner's wallets)")
    elif v["bidirectional"]:
        pts = sc.direct_bidir_base + sc.direct_bidir_step * min(max(n - 2, 0), 5)
        cap = sc.direct_bidir_cap
        text = f"transfers both ways: {v['n_out']} to it ({_amounts(out) or '?'}), {v['n_in']} back ({_amounts(inn) or '?'})"
    else:
        pts = sc.direct_one_way_base + sc.direct_one_way_step * (n - 1)
        cap = sc.direct_one_way_cap
        way = "target sent it" if v["n_out"] else "it sent the target"
        text = f"one-way only: {way} {n}× ({_amounts(out or inn) or '?'})"
        bags = {t["asset"] for t in out if t["asset"] != "SOL" and t["asset"] not in MINT_NAMES}
        if len(bags) >= sc.bag_min_mints:
            pts = sc.bag_base + sc.bag_step * (len(bags) - 1)
            cap = sc.bag_cap
            text = f"bag transfers: target sent it {len(bags)} different tokens, one way ({n}×)"
    reasons = [{"text": text, "points": min(pts, cap), "sigs": v["sigs"]}]
    rl = v.get("relay") or {}
    rel = [(k, x) for k, x in rl.items() if x and k != "target_forwards_from_it"]
    if rl.get("target_forwards_from_it"):
        x = rl["target_forwards_from_it"]  # the target passing on its money says nothing about the sender
        reasons.append({"text": f"note: target passes on what it receives from it ({x['n_episodes']}×); not scored",
                        "points": 0, "sigs": x["sigs"]})
    if rel:
        words = {"target_forwards_to_it": "target passes inflows straight on to it",
                 "it_forwards_to_target": "it passes inflows straight on to the target",
         }
        sigs = sorted({s for _, x in rel for s in x["sigs"]})
        reasons.append({"text": "relay: " + "; ".join(f"{words.get(k, k)} ({x['n_episodes']}×, ~{x['median_delay_min']:g} min)"
                                                       for k, x in rel),
                        "points": sc.direct_relay_bonus, "sigs": sigs})
        pts += sc.direct_relay_bonus
    return min(pts, cap), reasons


def _sweep(items: list[dict], ix: _Index, cand: str, sc: ScoringConfig) -> tuple[float, list[dict]]:
    reasons = []
    for it in items:
        dest = it["destination"]
        s = ix.sweeps.get(dest, {})
        member = next((m for m in s.get("members", []) if m["wallet"] == cand), {})
        amt = _amounts(member.get("transfers", []))
        n = it["n"]
        if dest in ix.service:
            dep = ix.service[dest]
            pts = sc.deposit_repeated if n >= 2 else sc.deposit_single
            text = (f"paid into the same deposit address as the target: {short(dest)} {n}× ({amt}); "
                    f"swept to {short(dep['collector'])} [{dep['collector_label']}]")
        else:
            pts = (sc.sweep_like_base if it.get("sweep_like") else sc.sweep_base) + min(sc.sweep_step * (n - 1), sc.sweep_step_cap)
            text = f"sends to the same wallet as the target: {short(dest)} {n}× ({amt})"
            if it.get("sweep_like"):
                text += ", most of its outflow"
            if s.get("destination_in_cluster"):
                pts += sc.sweep_in_cluster_bonus
                text += "; that wallet is in the target's funding cluster"
        reasons.append({"text": text, "points": pts, "sigs": it["sigs"]})
    reasons.sort(key=lambda r: -r["points"])
    return min(sum(r["points"] for r in reasons), sc.sweep_cap), reasons


def _distribution(items: list[dict], sc: ScoringConfig) -> tuple[float, list[dict]]:
    n = len(items)
    same = any(it["same_tx"] for it in items)
    pts = min(sc.dist_base + sc.dist_step * (n - 1) + (sc.dist_same_tx_bonus if same else 0), sc.dist_cap)
    text = (f"in {n} batch send(s): the target sent the same token to it and {max(len(it['co_recipients']) for it in items)}"
            f" other wallet(s) within {sc.dist_window_min:g} min" + ("; in the same transaction" if same else ""))
    reasons = [{"text": text, "points": pts, "sigs": sorted({x for it in items for x in it["sigs"]})}]
    for it in sorted(items, key=lambda x: -x["ts"])[:4]:
        when = datetime.fromtimestamp(it["ts"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        reasons.append({"text": f"  {short(it['token'])} at {when} to {it['recipients']} wallets: "
                                + ", ".join(short(a) for a in it["co_recipients"][:6]), "points": 0, "sigs": it["sigs"]})
    return pts, reasons


def _cotrade(v: dict, sc: ScoringConfig) -> tuple[float, list[dict]]:
    n, same, min_tokens = v["tokens"], v["same_slot_tokens"], v.get("min_tokens", 3)
    if n < min_tokens:
        return 0, [{"text": f"note: traded {n} token(s) with the target within seconds; {min_tokens}+ needed to score",
                    "points": 0, "sigs": v["sigs"]}]
    pts = sc.co_base + sc.co_step * (n - min_tokens)
    text = (f"traded {n} different tokens with the target within seconds ({v['buys']} buys, {v['sells']} sells)"
            + (f"; {same} in the very same slot" if same else ""))
    if same >= 2:
        pts += sc.co_same_slot_bonus
    pts = min(pts, sc.co_cap)
    if n == min_tokens and same == 0 and not v.get("follows_target"):
        pts = min(pts, sc.co_thin_points)
        text += "; only the minimum, none in the same slot: thin (active traders overlap by chance)"
    if v.get("follows_target"):
        pts = -sc.co_copy_penalty
        text += (f"; but always AFTER the target (median {v['median_lag_s']} s), never in its slot: "
                 f"copy-trader-like, which points to a separate follower")
    reasons = [{"text": text, "points": pts, "sigs": v["sigs"]}]
    for m in v["matches"][:5]:
        lag = "same slot" if m["slot_delta"] == 0 else f"{m['seconds_delta']:+d} s"
        reasons.append({"text": f"  {m['side']} {short(m['token'])} {lag}", "points": 0,
                        "sigs": [m["sig"], m["target_sig"]]})
    return pts, reasons


def _as_destination(ix: _Index, cand: str, sc: ScoringConfig) -> dict | None:
    """The candidate is itself a destination that the target AND other wallets send to (profit sweeps
    into one wallet). Deposit addresses never get here: they are service accounts, not candidates."""
    s = ix.sweeps.get(cand)
    if not s or not s.get("includes_target") or cand in ix.service:
        return None
    me = next((m for m in s["members"] if m["wallet"] == ix.target), None)
    others = [m for m in s["members"] if m["wallet"] != ix.target]
    if me is None or not others:
        return None
    pts = (sc.sweep_like_base if me.get("sweep_like") else sc.sweep_base) + sc.sweep_dest_per_member * min(len(others), 4)
    names = ", ".join(short(m["wallet"]) for m in others[:4]) + (" …" if len(others) > 4 else "")
    return {"text": f"target and {len(others)} other wallet(s) send to it ({names})", "points": pts,
            "sigs": sorted({t["sig"] for m in s["members"] for t in m["transfers"]})}


def score_candidate(c: dict, ix: _Index, sc: ScoringConfig) -> dict:
    fams: dict[str, dict] = {}
    dest = _as_destination(ix, c["address"], sc)
    for fam in FAMILIES:
        v = c["families"].get(fam)
        if v is None:
            continue
        if fam == "funding":
            pts, reasons = _funding(v, ix.service, sc)
            if not reasons:
                continue
        elif fam == "direct_transfer":
            pts, reasons = _direct(v, ix.direct.get(c["address"]), sc)
        elif fam == "co_trading":
            pts, reasons = _cotrade(v, sc)
        else:
            pts, reasons = _sweep(v, ix, c["address"], sc)
            if dest:
                reasons.append(dest)
                pts = min(pts + dest["points"], sc.sweep_cap)
        indep = fam in c["independent_families"]
        fams[fam] = {"points": round(pts if indep else pts * sc.dependent_factor, 1), "raw_points": pts,
                     "independent": indep, "reasons": reasons}
    dist = ix.batches(sc).get(c["address"])
    if dist:
        pts, reasons = _distribution(dist, sc)
        # independent: the fact is about OTHER wallets' shares, even when they rode in the same transaction
        indep = any(it["co_recipients"] for it in dist)
        fams["distribution"] = {"points": round(pts if indep else pts * sc.dependent_factor, 1), "raw_points": pts,
                                "independent": indep, "reasons": reasons}
    if dest and "shared_sweep" not in fams:
        # independent if the other senders' txs are not already counted by another family
        indep = bool(set(dest["sigs"]) - set(c["signatures"]))
        pts = min(dest["points"], sc.sweep_cap)
        fams["shared_sweep"] = {"points": round(pts if indep else pts * sc.dependent_factor, 1), "raw_points": pts,
                                "independent": indep, "reasons": [dest]}
    if "co_trading" in fams and (c["families"]["co_trading"] or {}).get("follows_target"):
        fams["co_trading"]["no_bonus"] = True  # copy-trader-like: evidence against, never counts as independent
    fams = {f: fams[f] for f in FAMILIES if f in fams}
    n_indep = sum(1 for f in fams.values()
                  if f["independent"] and f["points"] >= sc.bonus_min_family_points and not f.get("no_bonus"))
    bonus = sc.independent_family_bonus * max(n_indep - 1, 0)
    score = round(max(min(sum(f["points"] for f in fams.values()) + bonus, 100), 0), 1)
    held = None
    if sc.strong_needs_trading and score >= sc.likely_min and not _strong_basis(c, fams, sc, ix):
        held = score
        score = round(sc.likely_min - 0.5, 1)
    band = "likely" if score >= sc.likely_min else "possible" if score >= sc.possible_min else "weak"
    out = {"address": c["address"], "score": score, "band": band, "band_text": BAND_TEXT[band],
            "independent_families": [f for f in FAMILIES if f in fams and fams[f]["independent"]],
            "independence_bonus": bonus,
            "families": fams, "signatures": c["signatures"], "profile": ix.profile(c["address"]),
            "activity": c.get("activity")}
    if held is not None:  # shown with the reasons: what it would have scored, and why it stops below strong
        out["held_below_strong"] = {
            "would_score": held,
            "text": "money only: no trading evidence (co-trading, batch sends, bag transfers) and no owner-specific "
                    "money pattern (funding both ways, a fresh wallet the target funded, a shared destination, money "
                    "going back and forth repeatedly), so it stays below strong"}
    return out


def _strong_basis(c: dict, fams: dict, sc: ScoringConfig, ix: _Index) -> bool:
    """Evidence that can carry a wallet to strong (see ScoringConfig.strong_needs_trading)."""
    co = fams.get("co_trading")
    if co and co["raw_points"] > sc.co_thin_points and not co.get("no_bonus"):
        return True
    if fams.get("distribution"):
        return True
    link = ix.direct.get(c["address"])  # bags: the target sent it 2+ different tokens (either way overall)
    bags = {t["asset"] for t in (link or {}).get("transfers", [])
            if t["src"] == ix.target and t["asset"] != "SOL" and t["asset"] not in MINT_NAMES}
    if len(bags) >= sc.bag_min_mints:
        return True
    dt = c["families"].get("direct_transfer") or {}
    dr = (fams.get("direct_transfer") or {}).get("reasons") or [{}]
    if (sc.strong_repeat_min_transfers and dt.get("bidirectional") and not dr[0].get("text", "").startswith("one exchange")
            and dt.get("n_out", 0) + dt.get("n_in", 0) >= sc.strong_repeat_min_transfers):
        return True  # repeated back and forth: an owner moving its own money (the friend was one exchange)
    fund = fams.get("funding")
    if fund and fund["reasons"]:
        if fund["reasons"][0]["text"].startswith("funding both ways"):
            return True
        items = c["families"].get("funding") or []
        if any(it["kind"] == "funded_by_target" and it.get("child_fresh") is True for it in items):
            return True
    if fams.get("shared_sweep", {}).get("raw_points", 0) >= sc.bonus_min_family_points:
        return True
    return False


def score_report(rep: dict, sc: ScoringConfig | None = None, *, top: int | None = None) -> list[dict]:
    """Ranked, scored candidates from a LinkReport dict, each with its evidence packet."""
    from .addresses import is_on_curve
    from .identity import is_service
    sc = sc or ScoringConfig()
    ix = _Index(rep)
    ids = rep.get("identities") or {}  # Helius names it an exchange / protocol / program: a service, not a person
    # off-curve = program-derived (pool, vault, position account): no private key, so nobody's side wallet
    cands = [c for c in rep["candidates"] if not is_service(ids.get(c["address"])) and is_on_curve(c["address"])]
    ranked = sorted((score_candidate(c, ix, sc) for c in cands),
                    key=lambda s: (s["score"], len(s["independent_families"]), len(s["signatures"])), reverse=True)
    for i, s in enumerate(ranked, 1):
        s["rank"] = i
        s["packet"] = evidence_packet(rep, s, ix)
    return ranked[:top] if top else ranked


# --- evidence packet (AI input; schemas/evidence_packet.schema.json): structured facts only

def _transfers_for(ix: _Index, cand: str) -> dict[str, list[dict]]:
    """sig -> transfers involving the candidate (direct, sweep-member and funding legs)."""
    out: dict[str, list[dict]] = {}

    def add(t: dict) -> None:
        lst = out.setdefault(t["sig"], [])
        if not any(x["src"] == t["src"] and x["dst"] == t["dst"] and x["asset"] == t["asset"] for x in lst):
            lst.append(t)

    d = ix.direct.get(cand)
    for t in (d or {}).get("transfers", []):
        add(t)
    for s in ix.sweeps.values():
        for m in s["members"]:
            if m["wallet"] == cand or s["destination"] == cand:
                for t in m["transfers"]:
                    add(t)
    for sig, legs in ix.funding_tx.items():
        for t in legs:
            add(t)
    return out


def _link(kind: str, t: dict, **extra) -> dict:
    x = {"type": kind, "sig": t["sig"], "ts": t["ts"], "from": t["src"], "to": t["dst"]}
    if t["asset"] == "SOL":
        x["sol"] = t["amount"]
    else:
        x["token"] = t["asset"]
        x["amount"] = t["amount"]
    x.update({k: v for k, v in extra.items() if v is not None})
    return x


def evidence_packet(rep: dict, s: dict, ix: _Index | None = None) -> dict:
    ix = ix or _Index(rep)
    cand = s["address"]
    by_sig = _transfers_for(ix, cand)
    links: list[dict] = []
    seen: set[tuple] = set()

    def emit(x: dict) -> None:
        key = (x["type"], x["sig"], x["from"], x["to"], x.get("token"))
        if key not in seen:
            seen.add(key)
            links.append(x)

    fams = s["families"]
    for r_item in (rep_c := next(c for c in rep["candidates"] if c["address"] == cand))["families"].get("funding", []):
        for sig in r_item["sigs"]:
            for t in by_sig.get(sig, []):
                emit(_link(r_item["kind"], t, via=r_item.get("via"), child_fresh=r_item.get("child_fresh"),
                           minutes_to_first_swap=r_item.get("minutes_to_first_trade")))
    if "direct_transfer" in fams:
        for sig in rep_c["families"]["direct_transfer"]["sigs"]:
            for t in by_sig.get(sig, []):
                if {t["src"], t["dst"]} == {cand, ix.target}:
                    emit(_link("direct_transfer" if t["asset"] == "SOL" else "token_transfer", t))
    for it in rep_c["families"].get("shared_sweep", []):
        dest = it["destination"]
        kind = "shared_deposit" if dest in ix.service else "shared_sweep"
        for sig in it["sigs"]:
            for t in by_sig.get(sig, []):
                if t["dst"] == dest:
                    emit(_link(kind, t, destination=dest))
    if s["families"].get("distribution"):
        for it in getattr(ix, "_batches", {}).get(cand, []):  # computed while scoring, same settings
            for sig in it["sigs"]:
                for t in by_sig.get(sig, []):
                    if t["src"] == ix.target:
                        emit(_link("distribution", t, co_recipients=it["co_recipients"]))
    ct = rep_c["families"].get("co_trading")
    if ct:
        for m in ct["matches"]:
            links.append({"type": "co_trade", "sig": m["sig"], "target_sig": m["target_sig"],
                          "ts": datetime.fromtimestamp(m["ts"], tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "from": cand, "to": ix.target, "token": m["token"], "side": m["side"],
                          "seconds_delta": m["seconds_delta"], "slot_delta": m["slot_delta"]})
    d_s = ix.sweeps.get(cand)
    if d_s and "shared_sweep" in fams and cand not in ix.service:
        for m in d_s["members"]:
            for t in m["transfers"]:
                emit(_link("shared_sweep", t, destination=cand))
    links.sort(key=lambda x: (x["ts"], x["type"]))

    dests = {it["destination"] for it in rep_c["families"].get("shared_sweep", [])}
    service = [{"address": a, "reason": ix.service[a]["reason"], "collector_label": ix.service[a]["collector_label"],
                "target_deposits": next((x["n"] for x in ix.service[a]["senders"] if x["wallet"] == ix.target), 0)}
               for a in sorted(dests) if a in ix.service]
    prof = {k: v for k, v in s["profile"].items()}
    act = s.get("activity") or {}
    if act:
        prof.update(activity=act.get("label"), days_since_last_activity=act.get("days_since_last"),
                    recent_trades=act.get("trades_recent"), balance_usd=act.get("balance_usd"))
    return {
        "target": ix.target,
        "candidate": cand,
        "candidate_profile": prof,
        "links": links,
        "service_accounts": service,
        "family_scores": {f: v["points"] for f, v in fams.items()},
        "script_score": s["score"],
    }
