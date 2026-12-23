"""Private beta app (`utr serve`): invites, sessions, allowance, queue, pages. Offline (planted scenario,
temp cache and temp usage DB; a real HTTP server on a free port)."""
import http.client
import json
import re
import threading
import time

import pytest

from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server, read_session, sign_session
from undertherug.cache import Cache
from undertherug.refresh import Entry, refresh_list
from undertherug.sources import FixtureSource

from .scenario import W, build

CODE_A, CODE_B, CODE_ADMIN = "tester-a-code-123456", "tester-b-code-654321", "owner-code-abcdefgh"
SECRET = b"x" * 48


def write_invites(path, daily=2, extra=""):
    path.write_text(f"""[invites]
"{CODE_A}" = {{ name = "Alice", plan = "detective", daily_lookups = {daily} }}
"{CODE_B}" = {{ name = "Bob", plan = "detective", daily_lookups = {daily} }}
"{CODE_ADMIN}" = {{ name = "Owner", admin = true }}
{extra}""")


class Client:
    def __init__(self, port):
        self.port, self.cookie = port, None

    def req(self, method, path, body=None, headers=None, origin=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = dict(headers or {})
        if origin:
            h.setdefault("Origin", f"http://127.0.0.1:{self.port}")
        h["Host"] = f"127.0.0.1:{self.port}"
        if self.cookie:
            h["Cookie"] = self.cookie
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read().decode()
        sc = r.getheader("Set-Cookie")
        if sc:
            self.cookie = sc.split(";")[0] if "Max-Age=0" not in sc else None
        return r.status, dict(r.getheaders()), data

    def login(self, code):
        return self.req("POST", "/login", body=f"code={code}",
                        headers={"Content-Type": "application/x-www-form-urlencoded"})

    def lookup(self, address, refresh=False):
        s, _, d = self.req("POST", "/api/lookup", body=json.dumps({"address": address, "refresh": refresh}),
                           headers={"Content-Type": "application/json"})
        return s, json.loads(d)

    def wait(self, address, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            s, _, d = self.req("GET", f"/api/progress/{address}")
            p = json.loads(d)
            if p.get("done") or p.get("error"):
                return p
            time.sleep(0.02)
        raise AssertionError("lookup did not finish")


class Gate(LiveBackend):
    """Holds each lookup until released (to see queueing), or fails on demand."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.release = threading.Event()
        self.release.set()
        self.fail: set = set()
        self.calls: list = []

    def lookup(self, address, refresh, progress):
        self.calls.append(address)
        self.release.wait(30)
        if address in self.fail:
            raise RuntimeError("provider down")
        return super().lookup(address, refresh, progress)


@pytest.fixture
def beta(tmp_path, cfg, hubs):
    txs, labels = build()
    src = FixtureSource(txs, labels)
    now = src.latest_ts + 60
    reports = tmp_path / "reports"
    refresh_list([Entry(W["TARGET"], "Planted KOL")], cfg, hubs, reports, source=src, now_ts=now, log=lambda s: None)
    inv_path = tmp_path / "beta.local.toml"
    write_invites(inv_path)
    backend = Gate(cfg, hubs, src, Cache(tmp_path / "test_cache.sqlite"), None, now, str(reports))
    app = BetaApp(backend, Invites(inv_path), Usage(tmp_path / "usage.sqlite"), SECRET, clock=lambda: now).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app, backend, srv.server_address[1], inv_path
    backend.release.set()
    srv.shutdown()
    srv.server_close()


def test_sessions_sign_and_expire():
    v = sign_session(SECRET, "abc", 1000)
    assert read_session(SECRET, v, 1000 + 60) == "abc"
    assert read_session(SECRET, v, 1000 + 31 * 86400) is None          # expired
    assert read_session(b"y" * 48, v, 1100) is None                    # other secret
    assert read_session(SECRET, v.replace("abc", "abd"), 1100) is None  # tampered
    assert read_session(SECRET, "garbage", 1100) is None


def test_sign_in_flow_and_access_control(beta):
    app, _, port, inv_path = beta
    c = Client(port)
    s, h, body = c.req("GET", "/")                            # signed out: the public landing page
    assert s == 200 and 'data-page="landing"' in body and 'action="/login"' in body
    v = re.search(r'/static/app\.js\?v=([0-9a-f]{10})"', body)             # a new file version gets a new URL
    assert v and c.req("GET", f"/static/app.js?v={v.group(1)}")[0] == 200
    s, h, _ = c.req("GET", "/alerts")
    assert s == 303 and h["Location"] == "/"                       # the sign-in page is plain /
    s, _, body = c.req("GET", f"/w/{W['CHILD1']}")                 # never scanned: a sign-up prompt, not a report
    assert s == 404 and 'data-page="missing"' in body
    assert c.req("GET", "/api/progress/" + W["TARGET"])[0] == 401
    s, _, body = c.login("wrong-code-000000000")
    assert s == 401 and "isn't valid" in body and c.cookie is None
    s, h, _ = c.login(CODE_A)
    assert s == 303 and "HttpOnly" in h["Set-Cookie"] and "SameSite=Lax" in h["Set-Cookie"]
    s, h, body = c.req("GET", "/")
    assert s == 200 and "Alice" in body and "Planted KOL" in body
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    # a tampered cookie is no session
    good = c.cookie
    c.cookie = good[:-2] + ("aa" if not good.endswith("aa") else "bb")
    assert 'data-page="landing"' in c.req("GET", "/")[2] and c.req("GET", "/alerts")[0] == 303
    # revoking the code (editing the file) signs the tester out on the next request
    c.cookie = good
    time.sleep(0.01)
    write_invites(inv_path)
    inv_path.write_text(inv_path.read_text().replace(f'"{CODE_A}"', '"someone-else-code-1"'))
    assert 'data-page="landing"' in c.req("GET", "/")[2] and c.req("GET", "/alerts")[0] == 303


def test_posts_need_same_origin_and_json(beta):
    _, _, port, _ = beta
    c = Client(port)
    c.login(CODE_A)
    body = json.dumps({"address": W["CHILD1"]})
    assert c.req("POST", "/api/lookup", body=body, headers={"Content-Type": "application/json"}, origin=False)[0] == 403
    assert c.req("POST", "/api/lookup", body=body, headers={"Content-Type": "application/json",
                                                             "Origin": "https://evil.example"})[0] == 403
    assert c.req("POST", "/api/lookup", body=body, headers={"Content-Type": "text/plain"})[0] == 415
    assert c.lookup("not-an-address")[0] == 400


def test_lookup_runs_shows_progress_then_report_and_counts_once(beta):
    app, backend, port, _ = beta
    c = Client(port)
    c.login(CODE_A)
    a = W["CHILD1"]
    s, _, body = c.req("GET", f"/w/{a}")
    assert s == 200 and "Look up this wallet" in body
    s, out = c.lookup(a)
    assert s == 202 and out["status"] == "queued"
    p = c.wait(a)
    assert p["done"] and p["fraction"] == 1.0
    s, _, page = c.req("GET", f"/w/{a}")
    assert s == 200 and 'data-page="results"' in page and '"back":"/"' in page and 'data-search' in page
    rep = json.loads(c.req("GET", f"/api/report/{a}")[2])
    assert rep["target"] == a and rep["refresh"]["stale"] is False
    assert app.usage.used(app.invites.check(CODE_A).id, app.clock()) == 1
    s, out = c.lookup(a)                       # fresh report: nothing to do, nothing charged
    assert out["status"] == "ready" and app.usage.used(app.invites.check(CODE_A).id, app.clock()) == 1
    assert backend.calls == [a]


def test_daily_limit_admin_and_free_kol_reports(beta):
    app, _, port, _ = beta
    c = Client(port)
    c.login(CODE_A)
    for a in (W["CHILD1"], W["CHILD2"]):
        assert c.lookup(a)[0] == 202
        c.wait(a)
    s, out = c.lookup(W["SIB1"])
    assert s == 429 and "resets at midnight UTC" in out["error"]
    s, _, page = c.req("GET", f"/w/{W['TARGET']}")         # KOL list report: free to view
    assert s == 200 and 'data-page="results"' in page and '"name":"Planted KOL"' in page
    owner = Client(port)
    owner.login(CODE_ADMIN)
    assert owner.lookup(W["SIB1"])[0] == 202                 # admin: no limit
    owner.wait(W["SIB1"])


def test_queue_shares_jobs_and_refunds_failures(beta):
    app, backend, port, _ = beta
    a, b = Client(port), Client(port)
    a.login(CODE_A)
    b.login(CODE_B)
    backend.release.clear()                                   # hold the worker
    assert a.lookup(W["CHILD1"])[0] == 202
    s, out = a.lookup(W["CHILD2"])
    assert s == 202 and out["position"] == 1
    s, out = b.lookup(W["CHILD2"])                            # same wallet: joins, not charged
    assert out["status"] == "joined"
    p = json.loads(b.req("GET", f"/api/progress/{W['CHILD2']}")[2])
    assert p["queued"] and p["ahead"] == 1
    s, _, page = b.req("GET", f"/w/{W['CHILD2']}")
    assert "Looking up" in page and f"/api/progress/{W['CHILD2']}" in page
    backend.fail.add(W["CHILD2"])
    backend.release.set()
    p = a.wait(W["CHILD2"])
    assert p["error"] and "provider down" in p["error"]
    ida, idb = app.invites.check(CODE_A).id, app.invites.check(CODE_B).id
    assert app.usage.used(ida, app.clock()) == 1             # CHILD1 counted, failed CHILD2 refunded
    assert app.usage.used(idb, app.clock()) == 0
    s, _, page = a.req("GET", f"/w/{W['CHILD2']}")
    assert 'data-page="notyet"' in page and '"failed":"RuntimeError: provider down"' in page


def test_login_attempts_are_limited(beta):
    _, _, port, _ = beta
    c = Client(port)
    codes = [c.login(f"bad-code-{i:012d}")[0] for i in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    assert c.login(CODE_A)[0] == 429                          # even a good code waits out the window


def test_invites_must_be_long(tmp_path):
    p = tmp_path / "beta.local.toml"
    p.write_text('[invites]\n"short" = { name = "x" }\n')
    with pytest.raises(ValueError):
        Invites(p)


def test_landing_map_is_anonymous(beta):
    app, _, port, _ = beta
    s, _, body = Client(port).req("GET", "/")
    assert s == 200 and 'data-page="landing"' in body
    demo = json.loads(body.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])["demo"]
    assert demo and all(p["a"].startswith("w") and len(p["a"]) < 5 for p in demo)
    assert not any("kol" in p or "kav" in p for p in demo)  # no names, no pictures on the landing board
    assert "/avatars/" not in body
    for name in ("CHILD1", "SIB1", "TARGET", "PARENT"):
        assert W[name] not in body, name


def test_result_shows_even_without_a_cache(tmp_path, cfg, hubs):
    """A lookup that ran with no history cache (fixture, --no-cache) must still show its report afterwards."""
    txs, labels = build()
    src = FixtureSource(txs, labels)
    now = src.latest_ts + 60
    inv_path = tmp_path / "beta.local.toml"
    write_invites(inv_path)
    app = BetaApp(LiveBackend(cfg, hubs, src, None, None, now, None), Invites(inv_path), Usage(tmp_path / "u.sqlite"),
                  SECRET, clock=lambda: now).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        c.login(CODE_A)
        assert c.lookup(W["CHILD1"])[0] == 202
        c.wait(W["CHILD1"])
        s, _, page = c.req("GET", f"/w/{W['CHILD1']}")
        assert s == 200 and 'data-page="results"' in page
        assert c.lookup(W["CHILD1"])[1]["status"] == "ready"        # fresh: not charged again
    finally:
        srv.shutdown()
        srv.server_close()


def test_landing_showcase_uses_the_lookup_but_names_no_one(beta, tmp_path, monkeypatch):
    from undertherug.kols import KolDB, normalize
    app, _, port, _ = beta
    landing = lambda: json.loads(Client(port).req("GET", "/")[2].split('<script id="data" type="application/json">', 1)[1]
                                 .split("</script>", 1)[0])
    assert landing()["showcase"] is None                                     # default: anonymous
    kdir = tmp_path / "kols"
    db = KolDB(kdir)
    db.save([normalize({"wallet_address": W["TARGET"], "name": "Jack Example", "image_url": f"https://cabalspy.xyz/images/{W['TARGET']}.png",
                        "twitter": "https://x.com/jackex", "type": "kol"})])
    db.download_avatars(get=lambda url: b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
    monkeypatch.setenv("UTR_KOLS_DIR", str(kdir))
    monkeypatch.setenv("UTR_SHOWCASE", W["TARGET"])
    app._demo = None
    d = landing()
    assert d["showcase"] == {"name": "A Top KOL", "anon": True, "photo": "/showcase-avatar"}  # unnamed, blurred photo
    assert d["demo_counts"]["likely"] >= 1 and all(p["a"].startswith("w") for p in d["demo"])
    body = Client(port).req("GET", "/")[2]
    for leak in ("Planted KOL", "Jack Example", "jackex", "/avatars/", W["TARGET"]):
        assert leak not in body, leak                                         # no name, no address-bearing URL
    import urllib.request as ur
    with ur.urlopen(f"http://127.0.0.1:{port}/showcase-avatar") as r:   # served signed out, by a plain URL
        assert r.headers["Content-Type"] == "image/png" and r.read().startswith(b"\x89PNG")
    monkeypatch.delenv("UTR_SHOWCASE")
    app._demo = None
    assert landing()["showcase"] is None
    for name in ("CHILD1", "SIB1", "PARENT"):
        assert W[name] not in body, name                                      # linked wallets stay anonymous


def test_landing_counts_transactions_live(beta):
    app, backend, port, _ = beta
    get = lambda: json.loads(Client(port).req("GET", "/")[2].split('<script id="data" type="application/json">', 1)[1]
                             .split("</script>", 1)[0])
    assert get()["tx_count"] == 0                                             # empty cache: the page hides the stat
    c = Client(port)
    c.login(CODE_A)
    c.lookup(W["CHILD1"])
    c.wait(W["CHILD1"])
    app._txc = None                                                           # skip the 10-minute refresh
    n = get()["tx_count"]
    assert n > 0 and n == backend.cache.stats()["txs"]                        # grows with every lookup


def test_kol_cards_match_their_results_page(beta, tmp_path):
    """The home page's strong/possible counts come from the report as scored now, like its results page, not from
    the counts index.json kept when the report was saved (stale after a scoring change)."""
    import re
    app, _, port, _ = beta
    ix_path = tmp_path / "reports" / "index.json"
    ix = json.loads(ix_path.read_text())
    ix["wallets"][0]["bands"] = {"likely": 999, "possible": 999, "weak": 0}   # saved under an older scoring
    ix_path.write_text(json.dumps(ix))
    c = Client(port)
    c.login(CODE_A)
    home = c.req("GET", "/")[2]
    page = c.req("GET", f"/w/{W['TARGET']}")[2]
    card = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', home).group(1))["kols"]["groups"][0][0]
    res = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page).group(1))
    assert card["bands"] == res["summary"]["side_bands"] and card["bands"]["likely"] != 999


def test_refresh_waits_an_hour_then_charges_one_lookup(beta, tmp_path):
    app, backend, port, _ = beta
    c = Client(port)
    c.login(CODE_A)
    made = int((tmp_path / "reports" / f"{W['TARGET']}.json").stat().st_mtime)
    backend.now_ts = made + 1800                                   # looked up 30 min ago
    import re
    left = lambda: json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>',
                                        c.req("GET", "/")[2]).group(1))["left"]
    page = c.req("GET", f"/w/{W['TARGET']}")[2]
    assert '"can":false' in page and 'id="r-refresh"' in page
    before = left()
    s, out = c.lookup(W["TARGET"], refresh=True)
    assert s == 200 and out["status"] == "ready" and not backend.calls   # nothing fetched...
    assert left() == before                                        # ...and nothing charged
    backend.now_ts = made + 2 * 3600                               # two hours later: a refresh runs
    assert '"can":true' in c.req("GET", f"/w/{W['TARGET']}")[2]
    s, out = c.lookup(W["TARGET"], refresh=True)
    assert s == 202 and out["status"] == "queued" and left() == before - 1


def test_leaderboard_is_cached_ranked_by_profit_and_links_reports(beta):
    from undertherug.kols import fetch_leaderboard, leaderboard_row
    import re
    app, backend, port, _ = beta
    entry = lambda a, name, pnl, vol: {"wallet": a, "profile": {"name": name, "twitter": f"https://x.com/{name}"},
                                       "period_stats": {"realized_pnl_usd": pnl, "realized_pnl": pnl / 100, "total_volume_usd": vol,
                                                        "total_txn": 10}, "period_win_rate_distribution": {"win_rate_percentage": 50}}
    # untrusted rows: bad addresses dropped, NaN and junk numbers become None, names cleaned
    assert leaderboard_row({"wallet": "nope"}) is None
    odd = leaderboard_row(entry(W["CHILD1"], "x\u202eevil", float("nan"), "abc"))
    assert odd["pnl_usd"] is None and odd["volume_usd"] is None and odd["name"] == "xevil"   # control chars stripped
    pages = [{"success": True, "data": {"leaderboard": [entry(W["CHILD1"], "Small", 10, 900)],
                                         "pagination": {"has_more": True, "next_cursor": W["CHILD1"]}}},
             {"success": True, "data": {"leaderboard": [entry(W["TARGET"], "Big", 5000, 100)], "pagination": {"has_more": False}}}]
    urls = []
    rows = fetch_leaderboard("k", "7d", get=lambda url, key: (urls.append(url), pages[len(urls) - 1])[1])
    assert [r["name"] for r in rows] == ["Small", "Big"] and "cursor=" in urls[1] and "period=7d" in urls[0]
    calls = []
    backend.leaderboard = lambda period: (calls.append(period), rows)[1]
    c = Client(port)
    assert c.req("GET", "/leaderboard")[0] in (302, 303)                           # signed in only
    c.login(CODE_A)
    s, _, page = c.req("GET", "/leaderboard?period=7d")
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page).group(1))
    assert s == 200 and 'href="/leaderboard"' in page
    assert [r["name"] for r in data["rows"]] == ["Big", "Small"]                  # by profit, not CabalSpy's volume order
    assert data["total"] == 2                                                      # every row sent; the page sorts
    assert data["rows"][0]["bands"] is not None and data["rows"][1]["bands"] is None   # Big has a saved report
    c.req("GET", "/leaderboard?period=7d")
    assert calls == ["7d"]                                                         # cached: one CabalSpy request
    c.req("GET", "/leaderboard?period=bogus")
    assert calls == ["7d"]                                                         # unknown period -> 7d, still cached
    backend.leaderboard = lambda period: (_ for _ in ()).throw(RuntimeError("CabalSpy answered 429"))
    app._lb["7d"]["fetched_at"] -= 7 * 3600                                        # past the 6 h TTL
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>',
                                c.req("GET", "/leaderboard?period=7d")[2]).group(1))
    assert len(data["rows"]) == 2 and "429" in data["error"]                       # stale board kept, error shown
    saved = app.usage.kv_get("leaderboard:7d")
    app.usage.kv_put("leaderboard:7d", dict(saved, fetched_at=saved["fetched_at"] - 7 * 3600))
    app._lb.clear()                                                                # a restart: memory is empty...
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>',
                                c.req("GET", "/leaderboard?period=7d")[2]).group(1))
    assert len(data["rows"]) == 2 and "429" in data["error"]                       # ...the saved board still shows


def test_home_sorts_and_pages_kols_and_saved_wallets(beta, tmp_path, monkeypatch):
    """Home: KOL cards sorted on the server (strong links / PnL / A-Z), paged, a trader's wallets never split;
    the tester's saved wallets paged A-Z. Only page 1 is in the page; the rest come from /api/home/*."""
    import shutil
    from undertherug.kols import KolDB, normalize
    from .scenario import addr
    app, backend, port, _ = beta
    reports = tmp_path / "reports"
    ix = json.loads((reports / "index.json").read_text())
    src = reports / ix["wallets"][0]["file"]
    n = app.HOME_KOLS_PER + 6                                 # 30 traders + a 3-wallet one: two pages
    kols, bands, prof = [], {}, []
    for i in range(n):
        a = addr(f"kol{i}")
        shutil.copy(src, reports / f"{a}.json")
        kols.append({"address": a, "name": f"Kol {i:02d}", "status": "ok", "file": f"{a}.json", "bands": None})
        bands[a] = {"likely": i % 7, "possible": i, "weak": 0}
        prof.append({"wallet_address": a, "name": f"Kol {i:02d}", "twitter": f"https://x.com/kol{i}", "type": "kol"})
    trio = [addr(f"trio{i}") for i in range(3)]
    for i, a in enumerate(trio):
        shutil.copy(src, reports / f"{a}.json")
        kols.append({"address": a, "name": "Trio", "status": "ok", "file": f"{a}.json", "bands": None})
        bands[a] = {"likely": 1, "possible": 0, "weak": 0}          # 3 strong in all: a mid-table trader
        prof.append({"wallet_address": a, "name": "Trio", "twitter": "https://x.com/" + ("Trio" if i else "trio"), "type": "kol"})
    ix["wallets"] = kols                                       # the planted KOL drops out: only these listed
    (reports / "index.json").write_text(json.dumps(ix))
    db = KolDB(tmp_path / "kols")
    db.save([normalize(r) for r in prof])
    monkeypatch.setenv("UTR_KOLS_DIR", str(tmp_path / "kols"))
    monkeypatch.setattr(app, "card_bands", lambda a, memo=False: bands.get(a))
    lb = []
    backend.leaderboard = lambda period: (lb.append(period), [{"address": kols[i]["address"], "pnl_usd": float(i * 100)}
                                                              for i in (3, 9, 20)] + [{"address": trio[0], "pnl_usd": 950.0}])[1]
    c = Client(port)
    c.login(CODE_A)
    data = lambda: json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', c.req("GET", "/")[2]).group(1))
    api = lambda path: json.loads(c.req("GET", path)[2])
    flat = lambda P: [r["address"] for g in P["groups"] for r in g]

    first = data()["kols"]
    assert first["sort"] == "strong" and first["page"] == 1 and first["pages"] == 2 and first["total"] == n + 1
    assert len(first["groups"]) == app.HOME_KOLS_PER and not lb      # strong sort: no CabalSpy call
    p2 = api("/api/home/kols?sort=strong&page=2")
    every = first["groups"] + p2["groups"]
    assert len(every) == n + 1 and len(set(flat(first)) | set(flat(p2))) == n + 3
    key = lambda g: (-sum(bands[r["address"]]["likely"] for r in g), -sum(bands[r["address"]]["possible"] for r in g))
    assert [key(g) for g in every] == sorted(key(g) for g in every)  # most strong first, ties by possible
    trio_g = [g for g in every if any(r["address"] in trio for r in g)]
    assert len(trio_g) == 1 and sorted(r["address"] for r in trio_g[0]) == sorted(trio)   # one card, any-case handle

    az = api("/api/home/kols?sort=az")["groups"] + api("/api/home/kols?sort=az&page=2")["groups"]
    names = [g[0]["name"] for g in az]
    assert names == sorted(names, key=str.lower) and names.count("Trio") == 1

    pnl = api("/api/home/kols?sort=pnl")
    assert pnl["sort"] == "pnl" and lb == ["30d"]
    top = [g[0]["name"] for g in pnl["groups"][:4]]
    assert top == ["Kol 20", "Trio", "Kol 09", "Kol 03"]               # 2000 > 950 > 900 > 300
    rest = [g[0]["name"] for g in pnl["groups"][4:]]
    assert rest == sorted(rest)                                        # no PnL: last, by name
    api("/api/home/kols?sort=pnl&page=2")
    assert lb == ["30d"]                                               # the board is cached

    assert api("/api/home/kols?sort=bogus&page=99")["sort"] == "strong"
    assert api("/api/home/kols?page=99")["page"] == 2 and api("/api/home/kols?page=x")["page"] == 1

    # saved wallets: the tester's own names, A-Z, 20 a page; never another tester's
    m = app.HOME_SAVED_PER + 5
    inv_a, inv_b = app.invites.check(CODE_A), app.invites.check(CODE_B)
    for i in range(m):
        assert app.name_wallet(inv_a, addr(f"mine{i}"), f"Desk {m - i:02d}")[0] == 200
    app.usage.set_name(inv_a.id, kols[0]["address"], "Not shown", 0)   # a listed KOL keeps its public name
    app.usage.set_name(inv_b.id, addr("bobs"), "Bob's own", 0)
    s1 = data()["saved"]
    assert s1["page"] == 1 and s1["pages"] == 2 and s1["total"] == m and len(s1["saved"]) == app.HOME_SAVED_PER
    s2 = api("/api/home/saved?page=2")
    got = [r["name"] for r in s1["saved"] + s2["saved"]]
    assert got == sorted(got) and len(got) == m and "Not shown" not in got and "Bob's own" not in got
    assert "Bob's own" not in c.req("GET", "/")[2]
    gone = s1["saved"][0]                                              # Remove on the home page: an empty name
    assert _post(c, "/api/wallet/name", {"address": gone["address"], "name": ""})[0] == 200
    after = api("/api/home/saved")
    assert after["total"] == m - 1 and gone["address"] not in [r["address"] for r in after["saved"]]


def test_testers_name_their_own_wallets_privately(beta):
    """A tester can name a wallet that isn't a listed KOL; only they see the name (report, search, home list)."""
    app, backend, port, _ = beta
    a, b = Client(port), Client(port)
    a.login(CODE_A)
    b.login(CODE_B)
    assert a.lookup(W["SIB1"])[0] == 202 and a.wait(W["SIB1"]).get("done")
    post = lambda c, body: c.req("POST", "/api/wallet/name", body=json.dumps(body), headers={"Content-Type": "application/json"})
    report = lambda c, w: json.loads(c.req("GET", f"/api/report/{w}")[2])
    assert report(a, W["SIB1"])["kol"] is False and report(a, W["SIB1"])["my_name"] is None
    s, _, out = post(a, {"address": W["SIB1"], "name": "  Desk ‮whale  "})
    assert s == 200 and json.loads(out)["name"] == "Desk whale"
    assert report(a, W["SIB1"])["my_name"] == "Desk whale"
    assert report(b, W["SIB1"])["my_name"] is None                                 # private to the tester
    sugg = lambda c, q: json.loads(c.req("GET", f"/api/kols?q={q}")[2])["results"]
    assert sugg(a, "desk")[0] == {"address": W["SIB1"], "name": "Desk whale", "handle": None, "avatar": None, "mine": True}
    assert not any(r.get("mine") for r in sugg(b, "desk"))
    assert json.loads(a.req("GET", "/api/find?q=Desk%20whale")[2])["address"] == W["SIB1"]
    assert "Desk whale" in a.req("GET", "/")[2] and "Desk whale" not in b.req("GET", "/")[2]
    assert post(a, {"address": W["TARGET"], "name": "Mine now"})[0] == 409            # a listed KOL keeps its name
    assert post(a, {"address": "nope", "name": "x"})[0] == 400
    assert post(a, {"address": W["SIB1"], "name": ""})[0] == 200 and report(a, W["SIB1"])["my_name"] is None
    assert report(a, W["TARGET"])["kol"] is True


def _post(c, path, body):
    s, _, d = c.req("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
    return s, json.loads(d)


def test_admin_dashboard_activity_and_testers(beta, tmp_path):
    app, backend, port, _ = beta
    alice, owner = Client(port), Client(port)
    alice.login(CODE_A)
    owner.login(CODE_ADMIN)
    # testers never see it: same 404 as a missing page, and the nav link only shows for admins
    assert alice.req("GET", "/admin")[0] == 404 and alice.req("GET", "/api/admin")[0] == 404
    assert _post(alice, "/api/admin/testers/create", {"name": "Mallory"})[0] == 404
    assert 'href="/admin"' not in alice.req("GET", "/")[2] and 'href="/admin"' in owner.req("GET", "/")[2]
    s, _, body = owner.req("GET", "/admin")
    assert s == 200 and 'data-page="admin"' in body
    # activity: Alice's lookup shows up with her name, in her row and the feed
    alice.lookup(W["CHILD1"])
    alice.wait(W["CHILD1"])
    d = json.loads(owner.req("GET", "/api/admin")[2])
    a = next(t for t in d["testers"] if t["name"] == "Alice")
    assert (a["today"], a["total"], a["daily_lookups"], a["source"]) == (1, 1, 2, "file") and a["seen"]
    assert d["summary"]["today"] == 1 and d["daily"][-1]["n"] == 1 and len(d["daily"]) == 14
    assert d["log"][0]["who"] == "Alice" and d["log"][0]["address"] == W["CHILD1"]
    # create a tester: the code is shown once and only its hash is stored
    assert _post(owner, "/api/admin/testers/create", {"name": "  "})[0] == 400
    assert _post(owner, "/api/admin/testers/create", {"name": "Sam", "daily_lookups": 500})[0] == 400
    s, out = _post(owner, "/api/admin/testers/create", {"name": "Sam", "daily_lookups": 3})
    assert s == 200 and re.fullmatch(r"utr-[a-z2-9]{5}-[a-z2-9]{5}-[a-z2-9]{5}", out["code"])
    raw = (tmp_path / "usage.sqlite").read_bytes()
    assert out["code"].encode() not in raw
    sam = Client(port)
    assert sam.login(out["code"])[0] == 303
    s, _, body = sam.req("GET", "/")
    assert s == 200 and "Sam" in body and "3 of 3 lookups left today" in body
    # pause: signed out on the next request, can't sign back in; resume restores both
    assert _post(owner, "/api/admin/testers/update", {"id": out["id"], "disabled": True})[0] == 200
    assert sam.req("GET", "/")[2].count('data-page="landing"') == 1
    assert Client(port).login(out["code"])[0] == 401
    assert _post(owner, "/api/admin/testers/update", {"id": out["id"], "disabled": False, "daily_lookups": 7, "name": "Sam B"})[0] == 200
    assert "7 of 7 lookups left today" in sam.req("GET", "/")[2]
    # a new code: the old one stops working
    s, nc = _post(owner, "/api/admin/testers/code", {"id": out["id"]})
    assert s == 200 and nc["code"] != out["code"]
    assert Client(port).login(out["code"])[0] == 401 and Client(port).login(nc["code"])[0] == 303
    # file testers: name, limit and pause apply over the file; their code stays in the file; admins aren't editable
    aid = app.invites.check(CODE_A).id
    assert _post(owner, "/api/admin/testers/update", {"id": aid, "daily_lookups": 10, "name": "Alice K"})[0] == 200
    assert "9 of 10 lookups left today" in alice.req("GET", "/")[2] and app.invites.by_id(aid).name == "Alice K"
    assert _post(owner, "/api/admin/testers/code", {"id": aid})[0] == 400
    oid = app.invites.check(CODE_ADMIN).id
    assert _post(owner, "/api/admin/testers/update", {"id": oid, "disabled": True})[0] == 400
    assert _post(owner, "/api/admin/testers/update", {"id": "nobody"})[0] == 404
    # plans: a new tester is Rookie (1 a day); a plan change brings that plan's lookups; bad plans are refused
    assert d["plans"][0] == {"key": "rookie", "name": "Rookie", "daily_lookups": 1, "clusters": 2}
    assert _post(owner, "/api/admin/testers/create", {"name": "Ann", "plan": "gold"})[0] == 400
    s, ann = _post(owner, "/api/admin/testers/create", {"name": "Ann"})
    assert s == 200 and app.invites.by_id(ann["id"]).plan == "rookie" and app.invites.by_id(ann["id"]).daily_lookups == 1
    assert _post(owner, "/api/admin/testers/update", {"id": ann["id"], "plan": "chief", "daily_lookups": 10})[0] == 200
    inv = app.invites.by_id(ann["id"])
    assert (inv.plan, inv.daily_lookups, inv.clusters) == ("chief", 10, 20)
    assert app.usage.tester(ann["id"])["daily_lookups"] is None          # the plan's own number: follows the plan
    row = next(t for t in json.loads(owner.req("GET", "/api/admin")[2])["testers"] if t["id"] == ann["id"])
    assert (row["plan"], row["daily_lookups"]) == ("chief", 10)
    assert _post(owner, "/api/admin/testers/update", {"id": aid, "plan": "rookie"})[0] == 200   # file tester
    assert (app.invites.by_id(aid).plan, app.invites.by_id(aid).daily_lookups) == ("rookie", 1)
    assert _post(owner, "/api/admin/testers/update", {"id": aid, "disabled": True})[0] == 200
    assert alice.req("GET", "/api/admin")[0] == 401 and Client(port).login(CODE_A)[0] == 401
    names = {t["name"]: t for t in json.loads(owner.req("GET", "/api/admin")[2])["testers"]}
    assert names["Alice K"]["disabled"] and names["Sam B"]["source"] == "app" and names["Owner"]["admin"]
    # cross-site writes are refused like everywhere else
    s, _, _ = owner.req("POST", "/api/admin/testers/create", body=json.dumps({"name": "X"}),
                        headers={"Content-Type": "application/json"}, origin=False)
    assert s == 403


def test_waitlist_signup_referrals_and_invites(beta):
    """The waitlist is closed to new signups (open sign-up replaced it); people already on it can still be invited."""
    app, backend, port, _ = beta
    anon = Client(port)
    s, _, body = anon.req("GET", "/")
    assert 'id="wl-form"' not in body and 'id="su-tg"' in body and "Invite-only" not in body
    assert "Join the waitlist" not in body and "Sign up" in body
    assert _post(anon, "/api/waitlist", {"x": "late"})[0] == 401            # no public join any more
    assert anon.req("GET", "/api/waitlist?code=x")[0] != 200
    assert app.join_waitlist("1.1.1.1", {"x": ""})[0] == 400
    assert app.join_waitlist("1.1.1.1", {"x": "@ok_name", "telegram": "ab"})[0] == 400       # Telegram too short
    s, early = app.join_waitlist("1.1.1.1", {"x": "https://x.com/Early_Bird?s=21", "wants": "Cooker\x00 please"})
    assert s == 200 and early["position"] == 1 and early["waiting"] == 1 and set(early) == {"status", "position", "waiting", "referrals", "counted", "ref", "tg"}
    assert app.join_waitlist("1.1.1.1", {"x": "@early_bird"})[0] == 409                      # same handle, any case
    s, ref = app.join_waitlist("2.2.2.2", {"x": "referrer"})
    s, fr = app.join_waitlist("3.3.3.3", {"x": "friend", "telegram": "t.me/friend_tg", "ref": ref["ref"]})
    assert s == 200 and fr["position"] == 3
    st = app.waitlist_status(ref["ref"])
    assert (st["position"], st["referrals"], st["counted"]) == (2, 1, 0)                     # joined, not counted yet
    # the admin sees the list (handles, Telegram, wants) and invites the friend; testers can't
    alice, owner = Client(port), Client(port)
    alice.login(CODE_A)
    owner.login(CODE_ADMIN)
    d = json.loads(owner.req("GET", "/api/admin")[2])
    w = {x["x_handle"]: x for x in d["waitlist"]}
    assert w["early_bird"]["wants"] == "Cooker  please" and w["friend"]["telegram"] == "friend_tg" and d["summary"]["waitlist"] >= 3
    assert _post(alice, "/api/admin/waitlist/invite", {"id": w["friend"]["id"]})[0] == 404
    s, out = _post(owner, "/api/admin/waitlist/invite", {"id": w["friend"]["id"], "daily_lookups": 2})
    assert s == 200 and out["name"] == "@friend"
    assert _post(owner, "/api/admin/waitlist/invite", {"id": w["friend"]["id"]})[0] == 400  # once
    assert app.waitlist_status(fr["ref"])["status"] == "invited"
    # the referral counts only once the friend signs in AND opens a report (or runs a lookup): then referrer jumps the line
    friend = Client(port)
    assert friend.login(out["code"])[0] == 303
    friend.req("GET", "/")
    assert app.waitlist_status(ref["ref"])["counted"] == 0
    assert friend.req("GET", f"/w/{W['TARGET']}")[0] == 200
    st = app.waitlist_status(ref["ref"])
    assert (st["counted"], st["position"]) == (1, 1)
    # remove and restore someone still waiting
    assert _post(owner, "/api/admin/waitlist/remove", {"id": w["early_bird"]["id"]})[0] == 200
    assert app.waitlist_status(early["ref"])["status"] == "removed"
    assert _post(owner, "/api/admin/waitlist/remove", {"id": w["early_bird"]["id"], "restore": True})[0] == 200
    assert _post(owner, "/api/admin/waitlist/remove", {"id": w["friend"]["id"]})[0] == 400   # invited: not removable


class FakeTelegram:
    def __init__(self):
        self.username, self.sent = "utr_admin_test_bot", []

    def send(self, chat_id, text, buttons=(), html=False):
        self.sent.append((chat_id, text))


def _drain(bot):
    while not bot._out.empty():
        bot._send(*bot._out.get_nowait())


def test_admin_bot_links_notifies_and_answers(beta):
    from undertherug.admin_bot import AdminBot
    app, backend, port, _ = beta
    tg = FakeTelegram()
    bot = app.admin_bot = AdminBot(tg, app.usage.path, clock=app.clock).attach(app)
    alice, owner, anon = Client(port), Client(port), Client(port)
    alice.login(CODE_A)
    owner.login(CODE_ADMIN)
    assert _post(alice, "/api/admin/bot/link", {})[0] == 404                    # testers can't link it
    assert json.loads(owner.req("GET", "/api/admin")[2])["bot"] == {
        "configured": True, "username": "utr_admin_test_bot", "status": "starting", "linked": False}
    s, out = _post(owner, "/api/admin/bot/link", {})
    assert s == 200 and out["url"].startswith("https://t.me/utr_admin_test_bot?start=")
    code = out["url"].split("start=")[1]
    # strangers get one line; a used or wrong code doesn't link anyone
    bot.handle_update({"message": {"chat": {"id": 999, "type": "private"}, "text": "/stats"}})
    bot.handle_update({"message": {"chat": {"id": 999, "type": "private"}, "text": "/start nope"}})
    assert [t for c, t in tg.sent if c == 999] == ["This bot is private.", "That link has expired. Open /admin on the site and connect the bot again."]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": f"/start {code}"}})
    assert tg.sent[-1][0] == 42 and "Connected" in tg.sent[-1][1]
    bot.handle_update({"message": {"chat": {"id": 1000, "type": "private"}, "text": f"/start {code}"}})  # one use only
    assert tg.sent[-1] == (1000, "That link has expired. Open /admin on the site and connect the bot again.")
    assert json.loads(owner.req("GET", "/api/admin")[2])["bot"]["linked"] is True
    # a waitlist signup, then that person's first sign-in after the invite
    app.join_waitlist("9.9.9.9", {"x": "newperson", "wants": "Cooker <b>pls</b>"})
    _drain(bot)
    assert "@newperson" in tg.sent[-1][1] and "Cooker &lt;b&gt;pls&lt;/b&gt;" in tg.sent[-1][1] and "#1 of 1" in tg.sent[-1][1]
    wid = json.loads(owner.req("GET", "/api/admin")[2])["waitlist"][0]["id"]
    inv_code = _post(owner, "/api/admin/waitlist/invite", {"id": wid})[1]["code"]
    n = len(tg.sent)
    Client(port).login(inv_code)
    Client(port).login(inv_code)
    _drain(bot)
    assert len(tg.sent) == n + 1 and "@newperson</b> signed in for the first time" in tg.sent[-1][1]
    # a failed lookup
    backend.fail.add(W["CHILD2"])
    alice.lookup(W["CHILD2"])
    alice.wait(W["CHILD2"])
    _drain(bot)
    assert "Lookup failed" in tg.sent[-1][1] and "provider down" in tg.sent[-1][1]
    # commands
    for cmd, want in (("/stats", "Lookups:"), ("/waitlist", "Nobody is waiting."), ("/today", "Today's X pick"), ("/help", "/stats")):
        bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": cmd}})
        assert want in tg.sent[-1][1], (cmd, tg.sent[-1][1])
    assert _post(owner, "/api/admin/bot/test", {})[0] == 200 and "Admin bot test" in tg.sent[-1][1]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": "/stop"}})
    assert bot.chats() == [] and _post(owner, "/api/admin/bot/test", {})[0] in (400, 429)


def test_admin_deletes_a_person_so_they_can_start_over(beta):
    app, backend, port, _ = beta
    anon, owner, alice = Client(port), Client(port), Client(port)
    owner.login(CODE_ADMIN)
    alice.login(CODE_A)
    s, st = app.join_waitlist("9.9.9.9", {"x": "retry_me"})
    wid = json.loads(owner.req("GET", "/api/admin")[2])["waitlist"][0]["id"]
    code = _post(owner, "/api/admin/waitlist/invite", {"id": wid})[1]["code"]
    me = Client(port)
    me.login(code)
    me.req("GET", f"/w/{W['TARGET']}")
    assert _post(me, "/api/wallet/name", {"address": W["CHILD1"], "name": "mine"})[0] == 200
    iid = app.invites.check(code).id
    assert app.usage.names_for(iid) and app.usage.milestone(iid, "view", 0) is False   # data exists
    # only admins; file testers stay in the file
    assert _post(alice, "/api/admin/delete", {"waitlist_id": wid})[0] == 404
    assert _post(owner, "/api/admin/delete", {"id": app.invites.check(CODE_A).id})[0] == 400
    assert _post(owner, "/api/admin/delete", {"waitlist_id": 99999})[0] == 404
    # delete via the waitlist entry: the tester and their data go too
    s, out = _post(owner, "/api/admin/delete", {"waitlist_id": wid})
    assert s == 200 and out["tester"] == iid and out["waitlist"] == 1
    assert me.req("GET", "/api/admin")[0] == 401 and Client(port).login(code)[0] == 401
    assert app.usage.names_for(iid) == {} and app.usage.tester(iid) is None and app.usage.waitlist() == []
    assert all(t["id"] != iid for t in json.loads(owner.req("GET", "/api/admin")[2])["testers"])
    # the same handle can sign up again, fresh
    s, again = app.join_waitlist("9.9.9.9", {"x": "retry_me"})
    assert s == 200 and again["position"] == 1 and again["ref"] != st["ref"]
    # delete a tester made on /admin directly (no waitlist entry)
    t = _post(owner, "/api/admin/testers/create", {"name": "Temp"})[1]
    assert _post(owner, "/api/admin/delete", {"id": t["id"]})[1]["tester"] == t["id"] and app.usage.tester(t["id"]) is None


def _png(w, h):
    import struct
    import zlib
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x10" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def app_js_text():
    from pathlib import Path
    return (Path(__file__).resolve().parent.parent / "undertherug" / "static" / "app.js").read_text()


def _raw_status(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path)
    r = conn.getresponse()
    r.read()
    return r.status


def test_funnel_and_api_usage(beta, monkeypatch):
    from undertherug import meter
    from undertherug.admin_bot import AdminBot
    app, backend, port, _ = beta
    meter.drain()
    anon, owner = Client(port), Client(port)
    owner.login(CODE_ADMIN)
    # funnel: two signups (one via the other's link), one invited and active
    _, a = app.join_waitlist("9.9.9.9", {"x": "first_one"})
    app.join_waitlist("9.9.9.9", {"x": "second_one", "ref": a["ref"]})
    wid = next(w["id"] for w in app.usage.waitlist() if w["x_handle"] == "second_one")
    code = _post(owner, "/api/admin/waitlist/invite", {"id": wid})[1]["code"]
    me = Client(port)
    me.login(code)
    me.req("GET", f"/w/{W['TARGET']}")
    F = json.loads(owner.req("GET", "/api/admin")[2])["funnel"]
    assert F["waitlist"] == [["Joined the waitlist", 2], ["Connected Telegram", 0], ["Invited", 1], ["Signed in", 1]]
    steps = dict(F["testers"])
    assert steps["Testers"] == 3 and steps["Signed in"] == 1 and steps["Opened a report or ran a lookup"] == 1
    assert steps["Came back after 7+ days"] == 0
    assert F["sources"] == {"referral": 1, "direct": 1}
    assert F["referrers"] == [{"handle": "first_one", "joined": 1, "counted": 1}]   # their friend tried it
    # API usage: counted per provider and kind, saved, credits estimated, survives in the DB
    meter.add("helius", "enhanced", 3)
    meter.add("helius", "rpc", 50)
    meter.add("helius", "webhook_event", 7)
    meter.add("solscan", "api", 4)
    meter.add("cabalspy", "leaderboard", 2)
    U = json.loads(owner.req("GET", "/api/admin")[2])["api"]
    T = U["days"][-1]
    assert len(U["days"]) == 14 and T["day"] == meter.day()
    assert (T["helius"], T["credits"], T["solscan"], T["cabalspy"]) == (60, 3 * 100 + 50 + 7, 4, 2)
    assert U["month_credits"] >= 357 and U["plan_credits"] == 10_000_000 and meter.drain() == {}
    # the admin bot: a daily summary once, and a spike warning once a day
    tg = FakeTelegram()
    bot = app.admin_bot = AdminBot(tg, app.usage.path, clock=app.clock).attach(app)
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"},
                                   "text": "/start " + bot.link_url(app.invites.check(CODE_ADMIN).id).split("start=")[1]}})
    app._usage_messages()
    app._usage_messages()
    _drain(bot)
    assert sum("API usage" in t for _, t in tg.sent) == 1
    meter.add("helius", "enhanced", 4000)                                         # ~400k credits today: a spike
    app.flush_meter()
    app._usage_messages()
    app._usage_messages()
    _drain(bot)
    assert sum("usage spike" in t for _, t in tg.sent) == 1
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": "/stats"}})
    assert "API today: Helius" in tg.sent[-1][1]
    assert "Solscan this month: ~400 CU of 20,000,000" in tg.sent[-1][1]                 # 4 calls x 100 CU, estimated
    assert U["solscan"] == {"month_cu": 400, "plan_cu": 20_000_000, "live": None} and T["solscan_cu"] == 400
    # Solscan's own numbers: checked at most hourly, kept when a check fails, a warning once a day when low
    calls = []

    def fetch():
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("Solscan HTTP 500")
        return {"used": 18_500_000, "remaining": 1_500_000, "total_24h": 90_000, "requests_24h": 900,
                "reset": "2026-12-01", "renew": "2026-12-01", "end": "2027-01-01"}
    app.solscan_usage_fetch = fetch
    assert app.check_solscan()["remaining"] == 1_500_000 and app.check_solscan()["remaining"] == 1_500_000
    assert len(calls) == 1                                                           # the second was the saved copy
    app.check_solscan(force=True)
    L = app.check_solscan(force=True)
    assert len(calls) == 3 and L["remaining"] == 1_500_000 and "HTTP 500" in L["error"]
    live = json.loads(owner.req("GET", "/api/admin")[2])["api"]["solscan"]["live"]
    assert live["used"] == 18_500_000 and live["error"]
    app._usage_messages()
    app._usage_messages()
    _drain(bot)
    assert sum("Solscan CU running low" in t for _, t in tg.sent) == 1              # 7.5% left
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": "/stats"}})
    assert "Solscan CU left: 1,500,000 of 20,000,000" in tg.sent[-1][1]


def test_weekly_refresh_covers_viewed_kols_with_old_reports(beta):
    app, backend, port, _ = beta
    app.report_age_h = lambda a: 200 if app.saved(a) else None
    assert app.nightly_plan() == [(W["TARGET"], "X pick")]                     # today's X pick: refreshed nightly
    app.xpick = lambda swap=False: None
    assert app.nightly_plan() == []                                            # on the list but nobody looked
    c = Client(port)
    c.login(CODE_A)
    c.req("GET", f"/w/{W['TARGET']}")                                          # someone looks at it
    assert app.nightly_plan() == [(W["TARGET"], "weekly")]
    app.report_age_h = lambda a: 30 if app.saved(a) else None
    assert app.nightly_plan() == []                                            # under a week old: not yet


def test_build_log_queue_goes_to_the_admin_bot_one_at_a_time(beta, tmp_path, monkeypatch):
    from undertherug import buildlog
    from undertherug.admin_bot import AdminBot
    app, backend, port, _ = beta
    d = tmp_path / "bl"
    (d / "images").mkdir(parents=True)
    (d / "images" / "build-log-1.png").write_bytes(_png(1600, 900))
    (d / "posts.md").write_text("# Build log\n\n---\n\n## #1 First\n\n> Build log #1: hello.\n>\n> Second line.\n\n"
                                "Image: build-log-1.png\n\n## #2 Second\n\n> Build log #2: no image.\n\n")
    monkeypatch.setattr(buildlog, "DIR", d)
    assert [(p["n"], p["text"], p["image"]) for p in buildlog.posts()] == [
        (1, "Build log #1: hello.\n\nSecond line.", "build-log-1.png"), (2, "Build log #2: no image.", None)]
    assert buildlog.image("../x.png") is None

    class TG(FakeTelegram):
        def send(self, chat_id, text, buttons=(), html=False):
            self.sent.append(("text", chat_id, text, list(buttons)))

        def send_photo(self, chat_id, png, caption="", buttons=(), html=True, filename=""):
            self.sent.append(("photo", chat_id, caption, list(buttons), png[:8]))

        def answer_callback(self, cb, text=None):
            self.sent.append(("answer", text))
    tg = TG()
    owner, alice = Client(port), Client(port)
    owner.login(CODE_ADMIN)
    alice.login(CODE_A)
    assert app.buildlog_send()[0] == 400                                   # no admin bot yet
    bot = app.admin_bot = AdminBot(tg, app.usage.path, clock=app.clock).attach(app)
    assert app.buildlog_send()[1]["error"] == "Connect the admin bot first."
    code = _post(owner, "/api/admin/bot/link", {})[1]["url"].split("start=")[1]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": f"/start {code}"}})
    assert app.buildlog_due(app.clock())                                   # never sent: the first goes right away
    assert _post(alice, "/api/admin/buildlog/send", {})[0] == 404
    s, out = _post(owner, "/api/admin/buildlog/send", {})
    assert s == 200 and out == {"ok": True, "sent": 1, "left": 1}
    _drain(bot)
    kind, chat, cap, buttons, sig = tg.sent[-1]
    assert (kind, chat, sig) == ("photo", 42, b"\x89PNG\r\n\x1a\n") and "<pre>Build log #1: hello.\n\nSecond line.</pre>" in cap
    assert [b[0] for b in buttons] == ["✍️ Open on X", "⏭ Next one now"] and "1 more in the queue" in cap
    st = json.loads(owner.req("GET", "/api/admin")[2])["buildlog"]
    assert (st["sent"], st["total"], st["next"]["n"]) == (2 - 1, 2, 2)
    assert not app.buildlog_due(app.clock() + 3600)                        # not again within the gap
    # Next one now (a post with no image goes as text), then the queue is empty
    bot.handle_update({"callback_query": {"id": "c", "data": "bl:next", "message": {"chat": {"id": 42}, "message_id": 3}}})
    _drain(bot)
    assert tg.sent[-1][0] == "text" and "Build log #2: no image." in tg.sent[-1][2] and "last one" in tg.sent[-1][2]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": "/buildlog"}})
    assert "All 2 build-log posts are sent" in tg.sent[-1][2]
    assert not app.buildlog_due(app.clock() + 86400 * 3)


def test_shipped_build_log_posts_pass_the_x_checker():
    import re
    from undertherug.buildlog import image, posts
    from undertherug.xdrafts import BRAND, DISCLAIMER, banned_words, tweet_len
    ps = posts()
    assert len(ps) >= 8 and [p["n"] for p in ps] == list(range(1, len(ps) + 1))
    for p in ps:
        assert tweet_len(p["text"]) <= 280, p["n"]
        plain = BRAND.sub(" ", p["text"].replace(DISCLAIMER, " ")).lower()
        assert not [w for w in banned_words() if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", plain)], p["n"]
        assert not re.search(r"[1-9A-HJ-NP-Za-km-z]{32,44}", p["text"])          # no full addresses
        assert image(p["image"]) is not None, p["n"]


def test_daily_jabs_go_to_the_admin_bot_one_at_a_time_then_the_model_if_on(beta, tmp_path, monkeypatch):
    from undertherug import jabs
    from undertherug.admin_bot import AdminBot
    app, backend, port, _ = beta
    d = tmp_path / "jabs"
    d.mkdir()
    (d / "posts.md").write_text("# Jabs\n\n---\n\n## #1 One\n\n> First jab.\n>\n> undertherug.io\n\n"
                                "## #2 Two\n\n> Second jab.\n\n")
    monkeypatch.setattr(jabs, "DIR", d)
    monkeypatch.delenv("UTR_JAB_HOUR", raising=False)
    monkeypatch.delenv("UTR_JAB_MODEL", raising=False)

    class TG(FakeTelegram):
        def send(self, chat_id, text, buttons=(), html=False):
            self.sent.append(("text", chat_id, text, list(buttons)))

        def answer_callback(self, cb, text=None):
            self.sent.append(("answer", text))
    tg = TG()
    owner, alice = Client(port), Client(port)
    owner.login(CODE_ADMIN)
    alice.login(CODE_A)
    bot = app.admin_bot = AdminBot(tg, app.usage.path, clock=app.clock).attach(app)
    assert app.jab_send()[1]["error"] == "Connect the admin bot first."
    code = _post(owner, "/api/admin/bot/link", {})[1]["url"].split("start=")[1]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": f"/start {code}"}})
    st = json.loads(owner.req("GET", "/api/admin")[2])["jabs"]
    assert (st["total"], st["sent"], st["hour_utc"], st["next"]["n"], st["model"]) == (2, 0, 21, 1, None)
    assert app.jab_due(app.clock())                                        # never sent: the first goes right away
    assert _post(alice, "/api/admin/jab/send", {})[0] == 404
    s, out = _post(owner, "/api/admin/jab/send", {})
    assert s == 200 and out == {"ok": True, "sent": 1, "left": 1}
    _drain(bot)
    kind, chat, cap, buttons = tg.sent[-1]
    assert (kind, chat) == ("text", 42) and "Today's jab</b> #1" in cap and "<pre>First jab.\n\nundertherug.io</pre>" in cap
    assert [b[0] for b in buttons] == ["✍️ Open on X", "⏭ Next one now"] and buttons[1][1] == "cb:jb:next"
    assert "1 more in the queue" in cap
    assert app.usage.kv_get("buildlog:sent") is None                       # the build log's queue is untouched
    assert not app.jab_due(app.clock() + 3600)                             # not again within the gap
    later = app.clock() - app.clock() % 86400 + 2 * 86400 + 21 * 3600     # 21:00 UTC, two days on
    assert app.jab_due(later) and not app.jab_due(later + 3600)            # 21:00 UTC only
    bot.handle_update({"callback_query": {"id": "c", "data": "jb:next", "message": {"chat": {"id": 42}, "message_id": 3}}})
    _drain(bot)
    assert "Second jab." in tg.sent[-1][2] and "last one" in tg.sent[-1][2]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": "/jab"}})
    assert "All 2 jabs are sent" in tg.sent[-1][2]
    assert not app.jab_due(app.clock() + 86400 * 3)
    # model later: on only with UTR_JAB_MODEL + ANTHROPIC_API_KEY, once the queue is empty, and only if it passes
    monkeypatch.setenv("UTR_JAB_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    answers = iter(["Ten wallets, one funder, zero shame. undertherug.io"])
    monkeypatch.setattr(jabs, "model_jab", lambda *a, **k: next(answers))
    assert app.jab_status()["next"]["n"] is None and app.jab_due(later + 86400)
    s, out = _post(owner, "/api/admin/jab/send", {})
    assert s == 200 and out["model"] == "claude-haiku-5-5"
    _drain(bot)
    assert "zero shame" in tg.sent[-1][2] and "Model-written" in tg.sent[-1][2]
    bad = iter(["Same person, @someone, scam.", "Still a scam."])
    monkeypatch.setattr(jabs, "model_jab", lambda *a, **k: next(bad))
    s, out = _post(owner, "/api/admin/jab/send", {})
    assert s == 502 and "checker" in out["error"]
    _drain(bot)
    assert "nothing was sent" in tg.sent[-1][2]


def test_jab_checker():
    from undertherug.jabs import check
    assert check("Ten wallets, one funder. undertherug.io") == []
    assert check("Hi @UnderTheRugIO fans") == []
    assert any("banned" in e for e in check("Bundled, then rugged."))
    assert any("banned" in e for e in check("Our AI judge says hi."))
    assert any("account" in e for e in check("Looking at you, @somekol"))
    assert any("links" in e for e in check("See https://example.com"))
    assert any("address" in e for e in check("Wallet 8deJ9xeUvXSJwicYptA9mHsU2rN2pDx37KWzkDkEXhU6"))
    assert any("characters" in e for e in check("x" * 281))
    assert check("  ") == ["The jab is empty."]


def test_shipped_jabs_pass_the_x_checker():
    from undertherug.jabs import check, posts
    ps = posts()
    assert len(ps) >= 20 and [p["n"] for p in ps] == list(range(1, len(ps) + 1))
    for p in ps:
        assert check(p["text"]) == [], (p["n"], check(p["text"]))


def test_report_counts_are_memoized_until_the_report_changes(beta):
    """Pages listing many KOLs read each report's counts from a memo keyed by its version stamp, so they don't
    decompress and parse every report on each request (that stalled the whole site)."""
    app, backend, port, _ = beta
    calls = []
    real = backend.saved
    backend.saved = lambda a: (calls.append(a), real(a))[1]
    first = app.card_bands(W["TARGET"])
    assert first and first.get("likely", 0) >= 1 and len(calls) == 1
    assert app.card_bands(W["TARGET"]) == first and app.report_age_h(W["TARGET"]) is not None and len(calls) == 1
    backend.saved_version = lambda a: 12345                                    # the report changed
    assert app.card_bands(W["TARGET"]) == first and len(calls) == 2
    assert app.card_bands(W["TARGET"]) == first and len(calls) == 2


def test_report_counts_survive_a_restart_and_refresh_in_the_background(beta, tmp_path):
    """A restart (every deploy) reads the counts saved in the usage DB instead of parsing every report inside the
    first page request; an old entry for an unchanged report is answered at once and re-read in the background."""
    app, backend, port, _ = beta
    backend.saved_version = lambda a: 777
    first = app.card_bands(W["TARGET"])
    assert first and app.usage.kv_get("rinfo:" + W["TARGET"])["ver"] == [777, None]
    calls = []
    real = backend.saved
    backend.saved = lambda a: (calls.append(a), real(a))[1]
    app._bands.clear()                                                         # as after a restart
    assert app.card_bands(W["TARGET"]) == first and calls == []
    # an hour later: served from the memo right away, re-read once in the background
    t, ver, info = app._bands[W["TARGET"]]
    app._bands[W["TARGET"]] = (t - app.INFO_MAX_S - 1, ver, info)
    assert app.card_bands(W["TARGET"]) == first
    deadline = time.time() + 10
    while not calls and time.time() < deadline:
        time.sleep(0.02)
    assert calls == [W["TARGET"]]
    # a changed report is re-read right away
    backend.saved_version = lambda a: 778
    assert app.card_bands(W["TARGET"]) == first and calls.count(W["TARGET"]) == 2


def _get_bytes(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("GET", path)
    r = conn.getresponse()
    return r.status, dict(r.getheaders()), r.read()


def _page_data(body):
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', body, re.S).group(1))


def test_every_saved_report_is_public_signed_out(beta):
    """Owner, 2026-12-03: any saved report opens at /w/<address> for anyone. Signed out it's the full report, with
    sign-up prompts instead of Watch/Refresh, and none of the testers' private data."""
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())          # no private files in this test (the real ones are never read here)
    anon, alice = Client(port), Client(port)
    alice.login(CODE_A)
    assert _post(alice, "/api/wallet/name", {"address": W["CHILD1"], "name": "Alices secret label"})[0] == 200
    s, _, body = anon.req("GET", f"/w/{W['TARGET']}")
    assert s == 200 and 'data-page="results"' in body and "Sign up free" in body and 'id="r-pub"' in body  # banner slot
    d = _page_data(body)
    assert d["guest"] is True and d["target"] == W["TARGET"] and d["rookie"] == {"lookups": 1, "clusters": 2}
    assert W["CHILD1"] in body and "strongly linked on-chain" in body
    for private in ("Alices secret label", "Alice", "api_calls", "my_name", "timings", "same person", '"watch"', '"refresh"'):
        assert private not in body, private
    assert '<meta property="og:title" content="Planted KOL: ' in body
    assert W["TARGET"] not in app.usage.viewed_since("2000-01-01")   # signed-out views don't schedule refreshes
    # signed out: nothing that costs a lookup or touches an account
    assert anon.lookup(W["TARGET"], refresh=True)[0] == 401
    assert anon.req("GET", f"/api/report/{W['TARGET']}")[0] == 401
    assert anon.req("GET", "/alerts")[0] == 303
    # a wallet nobody scanned: a sign-up prompt (404), never a lookup
    s, _, body = anon.req("GET", f"/w/{W['CHILD2']}")
    assert s == 404 and 'data-page="missing"' in body and _page_data(body)["address"] == W["CHILD2"]
    assert backend.calls == []
    assert anon.req("GET", "/w/not-an-address")[0] == 404
    # a non-KOL wallet someone looked up is public too (owner's call), without anyone's private name for it
    backend.release.set()
    alice.lookup(W["CHILD1"])
    alice.wait(W["CHILD1"])
    s, _, body = anon.req("GET", f"/w/{W['CHILD1']}")
    assert s == 200 and _page_data(body)["guest"] is True and "Alices secret label" not in body
    # signed in, the same link is the full results page (Watch, Refresh, private names)
    s, _, body = alice.req("GET", f"/w/{W['CHILD1']}")
    assert s == 200 and "Alices secret label" in body and '"guest"' not in body


def test_private_wallets_are_never_public(beta, tmp_path, monkeypatch):
    app, backend, port, _ = beta
    priv = tmp_path / "exclude.txt"
    priv.write_text(f"# the owner's own wallet\n{W['TARGET']}\n")
    monkeypatch.setenv("UTR_PUBLIC_EXCLUDE", str(priv))
    monkeypatch.chdir(tmp_path)                 # no validation files here
    app._excl = None
    anon, alice = Client(port), Client(port)
    s, _, body = anon.req("GET", f"/w/{W['TARGET']}")
    assert s == 404 and 'data-page="missing"' in body and "Planted KOL" not in body  # looks like "not scanned yet"
    assert _raw_status(port, f"/w/{W['TARGET']}/card.png") == 404
    assert app.card(W["TARGET"]) is None and app.public_candidates() == [] and app.xpick() is None
    alice.login(CODE_A)
    s, _, body = alice.req("GET", f"/w/{W['TARGET']}")                    # signed in: unchanged, but no share card
    assert s == 200 and "/card.png" not in body and "static/brand/og-card.png" in body


def test_share_cards_drawn_on_the_server_and_redrawn_only_on_change(beta):
    pytest.importorskip("PIL")
    import struct
    from undertherug import sharecard
    if not sharecard.available():
        pytest.skip("this Pillow can't read the site's woff2 fonts")
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    t = W["TARGET"]
    key = app.card(t)
    assert key and len(key) == 16
    s, h, png = _get_bytes(port, f"/w/{t}/card.png?v={key}")
    assert s == 200 and h["Content-Type"] == "image/png" and h["Cache-Control"] == "public, max-age=86400"
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (1200, 630)
    page = Client(port).req("GET", f"/w/{t}")[2]
    assert f'<meta property="og:image" content="https://undertherug.io/w/{t}/card.png?v={key}">' in page
    # the same report again: same key, nothing redrawn
    data = app.public_report_data(t)
    assert sharecard.ensure(app.cards, t, data, None) == (key, False)
    # what the card shows changes (a name, a count): a new key and a new drawing
    k2, drew = sharecard.ensure(app.cards, t, dict(data, name="Renamed KOL"), None)
    assert drew and k2 != key and app.cards.png(t)[1] == k2
    # a tester's private name is never on a card: the card reads the public page data only
    facts = sharecard.card_facts(dict(data, my_name="Alices secret label"), None)
    assert "Alices secret label" not in json.dumps(facts)
    # a refresh that changes nothing on the card: the backfill skips it (same saved report, same stamp)
    app.cards.set_src(t, app._card_src(t))
    n = app.cards.stats()["cards"]
    app._draw_cards()
    assert app.cards.stats()["cards"] == n and app.cards.png(t)[1] == k2


def test_without_pillow_pages_keep_the_default_preview(beta, monkeypatch):
    from undertherug import sharecard
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    monkeypatch.setattr(sharecard, "_ok", False)
    assert app.card(W["TARGET"]) is None
    s, _, body = Client(port).req("GET", f"/w/{W['TARGET']}")
    assert s == 200 and "static/brand/og-card.png" in body and "/card.png?v=" not in body
    assert _raw_status(port, f"/w/{W['TARGET']}/card.png") == 404


def test_old_public_links_redirect_to_the_report(beta):
    """Today's three is retired (owner, 2026-12-03): /r/<kol>, old per-report links and their cards move to /w/."""
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    rid = app.public.add(W["TARGET"], "Planted KOL", "2026-01-01", app.clock())
    app.public.publish(rid, "Planted KOL", {"target": W["TARGET"]}, app.clock())
    anon = Client(port)
    for old, new in ((f"/r/planted-kol", f"/w/{W['TARGET']}"), (f"/r/{rid}-planted-kol", f"/w/{W['TARGET']}"),
                     (f"/r/{rid}", f"/w/{W['TARGET']}"), ("/r/planted-kol/card.png", f"/w/{W['TARGET']}/card.png"),
                     (f"/r/{rid}/card.png", f"/w/{W['TARGET']}/card.png"), ("/reports", "/")):
        s, h, _ = anon.req("GET", old)
        assert s == 301 and h["Location"] == new, old
    assert anon.req("GET", "/r/nobody-here")[0] == 404
    app._excl = (app.clock(), {W["TARGET"]})                     # marked private later: the old link goes nowhere
    assert anon.req("GET", "/r/planted-kol")[0] == 404


def test_daily_x_pick_drafts_to_the_admin_bot(beta, monkeypatch):
    from undertherug.admin_bot import AdminBot
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)    # template drafts only: no model call in tests
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())

    class TG(FakeTelegram):
        def send(self, chat_id, text, buttons=(), html=False):
            self.sent.append((chat_id, text, list(buttons)))

        def send_photo(self, chat_id, png, caption="", buttons=(), html=True, filename=""):
            self.sent.append((chat_id, caption, list(buttons), png))

        def edit(self, chat_id, mid, text, buttons=(), html=True):
            self.sent.append(("edit", text, list(buttons)))

        def answer_callback(self, cb, text=None):
            self.sent.append(("answer", text, []))
    tg = TG()
    bot = app.admin_bot = AdminBot(tg, app.usage.path, clock=app.clock).attach(app)
    owner, alice = Client(port), Client(port)
    owner.login(CODE_ADMIN)
    alice.login(CODE_A)
    code = _post(owner, "/api/admin/bot/link", {})[1]["url"].split("start=")[1]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": f"/start {code}"}})
    # one pick a day, at random from looked-up KOLs with a strong link; the same all day
    X = json.loads(owner.req("GET", "/api/admin")[2])["xpick"]
    assert X["pick"]["name"] == "Planted KOL" and X["pick"]["url"] == f"/w/{W['TARGET']}" and X["candidates"] == 1
    assert app.xpick()["address"] == W["TARGET"]
    assert _post(owner, "/api/admin/xpick/swap", {})[0] == 400                     # nobody else to pick
    for path in ("swap", "draft", "refresh"):
        assert _post(alice, f"/api/admin/xpick/{path}", {})[0] == 404             # admins only
    n = len(tg.sent)
    assert _post(owner, "/api/admin/xpick/draft", {}) == (200, {"ok": True})
    _drain(bot)
    msgs = tg.sent[n:]
    assert "X draft" in msgs[0][1] and "Planted KOL" in msgs[0][1]
    from undertherug import sharecard
    if sharecard.available():
        assert msgs[0][3][:8] == b"\x89PNG\r\n\x1a\n"                             # the share card comes with it
    posts = msgs[1:]
    assert "<pre>Today's report: Planted KOL" in posts[0][1] and "strongly linked on-chain" in posts[0][1]
    assert f"https://undertherug.io/w/{W['TARGET']}" in posts[-1][1] and "Not financial advice." in posts[-1][1]
    assert W["TARGET"] not in " ".join(m[1] for m in msgs[:-1])                   # wallets are shortened in posts
    labels = [b[0] for b in posts[-1][2]]
    assert labels == ["✍️ Open 1/ on X", "✅ Posted", "⏭ Skip"] and posts[-1][2][0][1].startswith("https://x.com/intent/post?text=")
    # once per pick and day; /admin and /today show it as drafted
    assert "Already drafted" in _post(owner, "/api/admin/xpick/draft", {})[1]["note"]
    X = json.loads(owner.req("GET", "/api/admin")[2])
    assert X["xpick"]["pick"]["draft"] and len(X["x"]["rows"]) == 1 and "facts" not in X["x"]["rows"][0]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": "/today"}})
    _drain(bot)
    assert "Today's X pick" in tg.sent[-1][1] and "drafted" in tg.sent[-1][1]
    # Posted from Telegram (admin chats only), then Undo from the admin page
    did = X["x"]["rows"][0]["id"]
    cb = lambda chat, data: bot.handle_update({"callback_query": {"id": "c", "data": data, "message": {"chat": {"id": chat}, "message_id": 7}}})
    cb(999, f"xp:{did}")
    assert tg.sent[-1] == ("answer", "Not allowed.", []) and app.xdrafts.get(did)["status"] == "drafted"
    cb(42, f"xp:{did}")
    assert app.xdrafts.get(did)["status"] == "posted"
    X = json.loads(owner.req("GET", "/api/admin")[2])["x"]                  # posted ones are cleared from /admin
    assert (X["rows"], X["done"]) == ([], 1)
    assert _post(owner, "/api/admin/x/status", {"id": did, "status": "drafted"})[1]["status"] == "drafted"
    assert [r["id"] for r in json.loads(owner.req("GET", "/api/admin")[2])["x"]["rows"]] == [did]
    _post(owner, "/api/admin/x/status", {"id": did, "status": "skipped"})
    assert json.loads(owner.req("GET", "/api/admin")[2])["x"]["rows"] == []


def test_kols_page_is_public_and_keeps_private_wallets_out(beta):
    """/kols: every KOL with a report, free to browse signed out (owner, 2026-12-03); the landing and public pages link
    it from a KOLs pill, next to one Sign up / Sign in button."""
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    anon = Client(port)
    s, _, body = anon.req("GET", "/kols")
    d = _page_data(body)
    assert s == 200 and 'data-page="kols"' in body and d["guest"] is True and d["total"] == 1
    assert d["groups"][0][0]["address"] == W["TARGET"] and d["groups"][0][0]["name"] == "Planted KOL"
    s, _, js = anon.req("GET", "/api/kols/list?sort=az&page=1")
    assert s == 200 and json.loads(js)["sort"] == "az" and json.loads(js)["total"] == 1
    app._excl = (app.clock(), {W["TARGET"]})                                 # the owner's own wallet: left out
    assert _page_data(anon.req("GET", "/kols")[2])["total"] == 0
    assert json.loads(anon.req("GET", "/api/kols/list")[2])["total"] == 0
    landing = anon.req("GET", "/")[2]
    assert 'href="/kols"' in landing and landing.count('nav-sign') == 1 and ">Sign in</a>" not in landing
    app._excl = (app.clock(), set())
    report = anon.req("GET", f"/w/{W['TARGET']}")[2]
    assert 'href="/kols"' in report and ">Sign in</a>" not in report
    alice = Client(port)
    alice.login(CODE_A)
    s, _, body = alice.req("GET", "/kols")                                   # signed in: same list, their own bar
    assert s == 200 and _page_data(body)["guest"] is False


UA_PERSON = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"


def test_public_report_views_counted_apart_from_refreshes(beta):
    """G1: signed-out views of /w/ reports are counted per day and report, once per visitor, bots left out, and
    never feed report_view (so crawlers can't pull reports into the weekly refresh). No raw IP is stored."""
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    app.trust_proxy = True
    view = lambda ip, ua=UA_PERSON, path=f"/w/{W['TARGET']}", method="GET": Client(port).req(
        method, path, headers={"CF-Connecting-IP": ip, **({"User-Agent": ua} if ua else {})})[0]
    assert view("203.0.113.7") == 200 and view("203.0.113.7") == 200       # same visitor twice: one view
    assert view("203.0.113.8") == 200
    for bot in ("Twitterbot/1.0", "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
                "TelegramBot (like TwitterBot)", "curl/8.4.0", "python-requests/2.31", None,
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/120.0 Safari/537.36"):
        assert view("198.51.100.1", bot) == 200
    assert view("203.0.113.9", method="HEAD") == 200                       # link checkers' HEAD: not a view
    assert view("203.0.113.9", path=f"/w/{W['CHILD2']}") == 404             # nothing saved there: not counted
    pv = app.usage.public_views("2000-01-01")
    assert pv["days"] == [{"day": Usage.day(app.clock()), "views": 2, "visitors": 2}]
    assert pv["top"] == [{"address": W["TARGET"], "views": 2}]
    assert W["TARGET"] not in app.usage.viewed_since("2000-01-01")        # never feeds the weekly refresh
    rows = app.usage._db.execute("SELECT * FROM public_view").fetchall()
    assert rows and not any("203.0.113" in str(r) for r in rows)          # only keyed hashes, never the IP
    # signed in, a view is the usual report_view (refresh), not a public one
    alice = Client(port)
    alice.login(CODE_A)
    alice.req("GET", f"/w/{W['TARGET']}", headers={"User-Agent": UA_PERSON})
    assert app.usage.public_views("2000-01-01")["top"][0]["views"] == 2
    # /admin: views per day (14 days, gaps filled) and the most-viewed reports with their names
    admin = Client(port)
    admin.login(CODE_ADMIN)
    d = json.loads(admin.req("GET", "/api/admin")[2])["public_views"]
    assert len(d["days"]) == 14 and d["today"] == 2 and d["week"] == 2
    assert d["top"] == [{"address": W["TARGET"], "views": 2, "name": "Planted KOL"}]
    # a wallet that later goes private drops off the admin list too
    app._excl = (app.clock(), {W["TARGET"]})
    assert app.public_views_data()["top"] == []


def test_public_pages_have_search_basics_in_plain_html(beta):
    """G2: signed-out /w/ and /kols carry title, one h1, meta description and a canonical without ?src= in the HTML
    the server sends (not only from JS). Signed-in pages stay as they were."""
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    anon = Client(port)
    s, _, body = anon.req("GET", f"/w/{W['TARGET']}?src=x")
    n = _page_data(body)["summary"]["side_bands"]["likely"]
    word = "wallet" if n == 1 else "wallets"
    assert s == 200 and f"<title>Planted KOL: {n} {word} strongly linked on-chain · UnderTheRug</title>" in body
    assert body.count("<h1") == 1 and f'<h1 id="r-h1"><em>{n} {word}</em> strongly linked to Planted KOL.</h1>' in body
    assert f'<meta name="description" content="Planted KOL: {n} {word} strongly linked on-chain. ' in body
    assert f'<link rel="canonical" href="https://undertherug.io/w/{W["TARGET"]}">' in body and "same person" not in body
    s, _, body = anon.req("GET", "/kols?src=tg&sort=az")
    assert s == 200 and body.count("<h1") == 1 and "<title>Solana KOL side wallets" in body
    assert '<meta name="description" content="Side wallet reports for Solana KOLs' in body
    assert '<link rel="canonical" href="https://undertherug.io/kols">' in body
    alice = Client(port)
    alice.login(CODE_A)
    for path in (f"/w/{W['TARGET']}", "/kols"):                       # signed in: unchanged, nothing for crawlers
        body = alice.req("GET", path)[2]
        assert 'rel="canonical"' not in body and 'name="description"' not in body


def test_sitemap_lists_public_reports_only_and_robots_points_to_it(beta, tmp_path, monkeypatch):
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    alice = Client(port)
    alice.login(CODE_A)
    alice.lookup(W["CHILD1"])                                          # a non-KOL lookup: public too (owner's call)
    alice.wait(W["CHILD1"])
    s, h, body = Client(port).req("GET", "/sitemap.xml")
    assert s == 200 and h["Content-Type"].startswith("application/xml")
    import xml.etree.ElementTree as ET
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls = {u.find("s:loc", ns).text: u.find("s:lastmod", ns) for u in ET.fromstring(body).findall("s:url", ns)}
    assert set(urls) == {"https://undertherug.io/", "https://undertherug.io/kols", "https://undertherug.io/runners",
                         f"https://undertherug.io/w/{W['TARGET']}", f"https://undertherug.io/w/{W['CHILD1']}"}
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", urls[f"https://undertherug.io/w/{W['TARGET']}"].text)
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", urls[f"https://undertherug.io/w/{W['CHILD1']}"].text)
    # a wallet in the owner's private files (the real exclusions path) never shows up
    priv = tmp_path / "exclude.txt"
    priv.write_text(f"# the owner's own wallet\n{W['CHILD1']}\n")
    monkeypatch.setenv("UTR_PUBLIC_EXCLUDE", str(priv))
    monkeypatch.chdir(tmp_path)
    app._excl, app._sitemap = None, None
    body = Client(port).req("GET", "/sitemap.xml")[2]
    assert W["CHILD1"] not in body and f"/w/{W['TARGET']}" in body
    assert backend.calls == [W["CHILD1"]]                              # the sitemap never looks anything up
    s, h, robots = Client(port).req("GET", "/robots.txt")
    assert s == 200 and h["Content-Type"].startswith("text/plain")
    for p in ("/api/", "/admin", "/alerts", "/plan", "/hooks/"):
        assert f"Disallow: {p}\n" in robots
    assert "Allow: /\n" in robots and "Sitemap: https://undertherug.io/sitemap.xml" in robots


def test_noindex_wallet_stays_public_but_out_of_search(beta, tmp_path, monkeypatch):
    """A wallet in noindex.local.txt: its report still opens signed out (and can be watched), but it's left out of the
    sitemap and its page tells search engines not to index it."""
    app, backend, port, _ = beta
    app._excl = (app.clock(), set())
    lst = tmp_path / "noindex.txt"
    lst.write_text(f"{W['TARGET']}\n")
    monkeypatch.setenv("UTR_NOINDEX", str(lst))
    monkeypatch.chdir(tmp_path)
    app._noidx, app._sitemap = None, None
    s, _, body = Client(port).req("GET", f"/w/{W['TARGET']}")
    assert s == 200 and '<meta name="robots" content="noindex">' in body
    assert f"/w/{W['TARGET']}" not in Client(port).req("GET", "/sitemap.xml")[2]
    monkeypatch.delenv("UTR_NOINDEX")
    app._noidx, app._sitemap = None, None
    s, _, body = Client(port).req("GET", f"/w/{W['TARGET']}")
    assert 'name="robots"' not in body and f"/w/{W['TARGET']}" in Client(port).req("GET", "/sitemap.xml")[2]


def test_sitemap_leaves_out_reports_with_no_strong_links(beta):
    """Owner, 2026-12-05: a report with 0 strong links is a thin page: out of the sitemap, still public at /w/."""
    app, backend, port, _ = beta
    app._excl, app._sitemap = (app.clock(), set()), None
    assert (app.report_info(W["TARGET"]) or {})["bands"]["likely"] > 0
    assert f"/w/{W['TARGET']}" in Client(port).req("GET", "/sitemap.xml")[2]
    real = app.report_info
    app.report_info = lambda a: {"bands": {"likely": 0, "possible": 3}} if a == W["TARGET"] else real(a)
    app._sitemap = None
    assert f"/w/{W['TARGET']}" not in Client(port).req("GET", "/sitemap.xml")[2]
    assert Client(port).req("GET", f"/w/{W['TARGET']}")[0] == 200


def test_runner_board_users_see_80_plus_only_and_it_watches_kols_with_their_side_wallets(beta, tmp_path):
    from undertherug.runners import RunnerStore, Runners
    from .test_runners import FakeMarket
    app, backend, port, _ = beta
    alice, owner = Client(port), Client(port)
    alice.login(CODE_A)
    owner.login(CODE_ADMIN)
    # open to signed-in users (owner, 2026-12-14): they get the 80+ view only; admins the whole board
    assert 'href="/runners"' in alice.req("GET", "/")[2] and 'href="/runners"' in owner.req("GET", "/")[2]
    s, _, d = owner.req("GET", "/api/runners")
    assert s == 200 and json.loads(d) == {"on": False, "view": "admin"}
    assert json.loads(alice.req("GET", "/api/runners")[2]) == {"on": False, "view": "user"}
    # the board's wallets: the KOL with a saved report and every strong side wallet of it, all one trader
    ws = app.build_runner_wallets()
    assert ws[W["TARGET"]] == {"trader": W["TARGET"], "name": "Planted KOL", "role": "kol"}
    side = [a for a in ws if a != W["TARGET"]]
    assert side and all(ws[a]["trader"] == W["TARGET"] and ws[a]["role"] == "side" for a in side)
    assert W["STRANGER"] not in ws
    r = Runners(RunnerStore(tmp_path / "runners.sqlite"), FakeMarket(app.clock()), wallets=lambda: ws,
                clock=app.clock, log=lambda m: None)
    app.runners = r
    r.on_trade(side[0], r.market.rows[0]["mint"], "buy", 2.0, int(app.clock()) - 60, "sigX")
    r.scan()
    s, _, d = owner.req("GET", "/api/runners")
    d = json.loads(d)
    assert s == 200 and d["on"] and d["hot"][0]["kols"][0]["name"] == "Planted KOL"
    s, _, body = owner.req("GET", "/runners")
    assert s == 200 and 'data-page="runners"' in body and 'id="rn-hot"' in body
    s, _, d = alice.req("GET", "/api/runners")
    d = json.loads(d)
    assert s == 200 and d["view"] == "user" and "hot" not in d and "volume_only" not in d and "listings" not in d
    assert d["calls"] == [] or all(c["kols"] is not None for c in d["calls"])
    s, _, body = alice.req("GET", "/runners")
    assert s == 200 and 'id="rn-calls"' in body and 'id="rn-hot"' not in body
    assert 'id="rn-calls"' in owner.req("GET", "/runners?view=user")[2]
    assert json.loads(owner.req("GET", "/api/runners?view=user")[2])["view"] == "user"
    # token pictures: served from our own site for mints the board has seen, 404 otherwise
    r._fetcher = lambda url: (b"GIF89a", "image/gif")
    mint = r.market.rows[0]["mint"]
    s, h, body = alice.req("GET", f"/ti/{mint}")
    assert s == 200 and h.get("Content-Type") == "image/gif"
    assert alice.req("GET", f"/ti/{W['STRANGER']}")[0] == 404 and alice.req("GET", "/ti/nope")[0] == 404
    # the live stream: users get their view
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", "/api/runners/stream", headers={"Cookie": alice.cookie, "Host": f"127.0.0.1:{port}"})
    resp = c.getresponse()
    lines = [resp.fp.readline().decode() for _ in range(4)]
    assert resp.status == 200 and json.loads(lines[3][len("data: "):])["view"] == "user"
    c.close()
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", "/api/runners/stream", headers={"Cookie": owner.cookie, "Host": f"127.0.0.1:{port}"})
    resp = c.getresponse()
    assert resp.status == 200 and resp.getheader("Content-Type") == "text/event-stream"
    lines = [resp.fp.readline().decode() for _ in range(4)]
    assert lines[2] == "event: board\n" and json.loads(lines[3][len("data: "):])["hot"][0]["mint"] == mint
    c.close()
    # signed out (owner, 2026-12-14): the same leads view, the public top bar, a sign-up prompt instead of Telegram
    anon = Client(port)
    s, _, d = anon.req("GET", "/api/runners")
    d = json.loads(d)
    assert s == 200 and d["view"] == "user" and "hot" not in d and "listings" not in d
    s, _, body = anon.req("GET", "/runners")
    assert s == 200 and 'id="rn-calls"' in body and 'id="rn-hot"' not in body and 'class="nav-kols nav-sherlock"' in body
    assert '"guest":true' in body and 'rel="canonical" href="https://undertherug.io/runners"' in body
    assert anon.req("GET", "/runners?view=admin")[2].count('id="rn-hot"') == 0
    assert anon.req("GET", "/api/sherlock/telegram")[0] == 401           # Telegram stays for accounts
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", "/api/runners/stream", headers={"Host": f"127.0.0.1:{port}"})
    resp = c.getresponse()
    lines = [resp.fp.readline().decode() for _ in range(4)]
    assert resp.status == 200 and json.loads(lines[3][len("data: "):])["view"] == "user"
    c.close()
    # the landing page: Sherlock next to KOLs, and its own section
    land = anon.req("GET", "/")[2]
    assert land.index('nav-sherlock') < land.index('href="/kols"') and 'id="sherlock"' in land and 'href="/runners">Open Sherlock' in land


def test_a_sherlock_lead_at_3x_sends_one_x_draft_to_the_admin_bot(beta):
    """leadpost.py: the card + the post (template, checked) + Open on X / Chart / Posted / Skip; once per lead, at most
    leadpost.DAILY_CAP a UTC day; failed checks come as "write this one by hand"."""
    from undertherug import leadpost
    from undertherug.admin_bot import AdminBot
    app, backend, port, _ = beta

    class TG(FakeTelegram):
        def send(self, chat_id, text, buttons=(), html=False):
            self.sent.append((chat_id, text, list(buttons), None))

        def send_photo(self, chat_id, png, caption="", buttons=(), html=True, filename=""):
            self.sent.append((chat_id, caption, list(buttons), png))
    tg = TG()
    bot = app.admin_bot = AdminBot(tg, app.usage.path, clock=app.clock).attach(app)
    owner = Client(port)
    owner.login(CODE_ADMIN)
    code = _post(owner, "/api/admin/bot/link", {})[1]["url"].split("start=")[1]
    bot.handle_update({"message": {"chat": {"id": 42, "type": "private"}, "text": f"/start {code}"}})

    def lead(i, sym="CALYPSO"):
        return {"id": i, "mint": f"MINT{i}", "symbol": sym, "first_ts": int(app.clock()) - 3600, "first_price": 1.0,
                "peak_price": 3.4, "first_fdv": 172_602, "peak_fdv": 590_000, "kols": json.dumps(["A", "B"]), "x3_ts": 0}
    _drain(bot)
    n = len(tg.sent)
    did = app.lead_3x_draft(lead(1))
    _drain(bot)
    chat, cap, buttons, png = tg.sent[n]
    assert chat == 42 and "Sherlock lead at 3.4x" in cap and "<pre>$CALYPSO became a Sherlock lead" in cap
    assert [b[0] for b in buttons] == ["✍️ Open on X", "📈 Chart", "✅ Posted", "⏭ Skip"]
    assert buttons[0][1].startswith("https://x.com/intent/post?text=") and buttons[1][1].endswith("/MINT1")
    from undertherug import sharecard
    if sharecard.available():
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert app.xdrafts.get(did)["status"] == "drafted" and app.xdrafts.get(did)["kind"] == "sherlock_3x"
    assert app.lead_3x_draft(lead(1)) is None                       # once per lead
    bad = app.lead_3x_draft(lead(2, "PUMP"))                       # banned word: no post buttons
    _drain(bot)
    assert app.xdrafts.get(bad)["status"] == "failed" and "Write this one by hand" in tg.sent[-1][1]
    assert app.lead_3x_draft(lead(3)) is not None
    assert app.xdrafts.count("sherlock_3x", 0) == leadpost.DAILY_CAP
    assert app.lead_3x_draft(lead(4)) is None                       # the day's cap
