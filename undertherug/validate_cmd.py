"""`utr validate TRUTH FILE...`: score saved lookups and compare with owner ground truth.

TRUTH is a TOML file of [[case]] tables: target, linked = [...], not_linked = [...].
A linked wallet found as a service account (deposit address) counts as found: those are reported
separately by design, not ranked. Labels saved with `utr label` (labels.local.json next to the truth file, or
--labels) are merged in and win over the TOML for the wallets they cover.

The last lines give precision by band: of the labelled wallets the tool put in each band, how many are linked.
That is the baseline any scoring change or AI judge has to beat.
"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

from .config import ScoringConfig
from .score import score_report, short


def default_labels_path(truth_path: str) -> Path:
    return Path(truth_path).parent / "labels.local.json"


def validate_files(truth_path: str, files: list[str], sc: ScoringConfig | None = None,
                   labels_path: str | Path | None = None) -> tuple[str, dict]:
    from .labels import LabelStore, merge_case
    with open(truth_path, "rb") as f:
        cases = {c["target"]: c for c in tomllib.load(f).get("case", [])}
    lp = Path(labels_path) if labels_path else default_labels_path(truth_path)
    labels = LabelStore(lp).load() if lp.is_file() else {}
    for t, per in labels.items():
        cases[t] = merge_case(cases.get(t), per)
    by_band: dict[str, dict[str, int]] = {b: {"linked": 0, "not_linked": 0} for b in ("likely", "possible", "weak")}
    out: list[str] = []
    if labels:
        out.append(f"labels: {sum(len(v) for v in labels.values())} from {lp}")
    tally = {"linked": 0, "linked_likely_or_possible": 0, "linked_service_account": 0, "linked_missed": 0,
             "not_linked": 0, "false_positive": 0}
    for path in files:
        rep = json.load(open(path))
        if "candidates" not in rep:
            raise ValueError(f"{path}: not a `utr links --json` output")
        case = cases.get(rep["target"])
        out.append(f"{path}: target {short(rep['target'])}")
        if case is None:
            out.append("  (no ground-truth case for this target)")
            continue
        ranked = {s["address"]: s for s in score_report(rep, sc)}
        service = {x["address"] for x in rep.get("service_accounts", [])}
        for a in case.get("linked", []):
            tally["linked"] += 1
            s = ranked.get(a)
            if s:
                by_band[s["band"]]["linked"] += 1
            if s and s["band"] in ("likely", "possible"):
                tally["linked_likely_or_possible"] += 1
                verdict = f"OK    #{s['rank']} {s['band']} {s['score']:g}"
            elif a in service:
                tally["linked_service_account"] += 1
                verdict = "OK    service account (deposit address)"
            elif s:
                tally["linked_missed"] += 1
                verdict = f"LOW   #{s['rank']} weak {s['score']:g}"
            else:
                tally["linked_missed"] += 1
                verdict = "MISS  not found"
            out.append(f"  linked      {short(a)}  {verdict}")
        for a in case.get("not_linked", []):
            tally["not_linked"] += 1
            s = ranked.get(a)
            if s:
                by_band[s["band"]]["not_linked"] += 1
            if s and s["band"] in ("likely", "possible"):
                tally["false_positive"] += 1
                verdict = f"FALSE POSITIVE  #{s['rank']} {s['band']} {s['score']:g}"
            else:
                verdict = f"OK    {'#' + str(s['rank']) + ' weak ' + format(s['score'], 'g') if s else 'not a candidate'}"
            out.append(f"  not linked  {short(a)}  {verdict}")
    out.append("")
    out.append("summary: " + ", ".join(f"{k}={v}" for k, v in tally.items()))
    out.append("precision by band (labelled wallets the tool ranked there):")
    for b, c in by_band.items():
        n = c["linked"] + c["not_linked"]
        out.append(f"  {b:<9}{c['linked']}/{n} linked" + (f" ({100 * c['linked'] / n:.0f}%)" if n else ""))
    tally["by_band"] = by_band
    return "\n".join(out), tally
