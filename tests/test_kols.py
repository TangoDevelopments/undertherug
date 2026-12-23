"""CabalSpy KOL profiles: fetch, clean, avatars, and how pages use them. Offline (fake API, temp folders)."""
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from undertherug.kols import KolDB, KolError, clean_name, fetch_list, image_kind, normalize, x_handle
from undertherug.links import build_link_report
from undertherug.sources import FixtureSource
from undertherug.view import build_view

from .scenario import W, build
from .test_app import beta  # noqa: F401  (the beta app fixture)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 40


def row(addr, name="Maze", img=None, tw="https://x.com/MazeCCC"):
    return {"wallet_address": addr, "name": name, "image_url": img if img is not None else f"https://cabalspy.xyz/images/{addr}.png",
            "twitter": tw, "telegram": "", "type": "kol"}


def fake_api(pages):
    """pages: list of wallet-row lists, served with next_cursor until the last."""
    calls = []

    def get(url, key):
        calls.append((url, key))
        i = 0 if "cursor=" not in url else int(url.split("cursor=")[1].split("&")[0].replace("c", ""))
        more = i + 1 < len(pages)
        return {"success": True, "data": {"wallets": pages[i], "pagination": {"has_more": more, "next_cursor": f"c{i + 1}" if more else ""}}}
    return get, calls


def test_cleaning_untrusted_rows():
    assert clean_name("  Coo‮ker\x00 ") == "Cooker" and clean_name("x" * 200) == "x" * 60 and clean_name(5) is None
    assert x_handle("https://x.com/MazeCCC") == "MazeCCC" and x_handle("https://twitter.com/a_b/") == "a_b"
    assert x_handle("https://evil.com/MazeCCC") is None and x_handle("javascript:alert(1)") is None
    assert normalize(row("not-an-address")) is None
    n = normalize(row(W["TARGET"], img="http://cabalspy.xyz/x.png"))          # not https: dropped
    assert n["image_url"] is None and n["handle"] == "MazeCCC"
    assert normalize(row(W["TARGET"], img="https://evil.example/x.png"))["image_url"] is None
    assert normalize(row(W["TARGET"], img="https://user@cabalspy.xyz/x.png"))["image_url"] is None
    assert image_kind(PNG) == "png" and image_kind(JPG) == "jpg" and image_kind(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp"
    assert image_kind(b"<svg onload=alert(1)>") is None and image_kind(b"<html>") is None


def test_fetch_pages_through_the_list_and_needs_a_key():
    get, calls = fake_api([[row(W["TARGET"], "Planted")], [row(W["CHILD1"], "Second"), row("bad")]])
    rows = fetch_list("k", get=get)
    assert [r["name"] for r in rows] == ["Planted", "Second"] and len(calls) == 2
    assert all(k == "k" for _, k in calls) and "api_key" not in calls[0][0]            # key in a header, not the URL
    with pytest.raises(KolError):
        fetch_list(None, get=get)
    demo_get, demo_calls = fake_api([[row(W["TARGET"])], [row(W["CHILD1"])]])
    assert len(fetch_list(None, demo=True, get=demo_get)) == 1 and demo_calls[0][1] is None


def test_avatars_are_checked_stored_and_served_by_name_only(tmp_path):
    db = KolDB(tmp_path / "kols")
    db.save([normalize(row(W["TARGET"], "Planted")), normalize(row(W["CHILD1"], "Fake")), normalize(row(W["SIB1"], "None", img=""))])
    served = {W["TARGET"]: PNG, W["CHILD1"]: b"<script>alert(1)</script>"}
    st = db.download_avatars(get=lambda url: served[url.rsplit("/", 1)[1].split(".")[0]])
    assert st == {"downloaded": 1, "rejected": 1, "failed": 0, "already": 0}
    assert db.profile(W["TARGET"]) == {"name": "Planted", "handle": "MazeCCC", "avatar": f"/avatars/{W['TARGET']}.png"}
    assert db.profile(W["CHILD1"])["avatar"] is None
    assert db.avatar_file(f"{W['TARGET']}.png") == (PNG, "image/png")
    for bad in (f"{W['CHILD1']}.png", f"../{W['TARGET']}.png", f"{W['TARGET']}.svg", "cabalspy.json", ""):
        assert db.avatar_file(bad) is None, bad
    # a re-sync keeps the downloaded picture unless the URL changed
    db.save([normalize(row(W["TARGET"], "Planted v2"))])
    assert db.profile(W["TARGET"])["avatar"] and db.profile(W["TARGET"])["name"] == "Planted v2"
    assert ["@MazeCCC", W["TARGET"]] in db.search_index()


def test_search_ranks_names_handles_words_and_addresses(tmp_path):
    db = KolDB(tmp_path / "kols")
    db.save([normalize(row(W["TARGET"], "Cooker", tw="https://x.com/CookerFlips")),
             normalize(row(W["CHILD1"], "CookDoc", tw="https://x.com/doc")),
             normalize(row(W["CHILD2"], "Goku", tw="https://x.com/cookgod")),
             normalize(row(W["SIB1"], "Big Cook", tw="")),
             normalize(row(W["SIB2"], "Precooked", tw=""))])
    order = lambda q: [r["address"] for r in db.search(q)]
    # names starting with it (shorter first), then handles, then a later word, then anywhere in the name
    assert order("cook") == [W["TARGET"], W["CHILD1"], W["CHILD2"], W["SIB1"], W["SIB2"]]
    assert order("cooker") == [W["TARGET"]] and order("@cookerflips") == [W["TARGET"]]
    assert order(W["SIB2"][:6]) == [W["SIB2"]] and order(W["SIB2"][:3]) == []   # address prefix needs 4+ characters
    assert order("") == [] and order("@") == [] and len(db.search("o", limit=2)) == 2
    assert db.search("goku")[0] == {"address": W["CHILD2"], "name": "Goku", "handle": "cookgod", "avatar": None}


def test_pages_get_names_avatars_and_listed_wallets(tmp_path, cfg, hubs):
    db = KolDB(tmp_path / "kols")
    db.save([normalize(row(W["TARGET"], "Planted")), normalize(row(W["CHILD1"], "OtherKOL", tw=""))])
    db.download_avatars(get=lambda url: PNG)
    src = FixtureSource(*build())
    rep = build_link_report(src, W["TARGET"], cfg, hubs, now_ts=src.latest_ts + 60).to_dict()
    d = build_view(rep, cfg.scoring, {}, kols=db)
    assert d["name"] == "Planted" and d["profile"]["avatar"] == f"/avatars/{W['TARGET']}.png"
    child = next(s for s in d["ranked"] if s["address"] == W["CHILD1"])
    assert child["kol"] == {"name": "OtherKOL", "handle": None, "avatar": child["kol"]["avatar"]} and child["map"]["kol"] == "OtherKOL"
    assert child["map"]["kav"] == child["kol"]["avatar"]  # their polaroid on the board (None without a picture)
    assert "Planted" in " ".join(g["sentence"] for g in child["plain"]["signals"])
    assert "same person" not in json.dumps(d).lower()
    # an explicit name (your KOL list, --name) still wins
    assert build_view(rep, cfg.scoring, {W["TARGET"]: "Mine"}, kols=db)["name"] == "Mine"


def test_app_finds_kols_by_name_and_serves_avatars(tmp_path, cfg, hubs, monkeypatch):
    from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server
    from .test_app import CODE_A, SECRET, Client, write_invites
    kdir = tmp_path / "kols"
    db = KolDB(kdir)
    db.save([normalize(row(W["TARGET"], "Planted Cooker")), normalize(row(W["CHILD1"], "Planted Twin", tw="https://x.com/twin"))])
    db.download_avatars(get=lambda url: PNG)
    monkeypatch.setenv("UTR_KOLS_DIR", str(kdir))
    src = FixtureSource(*build())
    inv = tmp_path / "beta.local.toml"
    write_invites(inv)
    app = BetaApp(LiveBackend(cfg, hubs, src, None, None, src.latest_ts + 60, None), Invites(inv), Usage(tmp_path / "u.sqlite"),
                  SECRET, clock=lambda: src.latest_ts + 60).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        assert c.req("GET", "/api/find?q=cooker")[0] == 401                     # signed in only
        c.login(CODE_A)
        find = lambda q: json.loads(c.req("GET", "/api/find?q=" + q)[2]).get("address")
        assert find("planted%20cooker") == W["TARGET"] and find("@twin") == W["CHILD1"] and find("twin") == W["CHILD1"]
        assert find("planted") is None                                           # ambiguous prefix: no guess
        sugg = lambda q: json.loads(c.req("GET", "/api/kols?q=" + q)[2])["results"]
        got = sugg("planted")                                                    # suggestions list every match
        assert [r["address"] for r in got] == [W["CHILD1"], W["TARGET"]]
        assert got[1] == {"address": W["TARGET"], "name": "Planted Cooker", "handle": "MazeCCC", "avatar": f"/avatars/{W['TARGET']}.png"}
        assert [r["address"] for r in sugg("%40twin")] == [W["CHILD1"]] and sugg("nobody") == [] and sugg("") == []
        assert app.jobs == {}                                                   # suggesting never starts a lookup
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with urllib.request.urlopen(f"{base}/avatars/{W['TARGET']}.png") as r:
            assert r.headers["Content-Type"] == "image/png" and r.read() == PNG
            assert r.headers["X-Content-Type-Options"] == "nosniff"
        for bad in ("/avatars/..%2Fcabalspy.json", f"/avatars/{W['SIB1']}.png", "/avatars/cabalspy.json"):
            try:  # never the file: a 404, or (signed out) the sign-in page
                with urllib.request.urlopen(base + bad) as r:
                    assert r.headers["Content-Type"].startswith("text/html") and r.geturl().endswith("/"), bad
            except urllib.error.HTTPError as e:
                assert e.code == 404, bad
    finally:
        srv.shutdown()
        srv.server_close()


def test_avatar_urls_with_spaces_are_encoded():
    from undertherug.kols import _safe_url
    assert _safe_url("https://cabalspy.xyz/images/WMH0-IGY_400x400 (1).jpg") == "https://cabalspy.xyz/images/WMH0-IGY_400x400%20%281%29.jpg"
    assert _safe_url("https://cabalspy.xyz/images/a%20b.png") == "https://cabalspy.xyz/images/a%20b.png"   # not double-encoded


def _no_cabalspy(monkeypatch):
    """Every way kols.py reaches CabalSpy, replaced by a recorder; also set a key so nothing is skipped for lack of one."""
    import undertherug.kols as kols
    calls = []

    def rec(*a, **k):
        calls.append(a[0] if a else k)
        raise AssertionError("CabalSpy was called")
    monkeypatch.setenv("CABALSPY_API_KEY", "k")
    monkeypatch.setattr(kols, "_get_json", rec)
    monkeypatch.setattr(kols, "_get_bytes", rec)
    monkeypatch.setattr(kols.urllib.request, "urlopen", rec)
    return calls


def test_match_wallet_never_calls_cabalspy(tmp_path, monkeypatch):
    from undertherug.kols import match_wallet
    calls = _no_cabalspy(monkeypatch)
    db = KolDB(tmp_path / "kols")
    db.save([normalize(row(W["TARGET"], "Jack"))])
    prof, note = match_wallet(W["TARGET"], db)                                 # on the saved list
    assert prof["name"] == "Jack" and note.startswith("Known from the KOL list: Jack")
    prof, note = match_wallet(W["SIB1"], db)                                   # unknown: no name, no request
    assert prof is None and note == "Not on the saved KOL list"
    prof, note = match_wallet(W["SIB1"], KolDB(tmp_path / "nothing"))          # no list at all
    assert prof is None
    assert calls == []


def test_lookups_and_refreshes_make_no_cabalspy_calls(tmp_path, cfg, hubs, monkeypatch):
    """The owner's rule (2026-12-03): lookups, refreshes and the nightly refresh spend 0 CabalSpy credits."""
    from undertherug import meter
    from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server
    from undertherug.cache import Cache
    from .test_app import CODE_A, SECRET, Client, write_invites
    calls = _no_cabalspy(monkeypatch)
    kdir = tmp_path / "kols"
    KolDB(kdir).save([normalize(row(W["CHILD1"], "Child KOL"))])
    monkeypatch.setenv("UTR_KOLS_DIR", str(kdir))
    meter.drain()
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    inv = tmp_path / "beta.local.toml"
    write_invites(inv)
    app = BetaApp(LiveBackend(cfg, hubs, src, Cache(tmp_path / "c.sqlite"), None, now, str(tmp_path / "reports")),
                  Invites(inv), Usage(tmp_path / "u.sqlite"), SECRET, clock=lambda: now).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        c.login(CODE_A)
        for a in (W["CHILD1"], W["SIB1"]):                                    # a listed KOL and an unknown wallet
            assert c.lookup(a)[0] == 202
            assert not c.wait(a).get("error")
        for a in (W["CHILD1"], W["SIB1"]):                                    # refreshes (what the nightly run queues)
            job = app._queue(a, refresh=True)
            end = time.time() + 60
            while job.status in ("queued", "running") and time.time() < end:
                time.sleep(0.05)
            assert job.status == "done"
    finally:
        srv.shutdown()
        srv.server_close()
    assert calls == []
    assert not [k for k in meter.drain() if k[1] == "cabalspy"]


def test_app_names_the_wallet_first(tmp_path, cfg, hubs, monkeypatch):
    from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server
    from .test_app import CODE_A, SECRET, Client, write_invites

    class Matched(LiveBackend):
        def match(self, address):
            return {"name": "Jack Duval", "handle": "jack", "avatar": None}, "Known from the KOL list: Jack Duval (@jack), KOL"
    src = FixtureSource(*build())
    inv = tmp_path / "beta.local.toml"
    write_invites(inv)
    app = BetaApp(Matched(cfg, hubs, src, None, None, src.latest_ts + 60, None), Invites(inv), Usage(tmp_path / "u.sqlite"),
                  SECRET, clock=lambda: src.latest_ts + 60).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        c.login(CODE_A)
        assert c.lookup(W["CHILD1"])[0] == 202
        p = c.wait(W["CHILD1"])
        snap = json.loads(c.req("GET", f"/api/progress/{W['CHILD1']}?since=0")[2])
        notes = [e for e in snap["events"] if e["kind"] == "note"]
        assert notes and notes[0]["text"].startswith("Known from the KOL list: Jack Duval") and notes[0]["seq"] == 1
        assert snap["profile"]["name"] == "Jack Duval" and snap["name"] == "Jack Duval"
        assert any("Jack Duval" in e.get("text", "") for e in snap["events"] if e["kind"] in ("found", "evidence"))
    finally:
        srv.shutdown()
        srv.server_close()


def test_kol_lookups_join_the_list_and_recents_get_faces(tmp_path, cfg, hubs, monkeypatch):
    from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server
    from undertherug.cache import Cache
    from undertherug.view import read_dir
    from .test_app import CODE_A, SECRET, Client, write_invites
    kdir = tmp_path / "kols"
    db = KolDB(kdir)
    db.save([normalize(row(W["CHILD1"], "Child KOL", tw="https://x.com/childkol")),
             normalize(row(W["CHILD2"], "Earlier KOL", tw=""))])
    db.download_avatars(get=lambda url: PNG)
    monkeypatch.setenv("UTR_KOLS_DIR", str(kdir))
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    reports = tmp_path / "reports"
    cache = Cache(tmp_path / "test_cache.sqlite")
    # a KOL looked up before this feature (e.g. via the CLI): report in the cache, not on the list
    from undertherug.refresh import lookup
    lookup(W["CHILD2"], cfg, hubs, source=src, cache=cache, now_ts=now)
    inv = tmp_path / "beta.local.toml"
    write_invites(inv)
    app = BetaApp(LiveBackend(cfg, hubs, src, cache, None, now, str(reports)), Invites(inv), Usage(tmp_path / "u.sqlite"),
                  SECRET, clock=lambda: now).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = Client(srv.server_address[1])
        c.login(CODE_A)
        for a in (W["CHILD1"], W["SIB1"]):                                    # a KOL and an ordinary wallet
            assert c.lookup(a)[0] == 202
            c.wait(a)
        listed = {w["address"]: w for w in read_dir(reports)["wallets"]}
        assert W["CHILD1"] in listed and W["SIB1"] not in listed
        assert listed[W["CHILD1"]]["name"] == "Child KOL" and listed[W["CHILD1"]]["bands"]["likely"] >= 0
        assert (reports / listed[W["CHILD1"]]["file"]).exists()
        assert "Child KOL " + W["CHILD1"] in (reports / "kols.txt").read_text()
        assert W["CHILD2"] not in listed
        assert c.req("GET", f"/w/{W['CHILD2']}")[0] == 200                   # opening the earlier KOL's results...
        assert W["CHILD2"] in {w["address"] for w in read_dir(reports)["wallets"]}   # ...puts it on the list
        home = c.req("GET", "/")[2]
        data = json.loads(home.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])
        rec = {r["address"]: r for r in data["recent"]}
        assert rec[W["CHILD1"]]["name"] == "Child KOL" and rec[W["CHILD1"]]["avatar"] == f"/avatars/{W['CHILD1']}.png"
        assert "name" not in rec[W["SIB1"]]                                    # ordinary wallet: default picture
        assert {k["address"] for g in data["kols"]["groups"] for k in g} >= {W["CHILD1"], W["CHILD2"]}
    finally:
        srv.shutdown()
        srv.server_close()


def test_landing_face_wall_without_addresses(tmp_path, cfg, hubs, monkeypatch):
    from undertherug.app import BetaApp, Invites, LiveBackend, Usage, make_server
    from .test_app import SECRET, Client, write_invites
    from .scenario import addr
    kdir = tmp_path / "kols"
    db = KolDB(kdir)
    people = [addr(f"kol{i}") for i in range(30)]
    db.save([normalize(row(a, f"KOL {i}", tw="")) for i, a in enumerate(people)])
    db.download_avatars(get=lambda url: PNG)
    monkeypatch.setenv("UTR_KOLS_DIR", str(kdir))
    src = FixtureSource(*build())
    inv = tmp_path / "beta.local.toml"
    write_invites(inv)
    app = BetaApp(LiveBackend(cfg, hubs, src, None, None, src.latest_ts + 60, None), Invites(inv), Usage(tmp_path / "u.sqlite"),
                  SECRET, clock=lambda: src.latest_ts + 60).start()
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        body = Client(srv.server_address[1]).req("GET", "/")[2]
        faces = json.loads(body.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])["faces"]
        assert len(faces) == 30 and {f["n"] for f in faces} == set(range(30)) and all(f["name"].startswith("KOL ") for f in faces)
        assert not any(a in body for a in people)                             # names yes, addresses never
        with urllib.request.urlopen(f"{base}/face/0") as r:
            assert r.headers["Content-Type"] == "image/png" and r.read() == PNG
        for bad in ("/face/999", "/face/x", "/face/-1", f"/face/{people[0]}"):
            try:
                with urllib.request.urlopen(base + bad) as r:
                    assert r.geturl().endswith("/"), bad                      # signed out: sent to sign-in, no file
            except urllib.error.HTTPError as e:
                assert e.code == 404, bad
        assert app.faces() == faces                                            # same set all day
        # dated URLs (cached by Cloudflare by their image extension, kept a day by browsers)
        from datetime import datetime, timezone
        day = datetime.fromtimestamp(app.clock(), tz=timezone.utc).strftime("%Y%m%d")
        assert faces[0]["src"] == f"/face/{day}/0.png"
        with urllib.request.urlopen(base + faces[0]["src"]) as r:
            assert r.read() == PNG and r.headers["Cache-Control"] == "public, max-age=86400, immutable"
        with urllib.request.urlopen(f"{base}/face/0") as r:
            assert r.headers["Cache-Control"] == "public, max-age=3600"        # undated: could change at midnight
        yday = datetime.fromtimestamp(app.clock() - 86400, tz=timezone.utc).strftime("%Y%m%d")
        assert app.face(f"{yday}/0.png") is not None                           # a page opened before midnight
        for bad in (f"{day}/0.jpg", f"{day}/0", "0.png", "20200101/0.png", f"{day}/999.png", f"{day}/x.png"):
            assert app.face(bad) is None, bad                                  # wrong type, old day, no file
        assert not any(a in body for a in people) and all(a not in f["src"] for f in faces for a in people)
    finally:
        srv.shutdown()
        srv.server_close()


def traders_db(tmp_path):
    """Casino: two wallets, handle spelled two ways. Jaden/Jdn: one handle, two names. Cupsey: two people (two handles).
    A wallet with no handle that shares a name with nobody else, and one that shares Casino's name."""
    db = KolDB(tmp_path / "kols")
    db.save([normalize(row(W["TARGET"], "Casino", tw="https://x.com/casino616")),
             normalize(row(W["CHILD1"], "Casino", tw="https://x.com/Casino616")),
             normalize(row(W["CHILD2"], "Jaden", tw="https://x.com/JadenOnChain")),
             normalize(row(W["SIB1"], "Jdn", tw="https://x.com/jadenonchain")),
             normalize(row(W["SIB2"], "Cupsey", tw="https://x.com/Cupseyy")),
             normalize(row(W["OLDFRIEND"], "Cupsey", tw="https://x.com/Sunnyikes")),
             normalize(row(W["COLD"], "Loner", tw="")),
             normalize(row(W["STRANGER"], "Casino", tw=""))])
    return db


def test_group_by_handle_keeps_order_case_and_handleless_rows():
    from undertherug.kols import group_by_handle, handle_key
    rows = [{"address": "a", "handle": "Casino616"}, {"address": "b", "handle": None}, {"address": "c", "handle": "casino616"},
            {"address": "d", "handle": "Cupseyy"}, {"address": "e", "handle": "Sunnyikes"}, {"address": "f", "handle": ""}]
    assert [[r["address"] for r in g] for g in group_by_handle(rows)] == [["a", "c"], ["b"], ["d"], ["e"], ["f"]]
    assert handle_key(" @Casino616 ") == "casino616" and handle_key("") is None and handle_key(None) is None


def test_search_shows_one_row_per_trader(tmp_path):
    db = traders_db(tmp_path)
    got = db.search("casino")
    # one row for @casino616 (both wallets), and the handle-less "Casino" stays its own row
    assert len(got) == 2 and {r["address"] for r in got} & {W["TARGET"], W["CHILD1"]}
    grp = next(r for r in got if r.get("wallets"))
    assert sorted(w["address"] for w in grp["wallets"]) == sorted([W["TARGET"], W["CHILD1"]])
    assert grp["wallets"][0]["address"] == grp["address"]                      # the matched wallet first
    alone = next(r for r in got if not r.get("wallets"))
    assert alone == {"address": W["STRANGER"], "name": "Casino", "handle": None, "avatar": None}
    # every name a handle has finds the whole trader
    for q in ("jaden", "jdn", "@jadenonchain"):
        r = db.search(q)
        assert len(r) == 1 and {w["address"] for w in r[0]["wallets"]} == {W["CHILD2"], W["SIB1"]}, q
    # same name, different handles: two people, two rows, no wallet list
    cup = db.search("cupsey")
    assert {r["handle"] for r in cup} == {"Cupseyy", "Sunnyikes"} and not any(r.get("wallets") for r in cup)
    assert db.search("loner") == [{"address": W["COLD"], "name": "Loner", "handle": None, "avatar": None}]
    assert len(db.search("c", limit=2)) == 2                                    # a trader takes one slot
    t = db.trader("CASINO616")
    assert t["name"] == "Casino" and len(t["wallets"]) == 2 and db.trader("nobody") is None
    assert db.trader("jadenonchain")["name"] in ("Jaden", "Jdn") and db.wallets_of("") == []


def test_app_search_find_and_trader_view_group_by_handle(beta, tmp_path, monkeypatch):
    from .test_app import CODE_A, Client
    db = traders_db(tmp_path)
    monkeypatch.setenv("UTR_KOLS_DIR", str(db.folder))
    app, _, port, _ = beta
    c = Client(port)
    assert c.req("GET", "/api/trader?handle=casino616")[0] == 401              # signed in only
    c.login(CODE_A)
    sugg = lambda q: json.loads(c.req("GET", "/api/kols?q=" + q)[2])["results"]
    find = lambda q: json.loads(c.req("GET", "/api/find?q=" + q)[2])
    ix = app.b.kol_index
    monkeypatch.setattr(app.b, "kol_index", lambda: {"wallets": ix()["wallets"] + [{"address": W["CHILD1"], "name": "Casino"}]})
    got = sugg("casino")   # @casino616 once (even with a wallet also on your KOL list), the handle-less Casino apart
    assert len(got) == 2 and len([r for r in got if r.get("wallets")]) == 1
    monkeypatch.setattr(app.b, "kol_index", ix)
    assert "error" in find("casino")                                            # @casino616 and a handle-less Casino
    assert find("%40casino616")["handle"].lower() == "casino616"
    assert find("jaden") == {"address": W["CHILD2"]}                            # one wallet by that name: straight to it
    assert find("%40jadenonchain")["handle"].lower() == "jadenonchain"            # the handle: the trader view
    assert "address" not in find("cupsey") and "handle" not in find("cupsey")     # two people: no guess
    s, _, body = c.req("GET", "/api/trader?handle=JadenOnChain")
    t = json.loads(body)
    assert s == 200 and {w["address"] for w in t["wallets"]} == {W["CHILD2"], W["SIB1"]}
    assert all(w["bands"] is None for w in t["wallets"])                          # neither looked up yet
    assert c.req("GET", "/api/trader?handle=nobody")[0] == 404
    cas = {w["address"]: w for w in json.loads(c.req("GET", "/api/trader?handle=CASINO616")[2])["wallets"]}
    assert cas[W["TARGET"]]["bands"]["likely"] >= 1 and cas[W["CHILD1"]]["bands"] is None   # each wallet its own report
    assert app.jobs == {}                                                         # nothing is looked up
