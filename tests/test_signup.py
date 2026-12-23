"""Open sign-up (signup.py): Telegram via the alerts bot, one-time email codes, per-IP and daily caps, the admin
funnel and bot. Offline: a real HTTP server on a free port, fake Telegram and a fake mailer."""
import json
import re
import threading

import pytest

from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server
from undertherug.sources import FixtureSource
from undertherug.watch import Watcher, WatchStore

from .scenario import build
from .test_app import CODE_A, CODE_ADMIN, SECRET, Client, write_invites

DAY = 86400


class FakeTG:
    def __init__(self, username):
        self.username, self.sent = username, []

    def send(self, chat, text, buttons=(), html=False):
        self.sent.append((chat, text))


class FakeMailer:
    def __init__(self):
        self.sent, self.down = [], False

    def send(self, to, subject, text, html=None):
        if self.down:
            raise OSError("smtp down")
        self.sent.append((to, subject, text))
        self.html = html

    def link_for(self, to):
        return re.search(r"#mail=([A-Za-z0-9_-]+)", next(t for a, _, t in reversed(self.sent) if a == to)).group(1)

    def code_for(self, to):
        return re.search(r"\b(\d{6})\b", next(t for a, _, t in reversed(self.sent) if a == to)).group(1)


class IPClient(Client):
    """A browser at a given IP (the app trusts CF-Connecting-IP behind the proxy)."""

    def __init__(self, port, ip):
        super().__init__(port)
        self.ip = ip

    def req(self, method, path, body=None, headers=None, origin=True):
        return super().req(method, path, body, dict(headers or {}, **{"CF-Connecting-IP": self.ip}), origin)

    def post(self, path, body):
        s, _, d = self.req("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
        return s, json.loads(d or "{}")


@pytest.fixture
def su(tmp_path, cfg, hubs):
    src = FixtureSource(*build())
    write_invites(tmp_path / "beta.local.toml")
    clock = [1_800_000_000.0]
    alerts = FakeTG("utr_alerts_bot")
    watcher = Watcher(WatchStore(tmp_path / "watch.sqlite"), hubs, telegram=alerts, site_url="https://example.test",
                      clock=lambda: clock[0])
    app = BetaApp(LiveBackend(cfg, hubs, src, None, None, src.latest_ts, None), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: clock[0], watch=watcher, trust_proxy=True).start()
    app.mailer = FakeMailer()
    from undertherug.admin_bot import AdminBot
    admin_tg = FakeTG("utr_admin_bot")
    bot = app.admin_bot = AdminBot(admin_tg, app.usage.path, site_url="https://example.test", clock=lambda: clock[0]).attach(app)
    owner = app.invites.check(CODE_ADMIN)
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"},
                                   "text": "/start " + bot.link_url(owner.id).split("start=")[1]}})
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def admin_msgs():
        while not bot._out.empty():
            bot._send(*bot._out.get_nowait())
        return [t for c, t in admin_tg.sent if c == 42]
    yield app, srv.server_address[1], alerts, clock, watcher, admin_msgs
    srv.shutdown()
    srv.server_close()


def _start(watcher, lid, chat, **user):
    watcher.handle_update({"message": {"chat": {"id": chat, "type": "private"}, "from": dict(user, id=user.get("id", chat)),
                                       "text": f"/start su_{lid}"}})


def test_telegram_sign_up_and_sign_in(su):
    app, port, alerts, clock, watcher, admin_msgs = su
    b = IPClient(port, "10.0.0.1")
    s, _, body = b.req("GET", "/")
    assert 'id="su-tg"' in body and '"signup":{"telegram":true,"email":true,"tg_login":null}' in body
    assert "Invite-only" not in body and "Have an invite code" not in body  # no invite-code box (owner, 2026-12-02)
    assert 'id="lg-form"' in body and 'id="lg-code" name="code"' in body   # hidden: old /#code= links still sign in
    s, st = b.post("/api/signup/telegram", {})
    assert s == 200 and st["url"] == f"https://t.me/utr_alerts_bot?start=su_{st['id']}" and len("su_" + st["id"]) <= 64
    poll = lambda c, sec=None: c.post("/api/signup/telegram/poll", {"id": st["id"], "secret": sec or st["secret"]})
    assert poll(b) == (200, {"status": "pending"}) and b.cookie is None
    _start(watcher, st["id"], 501, first_name="Tina", last_name="T", username="tina_t")
    assert alerts.sent[-1][0] == 501 and "Welcome" in alerts.sent[-1][1]
    # someone else who saw the link can't take the session: the secret stays in the page that asked for it
    thief = IPClient(port, "10.0.0.9")
    assert poll(thief, "guess")[1]["status"] == "expired" and thief.cookie is None
    assert poll(b) == (200, {"status": "ready"}) and b.cookie
    assert poll(b)[1]["status"] == "expired"                               # one use
    s, _, home = b.req("GET", "/")
    assert s == 200 and 'data-page="home"' in home and "Tina T" in home
    acc = app.usage.account_by(tg_user=501)
    inv = app.invites.by_id(acc["id"])
    assert (inv.plan, inv.daily_lookups, inv.clusters, acc["source"]) == ("rookie", 1, 2, "telegram")
    assert watcher.store.chat_for(inv.id) == 501                           # alerts arrive in that chat already
    assert any("Sign-up" in m and "Tina T" in m and "Telegram" in m for m in admin_msgs())
    assert not any("signed in for the first time" in m.lower() and "Tina" in m for m in admin_msgs())
    # the same Telegram account later, from another browser: signed in to the same account, not a new one
    b2 = IPClient(port, "10.0.0.2")
    _, st2 = b2.post("/api/signup/telegram", {})
    _start(watcher, st2["id"], 501, first_name="Tina")
    assert "Signed in" in alerts.sent[-1][1]
    assert b2.post("/api/signup/telegram/poll", {"id": st2["id"], "secret": st2["secret"]})[1]["status"] == "ready"
    assert app.usage.signups_since(0) == 1
    # an invited tester who linked the alerts bot earlier signs in to their own account with Telegram
    alice = app.invites.check(CODE_A)
    watcher.store.link_chat(alice.id, 600, int(clock[0]))
    b3 = IPClient(port, "10.0.0.3")
    _, st3 = b3.post("/api/signup/telegram", {})
    _start(watcher, st3["id"], 600, first_name="Alice")
    b3.post("/api/signup/telegram/poll", {"id": st3["id"], "secret": st3["secret"]})
    assert "Alice" in b3.req("GET", "/")[2] and app.usage.signups_since(0) == 1
    # bots, expired and unknown links
    _, st4 = b3.post("/api/signup/telegram", {})
    _start(watcher, st4["id"], 700, is_bot=True, first_name="Spam")
    assert "Bots" in alerts.sent[-1][1]
    clock[0] += 601
    _start(watcher, st4["id"], 701, first_name="Late")
    assert "expired" in alerts.sent[-1][1] and app.usage.account_by(tg_user=701) is None
    _start(watcher, "nope", 702)
    assert "expired" in alerts.sent[-1][1]
    # a paused account: the bot says so and the page never gets a session
    app.usage.edit_tester(inv.id, disabled=True)
    b5 = IPClient(port, "10.0.0.5")
    _, st5 = b5.post("/api/signup/telegram", {})
    _start(watcher, st5["id"], 501)
    assert "paused" in alerts.sent[-1][1]
    s, out = b5.post("/api/signup/telegram/poll", {"id": st5["id"], "secret": st5["secret"]})
    assert s == 403 and "paused" in out["error"] and b5.cookie is None


def test_email_code_sign_up_sign_in_and_limits(su, monkeypatch):
    app, port, alerts, clock, watcher, admin_msgs = su
    mail = app.mailer
    b = IPClient(port, "20.0.0.1")
    assert b.post("/api/signup/email", {"email": "not-an-email"})[0] == 400
    s, out = b.post("/api/signup/email", {"email": "  Bob.Smith@Example.com "})
    assert s == 200 and out["email"] == "bob.smith@example.com" and mail.sent[-1][0] == "bob.smith@example.com"
    code = mail.code_for("bob.smith@example.com")
    assert code in mail.sent[-1][1] and "example.test" in mail.sent[-1][2]
    assert mail.html and f">{code}</td>" in mail.html and "https://example.test" in mail.html
    assert code not in open(app.usage.path, "rb").read().decode(errors="replace")   # only a keyed hash is stored
    bad = "000000" if code != "000000" else "111111"
    s, out = b.post("/api/signup/email/verify", {"email": "bob.smith@example.com", "code": bad})
    assert s == 401 and "isn't right" in out["error"] and b.cookie is None
    s, out = b.post("/api/signup/email/verify", {"email": "bob.smith@example.com", "code": code})
    assert s == 200 and out.get("new") and b.cookie
    assert 'data-page="home"' in b.req("GET", "/")[2]
    acc = app.usage.account_by(email="bob.smith@example.com")
    assert acc["name"] == "bob.smith" and acc["source"] == "email" and app.invites.by_id(acc["id"]).plan == "rookie"
    assert any("Sign-up" in m and "email" in m for m in admin_msgs())
    # the code is used up; a new one signs in to the same account
    c2 = IPClient(port, "20.0.0.2")
    assert c2.post("/api/signup/email/verify", {"email": "bob.smith@example.com", "code": code})[0] == 401
    c2.post("/api/signup/email", {"email": "bob.smith@example.com"})
    s, out = c2.post("/api/signup/email/verify", {"email": "bob.smith@example.com", "code": mail.code_for("bob.smith@example.com")})
    assert s == 200 and not out.get("new") and app.usage.signups_since(0) == 1
    # five wrong guesses kill a code; codes expire after 10 minutes
    c3 = IPClient(port, "20.0.0.3")
    c3.post("/api/signup/email", {"email": "guess@example.com"})
    real = mail.code_for("guess@example.com")
    for g in ("123450", "123451", "123452", "123453", "123454"):
        if g != real:
            c3.post("/api/signup/email/verify", {"email": "guess@example.com", "code": g})
    assert c3.post("/api/signup/email/verify", {"email": "guess@example.com", "code": real})[0] == 401
    IPClient(port, "20.0.0.4").post("/api/signup/email", {"email": "slow@example.com"})
    clock[0] += 601
    assert IPClient(port, "20.0.0.4").post("/api/signup/email/verify", {"email": "slow@example.com",
                                                                        "code": mail.code_for("slow@example.com")})[0] == 401
    # at most 3 codes an hour to one address
    for i in range(2):
        assert IPClient(port, f"20.1.0.{i}").post("/api/signup/email", {"email": "guess@example.com"})[0] == 200
    assert IPClient(port, "20.1.0.9").post("/api/signup/email", {"email": "guess@example.com"})[0] == 429
    # mail server down: a clear error, nothing charged
    mail.down = True
    assert IPClient(port, "20.2.0.1").post("/api/signup/email", {"email": "down@example.com"})[0] == 502
    mail.down = False
    # cross-site posts are refused
    assert b.req("POST", "/api/signup/email", body=json.dumps({"email": "x@example.com"}),
                 headers={"Content-Type": "application/json"}, origin=False)[0] == 403


def _email_signup(port, mail, ip, email):
    c = IPClient(port, ip)
    s, out = c.post("/api/signup/email", {"email": email})
    if s != 200:
        return s, out
    return c.post("/api/signup/email/verify", {"email": email, "code": mail.code_for(email)})


def test_sign_up_caps_per_ip_and_per_day(su, monkeypatch):
    app, port, alerts, clock, watcher, admin_msgs = su
    mail = app.mailer
    for i in range(3):
        assert _email_signup(port, mail, "30.0.0.1", f"u{i}@example.com")[0] == 200
    s, out = _email_signup(port, mail, "30.0.0.1", "u3@example.com")
    assert s == 429 and "this network" in out["error"]
    _, st = IPClient(port, "30.0.0.1").post("/api/signup/telegram", {})        # same cap for Telegram
    _start(watcher, st["id"], 801, first_name="Fourth")
    assert "this network" in alerts.sent[-1][1] and app.usage.account_by(tg_user=801) is None
    assert _email_signup(port, mail, "30.0.0.1", "u0@example.com")[0] == 200   # existing accounts still sign in
    assert _email_signup(port, mail, "30.0.0.2", "u3@example.com")[0] == 200   # another network: fine
    # the site-wide cap: the admins hear once, existing users still get in, the next day opens again
    monkeypatch.setenv("UTR_SIGNUPS_PER_DAY", "4")
    s, out = _email_signup(port, mail, "30.0.0.3", "u4@example.com")
    assert s == 429 and "full for today" in out["error"]
    _email_signup(port, mail, "30.0.0.4", "u5@example.com")
    assert sum("Sign-ups full" in m for m in admin_msgs()) == 1
    assert _email_signup(port, mail, "30.0.0.5", "u1@example.com")[0] == 200
    clock[0] += DAY
    assert _email_signup(port, mail, "30.0.0.3", "u4@example.com")[0] == 200
    monkeypatch.setenv("UTR_SIGNUPS_PER_DAY", "0")
    s, out = _email_signup(port, mail, "30.0.0.6", "u6@example.com")
    assert s == 429 and "closed" in out["error"]
    # the admin sees sign-ups in the list and the funnel, can pause and delete them
    owner = IPClient(port, "30.9.9.9")
    owner.req("POST", "/login", body=f"code={CODE_ADMIN}", headers={"Content-Type": "application/x-www-form-urlencoded"})
    d = json.loads(owner.req("GET", "/api/admin")[2])
    mine = {t["email"]: t for t in d["testers"] if t["source"] == "email"}
    assert len(mine) == 5 and mine["u0@example.com"]["plan"] == "rookie" and mine["u0@example.com"]["daily_lookups"] == 1
    assert d["funnel"]["signups"][0] == ["Signed up", 5] and d["funnel"]["signup_by"]["email"] == 5
    assert d["summary"]["signups"] == 5 and d["summary"]["signups_today"] == 1
    s, _ = owner.post("/api/admin/delete", {"id": mine["u1@example.com"]["id"]})
    assert s == 200 and app.usage.account_by(email="u1@example.com") is None


def test_sign_up_off_without_bot_or_mail_server(su):
    app, port, alerts, clock, watcher, admin_msgs = su
    app.mailer, watcher.telegram = None, None
    b = IPClient(port, "40.0.0.1")
    assert '"signup":{"telegram":false,"email":false,"tg_login":null}' in b.req("GET", "/")[2]
    assert b.post("/api/signup/telegram", {})[0] == 404
    assert b.post("/api/signup/email", {"email": "a@example.com"})[0] == 404
    assert b.req("POST", "/login", body=f"code={CODE_A}", headers={"Content-Type": "application/x-www-form-urlencoded"})[0] == 303


def test_email_sign_in_link(su):
    """The button in the code email signs in directly: one use, 10 minutes, shared with the code."""
    app, port, alerts, clock, watcher, admin_msgs = su
    mail = app.mailer
    a = IPClient(port, "50.0.0.1")
    a.post("/api/signup/email", {"email": "link@example.com"})
    tok = mail.link_for("link@example.com")
    assert f"https://example.test/#mail={tok}" in mail.html and "Sign in to UnderTheRug" in mail.html
    assert "link@example.com" not in tok and len(tok) >= 20
    assert tok not in open(app.usage.path, "rb").read().decode(errors="replace")   # only a keyed hash is stored
    s, _, page = IPClient(port, "50.0.0.9").req("GET", f"/#mail={tok}")         # a scanner fetching the link: no sign-in
    assert app.usage.account_by(email="link@example.com") is None
    b = IPClient(port, "50.0.0.2")                                                 # e.g. the phone the mail was opened on
    assert b.post("/api/signup/email/link", {"token": "x" * 30})[0] == 401
    s, out = b.post("/api/signup/email/link", {"token": tok})
    assert s == 200 and out.get("new") and b.cookie and 'data-page="home"' in b.req("GET", "/")[2]
    assert b.post("/api/signup/email/link", {"token": tok})[0] == 401              # once
    assert a.post("/api/signup/email/verify", {"email": "link@example.com",
                                               "code": mail.code_for("link@example.com")})[0] == 401   # code used up too
    # a fresh mail: the code works and kills the link; links expire after 10 minutes
    a.post("/api/signup/email", {"email": "link@example.com"})
    tok2 = mail.link_for("link@example.com")
    assert a.post("/api/signup/email/verify", {"email": "link@example.com", "code": mail.code_for("link@example.com")})[0] == 200
    assert b.post("/api/signup/email/link", {"token": tok2})[0] == 401
    a.post("/api/signup/email", {"email": "late@example.com"})
    clock[0] += 601
    assert b.post("/api/signup/email/link", {"token": mail.link_for("late@example.com")})[0] == 401
    assert app.usage.signups_since(0) == 1


def test_telegram_bot_reply_has_no_open_button(su):
    """The bot's reply after Start sends them back to their page, with no "open the site" button: Telegram would
    open it in its own browser (owner, 2026-12-03)."""
    app, port, alerts, clock, watcher, admin_msgs = su
    sent = []
    alerts.send = lambda chat, text, buttons=(), html=False: sent.append((chat, text, list(buttons)))
    b = IPClient(port, "10.0.0.1")
    _, st = b.post("/api/signup/telegram", {})
    _start(watcher, st["id"], 777, first_name="Uma")
    chat, text, buttons = sent[-1]
    assert chat == 777 and "Go back to your UnderTheRug page" in text and "phone" not in text and buttons == []
    assert b.post("/api/signup/telegram/poll", {"id": st["id"], "secret": st["secret"]})[1]["status"] == "ready"
    assert b.post("/api/signup/telegram/link", {"token": "x" * 30})[0] == 404       # the one-time link is gone


def _tg_auth(token, **fields):
    """Login fields signed the way Telegram signs them (core.telegram.org/widgets/login#checking-authorization)."""
    import hashlib
    import hmac
    f = {k: str(v) for k, v in fields.items()}
    check = "\n".join(f"{k}={f[k]}" for k in sorted(f))
    return dict(fields, hash=hmac.new(hashlib.sha256(token.encode()).digest(), check.encode(), hashlib.sha256).hexdigest())


def test_telegram_login_one_tab(su, monkeypatch):
    """Telegram Login: the landing page sends the tab to oauth.telegram.org and gets it back with signed fields,
    which sign in (or sign up) here. No second tab, no bot chat needed first."""
    app, port, alerts, clock, watcher, admin_msgs = su
    alerts.token = "123456789:AAtest-token"
    assert app.signup_options()["tg_login"] is None                          # off until UTR_TG_LOGIN=1 (BotFather first)
    monkeypatch.setenv("UTR_TG_LOGIN", "1")
    sent = []
    alerts.send = lambda chat, text, buttons=(), html=False: sent.append((chat, text))
    b = IPClient(port, "10.0.0.1")
    body = b.req("GET", "/")[2]
    url = "https://oauth.telegram.org/auth?bot_id=123456789&origin=https%3A%2F%2Fexample.test&request_access=write&return_to=https%3A%2F%2Fexample.test%2F"
    assert app.signup_options()["tg_login"] == url and "oauth.telegram.org" in body
    now = int(clock[0])
    auth = _tg_auth(alerts.token, id=4242, first_name="Lia", last_name="K", username="lia_k", auth_date=now)
    # a wrong signature, a different bot's token, a stale approval: refused
    for bad in (dict(auth, first_name="Mallory"), _tg_auth("999:other", id=4242, first_name="Lia", auth_date=now),
                _tg_auth(alerts.token, id=4242, first_name="Lia", auth_date=now - 4000)):
        assert b.post("/api/signup/telegram/login", {"auth": bad})[0] == 401 and b.cookie is None
    assert b.req("POST", "/api/signup/telegram/login", body=json.dumps({"auth": auth}),
                 headers={"Content-Type": "application/json"}, origin=False)[0] == 403        # same-origin only
    s, out = b.post("/api/signup/telegram/login", {"auth": auth})
    assert s == 200 and out == {"ok": True, "new": True} and b.cookie
    assert "Lia K" in b.req("GET", "/")[2]
    acc = app.usage.account_by(tg_user=4242)
    assert acc["source"] == "telegram" and app.invites.by_id(acc["id"]).plan == "rookie"
    assert watcher.store.chat_for(acc["id"]) == 4242                          # alerts go to their private chat
    assert sent and sent[-1][0] == 4242 and "Welcome" in sent[-1][1]
    assert any("Sign-up" in m and "Lia K" in m for m in admin_msgs())
    # the same approval can't be used twice
    assert IPClient(port, "10.0.0.2").post("/api/signup/telegram/login", {"auth": auth})[0] == 401
    # a later Telegram Login is the same account; so is someone who signed up through the bot before
    clock[0] += 60
    b2 = IPClient(port, "10.0.0.2")
    assert b2.post("/api/signup/telegram/login", {"auth": _tg_auth(alerts.token, id=4242, first_name="Lia", auth_date=int(clock[0]))})[1] == {"ok": True, "new": False}
    assert app.usage.signups_since(0) == 1
    _, st = b2.post("/api/signup/telegram", {})
    _start(watcher, st["id"], 5151, first_name="Bo")
    bo = app.usage.account_by(tg_user=5151)["id"]
    b3 = IPClient(port, "10.0.0.3")
    b3.post("/api/signup/telegram/login", {"auth": _tg_auth(alerts.token, id=5151, first_name="Bo", auth_date=int(clock[0]))})
    assert app.usage.account_by(tg_user=5151)["id"] == bo and "Bo" in b3.req("GET", "/")[2]
    # a paused account can't sign in this way either
    app.usage.edit_tester(bo, disabled=True, now=clock[0])
    s, out = IPClient(port, "10.0.0.4").post("/api/signup/telegram/login", {"auth": _tg_auth(alerts.token, id=5151, first_name="Bo", auth_date=int(clock[0]) + 1)})
    assert s == 403 and out["error"] == "This account is paused."


def test_src_tag_remembered_until_sign_up(su, monkeypatch):
    """G1: ?src= on any page is kept in the browser (first tag wins) and saved on the account it signs up, by the
    Telegram bot, Telegram Login or an email code. /admin shows sign-ups by source and a Telegram linked step."""
    app, port, alerts, clock, watcher, admin_msgs = su
    mail = app.mailer
    # email code, arriving from X on the landing page; a later tag doesn't replace the first
    a = IPClient(port, "30.0.0.1")
    s, h, _ = a.req("GET", "/?src=X")
    assert s == 200 and h["Set-Cookie"].startswith("utr_src=x;") and "HttpOnly" in h["Set-Cookie"]
    assert a.cookie == "utr_src=x"
    assert "Set-Cookie" not in a.req("GET", "/kols?src=tg")[1]
    assert a.post("/api/signup/email", {"email": "xfan@example.com"})[0] == 200
    assert a.post("/api/signup/email/verify", {"email": "xfan@example.com", "code": mail.code_for("xfan@example.com")})[0] == 200
    assert app.usage.account_by(email="xfan@example.com")["src"] == "x"
    assert any("Sign-up" in m and "src x" in m for m in admin_msgs())
    # Telegram bot flow, arriving on /kols from Telegram
    b = IPClient(port, "30.0.0.2")
    assert b.req("GET", "/kols?src=tg")[0] == 200 and b.cookie == "utr_src=tg"
    _, st = b.post("/api/signup/telegram", {})
    _start(watcher, st["id"], 801, first_name="Tg")
    assert b.post("/api/signup/telegram/poll", {"id": st["id"], "secret": st["secret"]})[1]["status"] == "ready"
    assert app.usage.account_by(tg_user=801)["src"] == "tg"
    # Telegram Login (one tab); junk tags are ignored
    alerts.token = "123456789:AAtest-token"
    monkeypatch.setenv("UTR_TG_LOGIN", "1")
    alerts.send = lambda chat, text, buttons=(), html=False: None
    c = IPClient(port, "30.0.0.3")
    assert "Set-Cookie" not in c.req("GET", "/?src=<script>")[1] and c.cookie is None
    c.req("GET", "/?src=reddit")
    auth = _tg_auth(alerts.token, id=802, first_name="Rd", auth_date=int(clock[0]))
    assert c.post("/api/signup/telegram/login", {"auth": auth})[1] == {"ok": True, "new": True}
    assert app.usage.account_by(tg_user=802)["src"] == "reddit"
    # no tag: no source; signed-in people never get the cookie
    _email_signup(port, mail, "30.0.0.4", "plain@example.com")
    assert app.usage.account_by(email="plain@example.com")["src"] is None
    assert "Set-Cookie" not in c.req("GET", "/?src=x")[1]
    # /admin funnel: by source, and the Telegram linked step (bot and Telegram Login sign-ups link their chat)
    f = app.funnel()
    assert dict(f["signups"])["Telegram linked"] == 2 and dict(f["signups"])["Signed up"] == 4
    by = {r["src"]: r for r in f["signup_src"]}
    assert {k: r["signups"] for k, r in by.items()} == {"x": 1, "tg": 1, "reddit": 1, "": 1}
    assert by["tg"]["telegram"] == 1 and by["x"]["telegram"] == 0
    assert f["signup_src"][-1]["src"] == ""                                # untagged last
