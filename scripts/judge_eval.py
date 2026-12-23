"""Offline eval of the AI judge (CLAUDE.md "AI judge"): possible band only, owner-labelled wallets, several models.

  .venv/bin/python scripts/judge_eval.py build            # writes validation/judge_eval/set.local.json (no API calls)
  .venv/bin/python scripts/judge_eval.py run MODEL...     # needs the `anthropic` SDK and ANTHROPIC_API_KEY
  .venv/bin/python scripts/judge_eval.py probe MODEL...   # unlabelled possible wallets -> probe_MODEL.local.json

Only West, Cooker and the 7zyo case go in: NEVER the owner's own lookups (out_fomo4, out5).
The judge sees the evidence packet only (no labels, no names); it may move a wallet one band at most and must cite
packet signatures (schemas/verdict.schema.json). Scored: does judge-adjusted banding beat the script's?
"""
from __future__ import annotations

import collections
import json
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from undertherug.config import load_config  # noqa: E402
from undertherug.score import score_report  # noqa: E402

FILES = ["out_cooker20.json", "out_west1.json", "out_7zyo.json"]   # never out_fomo4.json / out5.json
NEVER = {"out_fomo4.json", "out5.json"}
OUT = ROOT / "validation/judge_eval"
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}

from undertherug.judge import SYSTEM  # noqa: E402 - one prompt for the eval and the live judge

VERDICT = json.loads((ROOT / "schemas/verdict.schema.json").read_text())


def _api_schema(x):
    """Structured outputs take no numeric / length / array-size constraints: drop them (clamped here instead)."""
    if isinstance(x, dict):
        return {k: _api_schema(v) for k, v in x.items()
                if k not in ("minimum", "maximum", "maxItems", "minItems", "$schema", "$id", "title", "description")}
    return [_api_schema(v) for v in x] if isinstance(x, list) else x


API_SCHEMA = _api_schema(VERDICT)


def truth() -> dict:
    lab = json.loads((ROOT / "validation/labels.local.json").read_text())["labels"]
    t = collections.defaultdict(dict)
    for tgt, m in lab.items():
        for a, v in m.items():
            t[tgt][a] = v["label"]
    for c in tomllib.loads((ROOT / "validation/known_links.local.toml").read_text())["case"]:
        for a in c["linked"]:
            t[c["target"]][a] = "linked"
        for a in c.get("not_linked", []):
            t[c["target"]][a] = "not_linked"
    return t


def build() -> list[dict]:
    cfg = load_config(ROOT / "config.local.toml")
    tr = truth()
    rows = []
    for f in FILES:
        assert f not in NEVER
        rep = json.loads((ROOT / f).read_text())
        for s in score_report(rep, cfg.scoring):
            lab = tr[rep["target"]].get(s["address"])
            if s["band"] == "possible" and lab in ("linked", "not_linked"):
                rows.append({"file": f, "address": s["address"], "label": lab, "score": s["score"],
                             "packet": s["packet"]})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "set.local.json").write_text(json.dumps(rows, indent=1))
    n_chars = sum(len(json.dumps(r["packet"])) for r in rows)
    print(f"{len(rows)} wallets ({collections.Counter(r['label'] for r in rows)}), ~{n_chars // 4:,} packet tokens")
    for m, (pi, po) in PRICES.items():  # + ~700 system tokens and ~600 output tokens (incl. thinking) per wallet
        est = (n_chars / 4 + 700 * len(rows)) * pi / 1e6 + 1500 * len(rows) * po / 1e6
        print(f"  {m}: ~${est:.2f}")
    return rows


def build_probe() -> list[dict]:
    """Unlabelled possible-band wallets of the same files: judged so the owner only reviews the ones a model moves."""
    cfg = load_config(ROOT / "config.local.toml")
    tr = truth()
    rows = []
    for f in FILES:
        assert f not in NEVER
        rep = json.loads((ROOT / f).read_text())
        for s in score_report(rep, cfg.scoring):
            if s["band"] == "possible" and s["address"] not in tr[rep["target"]]:
                rows.append({"file": f, "address": s["address"], "label": None, "score": s["score"],
                             "packet": s["packet"]})
    (OUT / "probe.local.json").write_text(json.dumps(rows, indent=1))
    print(f"{len(rows)} unlabelled possible-band wallets")
    return rows


def run(models: list[str], set_name: str = "set") -> None:
    import anthropic
    client = anthropic.Anthropic()
    rows = json.loads((OUT / f"{set_name}.local.json").read_text())
    for model in models:
        res, cost = [], 0.0
        for r in rows:
            pk = r["packet"]
            sigs = {l["sig"] for l in pk["links"]} | {l.get("target_sig") for l in pk["links"]}
            t0 = time.time()
            msg = client.messages.create(
                model=model, max_tokens=4000, system=SYSTEM,
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": API_SCHEMA}},
                messages=[{"role": "user", "content": "Evidence packet:\n" + json.dumps(pk)}])
            if msg.stop_reason == "refusal":
                res.append({"address": r["address"], "error": "refusal"})
                continue
            v = json.loads(next(b.text for b in msg.content if b.type == "text"))
            v["confidence"] = max(0.0, min(1.0, float(v["confidence"])))
            bad = [x for x in v["cited_signatures"] if x not in sigs]
            pi, po = PRICES[model]
            cost += msg.usage.input_tokens * pi / 1e6 + msg.usage.output_tokens * po / 1e6
            adj = max(-20, min(20, v["adjustment"])) if not bad else 0   # invalid citation: verdict rejected
            res.append({"address": r["address"], "label": r["label"], "score": r["score"], "verdict": v,
                        "rejected": bool(bad), "adjusted": r["score"] + adj, "s": round(time.time() - t0, 1)})
        if set_name != "set":
            (OUT / f"{set_name}_{model}.local.json").write_text(json.dumps(res, indent=1))
            print(f"{model}: ${cost:.2f}, {len(res)} judged")
            continue
        (OUT / f"run_{model}.local.json").write_text(json.dumps(res, indent=1))
        report(model, res, cost)


def report(model: str, res: list[dict], cost: float) -> None:
    ok = [x for x in res if "verdict" in x]
    # one band at most: possible -> likely (>= 60) or weak (< 25)
    up = [x for x in ok if x["adjusted"] >= 60]
    down = [x for x in ok if x["adjusted"] < 25]
    keep = [x for x in ok if 25 <= x["adjusted"] < 60]
    f = lambda xs: f"{sum(x['label'] == 'linked' for x in xs)}/{len(xs)} linked"
    print(f"{model}: ${cost:.2f}, {len(ok)}/{len(res)} answered, {sum(x['rejected'] for x in ok)} rejected citations")
    print(f"  up to strong: {f(up)} | stays possible: {f(keep)} | down to weak: {f(down)}")
    for x in ok:
        if (x["label"] == "not_linked") or x in up or x in down:
            print(f"   {x['label']:10s} {x['address'][:6]} {x['score']} -> {x['adjusted']} "
                  f"{x['verdict']['link_strength']} {x['verdict']['wallet_class']}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["build"]:
        build()
    elif sys.argv[1:2] == ["run"]:
        run(sys.argv[2:] or list(PRICES))
    elif sys.argv[1:2] == ["probe"]:   # judge unlabelled possible wallets, for owner review of the moved ones
        build_probe()
        run(sys.argv[2:] or ["claude-haiku-5-5"], "probe")
