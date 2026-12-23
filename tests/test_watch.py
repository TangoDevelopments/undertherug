"""Saved clusters and alerts (watch.py): buys by cluster wallets -> alerts -> Telegram. Offline: Helius deliveries
are built with the scenario's Builder (raw enhanced transactions), Telegram and the webhook API are fakes."""
import json
import re

import pytest

from undertherug.hubs import HubRegistry
from undertherug.watch import LimitError, Watcher, WatchStore

from .scenario import JUPITER, PUMPFUN, Builder, W, addr

T0 = 1_790_000_000
KOL, SIDE1, SIDE2, STRANGER = W["TARGET"], W["CHILD1"], W["SIB1"], W["STRANGER"]
MINT, OTHER = addr("memecoin"), addr("othercoin")


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def send(self, chat, text, buttons=(), html=False):
        self.sent.append((chat, text, list(buttons)))


class FakeHooks:
    def __init__(self):
        self.calls = []

    def put(self, hook_id, url, addresses, auth):
        self.calls.append((hook_id, url, list(addresses), auth))
        return hook_id or "wh_1"


@pytest.fixture
def w(tmp_path):
    store = WatchStore(tmp_path / "watch.sqlite")
    tg, hooks = FakeTelegram(), FakeHooks()
    watcher = Watcher(store, HubRegistry.load(), webhooks=hooks, public_url="https://example.test",
                      hook_secret="s" * 32, telegram=tg, clock=lambda: T0 + 3600)
    store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    return store, watcher, tg, hooks


def test_two_cluster_wallets_buying_one_token_fire_one_alert(w):
    store, watcher, tg, _ = w
    store.claim_link(store.new_link_code("tester", T0), 42, T0)
    b = Builder()
    b.swap(T0, SIDE1, PUMPFUN, 2.0, MINT)                 # first side wallet buys: no alert yet
    b.swap(T0 + 60, STRANGER, JUPITER, 9.0, MINT)         # not in the cluster: ignored
    b.swap(T0 + 120, SIDE1, JUPITER, 1.0, OTHER)          # other token: no alert
    assert watcher.process(b.txs) == [] and tg.sent == []
    n = len(b.txs)                                        # one Builder: signatures stay unique, as on-chain
    b.swap(T0 + 300, KOL, JUPITER, 5.0, MINT)             # the trader buys too, 5 min later: 2 wallets
    batch2 = b.txs[n:]
    fired = watcher.process(batch2)
    assert len(fired) == 1 and fired[0]["mint"] == MINT and set(fired[0]["wallets"]) == {SIDE1, KOL}
    assert fired[0]["sol"] == pytest.approx(7.0)
    (chat, text, buttons), = tg.sent
    assert chat == 42 and text.startswith("🟢 <b>BUY</b> · <b>Planted</b>\n\n🪙 <b>Token ") and "2 wallets bought within 5 min" in text
    assert f"<code>{MINT}</code>" in text and "same person" not in text                # the CA, tap-to-copy
    assert "strongly linked on-chain" in text and buttons[0][1].endswith(MINT)
    # Helius sent the same delivery twice: nothing new
    assert watcher.process(batch2) == [] and len(tg.sent) == 1
    # a third wallet joins the same episode: one alert row, Telegram hears "now 3"
    n = len(b.txs)
    b.swap(T0 + 600, SIDE2, PUMPFUN, 1.0, MINT)
    assert len(watcher.process(b.txs[n:])) == 1
    assert len(store.alerts_for("tester")) == 1 and len(store.alerts_for("tester")[0]["wallets"]) == 3
    assert "Now 3 wallets have bought" in tg.sent[-1][1]


def test_window_rule_and_limits(w, tmp_path):
    store, watcher, tg, _ = w
    cid = store.cluster_of("tester", KOL)["id"]
    b = Builder()
    b.swap(T0, SIDE1, PUMPFUN, 1.0, MINT)
    b.swap(T0 + 20 * 60, SIDE2, PUMPFUN, 1.0, MINT)       # 20 min apart: outside the 15 min default
    assert watcher.process(b.txs) == []
    assert store.set_rule("tester", cid, 2, 30)           # widen the window: the next buy finds both
    n = len(b.txs)
    b.swap(T0 + 25 * 60, KOL, PUMPFUN, 1.0, MINT)
    assert len(watcher.process(b.txs[n:])[0]["wallets"]) == 3
    assert not store.set_rule("someone_else", cid, 1, 5)  # only the owner edits a cluster
    with pytest.raises(ValueError):
        store.set_rule("tester", cid, 0, 5)
    for i in range(4):                                     # 5 clusters per tester...
        store.save_cluster("tester", addr(f"kol{i}"), None, [(addr(f"kol{i}"), "target")])
    with pytest.raises(LimitError):
        store.save_cluster("tester", addr("kol9"), None, [])
    store.save_cluster("admin", addr("kol9"), None, [], admin=True)   # ...admins unlimited
    assert store.save_cluster("tester", KOL, "Renamed", [(KOL, "target")]) == cid   # re-saving refreshes, no new slot
    assert store.members(cid) == {KOL}


def test_webhook_sync_only_when_the_list_changes(w):
    store, watcher, _, hooks = w
    assert watcher.sync() and hooks.calls[0][0] is None                # first sync creates the webhook
    _, url, addrs, auth = hooks.calls[0]
    assert url == "https://example.test/hooks/helius" and set(addrs) == {KOL, SIDE1, SIDE2} and auth == "s" * 32
    assert not watcher.sync()                                          # nothing changed: no call (100 credits saved)
    store.save_cluster("other", STRANGER, None, [(STRANGER, "target")])
    assert watcher.sync() and hooks.calls[-1][0] == "wh_1" and STRANGER in hooks.calls[-1][2]
    plain = Watcher(store, HubRegistry.load())                         # no public URL / secret: never calls out
    assert not plain.sync()


def test_telegram_linking(w):
    store, watcher, tg, _ = w
    code = store.new_link_code("tester", T0 + 3600)
    msg = lambda text, kind="private": {"update_id": 1, "message": {"chat": {"id": 7, "type": kind}, "text": text}}
    watcher.handle_update(msg("/start " + code, kind="group"))         # groups are ignored
    assert store.chat_for("tester") is None
    watcher.handle_update(msg("/start nonsense"))
    assert store.chat_for("tester") is None and "Connect Telegram" in tg.sent[-1][1]
    watcher.handle_update(msg("/start " + code))
    assert store.chat_for("tester") == 7 and tg.sent[-1][1].startswith("Connected")
    watcher.handle_update(msg("/start " + code))                       # a code works once; this chat is linked anyway
    assert "already connected" in tg.sent[-1][1]
    watcher.handle_update(msg("hello?"))                               # anything else still gets an answer
    assert tg.sent[-1][1].startswith("Connected") and "/alerts" in tg.sent[-1][1]
    assert watcher.send_test("tester") is None and tg.sent[-1][1].startswith("<b>Test alert</b>")
    assert watcher.stats["tg_sent"] >= 1 and watcher.send_test("nobody") is not None
    watcher.handle_update(msg("/stop"))
    assert store.chat_for("tester") is None
    watcher.handle_update(msg("/help"))
    assert tg.sent[-1][1].startswith("Not connected")
    watcher.handle_update(msg("/start " + code))                       # used code, unlinked chat
    assert "expired" in tg.sent[-1][1] and "Connect Telegram" in tg.sent[-1][1]


def test_sol_amounts_read_cleanly():
    from undertherug.watch import _sol
    assert [_sol(x) for x in (4.3546, 9.5, 3.0, 0.01234, 250.4, 0)] == ["4.35", "9.5", "3", "0.0123", "250", "0"]


def test_telegram_errors_keep_their_reason(monkeypatch):
    """Found live: the bot went quiet and the log only said "HTTP 409". Telegram's own reason is kept now, and a
    webhook left on the bot (which blocks polling) is removed."""
    import io
    import urllib.error
    import urllib.request
    from undertherug.watch import Telegram
    calls = []

    def fake(req, timeout=None):
        method = req.full_url.rsplit("/", 1)[1]
        calls.append(method)
        if method == "getUpdates":
            raise urllib.error.HTTPError(req.full_url, 409, "Conflict", {}, io.BytesIO(
                b'{"ok":false,"description":"Conflict: terminated by other getUpdates request"}'))
        body = {"getWebhookInfo": {"url": "https://old.example/hook"}, "deleteWebhook": True}[method]

        class R(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        return R(json.dumps({"ok": True, "result": body}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    t = Telegram("123:abc")
    assert t.drop_webhook() == "https://old.example/hook" and calls == ["getWebhookInfo", "deleteWebhook"]
    with pytest.raises(RuntimeError, match="terminated by other getUpdates"):
        t.updates(0)


def test_app_saves_clusters_from_reports_and_takes_webhooks(tmp_path, cfg, hubs):
    """Watch button -> cluster from the report as scored (server side); /alerts; the Helius endpoint needs the
    shared secret, skips the browser checks, answers at once and queues the delivery."""
    import json
    import re
    import threading
    from undertherug.app import BetaApp, Invites, Usage, make_server
    from undertherug.cache import Cache
    from undertherug.refresh import Entry, refresh_list
    from undertherug.sources import FixtureSource
    from .scenario import build
    from .test_app import CODE_A, SECRET, Client, Gate, write_invites
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    reports = tmp_path / "reports"
    refresh_list([Entry(W["TARGET"], "Planted KOL")], cfg, hubs, reports, source=src, now_ts=now, log=lambda s: None)
    write_invites(tmp_path / "beta.local.toml")
    backend = Gate(cfg, hubs, src, Cache(tmp_path / "c.sqlite"), None, now, str(reports))
    store = WatchStore(tmp_path / "watch.sqlite")
    watcher = Watcher(store, hubs, webhooks=FakeHooks(), public_url="https://example.test", hook_secret="h" * 32)
    app = BetaApp(backend, Invites(tmp_path / "beta.local.toml"), Usage(tmp_path / "u.sqlite"), SECRET,
                  clock=lambda: now, watch=watcher).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        c.login(CODE_A)
        data = lambda page: json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page).group(1))
        res = data(c.req("GET", f"/w/{W['TARGET']}")[2])
        assert res["watch"] == {"watching": False, "id": None, "clusters": [], "limit": 5}
        post = lambda path, body: c.req("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
        s, _, out = post("/api/clusters", {"target": W["TARGET"], "members": [W["STRANGER"]]})   # members ignored
        strong = {x["address"] for x in res["ranked"] if x["band"] == "likely" and not x.get("other_kol")}
        cid = json.loads(out)["id"]
        assert s == 200 and store.members(cid) == strong | {W["TARGET"]} and W["STRANGER"] not in store.members(cid)
        assert watcher.dirty.is_set()                                              # a webhook sync is due
        assert data(c.req("GET", f"/w/{W['TARGET']}")[2])["watch"]["watching"]
        assert json.loads(c.req("GET", "/api/alerts")[2])["alerts"] == []          # what the page polls
        import urllib.request as _u
        from undertherug.view import STATIC_DIR
        if (STATIC_DIR / "sounds/pop.mp3").exists():                               # not in the public repo
            with _u.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/static/sounds/pop.mp3") as r:   # the alert sound
                assert r.headers["Content-Type"] == "audio/mpeg" and r.read(3) == b"ID3"
                assert "media-src 'self'" in r.headers["Content-Security-Policy"]
        page = c.req("GET", "/alerts")[2]
        assert 'data-page="alerts"' in page and data(page)["clusters"][0]["id"] == cid and 'href="/alerts"' in page
        s404, _, out404 = post("/api/clusters", {"target": W["SIB1"]})            # not looked up: nothing to watch
        assert s404 == 404 and json.loads(out404)["lookup"] == f"/w/{W['SIB1']}"    # ...so the page offers the lookup
        # a second KOL into the same cluster (its report exists: the planted TARGET's own report stands in)
        s2, _, out2 = post("/api/clusters", {"target": W["TARGET"], "into": cid})
        assert s2 == 200 and json.loads(out2)["id"] == cid
        assert post("/api/clusters", {"target": W["TARGET"], "into": 999})[0] == 400   # not your cluster
        assert post("/api/clusters/remove_kol", {"id": cid, "target": W["STRANGER"]})[0] == 200
        assert W["TARGET"] in store.members(cid)
        assert post("/api/clusters/rule", {"id": cid, "min_wallets": 3, "window_min": 30})[0] == 200
        assert store.clusters_for(app.invites.check(CODE_A).id)[0]["sound"] == 1           # sound on by default
        assert post("/api/clusters/rule", {"id": cid, "min_wallets": 3, "window_min": 30, "sound": False})[0] == 200
        assert json.loads(c.req("GET", "/api/alerts")[2])["muted"] == [cid]                # the page knows to stay quiet
        uid = app.invites.check(CODE_A).id
        assert store.clusters_for(uid)[0]["min_wallets"] == 3
        # the Helius endpoint
        hook = lambda auth, body=b"[]", origin=False: c.req("POST", "/hooks/helius", body=body, origin=origin,
                                                            headers={"Authorization": auth, "Content-Type": "application/json"})
        assert hook("wrong")[0] == 401 and hook("")[0] == 401
        s, _, out = hook("h" * 32, json.dumps([{"signature": "x"}]).encode())
        assert s == 200 and json.loads(out)["ok"] and watcher.q.qsize() == 1      # queued, processed off-thread
        assert post("/api/clusters/delete", {"id": cid})[0] == 200 and store.clusters_for(uid) == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_auto_add_new_wallets_the_trader_funds(tmp_path):
    from undertherug.models import Tx
    store = WatchStore(tmp_path / "w.sqlite")
    tg = FakeTelegram()
    NEW, OLDW, LISTED, TINY = addr("fresh-burner"), addr("old-friend"), addr("other-kol"), addr("dust-target")
    histories = {}
    looked = []

    def history(a):
        looked.append(a)
        return histories.get(a, [])
    w = Watcher(store, HubRegistry.load(), telegram=tg, clock=lambda: T0 + 3600, history=history,
                is_listed=lambda a: a == LISTED)
    w.retry_wait = 0
    cid = store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong")], auto_add=True)
    off = store.save_cluster("other", KOL, "Planted", [(KOL, "target")], auto_add=False)
    store.claim_link(store.new_link_code("tester", T0), 42, T0)
    b = Builder()
    fund = b.transfer(T0, KOL, NEW, 3.0)
    b.transfer(T0 + 1, KOL, OLDW, 5.0)          # wallet with a long history: a friend or an exchange, not new
    b.transfer(T0 + 2, KOL, LISTED, 5.0)        # someone else's public KOL wallet: never added
    b.transfer(T0 + 3, KOL, TINY, 0.01)         # below 0.1 SOL: rent or dust, not checked at all
    mk = lambda sig, ts: Tx(sig, 1, ts, NEW, "TRANSFER", "SYSTEM_PROGRAM", False, frozenset(), (), (), frozenset())
    histories[NEW] = [mk(fund["signature"], T0)]
    histories[OLDW] = [mk("old" + str(i), T0 - 86400 * i) for i in range(4)]
    w.changed = lambda: setattr(w, "_synced_due", True)
    fired = w.process(b.txs)
    assert [a["mint"] for a in fired] == [NEW] and fired[0]["kind"] == "new_wallet"
    assert NEW in store.members(cid) and NEW not in store.members(off)        # only clusters that opted in
    assert OLDW not in store.members(cid) and LISTED not in store.members(cid) and TINY not in looked
    assert getattr(w, "_synced_due", False)                                    # the webhook must watch it now
    (chat, text, _), = tg.sent
    assert "funded a new wallet" in text and "3 SOL" in text and "same person" not in text
    assert store.clusters_for("tester")[0]["n_auto"] == 1
    # its buys now count: the new wallet and a side wallet buy the same token -> alert
    n = len(b.txs)
    b.swap(T0 + 60, NEW, PUMPFUN, 2.0, MINT)
    b.swap(T0 + 90, SIDE1, PUMPFUN, 1.0, MINT)
    buy = [a for a in w.process(b.txs[n:]) if a.get("kind", "buy") == "buy"]
    assert len(buy) == 1 and set(buy[0]["wallets"]) == {NEW, SIDE1}
    # re-saving the cluster from the report keeps auto-added wallets
    store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong")])
    assert NEW in store.members(cid) and store.clusters_for("tester")[0]["auto_add"] == 1
    # a trader spraying SOL at new wallets: freshness checks stop at 20 an hour per cluster
    n = len(b.txs)
    for i in range(30):
        b.transfer(T0 + 200 + i, KOL, addr(f"spray{i}"), 1.0)
    looked.clear()
    w.process(b.txs[n:])
    assert len(set(looked)) == 18                       # 20 checks per hour per cluster, 2 already used above
    assert len(looked) == 36                            # (no history yet: each check looked twice, see retry)


def test_alert_paging_and_retention(tmp_path):
    """The Alerts page shows 20 a page, newest first; old alerts go after 14 days and each cluster keeps its newest 200."""
    from undertherug.watch import ALERTS_PER_PAGE, KEEP_ALERT_DAYS, KEEP_ALERTS_PER_CLUSTER
    store = WatchStore(tmp_path / "w.sqlite")
    now = T0 + 30 * 86400
    busy = store.create_cluster("alice", now=now, first=KOL)
    quiet = store.create_cluster("alice", now=now, first=SIDE1)
    other = store.create_cluster("bob", now=now, first=SIDE2)
    row = lambda i, ts: [{"wallet": KOL, "sig": f"s{i}", "sol": 1.0, "ts": ts}]
    for i in range(KEEP_ALERTS_PER_CLUSTER + 30):                      # 230 recent alerts in one cluster
        store.upsert_alert(busy, addr(f"busy{i}"), row(i, now - i * 60), now)
    store.upsert_alert(quiet, addr("old"), row("o", now - (KEEP_ALERT_DAYS + 1) * 86400), now)   # 15 days old
    store.upsert_alert(quiet, addr("fresh"), row("f", now - 3600), now)
    store.upsert_alert(other, addr("bobs"), row("b", now - (KEEP_ALERT_DAYS + 1) * 86400), now - 86400 * 20)
    assert store.count_alerts("alice") == 232
    page1, page2 = store.alerts_for("alice"), store.alerts_for("alice", ALERTS_PER_PAGE, ALERTS_PER_PAGE)
    assert len(page1) == ALERTS_PER_PAGE and page1[0]["mint"] == addr("busy0")          # newest first
    assert not {a["id"] for a in page1} & {a["id"] for a in page2}                       # pages don't overlap
    store.prune(now)
    assert store.count_alerts("alice") == KEEP_ALERTS_PER_CLUSTER + 1                   # 200 newest + the fresh one
    assert {a["mint"] for a in store.alerts_for("alice", 500)} >= {addr("fresh"), addr("busy0")}
    assert addr(f"busy{KEEP_ALERTS_PER_CLUSTER}") not in {a["mint"] for a in store.alerts_for("alice", 500)}
    assert store.count_alerts("bob") == 0                                                # too old, any owner


def test_clusters_hold_several_kols(tmp_path):
    store = WatchStore(tmp_path / "w.sqlite")
    tg = FakeTelegram()
    w = Watcher(store, HubRegistry.load(), telegram=tg, clock=lambda: T0 + 3600)
    KOL2, SIDE2B = W["MAIN"], W["SIDE"]
    cid = store.save_cluster("tester", KOL, "Alpha", [(KOL, "target"), (SIDE1, "strong")])
    assert store.save_cluster("tester", KOL2, "Beta", [(KOL2, "target"), (SIDE2B, "strong")], into=cid) == cid
    c = store.clusters_for("tester")[0]
    assert c["name"] == "Alpha + Beta" and [k["label"] for k in c["kols"]] == ["Alpha", "Beta"]
    assert store.members(cid) == {KOL, SIDE1, KOL2, SIDE2B} and store.count_for("tester") == 1
    assert store.cluster_of("tester", KOL2)["id"] == cid
    # one of Alpha's side wallets and one of Beta's buy the same token: one alert, wallets named by KOL where public
    store.claim_link(store.new_link_code("tester", T0), 9, T0)
    b = Builder()
    b.swap(T0, SIDE1, PUMPFUN, 1.0, MINT)
    b.swap(T0 + 30, KOL2, PUMPFUN, 1.0, MINT)
    (a,) = w.process(b.txs)
    assert set(a["wallets"]) == {SIDE1, KOL2} and tg.sent[-1][1].startswith("🟢 <b>BUY</b> · <b>Alpha + Beta</b>")
    assert "👛 " in tg.sent[-1][1] and "<b>Beta</b>" in tg.sent[-1][1].split("👛 ")[1]          # KOLs by name
    assert store.alerts_for("tester")[0]["cluster_name"] == "Alpha + Beta"
    # removing Alpha takes its side wallets with it; Beta's stay; the cluster now answers to Beta
    with pytest.raises(ValueError):
        store.save_cluster("intruder", KOL, None, [], into=cid)        # someone else's cluster
    assert not store.remove_kol("intruder", cid, KOL2)
    assert store.remove_kol("tester", cid, KOL)
    assert store.members(cid) == {KOL2, SIDE2B} and store.clusters_for("tester")[0]["target"] == KOL2
    assert store.remove_kol("tester", cid, KOL2) and store.clusters_for("tester") == []   # empty: deleted
    # a cluster holds at most 10 traders
    cid = store.save_cluster("tester", addr("k0"), None, [])
    for i in range(1, 10):
        store.save_cluster("tester", addr(f"k{i}"), None, [], into=cid)
    with pytest.raises(LimitError):
        store.save_cluster("tester", addr("k10"), None, [], into=cid)


def test_old_watch_databases_are_migrated(tmp_path):
    import sqlite3
    p = tmp_path / "old.sqlite"
    db = sqlite3.connect(p)
    db.executescript(f"""
        CREATE TABLE cluster (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, target TEXT NOT NULL, name TEXT,
          min_wallets INTEGER NOT NULL, window_min INTEGER NOT NULL, created INTEGER NOT NULL, UNIQUE (owner, target));
        CREATE TABLE member (cluster_id INTEGER NOT NULL, address TEXT NOT NULL, role TEXT NOT NULL, PRIMARY KEY (cluster_id, address));
        CREATE TABLE alert (id INTEGER PRIMARY KEY, cluster_id INTEGER NOT NULL, mint TEXT NOT NULL, wallets TEXT NOT NULL,
          sigs TEXT NOT NULL, sol REAL NOT NULL, first_ts INTEGER NOT NULL, last_ts INTEGER NOT NULL, created INTEGER NOT NULL);
        INSERT INTO cluster VALUES (1, 'tester', '{KOL}', 'West', 3, 30, {T0});
        INSERT INTO member VALUES (1, '{KOL}', 'target'), (1, '{SIDE1}', 'strong');""")
    db.commit()
    db.close()
    store = WatchStore(p)
    c = store.clusters_for("tester")[0]
    assert c["name"] == "West" and c["kols"] == [{"address": KOL, "label": "West"}] and c["min_wallets"] == 3
    assert c["auto_add"] == 0 and store.members(1) == {KOL, SIDE1}
    KOL2 = W["MAIN"]
    assert store.save_cluster("tester", KOL2, "Other", [(KOL2, "target")], into=1) == 1   # no UNIQUE now
    assert store.remove_kol("tester", 1, KOL) and store.members(1) == {KOL2}                          # via backfilled


def test_memecoin_filter_minimum_buy_and_token_details(tmp_path):
    from .scenario import TOKEN_PROGRAM
    PUMPCOIN = addr("launch")[:-4] + "pump"           # launchpad vanity ending: passes with no lookup
    STAKED, FRESH, UNKNOWN = addr("jitosol-like"), addr("fresh-coin"), addr("not-indexed")
    details = {STAKED: {"symbol": "stSOL", "name": "Staked SOL", "created_time": T0 - 900 * 86400, "market_cap": 7e8},
               FRESH: {"symbol": "FROG", "name": "Frog", "created_time": T0 - 3 * 3600, "market_cap": 1.2e6}}
    asked = []

    def token_info(mint):
        asked.append(mint)
        return details.get(mint)
    store = WatchStore(tmp_path / "w.sqlite")
    tg = FakeTelegram()
    w = Watcher(store, HubRegistry.load(), telegram=tg, clock=lambda: T0 + 600, token_info=token_info, sol_price=lambda: 200.0)
    cid = store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    store.claim_link(store.new_link_code("tester", T0), 5, T0)
    b = Builder()

    def pair(mint, sol=1.0, at=0):
        n = len(b.txs)
        b.swap(T0 + at, SIDE1, PUMPFUN, sol, mint)
        b.swap(T0 + at + 30, SIDE2, PUMPFUN, sol, mint)
        return w.process(b.txs[n:])

    fired = pair(PUMPCOIN)
    assert len(fired) == 1 and fired[0]["token"]["launchpad"] == "pump.fun"
    assert pair(STAKED, at=60) == []                                   # old and big: not a memecoin, no alert
    fired = pair(FRESH, at=120)                                        # 3 hours old, $1.2M: alert, with its details
    assert fired[0]["token"]["symbol"] == "FROG"
    text = tg.sent[-1][1]
    assert "<b>$FROG</b> · Frog" in text and "📊 $1.2M mcap" in text and "🕐 3 h old" in text
    assert len(pair(UNKNOWN, at=180)) == 1                             # Solscan doesn't know it yet: brand new, counts
    assert asked.count(FRESH) == 1 and STAKED in asked
    assert pair(addr("dust-coin"), sol=0.05, at=240) == []             # two 0.05 SOL buys: under the 0.1 minimum
    # a stablecoin-paid buy is measured in SOL (300 USDC at $200 = 1.5 SOL)
    n = len(b.txs)
    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    leg = lambda a, z, mint, amt: {"fromUserAccount": a, "toUserAccount": z, "fromTokenAccount": addr(a + mint),
                                   "toTokenAccount": addr(z + mint), "tokenAmount": float(amt), "mint": mint}
    b._tx(T0 + 300, SIDE1, type_="SWAP", source="JUPITER", tokens=[leg(SIDE1, W["POOL"], usdc, 300), leg(W["POOL"], SIDE1, PUMPCOIN, 5)],
          programs=(JUPITER, TOKEN_PROGRAM))
    w.process(b.txs[n:])
    assert any(r["sol"] == pytest.approx(1.5) for r in store.buys(PUMPCOIN, {SIDE1}, T0))
    # per-cluster switches: memecoins-only off lets the staked token through; minimum 0 lets dust count
    assert store.set_rule("tester", cid, 2, 15, min_sol=0, meme_only=False)
    c = store.clusters_for("tester")[0]
    assert c["min_sol"] == 0 and c["meme_only"] == 0
    assert len(pair(STAKED, sol=0.05, at=400)) == 1
    with pytest.raises(ValueError):
        store.set_rule("tester", cid, 2, 15, min_sol=-1)
    assert store.alerts_for("tester")[0]["token"]["symbol"] == "stSOL"   # the page shows details from the cache


def test_new_cluster_popup_picks_names_and_settings(tmp_path, cfg, hubs):
    import json
    import threading
    from undertherug.app import BetaApp, Invites, Usage, make_server
    from undertherug.cache import Cache
    from undertherug.refresh import Entry, refresh_list
    from undertherug.sources import FixtureSource
    from undertherug.watch import clean_cluster_name
    from .scenario import build
    from .test_app import CODE_A, SECRET, Client, Gate, write_invites
    assert clean_cluster_name("  My ‮Whales ") == "My Whales" and clean_cluster_name("") is None
    assert len(clean_cluster_name("x" * 99)) == 40
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    reports = tmp_path / "reports"
    refresh_list([Entry(W["TARGET"], "Planted KOL")], cfg, hubs, reports, source=src, now_ts=now, log=lambda s: None)
    write_invites(tmp_path / "beta.local.toml")
    store = WatchStore(tmp_path / "watch.sqlite")
    app = BetaApp(Gate(cfg, hubs, src, Cache(tmp_path / "c.sqlite"), None, now, str(reports)), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: now, watch=Watcher(store, hubs)).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        c.login(CODE_A)
        uid = app.invites.check(CODE_A).id
        post = lambda path, body: c.req("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
        get = lambda path: json.loads(c.req("GET", path)[2])
        kol, plain = get(f"/api/clusters/preview?target={W['TARGET']}"), get(f"/api/clusters/preview?target={W['STRANGER']}")
        assert kol["report"] and kol["side"] > 0 and kol["name"] == "Planted KOL"
        assert not plain["report"] and plain["side"] == 0
        s, _, out = post("/api/clusters/create", {"name": "My ‮whales", "items": [
            {"address": W["TARGET"], "side": True}, {"address": W["STRANGER"]}, {"address": W["TARGET"], "side": True}],
            "min_wallets": 3, "window_min": 30, "min_sol": 0.5, "meme_only": False, "auto_add": True, "min_mcap": 250000})
        cid = json.loads(out)["id"]
        cl = store.clusters_for(uid)[0]
        assert cl["min_mcap"] == 250000
        assert s == 200 and cl["name"] == "My whales" and cl["own_name"] == "My whales"
        assert (cl["min_wallets"], cl["window_min"], cl["min_sol"], cl["meme_only"], cl["auto_add"]) == (3, 30, 0.5, 0, 1)
        assert [k["address"] for k in cl["kols"]] == [W["TARGET"], W["STRANGER"]]      # duplicates merged, order kept
        assert len(store.members(cid)) == 2 + kol["side"]                              # side wallets came from the report
        s, _, _ = post("/api/clusters/create", {"items": [{"address": W["TARGET"], "side": False}]})
        assert s == 200 and len(store.members(store.clusters_for(uid)[0]["id"])) == 1   # KOL without its side wallets
        assert post("/api/clusters/create", {"items": []})[0] == 400
        assert post("/api/clusters/create", {"items": [{"address": "nope"}]})[0] == 400
        assert post("/api/clusters/create", {"items": [{"address": W[k]} for k in list(W)[:11]]})[0] == 400   # 11 picks
        assert post("/api/clusters/create", {"items": [{"address": W["TARGET"]}], "min_wallets": 0})[0] == 400
        # rename (empty: named after its KOLs again)
        assert post("/api/clusters/rename", {"id": cid, "name": "Desk"})[0] == 200 and store.clusters_for(uid)[1]["name"] == "Desk"
        assert post("/api/clusters/rename", {"id": cid, "name": ""})[0] == 200
        assert store.clusters_for(uid)[1]["name"] == "Planted KOL + " + W["STRANGER"][:4] + "…" + W["STRANGER"][-4:]
        # the results popup: a new, named cluster even though this KOL is already in two
        s, _, out = post("/api/clusters", {"target": W["TARGET"], "name": "Solo"})
        assert s == 200 and store.clusters_for(uid)[0]["name"] == "Solo" and json.loads(out)["id"] != cid
        state = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>',
                                     c.req("GET", f"/w/{W['TARGET']}")[2]).group(1))["watch"]
        assert all(x["has"] for x in state["clusters"]) and state["clusters"][0]["name"] == "Solo"
        for i in range(25):                                                            # paged: 20 a page
            store.upsert_alert(cid, addr(f"tok{i}"), [{"wallet": W["TARGET"], "sig": f"p{i}", "sol": 1.0, "ts": now - i}], now)
        p1, p2 = get("/api/alerts"), get("/api/alerts?page=2")
        assert (p1["page"], p1["pages"], p1["total"], len(p1["alerts"])) == (1, 2, 25, 20)
        assert (p2["page"], len(p2["alerts"])) == (2, 5) and get("/api/alerts?page=99")["page"] == 2
        assert get("/api/alerts?page=x")["page"] == 1
        side = sorted(store.members(cid) - {W["TARGET"], W["STRANGER"]})[0]           # the wallet list and rule-out
        ws = get(f"/api/clusters/wallets?id={cid}")
        row = next(m for m in ws["members"] if m["address"] == side)
        assert row["role"] == "strong" and row["via_name"] == "Planted KOL" and row["score"] is not None
        assert ws["members"][0]["role"] == "target" and ws["excluded"] == []
        assert post("/api/clusters/exclude", {"id": cid, "address": side})[0] == 200
        assert [m["address"] for m in get(f"/api/clusters/wallets?id={cid}")["excluded"]] == [side]
        assert post("/api/clusters/exclude", {"id": cid, "address": W["TARGET"]})[0] == 404
        assert post("/api/clusters/restore", {"id": cid, "address": side})[0] == 200 and side in store.members(cid)
        assert c.req("GET", "/api/clusters/wallets?id=99999")[0] == 404
        for _ in range(2):                                                             # 5 clusters per tester
            post("/api/clusters/create", {"items": [{"address": W["STRANGER"]}]})
        assert post("/api/clusters/create", {"items": [{"address": W["STRANGER"]}]})[0] == 409
    finally:
        srv.shutdown()
        srv.server_close()


def test_webhook_requests_and_logging(tmp_path, monkeypatch):
    """Live 2026-12-01: Helius rejected transactionTypes [] ("At least one transaction type is required") and the
    server said nothing. Now: ["ANY"], Helius's reason in the error, a log line, and a webhook deleted on Helius's
    side is made again."""
    import io
    import urllib.error
    from undertherug.watch import HeliusWebhooks
    hooks = HeliusWebhooks("k")
    sent = []

    def fake_urlopen(req, timeout=None):
        sent.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None))
        if req.get_method() == "PUT":
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b'{"message":"not found"}'))
        if sent[-1][2] and sent[-1][2]["transactionTypes"] == []:
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(
                b'{"message":["At least one transaction type is required"]}'))

        class R:
            status = 201
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"webhookID": "wh_new"}'
        return R()
    import json
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert hooks.put("wh_gone", "https://x.test/hooks/helius", [KOL], "s" * 32) == "wh_new"   # 404 on PUT -> recreated
    assert sent[0][0] == "PUT" and sent[1][0] == "POST" and sent[1][2]["transactionTypes"] == ["ANY"]
    assert "k" not in sent[1][2].values()
    monkeypatch.setattr(hooks, "put", lambda *a: (_ for _ in ()).throw(RuntimeError(
        "Helius webhooks HTTP 400 on POST: At least one transaction type is required")))
    logs = []
    store = WatchStore(tmp_path / "w.sqlite")
    store.save_cluster("tester", KOL, None, [(KOL, "target")])
    w = Watcher(store, HubRegistry.load(), webhooks=hooks, public_url="https://x.test", hook_secret="s" * 32, log=logs.append)
    with pytest.raises(RuntimeError, match="transaction type is required"):
        w.sync()
    w2 = Watcher(store, HubRegistry.load(), webhooks=FakeHooks(), public_url="https://x.test", hook_secret="s" * 32,
                 log=logs.append)
    assert w2.sync() and any("webhook created (wh_1): watching 1 wallets" in m for m in logs)


def test_sell_alerts_are_opt_in_and_separate(tmp_path):
    from .scenario import LAMPORTS, TOKEN_PROGRAM
    store = WatchStore(tmp_path / "w.sqlite")
    tg = FakeTelegram()
    w = Watcher(store, HubRegistry.load(), telegram=tg, clock=lambda: T0 + 900)
    cid = store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    store.claim_link(store.new_link_code("tester", T0), 3, T0)
    coin = addr("dumped")[:-4] + "pump"
    b = Builder()

    def sell(at, wallet, sol_out):  # the wallet sends the token to the pool and gets SOL back
        return b._tx(T0 + at, wallet, type_="SWAP", source="PUMP_FUN", native=[(W["POOL"], wallet, sol_out * LAMPORTS)],
                     tokens=[{"fromUserAccount": wallet, "toUserAccount": W["POOL"], "fromTokenAccount": addr(wallet + "_ta"),
                              "toTokenAccount": addr("pool_ta"), "tokenAmount": 1000.0, "mint": coin}],
                     programs=(PUMPFUN, TOKEN_PROGRAM))
    b.swap(T0, SIDE1, PUMPFUN, 1.0, coin)
    b.swap(T0 + 20, SIDE2, PUMPFUN, 1.0, coin)                          # 2 buys: a buy alert
    sell(300, SIDE1, 3.0)
    sell(330, SIDE2, 2.5)                                               # 2 sells: nothing yet (sells are opt-in)
    fired = w.process(b.txs)
    assert [a["kind"] for a in fired] == ["buy"]
    assert len(store.trades(coin, "sell", {SIDE1, SIDE2}, T0)) == 2     # ...but they're recorded
    assert store.set_rule("tester", cid, 2, 15, sells=True) and store.clusters_for("tester")[0]["sells"] == 1
    n = len(b.txs)
    sell(400, KOL, 4.0)                                                 # the trader sells too: now it fires
    (a,) = w.process(b.txs[n:])
    assert a["kind"] == "sell" and set(a["wallets"]) == {SIDE1, SIDE2, KOL} and a["sol"] == pytest.approx(9.5)
    assert tg.sent[-1][1].startswith("🔴 <b>SELL</b> · <b>Planted</b>") and "3 wallets sold" in tg.sent[-1][1] and "~9.5 SOL out" in tg.sent[-1][1]
    kinds = sorted(x["kind"] for x in store.alerts_for("tester"))
    assert kinds == ["buy", "sell"]                                      # one of each, not merged
    c2 = store.create_cluster("tester", first=KOL, sells=True)
    assert store.owned("tester", c2)["sells"] == 1


def test_broadcast_wakes_waiters_instantly():
    import threading
    import time
    from undertherug.watch import Broadcast
    b = Broadcast(keep=3)
    got = []
    t = threading.Thread(target=lambda: got.append((time.monotonic(), b.wait(0, 5))))
    start = time.monotonic()
    t.start()
    time.sleep(0.05)
    b.publish({"alice"})
    t.join(2)
    when, (seq, owners) = got[0]
    assert seq == 1 and owners == {"alice"} and when - start < 0.5        # woke on publish, not after the 5 s timeout
    assert b.wait(1, 0.05) == (1, set())                                   # nothing new: times out empty
    for who in ("a", "b", "c", "d"):
        b.publish({who})
    assert "*" in b.wait(1, 0)[1]                                          # fell behind the kept events: refresh all


def test_alerts_stream_pushes_instantly_and_only_to_the_owner(tmp_path, cfg, hubs):
    import http.client
    import threading
    import time
    from undertherug.app import BetaApp, Invites, Usage, make_server
    from undertherug.cache import Cache
    from undertherug.sources import FixtureSource
    from .scenario import build
    from .test_app import CODE_A, CODE_B, SECRET, Client, Gate, write_invites
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    write_invites(tmp_path / "beta.local.toml")
    store = WatchStore(tmp_path / "watch.sqlite")
    watcher = Watcher(store, hubs, clock=lambda: T0 + 600)
    app = BetaApp(Gate(cfg, hubs, src, Cache(tmp_path / "c.sqlite"), None, now, None), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: now, watch=watcher).start()
    app.STREAM_PING_S, app.STREAM_MAX_S = 0.3, 3
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        a, bob = Client(port), Client(port)
        a.login(CODE_A)
        bob.login(CODE_B)
        store.save_cluster(app.invites.check(CODE_A).id, KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])

        def listen(cl, out):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", "/api/alerts/stream", headers={"Cookie": cl.cookie, "Host": f"127.0.0.1:{port}"})
            r = c.getresponse()
            out.append(r.getheader("Content-Type"))
            out.append(("hdr", r.getheader("Cache-Control")))
            while True:
                line = r.fp.readline()
                if not line:
                    break
                out.append((time.monotonic(), line.decode().strip()))
        mine, theirs = [], []
        for cl, out in ((a, mine), (bob, theirs)):
            threading.Thread(target=listen, args=(cl, out), daemon=True).start()
        time.sleep(0.4)
        b = Builder()
        b.swap(T0, SIDE1, PUMPFUN, 1.0, MINT)
        b.swap(T0 + 30, SIDE2, PUMPFUN, 1.0, MINT)
        fired_at = time.monotonic()
        assert len(watcher.process(b.txs)) == 1
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not any(isinstance(x, tuple) and x[1] == "event: alerts" for x in mine):
            time.sleep(0.02)
        ev = next(x for x in mine if isinstance(x, tuple) and x[1] == "event: alerts")
        assert mine[0] == "text/event-stream" and ev[0] - fired_at < 0.5                 # pushed at once
        assert "no-transform" in mine[1][1]                                             # no proxy may compress it
        data = next(x[1] for x in mine if isinstance(x, tuple) and x[1].startswith("data: "))
        assert json.loads(data[6:])["alerts"][0]["mint"] == MINT
        assert not any(isinstance(x, tuple) and x[1] == "event: alerts" for x in theirs)      # not someone else's
        assert any(isinstance(x, tuple) and x[1] == ": ping" for x in theirs)                 # ...they just get pings
        assert Client(port).req("GET", "/api/alerts/stream")[0] == 401                         # signed in only
    finally:
        srv.shutdown()
        srv.server_close()


def test_launchpad_alerts_do_not_wait_for_token_details(tmp_path):
    import time
    coin = addr("fast")[:-4] + "pump"

    def slow_details(mint):  # Solscan answers in ~0.5 s live; here 1 s to make the point
        time.sleep(1.0)
        return {"symbol": "FAST", "name": "Fast", "created_time": T0, "market_cap": 1e5}
    store = WatchStore(tmp_path / "w.sqlite")
    w = Watcher(store, HubRegistry.load(), clock=lambda: T0 + 600, token_info=slow_details)
    store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    b = Builder()
    b.swap(T0, SIDE1, PUMPFUN, 1.0, coin)
    b.swap(T0 + 30, SIDE2, PUMPFUN, 1.0, coin)
    seq = w.events.seq
    start = time.monotonic()
    (a,) = w.process(b.txs)
    assert time.monotonic() - start < 0.5 and a["token"]["launchpad"] == "pump.fun"    # out before the lookup returns
    new, owners = w.events.wait(seq + 1, 3)                                             # details land: pages refresh
    assert "*" in owners and store.alerts_for("tester")[0]["token"]["symbol"] == "FAST"



def test_alert_names_come_from_the_chain_and_text_is_escaped(tmp_path):
    """Live 2026-12-01: an alert said "bought one token" for a 5-minute-old pump.fun coin Solscan had no name for.
    The on-chain metadata (Helius getAsset) always has it; and names are outside text, so they're escaped."""
    coin = addr("named")[:-4] + "pump"
    asked = []
    store = WatchStore(tmp_path / "w.sqlite")
    tg = FakeTelegram()
    w = Watcher(store, HubRegistry.load(), telegram=tg, clock=lambda: T0 + 600,
                asset_name=lambda m: (asked.append(m), {"symbol": "<b>RUG</b>", "name": "Rug & Pull"})[1])
    store.save_cluster("tester", KOL, "Ops <desk>", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    store.claim_link(store.new_link_code("tester", T0), 1, T0)
    b = Builder()
    b.swap(T0, SIDE1, PUMPFUN, 1.0, coin)
    b.swap(T0 + 30, SIDE2, PUMPFUN, 1.0, coin)
    (a,) = w.process(b.txs)
    assert a["token"]["symbol"] == "<b>RUG</b>" and asked == [coin]                 # looked up before the alert left
    text = tg.sent[-1][1]
    assert text.startswith("🟢 <b>BUY</b> · <b>Ops &lt;desk&gt;</b>") and "<b>$&lt;b&gt;RUG&lt;/b&gt;</b> · Rug &amp; Pull" in text
    assert store.alerts_for("tester")[0]["token"]["name"] == "Rug & Pull"           # the page shows it too (cached)
    n = len(b.txs)
    b.swap(T0 + 60, KOL, PUMPFUN, 1.0, coin)
    w.process(b.txs[n:])
    assert asked == [coin]                                                          # cached: asked once per token


def test_telegram_sends_never_hold_up_the_next_delivery(tmp_path):
    """Found live: alerts arrived in chunks. A Telegram send (~0.3 s) ran inside the processing loop, so a burst of
    trades queued up behind it. Sends now have their own thread; the delays are measured."""
    import time

    class SlowTelegram(FakeTelegram):
        username = "bot"
        def send(self, chat, text, buttons=(), html=False):
            time.sleep(0.5)
            super().send(chat, text, buttons, html)
        def updates(self, offset):
            time.sleep(1)
            return []
    store = WatchStore(tmp_path / "w.sqlite")
    tg = SlowTelegram()
    w = Watcher(store, HubRegistry.load(), telegram=tg, clock=lambda: T0 + 600).start()
    try:
        store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
        store.claim_link(store.new_link_code("tester", T0), 9, T0)
        b = Builder()
        for i, coin in enumerate((addr("c1")[:-4] + "pump", addr("c2")[:-4] + "pump", addr("c3")[:-4] + "pump")):
            b.swap(T0 + i * 60, SIDE1, PUMPFUN, 1.0, coin)
            b.swap(T0 + i * 60 + 5, SIDE2, PUMPFUN, 1.0, coin)
        start = time.monotonic()
        w.accept(b.txs)
        while time.monotonic() - start < 5 and len(store.alerts_for("tester")) < 3:
            time.sleep(0.02)
        assert len(store.alerts_for("tester")) == 3 and time.monotonic() - start < 1.0   # 3 alerts, no waiting on Telegram
        while time.monotonic() - start < 5 and len(tg.sent) < 3:
            time.sleep(0.05)
        assert len(tg.sent) == 3                                                       # ...and every message still goes out
        d = w.delays()
        assert d["work"]["n"] == 1 and d["work"]["median"] < 0.5 and d["helius"]["n"] == 6 and d["queued"] == 0
        a = store.alerts_for("tester")[0]
        assert a["updated"] == T0 + 600                                                # when it fired (trade -> alert delay)
    finally:
        w.stop()


def test_trade_sizes_come_from_the_net_balance_change(tmp_path):
    """Found live: pump.fun sells showed 0 SOL (proceeds are credited without a transfer), a Jupiter buy showed 4 SOL
    for 2 (the SOL appears as a native AND a wSOL transfer), and a swap route's middle token read as extra buys."""
    from .scenario import LAMPORTS, TOKEN_PROGRAM
    WSOL, USDC = "So11111111111111111111111111111111111111112", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    coin, hop = addr("sized")[:-4] + "pump", addr("route-hop")[:-4] + "pump"
    leg = lambda a, z, mint, amt: {"fromUserAccount": a, "toUserAccount": z, "fromTokenAccount": addr(a + mint),
                                   "toTokenAccount": addr(z + mint), "tokenAmount": float(amt), "mint": mint}
    bal = lambda wallet, lamports, tokens=(): {"account": wallet, "nativeBalanceChange": lamports, "tokenBalanceChanges": [
        {"userAccount": wallet, "tokenAccount": addr(wallet + m), "mint": m, "rawTokenAmount": {"tokenAmount": str(int(a * 10 ** d)), "decimals": d}}
        for m, a, d in tokens]}
    store = WatchStore(tmp_path / "w.sqlite")
    w = Watcher(store, HubRegistry.load(), clock=lambda: T0 + 600, sol_price=lambda: 200.0)
    store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong")])
    b = Builder()
    # pump.fun sell: token out, no SOL transfer at all; the wallet's balance went up 2.05 SOL (fee 0.000005 paid)
    b._tx(T0, SIDE1, type_="SELL", source="PUMP_FUN", tokens=[leg(SIDE1, W["POOL"], coin, 1000)],
          account_data=[bal(SIDE1, int(2.05 * LAMPORTS) - 5000)], programs=(PUMPFUN, TOKEN_PROGRAM))
    # Jupiter buy: 2 SOL out natively AND as wSOL (wrap + swap): one 2 SOL buy, not 4
    b._tx(T0 + 10, KOL, type_="SWAP", source="JUPITER", native=[(KOL, addr(KOL + WSOL), 2 * LAMPORTS)],
          tokens=[leg(KOL, W["POOL"], WSOL, 2.0), leg(W["POOL"], KOL, coin, 500)],
          account_data=[bal(KOL, -2 * LAMPORTS - 5000)], programs=(JUPITER, TOKEN_PROGRAM))
    # a route through a middle token: SOL -> hop -> coin; the hop is passed straight on, not bought or sold
    b._tx(T0 + 20, SIDE1, type_="SWAP", source="JUPITER", native=[(SIDE1, W["POOL"], 1 * LAMPORTS)],
          tokens=[leg(W["POOL"], SIDE1, hop, 50), leg(SIDE1, W["POOL"], hop, 50), leg(W["POOL"], SIDE1, coin, 100)],
          account_data=[bal(SIDE1, -1 * LAMPORTS - 5000)], programs=(JUPITER, TOKEN_PROGRAM))
    # paid in USDC: 300 USDC at $200 = 1.5 SOL
    b._tx(T0 + 30, KOL, type_="SWAP", source="JUPITER", tokens=[leg(KOL, W["POOL"], USDC, 300), leg(W["POOL"], KOL, coin, 10)],
          account_data=[bal(KOL, -5000, [(USDC, -300, 6)])], programs=(JUPITER, TOKEN_PROGRAM))
    w.process(b.txs)
    got = sorted((r["side"], r["wallet"], round(r["sol"], 4)) for r in store._db.execute("select * from trade").fetchall())
    assert ("sell", SIDE1, 2.05) in got                                     # was 0.0
    assert ("buy", KOL, 2.0) in got                                         # was 4.0
    assert ("buy", SIDE1, 1.0) in got and ("buy", KOL, 1.5) in got
    assert not any(r[1] == hop for r in store._db.execute("select side, mint from trade").fetchall())   # no route hops
    assert len(got) == 4


def test_private_wallet_names_follow_into_own_clusters(tmp_path):
    store = WatchStore(tmp_path / "w.sqlite")
    cid = store.save_cluster("alice", STRANGER, None, [(STRANGER, "target"), (SIDE1, "strong")], now=T0)
    other = store.save_cluster("bob", STRANGER, None, [(STRANGER, "target")], now=T0)
    assert store.relabel("alice", STRANGER, "Discord whale") == 1
    assert store.clusters_for("alice")[0]["name"] == "Discord whale"
    assert store.clusters_for("bob")[0]["name"] != "Discord whale" and other != cid    # only the tester's own
    store.relabel("alice", STRANGER, None)
    assert store.clusters_for("alice")[0]["name"] == STRANGER[:4] + "…" + STRANGER[-4:]


def test_owner_can_rule_out_cluster_wallets(tmp_path):
    """A ruled-out wallet stops counting, and refreshing the KOL or auto-add doesn't bring it back."""
    store = WatchStore(tmp_path / "w.sqlite")
    cid = store.save_cluster("alice", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")], now=T0)
    assert store.exclude("bob", cid, SIDE1, T0) is False                     # not bob's cluster
    assert store.exclude("alice", cid, KOL, T0) is False                     # the KOL itself: remove_kol instead
    assert store.exclude("alice", cid, SIDE1, T0) and SIDE1 not in store.members(cid)
    assert SIDE1 not in store.watched()                                      # the webhook stops watching it
    store.save_cluster("alice", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])  # refresh
    assert SIDE1 not in store.members(cid) and SIDE2 in store.members(cid)
    assert store.add_member(cid, SIDE1, via=KOL) is False                    # auto-add can't re-add it
    rows = store.member_rows("alice", cid)
    assert [m["address"] for m in rows["excluded"]] == [SIDE1] and rows["members"][0]["role"] == "target"
    assert store.clusters_for("alice")[0]["n_excluded"] == 1 and store.member_rows("bob", cid) is None
    assert store.restore("alice", cid, SIDE1) and SIDE1 in store.members(cid) and not store.excluded(cid)
    store.exclude("alice", cid, SIDE2, T0)
    store.remove_kol("alice", cid, KOL)                                      # the KOL leaves: so do its rule-outs
    assert store.owned("alice", cid) is None and not store.excluded(cid)


def test_waitlist_invite_approved_in_admin_bot_arrives_on_telegram(tmp_path, cfg, hubs):
    """A signup connects the alerts bot from the waitlist; the admin taps Invite under the admin bot's message; the
    invite (with a one-tap sign-in link) arrives in the signup's Telegram, and their alerts are linked to that chat.
    Without Telegram, the code comes back to the admin to send by hand."""
    from undertherug.admin_bot import AdminBot
    from undertherug.app import BetaApp, Invites, LiveBackend, Usage
    from undertherug.sources import FixtureSource

    from .scenario import build
    from .test_app import SECRET, write_invites

    class Bot(FakeTelegram):
        def __init__(self, name):
            super().__init__()
            self.username, self.edits, self.answers = name, [], []

        def edit(self, chat, mid, text, buttons=(), html=True):
            self.edits.append((chat, mid, text, list(buttons)))

        def answer_callback(self, cb, text=None):
            self.answers.append(text)

    src = FixtureSource(*build())
    write_invites(tmp_path / "beta.local.toml")
    store = WatchStore(tmp_path / "watch.sqlite")
    alerts = Bot("utr_alerts_bot")
    watcher = Watcher(store, hubs, telegram=alerts, site_url="https://example.test", clock=lambda: T0)
    app = BetaApp(LiveBackend(cfg, hubs, src, None, None, src.latest_ts, None), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: T0, watch=watcher)
    admin_tg = Bot("utr_admin_bot")
    bot = app.admin_bot = AdminBot(admin_tg, app.usage.path, site_url="https://example.test", clock=lambda: T0).attach(app)
    owner = app.invites.check("owner-code-abcdefgh")
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"},
                                   "text": "/start " + bot.link_url(owner.id).split("start=")[1]}})
    drain = lambda: [bot._send(*bot._out.get_nowait()) for _ in range(bot._out.qsize())]

    # 1. sign up, connect the alerts bot from the waitlist page
    s, st = app.join_waitlist("1.1.1.1", {"x": "tgperson"})
    assert s == 200 and st["tg"] is False and st["tg_url"] == f"https://t.me/utr_alerts_bot?start=wl_{st['ref']}"
    watcher.handle_update({"message": {"chat": {"id": 77, "type": "private"}, "text": f"/start wl_{st['ref']}"}})
    assert alerts.sent[-1][0] == 77 and "#1 of 1" in alerts.sent[-1][1] and app.waitlist_status(st["ref"])["tg"] is True
    watcher.handle_update({"message": {"chat": {"id": 78, "type": "private"}, "text": "/start wl_nope"}})
    assert "isn't valid" in alerts.sent[-1][1]
    drain()
    signup = [m for m in admin_tg.sent if "@tgperson" in m[1]]
    wid = app.usage.waitlist()[0]["id"]
    assert ("✅ Invite", f"cb:inv:{wid}") in signup[0][2] and ("🗑 Remove", f"cb:rm:{wid}") in signup[0][2]
    assert "connected Telegram" in signup[-1][1] and ("✅ Invite", f"cb:inv:{wid}") in signup[-1][2]   # told once, on Start
    watcher.handle_update({"message": {"chat": {"id": 77, "type": "private"}, "text": f"/start wl_{st['ref']}"}})
    drain()
    assert len([m for m in admin_tg.sent if "connected Telegram" in m[1]]) == 1

    # 2. strangers can't press the buttons
    cq = lambda data, chat=42: {"callback_query": {"id": "cb", "data": data, "message": {
        "chat": {"id": chat, "type": "private"}, "message_id": 5, "text": "🆕 Waitlist · @x"}}}
    bot.handle_update(cq(f"inv:{wid}", chat=999))
    assert admin_tg.answers[-1] == "Not allowed." and app.usage.waitlist()[0]["status"] == "waiting"

    # 3. the admin taps Invite: the invite arrives in their Telegram, alerts linked to that chat
    bot.handle_update(cq(f"inv:{wid}"))
    chat, text, buttons = alerts.sent[-1]
    code = re.search(r"<code>(utr-[a-z0-9-]+)</code>", text).group(1)
    assert chat == 77 and "You're in" in text and buttons == [("🔑 Sign in", f"https://example.test/#code={code}")]
    inv = app.invites.check(code)
    assert inv is not None and inv.name == "@tgperson" and store.chat_for(inv.id) == 77
    assert "sent to them on Telegram" in admin_tg.edits[-1][2] and code not in admin_tg.edits[-1][2]
    bot.handle_update(cq(f"inv:{wid}"))                                       # a second tap: already invited
    assert admin_tg.answers[-1] == "Already invited."
    watcher.handle_update({"message": {"chat": {"id": 77, "type": "private"}, "text": f"/start wl_{st['ref']}"}})
    assert "already in" in alerts.sent[-1][1]

    # 4. no Telegram: the admin gets the code to send by hand; Remove works too
    _, st2 = app.join_waitlist("2.2.2.2", {"x": "xonly"})
    _, st3 = app.join_waitlist("3.3.3.3", {"x": "spammer"})
    ids = {w["x_handle"]: w["id"] for w in app.usage.waitlist()}
    n = len(alerts.sent)
    bot.handle_update(cq(f"inv:{ids['xonly']}"))
    assert len(alerts.sent) == n and re.search(r"send them this code on X:\n<code>utr-", admin_tg.edits[-1][2])
    bot.handle_update(cq(f"rm:{ids['spammer']}"))
    assert "Removed" in admin_tg.edits[-1][2] and app.waitlist_status(st3["ref"])["status"] == "removed"


def test_delete_owner_clears_their_clusters_and_telegram(w):
    store, watcher, tg, _ = w
    store.link_chat("tester", 9, T0)
    other = store.save_cluster("someone", KOL, "Theirs", [(KOL, "target")])
    assert store.clusters_for("tester") and store.chat_for("tester") == 9
    assert store.delete_owner("tester") == 1
    assert store.clusters_for("tester") == [] and store.chat_for("tester") is None
    assert [c["id"] for c in store.clusters_for("someone")] == [other]       # nobody else's


def test_nightly_refresh_first_seen_and_new_wallet_messages(tmp_path, cfg, hubs):
    """The nightly run refreshes every watched main wallet (KOL or not); the first lookup sets a baseline of
    first-seen dates; a strongly linked wallet that turns up on a later refresh is "new": its watchers are told on
    Telegram, and clusters with auto-add get it."""
    from undertherug.app import BetaApp, Invites, LiveBackend, Usage
    from undertherug.cache import Cache
    from undertherug.sources import FixtureSource

    from .scenario import build
    from .test_app import SECRET, write_invites

    class Bot(FakeTelegram):
        username = "utr_alerts_bot"

    src = FixtureSource(*build())
    now = src.latest_ts + 60
    write_invites(tmp_path / "beta.local.toml")
    store = WatchStore(tmp_path / "watch.sqlite")
    tg = Bot()
    watcher = Watcher(store, hubs, telegram=tg, site_url="https://example.test", clock=lambda: now)
    app = BetaApp(LiveBackend(cfg, hubs, src, Cache(tmp_path / "c.sqlite"), None, now, None), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: now, watch=watcher).start()
    cid = store.save_cluster("tester", SIDE2, "Not a KOL", [(SIDE2, "target")], auto_add=True)   # any wallet can be watched
    store.link_chat("tester", 55, now)
    assert app.nightly_plan() == [(SIDE2, "watched")]                          # never looked up: due
    st = app.run_nightly(timeout_s=60)
    assert (st["total"], st["refreshed"], st["failed"]) == (1, 1, []) and app.saved(SIDE2) is not None
    assert app.nightly_status()["last"]["refreshed"] == 1
    fs = app.usage.first_seen(SIDE2)
    assert fs and all(base for _, base in fs.values())                        # the first lookup is the baseline
    assert app.nightly_plan() == []                                            # fresh now: skipped tonight
    assert tg.sent == []                                                       # nothing new yet
    # a later refresh finds a new strongly linked wallet
    linked = app._linked(SIDE2, app.saved(SIDE2))
    extra = {"address": STRANGER, "band": "likely", "plain": {"signals": [{"title": "Funding", "points": 40}]}}
    app._linked = lambda address, rep: linked + [extra]
    app.after_lookup(SIDE2)
    chat, text, buttons = tg.sent[-1]
    assert chat == 55 and "New side wallet" in text and STRANGER in text and "Added to this cluster" in text
    assert buttons == [("🔍 Report", f"https://example.test/w/{SIDE2}")]
    assert STRANGER in store.members(cid)
    seen = app.seen_map(SIDE2, app.saved(SIDE2))
    assert seen[STRANGER]["new"] is True and not any(v["new"] for w, v in seen.items() if w != STRANGER)
    app.after_lookup(SIDE2)                                                    # told once
    assert sum("New side wallet" in t for _, t, _ in tg.sent) == 1


def test_telegram_send_photo_is_multipart(monkeypatch):
    import io
    import json as _json
    import urllib.request
    from undertherug.watch import Telegram
    seen = {}

    def fake(req, timeout=None):
        seen["ct"], seen["body"], seen["url"] = req.headers["Content-type"], req.data, req.full_url
        return io.BytesIO(_json.dumps({"ok": True, "result": {}}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    Telegram("T0KEN").send_photo(42, b"\x89PNGdata", caption="<b>hi</b>", buttons=[("Go", "https://x.com"), ("Next", "cb:bl:next")])
    b = seen["ct"].split("boundary=")[1]
    assert seen["url"].endswith("/sendPhoto") and seen["ct"].startswith("multipart/form-data")
    assert f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n42\r\n'.encode() in seen["body"]
    assert b'name="photo"; filename="image.png"\r\nContent-Type: image/png\r\n\r\n\x89PNGdata\r\n' in seen["body"]
    assert b'"callback_data": "bl:next"' in seen["body"] and b'name="parse_mode"\r\n\r\nHTML' in seen["body"]
    assert seen["body"].endswith(f"--{b}--\r\n".encode())


def test_alerts_show_the_market_cap_each_wallet_traded_at(tmp_path):
    """Entry market cap = (SOL / tokens) x SOL USD x supply, from each trade's own amounts; a trade with no token
    amount (stored before the column existed) is left out, never guessed."""
    from .scenario import LAMPORTS, TOKEN_PROGRAM
    coin = addr("entry")[:-4] + "pump"                                 # launchpad: supply 1 billion, no lookup
    leg = lambda a, z, amt: {"fromUserAccount": a, "toUserAccount": z, "fromTokenAccount": addr(a + "e"),
                             "toTokenAccount": addr(z + "e"), "tokenAmount": float(amt), "mint": coin}
    bal = lambda wallet, lamports, tokens: {"account": wallet, "nativeBalanceChange": lamports, "tokenBalanceChanges": [
        {"userAccount": wallet, "tokenAccount": addr(wallet + "e"), "mint": coin,
         "rawTokenAmount": {"tokenAmount": str(int(tokens * 1e6)), "decimals": 6}}]}
    store = WatchStore(tmp_path / "w.sqlite")
    tg = FakeTelegram()
    w = Watcher(store, HubRegistry.load(), telegram=tg, clock=lambda: T0 + 900, sol_price=lambda: 200.0)
    cid = store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    store.claim_link(store.new_link_code("tester", T0), 5, T0)
    store.save_token(coin, {"symbol": "ENT", "market_cap": 300_000}, T0 + 900)    # today's figure
    assert store.set_rule("tester", cid, 3, 15, sells=True)
    store.add_trade("oldsig", SIDE2, coin, "buy", 1.0, T0)              # an old row: no token amount
    b = Builder()
    # 2 SOL for 4M tokens (transfers only): 5e-7 SOL x $200 x 1e9 = $100k
    b._tx(T0 + 10, SIDE1, type_="SWAP", source="PUMP_FUN", native=[(SIDE1, W["POOL"], 2 * LAMPORTS)],
          tokens=[leg(W["POOL"], SIDE1, 4_000_000)], programs=(PUMPFUN, TOKEN_PROGRAM))
    # 1 SOL for 1M tokens, read from the balance change (the transfer list says more): $200k
    b._tx(T0 + 20, KOL, type_="SWAP", source="PUMP_FUN", native=[(KOL, W["POOL"], 1 * LAMPORTS)],
          tokens=[leg(W["POOL"], KOL, 9_999_999)], account_data=[bal(KOL, -LAMPORTS - 5000, 1_000_000)],
          programs=(PUMPFUN, TOKEN_PROGRAM))
    (a,) = w.process(b.txs)
    assert a["kind"] == "buy" and set(a["wallets"]) == {SIDE1, SIDE2, KOL}
    assert a["mcaps"] == {SIDE1: 100_000, KOL: 200_000}                 # SIDE2 had no amount: no figure
    assert a["entry_mcap"] == 133_333                                   # SOL-weighted: (2x100k + 1x200k) / 3
    assert "🎯 Bought at ~$133k mcap (now $300k)" in tg.sent[-1][1] and "📊" not in tg.sent[-1][1]
    page = store.alerts_for("tester")[0]
    assert page["mcaps"] == a["mcaps"] and page["entry_mcap"] == 133_333
    # sells: 4 SOL for 2M ($400k) and 1.5 SOL for 500k ($600k), plus SIDE2's old row again with no amount
    store.add_trade("oldsig2", SIDE2, coin, "sell", 1.0, T0 + 100)
    n = len(b.txs)
    b._tx(T0 + 300, SIDE1, type_="SWAP", source="PUMP_FUN", native=[(W["POOL"], SIDE1, 4 * LAMPORTS)],
          tokens=[leg(SIDE1, W["POOL"], 2_000_000)], programs=(PUMPFUN, TOKEN_PROGRAM))
    b._tx(T0 + 320, KOL, type_="SWAP", source="PUMP_FUN", native=[(W["POOL"], KOL, int(1.5 * LAMPORTS))],
          tokens=[leg(KOL, W["POOL"], 500_000)], programs=(PUMPFUN, TOKEN_PROGRAM))
    (s,) = w.process(b.txs[n:])
    assert s["kind"] == "sell" and s["mcaps"] == {SIDE1: 400_000, KOL: 600_000}
    assert s["entry_mcap"] == 454_545 and "🎯 Sold at ~$455k mcap (now $300k)" in tg.sent[-1][1]
    stored = {r["wallet"]: r["tokens"] for r in store._db.execute("select * from trade where side='sell'")}
    assert stored == {SIDE1: 2_000_000, KOL: 500_000, SIDE2: None}


def test_entry_market_cap_needs_price_and_supply(tmp_path):
    """Not a launchpad token: supply from Solscan, else one Helius call (cached); no price or no supply: no figure."""
    coin = addr("plaincoin")
    calls = []

    def supply(mint):
        calls.append(mint)
        return 2e9
    store = WatchStore(tmp_path / "w.sqlite")
    price = {"v": 100.0}
    w = Watcher(store, HubRegistry.load(), clock=lambda: T0 + 900, sol_price=lambda: price["v"], token_supply=supply)
    cid = store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    store.set_rule("tester", cid, 2, 15, meme_only=False)
    b = Builder()
    b.swap(T0, SIDE1, JUPITER, 1.0, coin)                              # 1 SOL for 1000 tokens: 1e-3 x $100 x 2e9
    b.swap(T0 + 10, KOL, JUPITER, 1.0, coin)
    (a,) = w.process(b.txs)
    assert a["entry_mcap"] == 200_000_000 and calls == [coin]
    n = len(b.txs)
    b.swap(T0 + 20, SIDE2, JUPITER, 1.0, coin)
    w.process(b.txs[n:])
    assert calls == [coin]                                              # supply cached with the token's details
    assert store.token(coin, T0 + 900)[1] is False                     # ...without marking Solscan's details fresh
    # Solscan's own supply wins; no supply anywhere, or no price: the figure is left out
    assert w.supply(coin, {"supply": 5e8}) == 5e8
    w2 = Watcher(WatchStore(tmp_path / "w2.sqlite"), HubRegistry.load(), clock=lambda: T0, sol_price=lambda: 100.0)
    assert w2.mcaps(coin, [{"wallet": KOL, "sol": 1.0, "tokens": 10.0}], None) == {}
    price["v"] = None
    assert w.mcaps(coin, [{"wallet": KOL, "sol": 1.0, "tokens": 10.0}], None) == {}


def test_minimum_market_cap_per_cluster(tmp_path):
    """A cluster's minimum market cap: judged on the market cap the wallets traded at; below it no alert, at or
    above it the alert fires; unknown (no figure from the trades nor Solscan) lets the alert through; 0 = off."""
    import sqlite3
    from undertherug.watch import mcap_ok
    from .scenario import LAMPORTS, TOKEN_PROGRAM
    coin = addr("mcapcoin")
    store = WatchStore(tmp_path / "w.sqlite")
    price = {"v": 100.0}
    w = Watcher(store, HubRegistry.load(), clock=lambda: T0 + 900, sol_price=lambda: price["v"], token_supply=lambda m: 2e9)
    cid = store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    assert store.clusters_for("tester")[0]["min_mcap"] == 0                       # off by default
    assert store.set_rule("tester", cid, 2, 15, meme_only=False, min_mcap=300e6)
    assert store.clusters_for("tester")[0]["min_mcap"] == 300e6
    b = Builder()
    b.swap(T0, SIDE1, JUPITER, 1.0, coin)                                         # 1e-3 SOL x $100 x 2e9 = $200M
    b.swap(T0 + 10, KOL, JUPITER, 1.0, coin)
    assert w.process(b.txs) == [] and store.alerts_for("tester") == []           # below the minimum: quiet
    assert store.set_rule("tester", cid, 2, 15, min_mcap=200e6)                  # exactly at it: fires
    n = len(b.txs)
    b.swap(T0 + 20, SIDE2, JUPITER, 1.0, coin)
    (a,) = w.process(b.txs[n:])
    assert a["entry_mcap"] == 200_000_000 and len(a["wallets"]) == 3
    # sells follow the same rule
    assert store.set_rule("tester", cid, 2, 15, sells=True, min_mcap=500e6)
    n = len(b.txs)
    for at, wal in ((60, SIDE1), (70, KOL)):                                       # 1 SOL out for 1000 tokens: $200M
        b._tx(T0 + at, wal, type_="SWAP", source="JUPITER", native=[(W["POOL"], wal, LAMPORTS)],
              tokens=[{"fromUserAccount": wal, "toUserAccount": W["POOL"], "fromTokenAccount": addr(wal + "_ta"),
                       "toTokenAccount": addr("pool_ta"), "tokenAmount": 1000.0, "mint": coin}], programs=(JUPITER, TOKEN_PROGRAM))
    assert [x for x in w.process(b.txs[n:]) if x["kind"] == "sell"] == []
    assert len(store.trades(coin, "sell", {SIDE1, KOL}, T0)) == 2                # recorded, just not alerted
    assert store.set_rule("tester", cid, 2, 15, min_mcap=0)                      # off again: the next sell alerts
    n = len(b.txs)
    b._tx(T0 + 80, SIDE2, type_="SWAP", source="JUPITER", native=[(W["POOL"], SIDE2, LAMPORTS)],
          tokens=[{"fromUserAccount": SIDE2, "toUserAccount": W["POOL"], "fromTokenAccount": addr(SIDE2 + "_ta"),
                   "toTokenAccount": addr("pool_ta"), "tokenAmount": 1000.0, "mint": coin}], programs=(JUPITER, TOKEN_PROGRAM))
    assert [x["kind"] for x in w.process(b.txs[n:])] == ["sell"]
    # unknown market cap (no SOL price, nothing cached): the alert goes through rather than being dropped
    coin2 = addr("mcapcoin2")
    price["v"] = None
    n = len(b.txs)
    b.swap(T0 + 100, SIDE1, JUPITER, 1.0, coin2)
    b.swap(T0 + 110, KOL, JUPITER, 1.0, coin2)
    (u,) = w.process(b.txs[n:])
    assert u["mint"] == coin2 and u.get("entry_mcap") is None
    # no figure from the trades: the cached Solscan market cap decides
    assert mcap_ok(0, None, None) and mcap_ok(0, 1.0, 1.0)                       # 0 = off
    assert mcap_ok(100e3, None, None)                                            # unknown: through
    assert not mcap_ok(100e3, None, 40e3) and mcap_ok(100e3, None, 100e3)
    assert not mcap_ok(100e3, 60e3, 900e3)                                       # the trades' own figure wins
    with pytest.raises(ValueError):
        store.set_rule("tester", cid, 2, 15, min_mcap=-1)
    # a watch.sqlite from before the setting: column added, existing clusters keep alerting as before
    old = tmp_path / "old.sqlite"
    WatchStore(old)._db.close()
    db = sqlite3.connect(old)
    db.execute("ALTER TABLE cluster DROP COLUMN min_mcap")
    db.execute("INSERT INTO cluster (owner, target, name, min_wallets, window_min, created) VALUES ('t', ?, 'x', 2, 15, 0)", (KOL,))
    db.commit()
    db.close()
    assert WatchStore(old).clusters_for("t")[0]["min_mcap"] == 0


def test_solscan_supply_is_scaled_and_cross_checked():
    from undertherug.sources.solscan import _supply
    assert _supply({"supply": "1000000000000000", "decimals": 6}) == 1e9
    assert _supply({"supply": "1000000000000000", "decimals": 6, "price": 0.0001, "market_cap": 100_000}) == 1e9
    assert _supply({"supply": "1000000000000000", "decimals": 6, "price": 0.1, "market_cap": 100_000}) is None  # disagree
    assert _supply({"supply": None, "decimals": 6}) is None and _supply({}) is None


# --- overload guard (2026-12-10: ~30 webhook events/s from busy KOL wallets took the site down twice)

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def _spam(b: Builder, ts: int, n: int, wallets) -> None:
    """What busy wallets mostly bring: dust and USDC sent to them, token airdrops, failed swaps, SOL they send."""
    for i in range(n):
        w_ = wallets[i % len(wallets)]
        k = i % 5
        if k == 0:
            b.transfer(ts, STRANGER, w_, 0.0001)                              # dust in
        elif k == 1:
            b.token_send(ts, STRANGER, w_, USDC, 5)                           # stablecoin in
        elif k == 2:
            b.token_send(ts, STRANGER, w_, addr(f"spam{i % 50}"), 1e6)        # airdrop: paid for by the spammer
        elif k == 3:
            b._tx(ts, w_, type_="SWAP", native=[(w_, W["POOL"], 10**9)], error={"InstructionError": [0, "x"]},
                  tokens=[{"fromUserAccount": W["POOL"], "toUserAccount": w_, "mint": MINT, "tokenAmount": 1.0}])
        else:
            b.transfer(ts, w_, STRANGER, 0.05)                                # small SOL out (no auto-add here)


def test_quick_pass_skips_floods_of_non_trades_without_normalizing(tmp_path, monkeypatch):
    import time as _t
    from undertherug import watch as wmod
    from undertherug.sources import helius_normalize
    monkeypatch.setattr(wmod, "FLOOD_EVENTS_PER_HOUR", 10**9)    # this test is about the quick pass, not the mute
    store = WatchStore(tmp_path / "w.sqlite")
    store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    w = Watcher(store, HubRegistry.load(), clock=lambda: T0 + 600)
    calls = []
    real = helius_normalize.normalize_helius_tx
    monkeypatch.setattr(helius_normalize, "normalize_helius_tx", lambda raw: calls.append(1) or real(raw))
    b = Builder()
    _spam(b, T0, 5000, [KOL, SIDE1, SIDE2])
    spam = list(b.txs)
    started = _t.perf_counter()
    assert w.process(spam) == []
    took = _t.perf_counter() - started
    assert calls == [] and w.guard["skipped"] == 5000 and w.guard["kept"] == 0
    assert store._db.execute("SELECT COUNT(*) FROM seen").fetchone()[0] == 0           # no database write per event
    assert took < 1.0, took                                                          # ~40 µs an event here
    # real buys in the same flood still alert
    n = len(b.txs)
    b.swap(T0 + 30, SIDE1, PUMPFUN, 1.0, MINT)
    b.swap(T0 + 40, SIDE2, JUPITER, 2.0, MINT)
    _spam(b, T0 + 50, 200, [KOL, SIDE1, SIDE2])
    fired = w.process(b.txs[n:])
    assert len(fired) == 1 and set(fired[0]["wallets"]) == {SIDE1, SIDE2} and len(calls) == 2
    # a sell is kept (only the wallet can send its tokens away); a relayer-paid buy is kept (the wallet paid SOL)
    n = len(b.txs)
    b.token_send(T0 + 60, SIDE1, W["POOL"], MINT, 10)
    b._tx(T0 + 61, STRANGER, type_="SWAP", native=[(SIDE2, W["POOL"], 10**9)],
          tokens=[{"fromUserAccount": W["POOL"], "toUserAccount": SIDE2, "mint": OTHER, "tokenAmount": 5.0}])
    from undertherug.watch import quick_pass
    active = {KOL, SIDE1, SIDE2}
    assert [quick_pass(t, active)[1] for t in b.txs[n:]] == [True, True]
    assert quick_pass(b.swap(T0, STRANGER, JUPITER, 1.0, MINT), active) == (set(), False)   # not ours at all


def test_flooding_wallet_is_muted_for_the_day_and_comes_back(tmp_path):
    store = WatchStore(tmp_path / "w.sqlite")
    store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    now = [T0 - T0 % 86400 + 10 * 3600]                   # 10:00 UTC
    logs, told, hooks = [], [], FakeHooks()
    w = Watcher(store, HubRegistry.load(), webhooks=hooks, public_url="https://x.test", hook_secret="s" * 32,
                clock=lambda: now[0], log=logs.append)
    w.on_flood = told.append
    assert w.sync() and set(hooks.calls[-1][2]) == {KOL, SIDE1, SIDE2}
    b = Builder()
    _spam(b, now[0], 300, [SIDE1])                        # 300 in an hour: at the limit, still fine
    w.process(b.txs)
    assert w.guard_status()["muted"] == [] and not told
    n = len(b.txs)
    _spam(b, now[0], 50, [SIDE1])                         # over it: muted
    w.process(b.txs[n:])
    st = w.guard_status()
    assert [m["wallet"] for m in st["muted"]] == [SIDE1] and st["muted"][0]["events"] == 301
    assert told and told[0]["wallet"] == SIDE1 and told[0]["clusters"] == ["Planted"]
    assert any("flood guard" in m and SIDE1 in m and "until 00:00 UTC" in m for m in logs)
    assert w.dirty.is_set() and w.sync() and set(hooks.calls[-1][2]) == {KOL, SIDE2}   # off the webhook
    # while muted its buys don't count; the others still alert
    n = len(b.txs)
    b.swap(now[0] + 10, SIDE1, PUMPFUN, 1.0, MINT)
    b.swap(now[0] + 20, KOL, PUMPFUN, 1.0, MINT)
    assert w.process(b.txs[n:]) == []
    n = len(b.txs)
    b.swap(now[0] + 30, SIDE2, PUMPFUN, 1.0, MINT)
    (a,), = [w.process(b.txs[n:])]
    assert set(a["wallets"]) == {KOL, SIDE2}
    # a restart keeps the mute (same UTC day)
    w2 = Watcher(store, HubRegistry.load(), webhooks=hooks, public_url="https://x.test", hook_secret="s" * 32,
                 clock=lambda: now[0], log=logs.append)
    assert SIDE1 not in w2.watched() and [m["wallet"] for m in w2.guard_status()["muted"]] == [SIDE1]
    # next UTC day: back on the webhook, its buys count again
    now[0] += 15 * 3600                                   # 01:00 UTC the next day
    assert SIDE1 in w.watched() and w.guard_status()["muted"] == [] and w.dirty.is_set()
    assert w.sync() and set(hooks.calls[-1][2]) == {KOL, SIDE1, SIDE2}
    assert any("back on the webhook" in m for m in logs)
    n = len(b.txs)
    b.swap(now[0], SIDE1, PUMPFUN, 1.0, OTHER)
    b.swap(now[0] + 5, SIDE2, PUMPFUN, 1.0, OTHER)
    (a,), = [w.process(b.txs[n:])]
    assert set(a["wallets"]) == {SIDE1, SIDE2}


def test_hook_answers_at_once_and_drops_when_the_queue_is_full(tmp_path):
    import queue as _q
    import time as _t
    from undertherug import meter
    store = WatchStore(tmp_path / "w.sqlite")
    store.save_cluster("tester", KOL, "Planted", [(KOL, "target"), (SIDE1, "strong"), (SIDE2, "strong")])
    logs = []
    w = Watcher(store, HubRegistry.load(), clock=lambda: T0 + 600, log=logs.append)
    w.q = _q.Queue(maxsize=2)                              # the ingest thread isn't running: the queue fills
    b = Builder()
    b.swap(T0, SIDE1, PUMPFUN, 1.0, MINT)
    b.swap(T0 + 5, SIDE2, PUMPFUN, 1.0, MINT)
    body = json.dumps(b.txs).encode()
    meter.drain()
    started = _t.perf_counter()
    assert w.accept(body) and w.accept(body)
    assert not w.accept(body) and not w.accept(body)       # full: dropped, never waited on
    assert _t.perf_counter() - started < 0.05
    assert w.guard["dropped"] == 4 and sum(1 for m in logs if "queue full" in m) == 1
    assert meter.drain().get((meter.day(), "helius", "webhook_event")) == 4             # dropped events are billed too
    w.start()                                              # raw bytes are parsed on the ingest thread
    try:
        deadline = _t.monotonic() + 5
        while _t.monotonic() < deadline and not store.alerts_for("tester"):
            _t.sleep(0.02)
        assert len(store.alerts_for("tester")) == 1
    finally:
        w.stop()


def test_sherlock_new_leads_go_to_telegram_for_users_who_switch_it_on(tmp_path, cfg, hubs):
    """Owner, 2026-12-14: Sherlock's leads on Telegram, opt-in, through the alerts bot; no score in the message."""
    import threading
    from undertherug.app import BetaApp, Invites, Usage, make_server
    from undertherug.cache import Cache
    from undertherug.sources import FixtureSource
    from .scenario import build
    from .test_app import CODE_A, CODE_B, SECRET, Client, Gate, _post, write_invites
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    write_invites(tmp_path / "beta.local.toml")
    store, tg = WatchStore(tmp_path / "watch.sqlite"), FakeTelegram()
    tg.username = "utr_alerts_test_bot"
    watcher = Watcher(store, hubs, telegram=tg, clock=lambda: T0 + 600)
    app = BetaApp(Gate(cfg, hubs, src, Cache(tmp_path / "c.sqlite"), None, now, None), Invites(tmp_path / "beta.local.toml"),
                  Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: now, watch=watcher).start()
    app.SHERLOCK_SEND_GAP_S = 0
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        a, bob = Client(port), Client(port)
        a.login(CODE_A)
        bob.login(CODE_B)
        ia, ib = app.invites.check(CODE_A).id, app.invites.check(CODE_B).id
        assert json.loads(a.req("GET", "/api/sherlock/telegram")[2]) == {"configured": True, "linked": False, "on": False}
        assert 'id="rn-tg"' in a.req("GET", "/runners")[2]
        store.link_chat(ia, 111, T0)
        store.link_chat(ib, 222, T0)                       # Bob is connected for cluster alerts but never switched Sherlock on
        s, out = _post(a, "/api/telegram/sherlock", {"on": True})
        assert s == 200 and out == {"configured": True, "linked": True, "on": True}
        st = {"mint": MINT, "symbol": "RUN<x>", "first_fdv": 210_000, "first_score": 84.2, "kols": json.dumps(["Alpha", "Bravo"])}
        assert app._send_lead(st) == 1
        ((chat, text, buttons),) = tg.sent
        assert chat == 111 and "Sherlock · new lead" in text and "$RUN&lt;x&gt;" in text and "$210k" in text
        assert "Alpha, Bravo" in text and MINT in text and "84" not in text and "80" not in text   # no score shown
        assert [b[0] for b in buttons] == ["📈 Chart", "🔎 Sherlock"]
        assert _post(a, "/api/telegram/sherlock", {"on": False})[1]["on"] is False
        tg.sent.clear()
        assert app._send_lead(st) == 0 and tg.sent == []
    finally:
        srv.shutdown()
