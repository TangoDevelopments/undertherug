"""Compare lookup settings offline by replaying saved lookups from the history cache (no API calls).

    .venv/bin/python scripts/replay_grid.py validation/known_links.local.toml out_cooker20.json out_west1.json \
        --grid '{"defaults": {}, "cotrade 150": {"cotrade": {"max_calls": 150}}}'

Each saved `utr links --json` file gives a target and the time it ran; the lookup is rebuilt from
`.utr_cache.sqlite` (read only) as if cold, with each grid entry's config overrides on top of --config.
Per target: calls (by phase), known links found (possible or better, or as a service account), how many
reach likely, known non-links above weak, and the likely / possible counts. See `sources/replay.py` for
what replay can't reproduce: compare settings with each other, and confirm a winner with one live run.
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from undertherug.config import load_config  # noqa: E402
from undertherug.hubs import HubRegistry  # noqa: E402
from undertherug.links import build_link_report  # noqa: E402
from undertherug.score import score_report  # noqa: E402
from undertherug.sources.replay import ReplaySource  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("truth")
    p.add_argument("files", nargs="+", help="saved `utr links --json` lookups (target + run time)")
    p.add_argument("--grid", default='{"current": {}}', help='JSON {label: {section: {key: value}}}')
    p.add_argument("--config", default="config.local.toml")
    p.add_argument("--cache", default=".utr_cache.sqlite")
    a = p.parse_args()
    truth = {c["target"]: c for c in tomllib.load(open(a.truth, "rb")).get("case", [])}
    runs = []
    for f in a.files:
        rep = json.load(open(f))
        runs.append((Path(f).stem, rep["target"], rep["funding"]["params"]["now_ts"]))
    src = ReplaySource.from_cache(a.cache)
    hubs = HubRegistry.load()
    base = load_config(a.config if Path(a.config).exists() else None)
    for label, over in json.loads(a.grid).items():
        cfg = base.with_overrides(**over) if over else base
        print(label)
        for name, target, now in runs:
            rep = build_link_report(src, target, cfg, hubs, now_ts=now, solscan=src, cache=None).to_dict()
            rk = {s["address"]: s for s in score_report(rep, cfg.scoring)}
            case = truth.get(target, {})
            linked = case.get("linked", [])
            svc = {x["address"] for x in rep.get("service_accounts", [])}
            found = sum(1 for x in linked if (x in rk and rk[x]["band"] != "weak") or x in svc)
            likely = sum(1 for x in linked if x in rk and rk[x]["band"] == "likely")
            fp = sum(1 for x in case.get("not_linked", []) if x in rk and rk[x]["band"] != "weak")
            bands = [sum(1 for s in rk.values() if s["band"] == b) for b in ("likely", "possible")]
            ph = rep["api_calls_by_phase"]
            print(f"  {name:<18} {rep['api_calls']:>4} calls (funding {ph['funding']}, direct {ph['direct']}, "
                  f"sweeps {ph['sweeps']}, co-trading {ph['co_trading']}, activity {ph['activity']})  "
                  f"found {found}/{len(linked)}, {likely} likely, {fp} non-links above weak  "
                  f"[likely {bands[0]}, possible {bands[1]}]", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
