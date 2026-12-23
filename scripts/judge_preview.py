"""Local preview of AI judge verdicts on a results page, from verdicts already saved by judge_eval.py (no model calls).

  .venv/bin/python scripts/judge_preview.py out_west1.json [MODEL] [--port 8767]

Reads validation/judge_eval/{run,probe}_MODEL.local.json, stores those verdicts under the packets' hashes in a temp
store, and serves the lookup with them applied (the `utr view` page). Local only.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from undertherug.config import load_config  # noqa: E402
from undertherug.judge import Judge, JudgeStore, check_verdict, packet_hash  # noqa: E402
from undertherug.view import build_view, serve  # noqa: E402


def main(argv: list[str]) -> int:
    port = int(argv[argv.index("--port") + 1]) if "--port" in argv else 8767
    args = [a for i, a in enumerate(argv) if a != "--port" and (i == 0 or argv[i - 1] != "--port")]
    file, model = args[0], (args[1] if len(args) > 1 else "claude-haiku-5-5")
    if Path(file).name in ("out_fomo4.json", "out5.json"):
        print("not the owner's own lookups", file=sys.stderr)
        return 1
    cfg = load_config(ROOT / "config.local.toml")
    ev = ROOT / "validation/judge_eval"
    packets = {r["address"]: r["packet"] for n in ("set", "probe")
               if (ev / f"{n}.local.json").exists() for r in json.loads((ev / f"{n}.local.json").read_text())}
    store = JudgeStore(Path(tempfile.mkdtemp()) / "judge.sqlite")
    rep = json.loads(Path(file).read_text())
    for n in ("run", "probe"):
        f = ev / f"{n}_{model}.local.json"
        for x in json.loads(f.read_text()) if f.exists() else []:
            p = packets.get(x["address"])
            if p and "verdict" in x and p["target"] == rep["target"]:
                store.put(packet_hash(p, model), rep["target"], x["address"], model, check_verdict(x["verdict"], p), {}, 0)

    def no_calls(*_):
        raise OSError("preview: no model calls")

    judge = Judge(store, model, "", call=no_calls)
    data = build_view(rep, cfg.scoring, judge=judge)
    print(f"{sum(1 for s in data['ranked'] if s.get('judge'))} wallets with a verdict", file=sys.stderr)
    return serve(data, port=port)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
