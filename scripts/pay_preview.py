"""Local preview of the crypto checkout with a simulated wallet: no Helius, no real money.

    .venv/bin/python scripts/pay_preview.py [--port 8770] [--delay 6]

Serves the beta app on 127.0.0.1 from the test fixtures (tests/scenario.py) with a fake chain. Any open order is
"paid" by the simulated wallet after --delay seconds (exact amount, with its reference), then the real payments code
scans, matches and credits it. Prints a sign-in link for a Rookie tester and the admin.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.scenario import build  # noqa: E402
from tests.test_payments import ATA, WALLET, FakeChain  # noqa: E402
from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server  # noqa: E402
from undertherug.config import Config  # noqa: E402
from undertherug.hubs import HubRegistry  # noqa: E402
from undertherug.payments import Payments, receipt_text  # noqa: E402
from undertherug.sources import FixtureSource  # noqa: E402

ADMIN_CODE = "preview-admin-code-0001"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--delay", type=float, default=6.0)
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="utr-pay-"))
    (tmp / "beta.local.toml").write_text(f'[invites]\n"{ADMIN_CODE}" = {{ name = "Owner", admin = true }}\n')
    src = FixtureSource(*build())
    cfg = Config()
    app = BetaApp(LiveBackend(cfg, HubRegistry.load(None), src, None, None, src.latest_ts, None),
                  Invites(tmp / "beta.local.toml"), Usage(tmp / "u.sqlite"), b"p" * 48)
    chain = FakeChain()
    pay = Payments(app.usage, chain, WALLET, sol_price=lambda: 200.0, notify=lambda what, *a: print(f"[admin bot] {what}: "
                   + ", ".join(f"{k}={v}" for k, v in (a[0] if a else {}).items() if k in ("name", "plan_name", "months", "usd", "amount", "coin", "status", "until")),
                   flush=True), receipt=lambda iid, r: print("[receipt]\n" + receipt_text(r, f"http://127.0.0.1:{args.port}"), flush=True),
                   site_url=f"http://127.0.0.1:{args.port}")
    app.start()
    app.start_payments(pay)
    _, code = app.usage.add_tester("Dana", None, time.time())

    def wallet():  # the simulated buyer: pays each open order once, after a few seconds
        paid = set()
        while True:
            time.sleep(1)
            for o in pay.store.watched(time.time() - 3600):
                if o["status"] == "open" and o["id"] not in paid and time.time() - o["created"] >= args.delay:
                    paid.add(o["id"])
                    unit = {"USDC": "usdc", "SOL": "sol"}[o["coin"]]
                    chain.pay("SIM" + o["id"], **{unit: o["amount"]}, ref=o["reference"], bt=int(time.time()))
                    print(f"[wallet] sent {o['amount']} ({o['coin']} units) for order {o['id']}", flush=True)
    threading.Thread(target=wallet, daemon=True).start()
    assert ATA  # the fake chain's USDC account
    srv = make_server(app, "127.0.0.1", args.port)
    print(f"Pay preview: http://127.0.0.1:{args.port}/#code={code}  (Rookie tester Dana)\n"
          f"Admin:       http://127.0.0.1:{args.port}/#code={ADMIN_CODE}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
