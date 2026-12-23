"""Local preview of the runner board from a copy of runners.sqlite: no API calls (the market is a stub, nothing is
scanned), no private files. Admins see the whole board at /runners (as saved in the last snapshot) and the users'
80+ view at /runners?view=user; the tester code below sees only the users' view.

    .venv/bin/python scripts/runners_preview.py COPY_OF_runners.sqlite [--port 8773]

Use a copy: the preview never writes to it on purpose, but sqlite may touch the file.
"""
from __future__ import annotations

import argparse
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
from undertherug.runners import RunnerStore, Runners  # noqa: E402
from undertherug.sources import FixtureSource  # noqa: E402

ADMIN_CODE, USER_CODE = "preview-admin-code-0001", "preview-user-code-00001"


class NoMarket:
    def trending_page(self, page):
        return []

    def tokens(self, mints):
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("--port", type=int, default=8773)
    args = ap.parse_args()
    db = Path(args.db).resolve()
    cfg = load_config(str(ROOT / "config.example.toml"))
    tmp = Path(tempfile.mkdtemp(prefix="utr-runners-"))
    (tmp / "reports").mkdir()
    (tmp / "beta.local.toml").write_text(f'[invites]\n"{ADMIN_CODE}" = {{ name = "Owner", admin = true }}\n'
                                         f'"{USER_CODE}" = {{ name = "Tester" }}\n')
    os.chdir(tmp)
    hubs = HubRegistry.load(None)
    app = BetaApp(LiveBackend(cfg, hubs, FixtureSource([], {}), None, None, int(time.time()), str(tmp / "reports")),
                  Invites(tmp / "beta.local.toml"), Usage(tmp / "u.sqlite"), b"p" * 48)
    app.start()
    r = Runners(RunnerStore(db), NoMarket(), log=lambda m: None)
    r.board = r.store.last_snapshot()
    app.runners = r
    srv = make_server(app, "127.0.0.1", args.port)
    print(f"Admin: http://127.0.0.1:{args.port}/#code={ADMIN_CODE}   then /runners (or /runners?view=user)\n"
          f"User:  http://127.0.0.1:{args.port}/#code={USER_CODE}   then /runners", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
