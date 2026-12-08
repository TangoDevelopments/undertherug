"""Local preview of the Alerts page: no API calls, no real cache, no private files.

    .venv/bin/python scripts/alerts_preview.py [--port 8772]

Like scripts/public_preview.py (Cooker and West's saved lookups in a temp folder), plus alerts switched on: a watch
store with no Helius webhook or Telegram, a cluster for the admin built from West's report, and a few made-up
alerts (buys, a sell, a new-wallet notice) on placeholder token mints, so the page has something to show.
Sign in with the printed link, then open /alerts.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server  # noqa: E402
from undertherug.config import load_config  # noqa: E402
from undertherug.hubs import HubRegistry  # noqa: E402
from undertherug.refresh import add_to_list  # noqa: E402
from undertherug.sources import FixtureSource  # noqa: E402
from undertherug.watch import Watcher, WatchStore  # noqa: E402

ADMIN_CODE = "preview-admin-code-0001"
SAVED = (("out_cooker20.json", "Cooker"), ("out_west1.json", "West"))
MINTS = ["So1anaMemeCoinAAAAAAAAAAAAAAAAAAAAAAAAApump", "So1anaMemeCoinBBBBBBBBBBBBBBBBBBBBBBBBBBBpump",
         "So1anaMemeCoinCCCCCCCCCCCCCCCCCCCCCCCCCCCbonk"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8772)
    args = ap.parse_args()
    cfg = load_config(str(ROOT / "config.example.toml"))
    tmp = Path(tempfile.mkdtemp(prefix="utr-alerts-"))
    reports = tmp / "reports"
    reps = {}
    for f, name in SAVED:
        rep = json.loads((ROOT / f).read_text())
        reps[name] = rep
        add_to_list(reports, rep["target"], name, rep, cfg.scoring)
    (tmp / "beta.local.toml").write_text(f'[invites]\n"{ADMIN_CODE}" = {{ name = "Owner", admin = true }}\n')
    os.environ.setdefault("UTR_KOLS_DIR", str(ROOT / "kols"))
    os.chdir(tmp)
    hubs = HubRegistry.load(None)
    watcher = Watcher(WatchStore(tmp / "watch.sqlite"), hubs)
    app = BetaApp(LiveBackend(cfg, hubs, FixtureSource([], {}), None, None, int(time.time()), str(reports)),
                  Invites(tmp / "beta.local.toml"), Usage(tmp / "u.sqlite"), b"p" * 48, watch=watcher)
    app.CARDS_START_DELAY_S = 0
    app.start()
    inv = app.invites.check(ADMIN_CODE) if hasattr(app.invites, "check") else None
    owner = getattr(inv, "id", None)
    st, now = watcher.store, int(time.time())
    if owner:
        west = reps["West"]["target"]
        side = [c["address"] for c in (reps["West"].get("candidates") or [])][:8]
        cid = st.create_cluster(owner, admin=True, now=now, first=west, name=None, sells=True)
        st.add_kol(cid, west, "West", side)
        cid2 = st.create_cluster(owner, admin=True, now=now, first=reps["Cooker"]["target"], name="Cooker crew")
        st.add_kol(cid2, reps["Cooker"]["target"], "Cooker", [c["address"] for c in (reps["Cooker"].get("candidates") or [])][:5])
        for i, (mint, side_kind, n) in enumerate([(MINTS[0], "buy", 3), (MINTS[1], "buy", 2), (MINTS[2], "sell", 2)]):
            rows = [{"wallet": w, "sig": f"sig{i}{k}" + "x" * 80, "sol": 1.5 + k, "ts": now - 600 * (i + 1) + k * 20}
                    for k, w in enumerate(side[:n])]
            st.upsert_alert(cid, mint, rows, now - 600 * (i + 1), kind=side_kind,
                            mcaps={r["wallet"]: {"sol": r["sol"], "mcap": 84000 + 9000 * k} for k, r in enumerate(rows)})
        if side:
            st.add_notice(cid, side[-1], west, 4.2, "sigN" + "y" * 80, now - 4000, now - 4000)
    else:
        print("(could not resolve the admin's id: the page will show no clusters)", file=sys.stderr)
    srv = make_server(app, "127.0.0.1", args.port)
    print(f"Sign in: http://127.0.0.1:{args.port}/#code={ADMIN_CODE}   then open /alerts", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
