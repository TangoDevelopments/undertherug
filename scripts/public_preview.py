"""Local preview of public reports and share cards: no API calls, no real cache, no private files.

    .venv/bin/python scripts/public_preview.py [--port 8771]

Serves the beta app on 127.0.0.1 from a temp folder holding saved lookups of two public KOLs (Cooker and West, from
out_cooker20.json and out_west1.json) and the CabalSpy names/pictures in kols/. The app runs with the temp folder as
its working directory, so the owner's validation files aren't read as "private" here (on the server they don't
exist; public_exclude.local.txt plays that part). Open a report signed out, or sign in with the printed links.
Never point this at out_fomo4.json or out5.json: those are the owner's own wallets.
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

ADMIN_CODE = "preview-admin-code-0001"
SAVED = (("out_cooker20.json", "Cooker"), ("out_west1.json", "West"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8771)
    args = ap.parse_args()
    cfg = load_config(str(ROOT / "config.example.toml"))
    tmp = Path(tempfile.mkdtemp(prefix="utr-public-"))
    reports = tmp / "reports"
    for f, name in SAVED:
        rep = json.loads((ROOT / f).read_text())
        add_to_list(reports, rep["target"], name, rep, cfg.scoring)
    (tmp / "beta.local.toml").write_text(f'[invites]\n"{ADMIN_CODE}" = {{ name = "Owner", admin = true }}\n')
    os.environ.setdefault("UTR_KOLS_DIR", str(ROOT / "kols"))
    os.chdir(tmp)                                    # exclusions() reads private files from the working directory
    src = FixtureSource([], {})
    app = BetaApp(LiveBackend(cfg, HubRegistry.load(None), src, None, None, int(time.time()), str(reports)),
                  Invites(tmp / "beta.local.toml"), Usage(tmp / "u.sqlite"), b"p" * 48)
    app.CARDS_START_DELAY_S = 0
    app.start()
    _, code = app.usage.add_tester("Dana", None, time.time())
    srv = make_server(app, "127.0.0.1", args.port)
    base = f"http://127.0.0.1:{args.port}"
    print("Public reports (signed out):\n" + "\n".join(f"  {base}/w/{json.loads((ROOT / f).read_text())['target']}  ({n})"
                                                       for f, n in SAVED) +
          f"\nSign in: {base}/#code={code}  (Rookie tester Dana)\nAdmin:   {base}/#code={ADMIN_CODE}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
