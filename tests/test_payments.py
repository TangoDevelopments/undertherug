"""Crypto payments (payments.py): Solana Pay orders, on-chain matching by reference or exact amount, plan end dates,
idempotent crediting, founding testers, the admin view and bot. Offline: a fake chain instead of Helius."""
import json
import threading

import pytest

from undertherug.addresses import b58encode
from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server
from undertherug.payments import GRACE_S, QUOTE_S, USDC_MINT, Payments, fmt_amount
from undertherug.plans import MONTH_S, price_cents, was_cents
from undertherug.sources import FixtureSource
from undertherug.watch import Watcher, WatchStore

from .scenario import build
from .test_app import CODE_A, CODE_ADMIN, SECRET, Client, write_invites
from .test_signup import FakeMailer, FakeTG

WALLET = b58encode(b"\x07" * 32)      # the payment wallet
ATA = b58encode(b"\x08" * 32)         # its USDC account
PAYER = b58encode(b"\x09" * 32)
OTHER = b58encode(b"\x0a" * 32)
DAY = 86400


class FakeChain:
    def __init__(self):
        self.sigs, self.txs, self.calls = {WALLET: [], ATA: []}, {}, 0
        self.balances, self.existing = {}, {ATA}

    def signatures(self, address, limit=25):
        self.calls += 1
        return list(reversed(self.sigs.get(address, [])))[:limit]

    def transaction(self, sig):
        self.calls += 1
        return self.txs.get(sig)

    def token_accounts(self, owner, mint):
        return [ATA] if owner == WALLET and mint == USDC_MINT else []

    balances = {}          # payer -> [(token account, USDC units)]
    existing = {ATA}       # accounts that exist on-chain

    def token_balances(self, owner, mint):
        return list(self.balances.get(owner, []))

    def account_exists(self, address):
        return address in self.existing

    def latest_blockhash(self):
        return b58encode(b"\x05" * 32)

    def pay(self, sig, *, usdc=0, sol=0, ref=None, bt=0, err=None, to=WALLET):
        """A transaction that moves `usdc` units into the wallet's USDC account or `sol` lamports into the wallet."""
        keys = [PAYER, to] + ([ATA] if usdc else []) + ([ref] if ref else [])
        tok = lambda n: [{"accountIndex": 2, "mint": USDC_MINT, "owner": to, "uiTokenAmount": {"amount": str(n)}}] if usdc else []
        self.txs[sig] = {"blockTime": bt, "transaction": {"message": {"accountKeys": [{"pubkey": k} for k in keys]}},
                         "meta": {"err": err, "preBalances": [10 ** 10, 5_000] + [0] * (len(keys) - 2),
                                  "postBalances": [10 ** 10 - sol - 5000, 5_000 + sol] + [0] * (len(keys) - 2),
                                  "preTokenBalances": tok(1_000), "postTokenBalances": tok(1_000 + usdc)}}
        self.sigs[ATA if usdc else WALLET].append({"signature": sig, "blockTime": bt, "err": err})


class Browser(Client):
    def get(self, path):
        s, _, d = self.req("GET", path)
        return s, (json.loads(d) if d.startswith("{") else d)

    def post(self, path, body, origin=True):
        s, _, d = self.req("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"}, origin=origin)
        return s, json.loads(d or "{}")


@pytest.fixture
def pay(tmp_path, cfg, hubs):
    src = FixtureSource(*build())
    write_invites(tmp_path / "beta.local.toml")
    clock = [1_800_000_000.0]
    alerts = FakeTG("utr_alerts_bot")
    watcher = Watcher(WatchStore(tmp_path / "watch.sqlite"), hubs, telegram=alerts, site_url="https://example.test",
                      clock=lambda: clock[0])
    app = BetaApp(LiveBackend(cfg, hubs, src, None, None, src.latest_ts, None), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: clock[0], watch=watcher).start()
    from undertherug.admin_bot import AdminBot
    admin_tg = FakeTG("utr_admin_bot")
    bot = app.admin_bot = AdminBot(admin_tg, app.usage.path, site_url="https://example.test", clock=lambda: clock[0]).attach(app)
    owner = app.invites.check(CODE_ADMIN)
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"},
                                   "text": "/start " + bot.link_url(owner.id).split("start=")[1]}})
    chain = FakeChain()
    sol = [200.0]
    app.pay = Payments(app.usage, chain, WALLET, sol_price=lambda: sol[0], clock=lambda: clock[0],
                       notify=app.tell_admins, tell_user=app.tell_user, receipt=app.send_receipt,
                       site_url="https://example.test")
    app.mailer = FakeMailer()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def admin_msgs():
        while not bot._out.empty():
            bot._send(*bot._out.get_nowait())
        return [t for c, t in admin_tg.sent if c == 42]

    def user(name="Dana"):  # a Rookie account made on /admin, signed in
        iid, code = app.usage.add_tester(name, None, clock[0])
        b = Browser(srv.server_address[1])
        b.login(code)
        return iid, b
    yield app, chain, clock, sol, user, admin_msgs, alerts, srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def test_prices_and_prepay_discounts():
    assert price_cents("detective", 1) == 499 and price_cents("chief", 1) == 1499
    assert price_cents("detective", 3) == 1347 and price_cents("detective", 12) == 4790   # 10% / 20% off, to the cent
    assert price_cents("chief", 12) == 14390
    assert was_cents("detective", 1) == 1500 and was_cents("chief", 3) == 12150 and was_cents("rookie", 1) == 0
    for bad in (("rookie", 1), ("detective", 2), ("nope", 1)):
        with pytest.raises(ValueError):
            price_cents(*bad)
    assert fmt_amount(15_000_123, "USDC") == "15.000123" and fmt_amount(75_000_000, "SOL") == "0.075"


def test_usdc_payment_by_reference_sets_plan_once(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    iid, b = user()
    assert app.invites.by_id(iid).plan == "rookie"
    s, out = b.post("/api/pay/order/new", {"plan": "detective", "months": 1, "coin": "USDC"})
    o = out["order"]
    assert s == 200 and o["status"] == "open" and o["usd"] == 4.99 and o["coin"] == "USDC" and o["wallet"] == WALLET
    units = round(float(o["amount"]) * 1e6)
    assert 4_990_000 < units < 5_000_000                                    # the price plus a unique tail
    assert o["pay_amount"] == "4.99"                                          # QR / link / popup: the round price
    assert o["url"].startswith(f"solana:{WALLET}?amount=4.99&spl-token={USDC_MINT}&reference={o['reference']}")
    assert o["expires"] == clock[0] + QUOTE_S
    # nothing on-chain yet
    assert app.pay.scan(force=True) == [] and b.get(f"/api/pay/order?id={o['id']}")[1]["order"]["status"] == "open"
    clock[0] += 60
    chain.pay("SIG1", usdc=units, ref=o["reference"], bt=clock[0])
    done = app.pay.scan(force=True)
    assert [d["status"] for d in done] == ["paid"]
    inv = app.invites.by_id(iid)
    assert inv.plan == "detective" and inv.daily_lookups == 2 and inv.clusters == 5
    row = app.usage.tester(iid)
    assert row["plan_until"] == int(clock[0] + MONTH_S)
    st = b.get(f"/api/pay/order?id={o['id']}")[1]["order"]
    assert st["status"] == "paid" and st["signature"] == "SIG1" and st["until"] == row["plan_until"]
    msgs = admin_msgs()
    assert any("Payment" in m and "Dana" in m and "Detective, 1 month" in m and "$4.99" in m for m in msgs)
    # idempotent: a re-scan, a forgotten "seen" and the same signature again never credit twice
    assert app.pay.scan(force=True) == []
    with app.pay.store._lock, app.pay.store._db:
        app.pay.store._db.execute("DELETE FROM pay_seen")
    assert app.pay.scan(force=True) == [] and app.usage.tester(iid)["plan_until"] == row["plan_until"]
    assert not app.pay.store.settle(o["id"], "paid", "SIG1", units, PAYER, int(clock[0]))
    # the page shows it
    s, html = b.get("/plan")
    assert s == 200 and '"plan":"detective"' in html and '"until":' in html


def test_sol_by_exact_amount_and_renewal_extends(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    iid, b = user()
    o = b.post("/api/pay/order/new", {"plan": "detective", "months": 3, "coin": "SOL"})[1]["order"]
    assert o["usd"] == 13.47 and o["sol_usd"] == 200.0
    lamports = round(float(o["amount"]) * 1e9)
    assert 67_400_000 < lamports < 67_410_000                                # $13.47 at $200 = 0.06735, to 0.0001 SOL, + a tail
    chain.pay("SIG2", sol=lamports + 1, bt=clock[0] + 30)                    # one lamport off: not this order
    chain.pay("SIG3", sol=lamports, bt=clock[0] + 40)                        # typed by hand: no reference, exact amount
    done = app.pay.scan(force=True)
    assert [d["id"] for d in done] == [o["id"]]
    end = app.usage.tester(iid)["plan_until"]
    assert end == int(clock[0] + 3 * MONTH_S)
    assert any("Unmatched payment" in m for m in admin_msgs())               # the stray SIG2 reaches the admin
    # paying again adds to the end, not to today
    clock[0] += 10 * DAY
    o2 = b.post("/api/pay/order/new", {"plan": "detective", "months": 1, "coin": "USDC"})[1]["order"]
    chain.pay("SIG4", usdc=round(float(o2["amount"]) * 1e6), ref=o2["reference"], bt=clock[0] + 5)
    app.pay.scan(force=True)
    assert app.usage.tester(iid)["plan_until"] == end + MONTH_S
    # upgrading converts the days left at the two prices (Detective days are worth a third of Chief's)
    o3 = b.post("/api/pay/order/new", {"plan": "chief", "months": 1, "coin": "USDC"})[1]["order"]
    chain.pay("SIG5", usdc=round(float(o3["amount"]) * 1e6), ref=o3["reference"], bt=clock[0] + 9)
    app.pay.scan(force=True)
    left = end + MONTH_S - clock[0]
    assert app.invites.by_id(iid).plan == "chief"
    assert app.usage.tester(iid)["plan_until"] == int(clock[0] + left * 4.99 / 14.99 + MONTH_S)


def test_plan_ends_back_to_rookie_with_a_reminder(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    iid, b = user()
    with app.watch.store._lock, app.watch.store._db:
        app.watch.store._db.execute("INSERT OR REPLACE INTO telegram (owner, chat_id, linked) VALUES (?, ?, 0)", (iid, 777))
    o = b.post("/api/pay/order/new", {"plan": "chief", "months": 1, "coin": "USDC"})[1]["order"]
    chain.pay("SIG6", usdc=round(float(o["amount"]) * 1e6), ref=o["reference"], bt=clock[0])
    app.pay.scan(force=True)
    assert app.invites.by_id(iid).plan == "chief" and app.invites.by_id(iid).daily_lookups == 10
    assert any(c == 777 and "Payment received" in t for c, t in alerts.sent)
    clock[0] += MONTH_S - 2 * DAY
    assert app.pay.remind(app.usage.testers()) == 1 and app.pay.remind(app.usage.testers()) == 0   # once
    assert any(c == 777 and "ends" in t and "/plan" in t for c, t in alerts.sent)
    clock[0] += 2 * DAY + 1
    inv = app.invites.by_id(iid)
    assert inv.plan == "rookie" and inv.daily_lookups == 1 and inv.clusters == 2
    assert app.pay.remind(app.usage.testers()) == 1 and any("has ended" in t for _, t in alerts.sent)
    t = next(p for p in app.admin_data()["testers"] if p["id"] == iid)
    assert t["plan"] == "rookie" and t["paid_plan"] == "chief" and t["plan_until"] < clock[0]


def test_file_tester_falls_back_to_their_file_plan(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    a = Browser(port)
    a.login(CODE_A)                                                          # Alice: detective in beta.local.toml
    alice = app.invites.check(CODE_A)
    o = a.post("/api/pay/order/new", {"plan": "chief", "months": 1, "coin": "USDC"})[1]["order"]
    chain.pay("SIG7", usdc=round(float(o["amount"]) * 1e6), ref=o["reference"], bt=clock[0])
    app.pay.scan(force=True)
    assert app.invites.by_id(alice.id).plan == "chief"
    clock[0] += MONTH_S + 1
    assert app.invites.by_id(alice.id).plan == "detective"


def test_underpaid_late_and_failed_are_not_credited(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    iid, b = user()
    o = b.post("/api/pay/order/new", {"plan": "detective", "months": 1, "coin": "USDC"})[1]["order"]
    units = round(float(o["amount"]) * 1e6)
    chain.pay("FAIL", usdc=units, ref=o["reference"], bt=clock[0], err={"InstructionError": [0, "x"]})
    assert app.pay.scan(force=True) == []                                    # a failed transaction is nothing
    chain.pay("SHORT", usdc=units - 2_000_000, ref=o["reference"], bt=clock[0] + 5)
    done = app.pay.scan(force=True)
    assert [d["status"] for d in done] == ["short"] and app.invites.by_id(iid).plan == "rookie"
    assert any("needs a look" in m and "underpaid" in m for m in admin_msgs())
    # the admin checks the wallet and credits it by hand
    owner = Browser(port)
    owner.login(CODE_ADMIN)
    d = owner.get("/api/admin")[1]["payments"]
    assert d["on"] and d["recent"][0]["status"] == "short" and d["recent"][0]["note"].startswith("received 2.")
    assert b.post("/api/admin/payments/credit", {"id": o["id"]})[0] == 404     # not for testers
    s, out = owner.post("/api/admin/payments/credit", {"id": o["id"]})
    assert s == 200 and app.invites.by_id(iid).plan == "detective"
    assert owner.post("/api/admin/payments/credit", {"id": o["id"]})[0] == 409  # once
    assert any("credited by hand" in m for m in admin_msgs())
    # late: paid well after the quote ran out
    iid2, b2 = user("Eve")
    o2 = b2.post("/api/pay/order/new", {"plan": "detective", "months": 1, "coin": "USDC"})[1]["order"]
    clock[0] += QUOTE_S + GRACE_S + 60
    chain.pay("LATE", usdc=round(float(o2["amount"]) * 1e6), ref=o2["reference"], bt=clock[0])
    assert [d["status"] for d in app.pay.scan(force=True)] == ["late"] and app.invites.by_id(iid2).plan == "rookie"
    # inside the grace period it still counts
    iid3, b3 = user("Finn")
    o3 = b3.post("/api/pay/order/new", {"plan": "detective", "months": 1, "coin": "USDC"})[1]["order"]
    clock[0] += QUOTE_S + 60
    chain.pay("GRACE", usdc=round(float(o3["amount"]) * 1e6), ref=o3["reference"], bt=clock[0])
    assert [d["status"] for d in app.pay.scan(force=True)] == ["paid"]
    assert b3.get(f"/api/pay/order?id={o3['id']}")[1]["order"]["status"] == "paid"


def test_orders_are_private_and_checked(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    iid, b = user()
    _, eve = user("Eve")
    anon = Browser(port)
    assert anon.post("/api/pay/order/new", {"plan": "detective"})[0] == 401
    assert b.post("/api/pay/order/new", {"plan": "detective"}, origin=False)[0] == 403
    assert b.post("/api/pay/order/new", {"plan": "rookie"}) == (400, {"error": "Pick Detective or Chief."})
    assert b.post("/api/pay/order/new", {"plan": "chief", "months": 2})[1]["error"] == "Pay for 1, 3 or 12 months."
    assert b.post("/api/pay/order/new", {"plan": "chief", "coin": "BTC"})[1]["error"] == "Pay with USDC or SOL."
    sol[0] = 0
    assert b.post("/api/pay/order/new", {"plan": "chief", "coin": "SOL"})[0] == 503
    o = b.post("/api/pay/order/new", {"plan": "chief"})[1]["order"]
    assert eve.get(f"/api/pay/order?id={o['id']}")[0] == 404
    assert eve.post("/api/pay/order/cancel", {"id": o["id"]})[0] == 404
    # a new order replaces the open one; the old one still counts if it gets paid after all
    o2 = b.post("/api/pay/order/new", {"plan": "detective"})[1]["order"]
    assert b.get(f"/api/pay/order?id={o['id']}")[1]["order"]["status"] == "cancelled"
    assert o2["amount"] != o["amount"] and o2["reference"] != o["reference"]
    chain.pay("OLD", usdc=round(float(o["amount"]) * 1e6), ref=o["reference"], bt=clock[0] + 3)
    assert [d["id"] for d in app.pay.scan(force=True)] == [o["id"]] and app.invites.by_id(iid).plan == "chief"
    assert b.post("/api/pay/order/cancel", {"id": o2["id"]}) == (200, {"ok": True})
    owner = Browser(port)
    owner.login(CODE_ADMIN)
    assert owner.post("/api/pay/order/new", {"plan": "chief"})[1]["error"] == "Admins don't need a plan."


def test_founding_tester_and_admin_plan_edits(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    iid, b = user()
    owner = Browser(port)
    owner.login(CODE_ADMIN)
    assert b.post("/api/admin/testers/founding", {"id": iid, "on": True})[0] == 404
    s, out = owner.post("/api/admin/testers/founding", {"id": iid, "on": True})
    assert s == 200 and out["until"] == int(clock[0] + 90 * DAY)
    assert app.invites.by_id(iid).plan == "detective"
    assert owner.post("/api/admin/testers/founding", {"id": iid, "on": True})[1]["until"] is None   # given once
    t = next(p for p in owner.get("/api/admin")[1]["testers"] if p["id"] == iid)
    assert t["founding"] and t["plan_until"] == out["until"]
    # no special price after the free months: the list price, like everyone (owner, 2026-12-03)
    o = b.post("/api/pay/order/new", {"plan": "detective", "months": 1})[1]["order"]
    assert o["usd"] == 4.99
    assert b.post("/api/pay/order/new", {"plan": "chief", "months": 1})[1]["order"]["usd"] == 14.99
    s, html = b.get("/plan")
    assert '"founding":true' in html and '"detective":{"1":499,"3":1347,"12":4790}' in html
    # an admin setting a plan by hand: no end date
    assert owner.post("/api/admin/testers/update", {"id": iid, "plan": "chief"})[0] == 200
    assert app.usage.tester(iid)["plan_until"] is None
    clock[0] += 400 * DAY
    assert app.invites.by_id(iid).plan == "chief"


def test_payments_off(tmp_path, cfg, hubs):
    src = FixtureSource(*build())
    write_invites(tmp_path / "beta.local.toml")
    app = BetaApp(LiveBackend(cfg, hubs, src, None, None, src.latest_ts, None), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        b = Browser(srv.server_address[1])
        s, html = b.get("/")
        assert "Paid plans start after the beta" in html
        b.login(CODE_A)
        s, html = b.get("/plan")
        assert s == 200 and '"pay":{"on":false}' in html and 'href="/plan"' in html
        assert b.post("/api/pay/order/new", {"plan": "chief"})[0] == 404
        assert b.get("/api/pay/order?id=x")[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_scan_paces_itself(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    assert app.pay.scan() == [] and chain.calls == 0                         # no orders: no RPC at all
    iid, b = user()
    b.post("/api/pay/order/new", {"plan": "detective"})
    app.pay.scan()
    n = chain.calls
    app.pay.scan()
    assert chain.calls == n                                                  # FAST_S apart
    clock[0] += 5
    app.pay.scan()
    assert chain.calls > n
    clock[0] += QUOTE_S + GRACE_S + 10                                       # only an old order: every 2 minutes
    app.pay.scan()
    n = chain.calls
    clock[0] += 30
    app.pay.scan()
    assert chain.calls == n
    clock[0] += 120
    app.pay.scan()
    assert chain.calls > n
    clock[0] += DAY                                                          # a day later: nothing watched
    n = chain.calls
    app.pay.scan()
    assert chain.calls == n


def _paid(app, chain, clock, b, plan="detective", months=1, coin="USDC", sig="RCPT"):
    o = b.post("/api/pay/order/new", {"plan": plan, "months": months, "coin": coin})[1]["order"]
    unit = 1e6 if coin == "USDC" else 1e9
    chain.pay(sig, **{coin.lower(): round(float(o["amount"]) * unit)}, ref=o["reference"], bt=clock[0] + 5)
    assert [d["status"] for d in app.pay.scan(force=True)] == ["paid"]
    return o


def test_receipts_by_email_and_telegram(pay):
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    # an email sign-up gets the receipt by email (text + HTML)
    iid, b = user("Gail")
    with app.usage._lock, app.usage._db:
        app.usage._db.execute("UPDATE tester SET email='gail@example.test', source='email' WHERE id=?", (iid,))
    o = _paid(app, chain, clock, b, months=3, coin="SOL", sig="RCPT1")
    to, subject, text = app.mailer.sent[-1]
    assert to == "gail@example.test" and subject == "UnderTheRug receipt: Detective, 3 months"
    for want in (f"Receipt: {o['id']}", "Plan: Detective, 3 months", "Price: $13.47 (10% off for 3 months)",
                 f"Paid: {o['amount']} SOL (SOL at $200.00)", "Transaction: RCPT1", "https://solscan.io/tx/RCPT1",
                 "Plan ends", "https://example.test/plan", "nothing is charged again"):
        assert want in text, want
    assert "<table" in app.mailer.html and "RCPT1" in app.mailer.html and "<script" not in app.mailer.html
    # a Telegram sign-up gets it from the alerts bot (they pressed Start there to sign up)
    iid2, b2 = user("Hal")
    with app.usage._lock, app.usage._db:
        app.usage._db.execute("UPDATE tester SET tg_user=9001, source='telegram' WHERE id=?", (iid2,))
    n_mail = len(app.mailer.sent)
    _paid(app, chain, clock, b2, plan="chief", sig="RCPT2")
    assert any(c == 9001 and t.startswith("Payment received, thank you, Hal!") and "Plan: Chief, 1 month" in t
               for c, t in alerts.sent)
    assert len(app.mailer.sent) == n_mail
    # an admin credit sends one too
    iid3, b3 = user("Ivy")
    with app.usage._lock, app.usage._db:
        app.usage._db.execute("UPDATE tester SET email='ivy@example.test' WHERE id=?", (iid3,))
    o3 = b3.post("/api/pay/order/new", {"plan": "detective"})[1]["order"]
    app.pay.credit(o3["id"])
    assert app.mailer.sent[-1][0] == "ivy@example.test" and "credited by UnderTheRug" in app.mailer.sent[-1][2]
    # nowhere to send it: the admin hears, the payment still stands
    iid4, b4 = user("Jo")
    app.mailer.down = True
    with app.usage._lock, app.usage._db:
        app.usage._db.execute("UPDATE tester SET email='jo@example.test' WHERE id=?", (iid4,))
    _paid(app, chain, clock, b4, sig="RCPT4")
    assert app.invites.by_id(iid4).plan == "detective"
    assert any("No receipt sent" in m and "Jo" in m for m in admin_msgs())


def _decode(tx_b64):
    """Our own minimal reader of a legacy transaction: (keys, header, blockhash, [(program, [accounts], data)])."""
    import base64
    from undertherug.addresses import b58encode as enc
    b = base64.b64decode(tx_b64)

    def cu16(i):
        n = shift = 0
        while True:
            x = b[i]
            i += 1
            n |= (x & 0x7F) << shift
            shift += 7
            if not x & 0x80:
                return n, i
    nsig, i = cu16(0)
    assert nsig == 1 and b[i:i + 64] == bytes(64)
    i += 64
    header = tuple(b[i:i + 3])
    i += 3
    nk, i = cu16(i)
    keys = [enc(b[i + 32 * k:i + 32 * k + 32]) for k in range(nk)]
    i += 32 * nk
    bh = enc(b[i:i + 32])
    i += 32
    ni, i = cu16(i)
    ins = []
    for _ in range(ni):
        prog = keys[b[i]]
        i += 1
        na, i = cu16(i)
        accts = [keys[x] for x in b[i:i + na]]
        i += na
        nd, i = cu16(i)
        ins.append((prog, accts, b[i:i + nd]))
        i += nd
    assert i == len(b)
    return keys, header, bh, ins


def test_wallet_popup_transactions(pay):
    from undertherug.payments import ATA_PROGRAM, SYSTEM_PROGRAM, TOKEN_PROGRAM, ata, on_curve
    from undertherug.addresses import b58decode
    app, chain, clock, sol, user, admin_msgs, alerts, port = pay
    iid, b = user()
    _, eve = user("Eve")
    # SOL: a system transfer of the round price, the reference riding along read-only
    o = b.post("/api/pay/order/new", {"plan": "detective", "coin": "SOL"})[1]["order"]
    assert o["pay_amount"] == "0.025" and o["amount"].startswith("0.0250")
    s, out = b.post("/api/pay/order/tx", {"id": o["id"], "payer": PAYER})
    assert s == 200 and out["amount"] == "0.025" and out["coin"] == "SOL"
    keys, header, bh, ins = _decode(out["tx"])
    assert keys[0] == PAYER and header == (1, 0, 2) and bh == b58encode(b"\x05" * 32)
    assert keys[1] == WALLET and set(keys[2:]) == {o["reference"], SYSTEM_PROGRAM}        # writable first, then read-only
    (prog, accts, data), = ins
    assert prog == SYSTEM_PROGRAM and accts == [PAYER, WALLET, o["reference"]]
    assert data == (2).to_bytes(4, "little") + (25_000_000).to_bytes(8, "little")
    # the round price with the reference is a full payment
    chain.pay("POP1", sol=25_000_000, ref=o["reference"], bt=clock[0] + 3)
    assert [d["status"] for d in app.pay.scan(force=True)] == ["paid"]
    # USDC: from the payer's fullest USDC account to the payment wallet's own; its account created if missing
    o2 = b.post("/api/pay/order/new", {"plan": "chief", "coin": "USDC"})[1]["order"]
    src_small, src_big = b58encode(b"\x21" * 32), b58encode(b"\x22" * 32)
    chain.balances[PAYER] = [(src_small, 1_000_000), (src_big, 50_000_000)]
    dest = ata(WALLET)
    assert not on_curve(b58decode(dest)) and dest == ata(WALLET) and dest != ata(PAYER)
    s, out = b.post("/api/pay/order/tx", {"id": o2["id"], "payer": PAYER})
    keys, header, bh, ins = _decode(out["tx"])
    assert [p for p, _, _ in ins] == [ATA_PROGRAM, TOKEN_PROGRAM]                           # create, then transfer
    assert ins[0][1] == [PAYER, dest, WALLET, USDC_MINT, SYSTEM_PROGRAM, TOKEN_PROGRAM] and ins[0][2] == bytes([1])
    assert ins[1][1] == [src_big, USDC_MINT, dest, PAYER, o2["reference"]]
    assert ins[1][2] == bytes([12]) + (14_990_000).to_bytes(8, "little") + bytes([6])
    chain.existing.add(dest)
    keys, _, _, ins = _decode(b.post("/api/pay/order/tx", {"id": o2["id"], "payer": PAYER})[1]["tx"])
    assert [p for p, _, _ in ins] == [TOKEN_PROGRAM]
    # the payment wallet's own USDC account is watched even before it exists
    assert dest in app.pay._usdc_accounts(clock[0])
    # not enough USDC, someone else's order, the payment wallet itself, a closed order
    chain.balances[PAYER] = [(src_small, 1_000_000)]
    assert b.post("/api/pay/order/tx", {"id": o2["id"], "payer": PAYER}) == (400, {"error": "This wallet doesn't hold 14.99 USDC on Solana."})
    assert eve.post("/api/pay/order/tx", {"id": o2["id"], "payer": PAYER})[0] == 404
    assert b.post("/api/pay/order/tx", {"id": o2["id"], "payer": WALLET})[0] == 400
    assert b.post("/api/pay/order/tx", {"id": o["id"], "payer": PAYER})[0] == 409
    # without the reference, only the exact odd-cents amount names an order: a round $14.99 alone is unmatched
    chain.pay("ROUND", usdc=14_990_000, bt=clock[0] + 4)
    assert app.pay.scan(force=True) == [] and any("Unmatched payment" in m for m in admin_msgs())
