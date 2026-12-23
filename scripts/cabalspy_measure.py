"""Measure CabalSpy streams under the credit cap (undertherug.cabalfeed.CREDIT_CAP, persisted meter).

    zsh -ic '.venv/bin/python scripts/cabalspy_measure.py signal --minutes 120 --budget 2500 --out FILE.jsonl \
             --entry 3,5 --exit 1 --min-buy 1'
    zsh -ic '.venv/bin/python scripts/cabalspy_measure.py tx --minutes 10 --budget 400 --out FILE.jsonl'

Every message is written to --out with the local receive time. Stops at --minutes, at --budget credits spent in this
run, or at the global cap, whichever comes first. Reconnects (max 5) after an error.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from undertherug import cabalfeed as c  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stream", choices=["signal", "tx"])
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--budget", type=int, default=500)
    ap.add_argument("--out", required=True)
    ap.add_argument("--entry", default="3,5")
    ap.add_argument("--exit", default="1")
    ap.add_argument("--min-buy", type=float, default=0)
    a = ap.parse_args()
    meter = c.CreditMeter()
    start_spent, end, orig_cap = meter.spent, time.time() + a.minutes * 60, meter.cap
    run_cap = min(meter.cap, start_spent + a.budget)
    meter.data["cap"] = run_cap          # this run's ceiling (never above the global cap); restored at the end
    if a.stream == "signal":
        sub = c.subscribe_msg(a.min_buy, [int(x) for x in a.entry.split(",") if x], [int(x) for x in a.exit.split(",") if x])
    else:
        sub = {"op": "subscribe", "stream": "tx", "blockchain": "solana", "type": "kol", "token": "*"}
    stop = threading.Event()
    threading.Timer(max(1, end - time.time()), stop.set).start()
    out = open(a.out, "a")
    n = {"signal": 0, "other": 0}

    def write(msg, kind):
        n[kind] += 1
        out.write(json.dumps({"t": time.time(), "msg": msg}) + "\n")
        out.flush()

    def other(msg):
        # tx events are billed 1 each (run_stream already charged 1 for every non-signal message)
        write(msg, "other")

    why = ""
    for attempt in range(6):
        if stop.is_set():
            break
        why = c.run_stream(sub, meter, lambda m: write(m, "signal"), on_other=other, stop=stop)
        print(f"{time.strftime('%H:%M:%S')} stream ended: {why}", flush=True)
        if why in ("cap", "stop"):
            break
        time.sleep(5 * (attempt + 1))
    stop.set()
    meter.data["cap"] = orig_cap
    meter._save()
    print(json.dumps({"why": why, "messages": n, "spent_this_run": meter.spent - start_spent, "meter": meter.data}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
