"""Internal web view (`utr view`): page + JSON endpoint from the planted scenario, offline."""
import json
import re
import threading
import urllib.error
import urllib.request

import pytest

from undertherug.cli import main
from undertherug.links import build_link_report
from undertherug.sources import FixtureSource
from undertherug.view import STATIC_DIR as STATIC, build_view, make_server, render_page

from .scenario import W, build


@pytest.fixture
def report(cfg, hubs):
    src = FixtureSource(*build())
    return build_link_report(src, W["TARGET"], cfg, hubs, now_ts=src.latest_ts + 60).to_dict(), src.labels


@pytest.fixture
def data(report, cfg):
    rep, labels = report
    return build_view(rep, cfg.scoring, labels)


def _embedded(html: str) -> dict:
    start = html.index('<script id="data" type="application/json">') + len('<script id="data" type="application/json">')
    return json.loads(html[start:html.index("</script>", start)])


def test_view_data_has_ranked_bands_activity_and_services(data):
    r = data["ranked"]
    assert [s["rank"] for s in r] == list(range(1, len(r) + 1))
    assert r[0]["address"] == W["CHILD1"] and r[0]["band"] == "likely"
    assert r[0]["band_text"] == "strongly linked on-chain"
    assert all("packet" not in s for s in r)
    acts = {s["address"]: (s["activity"] or {}).get("label") for s in r}
    assert acts[W["PASSTHRU"]] == "pass-through" and acts[W["CHILD1"]] == "active"
    assert sum(data["summary"]["bands"].values()) == len(r) == data["summary"]["n_candidates"]
    assert data["service_accounts"] and W["PAYSVC"] in data["service_like"]
    svc = {x["address"] for x in data["service_accounts"]}
    assert not svc & {s["address"] for s in r}                 # deposit addresses are never candidates
    assert data["summary"]["api_calls"] is not None and "total" in data["summary"]["timings"]


def test_page_is_escaped_and_loads_only_its_own_assets(data):
    data = dict(data, labels={**data["labels"], W["CHILD1"]: "</script><script>alert(1)</script>"})
    html = render_page(data)
    assert "same person" not in html.lower()
    assert "</script><script>alert" not in html                # label cannot break out of the data block
    back = _embedded(html)
    assert back["labels"][W["CHILD1"]].startswith("</script>")
    assert back["ranked"][0]["address"] == W["CHILD1"]
    strip = lambda xs: [x.split("?v=")[0] for x in xs]                   # ?v=<hash>: a new version, a new URL
    assert strip(re.findall(r'<script src="([^"]+)"', html)) == ["/static/app.js"]
    assert strip(re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)) == ["/static/app.css"]
    assert "http://" not in html
    # every signature behind every reason reaches the page
    sigs = {x for s in data["ranked"] for f in s["families"].values() for r in f["reasons"] for x in r["sigs"]}
    assert sigs and sigs <= {x for s in back["ranked"] for f in s["families"].values() for r in f["reasons"] for x in r["sigs"]}
    js = (STATIC / "app.js").read_text()
    assert '"tx/"' in js and '"account/"' in js and "innerHTML" not in js


def test_standalone_file_inlines_everything(data):
    html = render_page(data, inline=True)
    assert "<script src" not in html and 'rel="stylesheet"' not in html
    if (STATIC / "fonts" / "Satoshi-Variable.woff2").exists():  # not in the public repo
        assert "data:font/woff2;base64," in html
    assert "/static/" not in html.replace('url("/static/', "")
    assert _embedded(html)["target"] == W["TARGET"]


def test_plain_language_and_map_points(data):
    r = {s["address"]: s for s in data["ranked"]}
    child = r[W["CHILD1"]]
    sentences = " ".join(g["sentence"] for g in child["plain"]["signals"])
    assert "brand new" in sentences and child["plain"]["why"]
    assert all(g["sigs"] for g in child["plain"]["signals"])
    m = child["map"]
    assert m["a"] == W["CHILD1"] and m["band"] == "s" and m["vol"] is not None and m["label"] == "active"
    assert "same person" not in json.dumps(data).lower()

def test_server_serves_page_and_json_on_localhost(data):
    srv = make_server(data, "127.0.0.1", 0)
    assert srv.server_address[0] == "127.0.0.1"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with urllib.request.urlopen(base + "/") as r:
            html = r.read().decode()
            assert r.headers["Content-Type"].startswith("text/html")
            assert "default-src 'none'" in r.headers["Content-Security-Policy"]
        assert _embedded(html)["target"] == W["TARGET"]
        with urllib.request.urlopen(base + "/api/report") as r:
            api = json.loads(r.read())
        assert api["target"] == W["TARGET"] and len(api["ranked"]) == len(data["ranked"])
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/nope")
        assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_view_from_saved_file_writes_page(report, tmp_path):
    rep, _ = report
    saved = tmp_path / "lookup.json"
    saved.write_text(json.dumps(rep))
    out = tmp_path / "page.html"
    assert main(["view", "--from", str(saved), "--out", str(out)]) == 0
    back = _embedded(out.read_text())
    assert back["target"] == W["TARGET"] and back["ranked"][0]["address"] == W["CHILD1"]


def test_cli_view_fixture_lookup_uses_no_cache(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a stray default cache file would land here, not in the repo
    fx = tmp_path / "fx.json"
    txs, labels = build()
    fx.write_text(json.dumps({"transactions": txs, "labels": labels}))
    out = tmp_path / "page.html"
    assert main(["view", W["TARGET"], "--fixture", str(fx), "--out", str(out)]) == 0
    assert _embedded(out.read_text())["labels"].get(W["TARGET"]) == labels.get(W["TARGET"])
    assert not (tmp_path / ".utr_cache.sqlite").exists()


def test_cli_view_default_host_is_loopback(report, tmp_path, monkeypatch):
    rep, _ = report
    saved = tmp_path / "lookup.json"
    saved.write_text(json.dumps(rep))
    seen = {}
    import undertherug.view as view
    monkeypatch.setattr(view, "serve", lambda data, host, port, open_browser=False: seen.update(host=host, port=port) or 0)
    assert main(["view", "--from", str(saved)]) == 0
    assert seen == {"host": "127.0.0.1", "port": 8765}


def test_page_tags_wallets_with_no_trades_seen(data):
    acts = {s["address"]: s["activity"] for s in data["ranked"] if s.get("activity")}
    assert acts[W["SIB2"]]["label"] == "holding" and acts[W["SIB2"]]["ever_traded"] is False  # never trades
    assert acts[W["CHILD1"]]["ever_traded"] is True
    js = (STATIC / "app.js").read_text()
    assert "no trades seen" in js and "a.ever_traded === false" in js

def test_back_link_hidden_unless_browsing_a_folder(data):
    html = render_page(data)
    assert 'id="back" hidden' in html and "back" not in _embedded(html)
    assert "[hidden] { display: none !important; }" in (STATIC / "app.css").read_text()


def test_static_files_and_security_headers(data):
    srv = make_server(data, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        for path, ctype in (("/static/app.js", "text/javascript"), ("/static/app.css", "text/css"),
                            ("/static/fonts/Satoshi-Variable.woff2", "font/woff2"),
                            ("/static/brand/favicon.svg", "image/svg+xml"), ("/static/brand/og-card.png", "image/png"),
                            ("/static/brand/default-avatar.svg", "image/svg+xml"),
                            ("/static/brand/site.webmanifest", "application/manifest+json"),
                            ("/favicon.ico", "image/png"), ("/apple-touch-icon.png", "image/png")):
            if path.endswith(".woff2") and not (STATIC / "fonts" / path.rsplit("/", 1)[1]).exists():
                with pytest.raises(urllib.error.HTTPError) as e:  # not in the public repo: a plain 404
                    urllib.request.urlopen(base + path)
                assert e.value.code == 404
                continue
            with urllib.request.urlopen(base + path) as r:
                assert r.headers["Content-Type"].startswith(ctype) and r.read()
        for bad in ("/static/../view.py", "/static/fonts/LICENSE-ITF-FFL.txt", "/static/x.js"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(base + bad)
        with urllib.request.urlopen(base + "/") as r:
            csp = r.headers["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "unsafe-inline" not in csp.split("script-src")[1].split(";")[0]
        assert "frame-ancestors 'none'" in csp
    finally:
        srv.shutdown()
        srv.server_close()


def test_contact_details_on_pages(data):
    from undertherug.pages import landing_page
    for html in (render_page(data), landing_page([], {})):
        assert 'href="https://x.com/UnderTheRugIO"' in html and 'href="mailto:contact@undertherug.io"' in html
        assert '<meta name="twitter:site" content="@UnderTheRugIO">' in html
        assert 'href="/static/brand/favicon.svg"' in html and 'id="utr-logo-cut"' in html
        assert '<meta property="og:image" content="https://undertherug.io/static/brand/og-card.png?v=5">' in html
    land = landing_page([], {})
    assert "subject=UnderTheRug%20beta%20invite" not in land and 'id="su-tg"' in land     # open sign-up replaced the waitlist
    assert 'id="wl-form"' not in land and "Invite-only" not in land
    assert land.count('href="#join"') == 0 and land.count('href="#signin"') == 2         # one nav Sign up / Sign in + closing CTA
    assert "{INVITE}" not in land and "{XH}" not in land
