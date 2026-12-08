"""Plain-language evidence for the pages: one short sentence per signal family, built from the facts the lookup
established (counts, amounts, timing), never from the score's internal notes. Wording rule: links are
"strongly linked on-chain"; nothing here says who owns a wallet.

    explain_all(rep, ranked, sc, name) -> {address: {"why": "in sync", "signals": [...]}}
    signal = {"key", "title", "sentence", "points", "sigs"}
"""
from __future__ import annotations

from .config import ScoringConfig
from .score import MINT_NAMES, _Index, short

TITLE = {"funding": "Funding", "direct_transfer": "Back and forth", "distribution": "Batch sends",
         "shared_sweep": "Same destination", "co_trading": "Trading in sync"}
WHY = {"funding": "funded", "direct_transfer": "back & forth", "distribution": "batch",
       "shared_sweep": "same destination", "co_trading": "in sync"}


def _n(x: float) -> str:
    """Amounts for people: 93.87 -> 93.9, 1234.5 -> 1,235, 0.012 -> 0.012."""
    if x >= 1000:
        return f"{x:,.0f}"
    if x >= 10:
        return f"{x:,.1f}".rstrip("0").rstrip(".")
    return f"{x:.3g}"


def _times(k: int) -> str:
    return "once" if k == 1 else "twice" if k == 2 else f"{k} times"


def _plural(k: int, word: str) -> str:
    return f"{k} {word}" + ("" if k == 1 else "s")


def _biggest(transfers: list[dict]) -> str | None:
    """The most telling amount: largest SOL, else largest stablecoin."""
    sol = [t["amount"] for t in transfers if t["asset"] == "SOL"]
    if sol and max(sol) >= .01:
        return f"{_n(max(sol))} SOL"
    st = [(t["amount"], MINT_NAMES[t["asset"]]) for t in transfers
          if MINT_NAMES.get(t["asset"]) in ("USDC", "USDT", "USD1")]
    if st:
        a, nm = max(st)
        return f"{_n(a)} {nm}"
    return None


def _funding(items: list[dict], name: str, service: dict) -> str | None:
    items = [i for i in items if i.get("via") not in service]
    if not items:
        return None
    it = max(items, key=lambda i: i["sol"])
    k, sol = it["kind"], f"{_n(it['sol'])} SOL"
    if k == "funded_target":
        s = f"Sent {name} {sol}"
        if it.get("child_fresh") is True:
            s += f" when {name} was brand new"
    elif k == "funded_by_target":
        s = f"{name} sent it {sol}"
        if it.get("child_fresh") is True:
            s += " when it was brand new"
            m = it.get("minutes_to_first_trade")
            if m is not None and m <= 60:
                s += f", and it traded {_n(m)} min later"
    elif k == "sibling_via_parent":
        s = f"Funded by the same wallet as {name} ({short(it['via'])}), {sol}"
    elif k == "grandchild_via_child":
        s = f"Funded by a wallet that {name} funded ({short(it['via'])})"
    elif k == "grandparent":
        s = f"Funded the wallet that funded {name}"
    else:
        s = f"Funding link with {name}, {sol}"
    kinds = {i["kind"] for i in items}
    if {"funded_by_target", "funded_target"} <= kinds:  # scored as a round trip (score.py)
        back = max((i for i in items if i["kind"] != k and i["kind"] in ("funded_by_target", "funded_target")),
                   key=lambda i: i["sol"])
        s += (f", and {name} sent it {_n(back['sol'])} SOL" if back["kind"] == "funded_by_target"
              else f", and it sent {name} {_n(back['sol'])} SOL") + ": money went both ways"
        rest = len(items) - 2
    else:
        rest = len(items) - 1
    if rest > 0:
        s += f", and {_plural(rest, 'more funding link')}"
    return s + "."


def _direct(v: dict, link: dict | None, name: str, target: str, sc: ScoringConfig) -> str:
    tr = (link or {}).get("transfers", [])
    cp = (link or {}).get("counterparty")
    out = [t for t in tr if t["src"] == target and t["dst"] == cp]
    inn = [t for t in tr if t["src"] == cp and t["dst"] == target]
    if v["bidirectional"]:
        s = f"{_plural(v['n_out'], 'transfer')} from {name} and {v['n_in']} back"
        big = _biggest(out + inn)
        return s + (f", including {big}." if big else ".")
    bags = {t["asset"] for t in out if t["asset"] != "SOL" and t["asset"] not in MINT_NAMES}
    if len(bags) >= sc.bag_min_mints:
        return f"{name} sent it {len(bags)} different tokens, one way: moving holdings, not paying."
    n = v["n_out"] or v["n_in"]
    big = _biggest(out or inn)
    way = f"from {name}" if v["n_out"] else f"to {name}"
    return f"{_plural(n, 'transfer')} {way}, none back" + (f" ({big})." if big else ".")


def _distribution(items: list[dict], name: str) -> str:
    others = max(len(i["co_recipients"]) for i in items)
    s = (f"Received tokens in {_plural(len(items), 'batch send')} from {name}, at the same moment as "
         f"{_plural(others, 'other wallet')}")
    if any(i["same_tx"] for i in items):
        s += ", in the very same transaction"
    return s + "."


def _sweep(items: list[dict], ix: _Index, name: str, cand: str) -> str:
    parts = []
    for it in sorted(items, key=lambda i: -i["n"])[:2]:
        d = it["destination"]
        if d in ix.service:
            parts.append(f"paid {_times(it['n'])} into the same exchange deposit address as {name}")
        else:
            parts.append(f"sends to the same wallet as {name} ({short(d)}), {_times(it['n'])}")
    s = "; ".join(parts)
    return s[:1].upper() + s[1:] + "." if s else ""


def _as_destination(ix: _Index, cand: str, name: str) -> str | None:
    s = ix.sweeps.get(cand)
    if not s or not s.get("includes_target") or cand in ix.service:
        return None
    others = [m for m in s["members"] if m["wallet"] != ix.target]
    return f"{name} and {_plural(len(others), 'other wallet')} send money to it." if others else None


def _cotrade(v: dict, name: str) -> str:
    n, same = v["tokens"], v["same_slot_tokens"]
    if v.get("follows_target"):
        return (f"Trades the same tokens as {name}, but always after it (about {v.get('median_lag_s')} s later), never "
                f"in the same block: a copy-trader, which points away from a link.")
    if n < v.get("min_tokens", 3):
        return f"Traded {_plural(n, 'token')} within seconds of {name}; 3 or more are needed to count."
    s = f"Bought or sold the same {n} tokens within seconds of {name}"
    if same:
        s += f", {_times(same)} in the very same block"
    return s + "."


def explain_all(rep: dict, ranked: list[dict], sc: ScoringConfig | None = None, name: str | None = None) -> dict:
    sc = sc or ScoringConfig()
    ix = _Index(rep)
    name = name or short(rep["target"])
    batches = ix.batches(sc)
    raw = {c["address"]: c for c in rep["candidates"]}
    out = {}
    for s in ranked:
        a = s["address"]
        fams = raw.get(a, {}).get("families", {})
        sigs_of = lambda f: sorted({x for r in s["families"][f]["reasons"] for x in r["sigs"]})
        signals = []
        for fam, f in s["families"].items():
            if fam == "funding":
                text = _funding(fams.get("funding", []), name, ix.service)
            elif fam == "direct_transfer":
                text = _direct(fams["direct_transfer"], ix.direct.get(a), name, ix.target, sc)
            elif fam == "distribution":
                text = _distribution(batches.get(a, []), name) if batches.get(a) else None
            elif fam == "shared_sweep":
                text = " ".join(x for x in (_sweep(fams.get("shared_sweep", []), ix, name, a), _as_destination(ix, a, name)) if x)
            elif fam == "co_trading":
                text = _cotrade(fams["co_trading"], name)
            else:
                text = None
            if text:
                signals.append({"key": fam, "title": TITLE[fam], "sentence": text, "points": f["points"], "sigs": sigs_of(fam)})
        signals.sort(key=lambda x: -x["points"])
        top = next((x["key"] for x in signals if x["points"] > 0), signals[0]["key"] if signals else None)
        out[a] = {"why": WHY.get(top, ""), "signals": signals}
    return out
