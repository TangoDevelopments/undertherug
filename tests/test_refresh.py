"""`utr refresh` over a wallet list and `utr view --dir`, offline (planted scenario, temp cache only)."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from undertherug.cache import Cache
from undertherug.cli import main
from undertherug.refresh import Entry, parse_list, refresh_list
from undertherug.sources import FixtureSource, SourceError
from undertherug.view import make_dir_server

from .scenario import W, build


class _Flaky(FixtureSource):
    """Fails every call about one wallet, as a dead API would."""

    def __init__(self, bad, *a):
        super().__init__(*a)
        self.bad = bad

    def get_transactions(self, address, **kw):
        if address == self.bad:
            raise SourceError("simulated outage")
        return super().get_transactions(address, **kw)


@pytest.fixture
def src():
    return FixtureSource(*build())


def test_parse_list_names_comments_and_problems():
    text = f"""# KOLs
{W['TARGET']}  Planted target
Second guy {W['CHILD1']}
{W['TARGET']} again
not-an-address
{W['SIB1']}, {W['SIB2']}
"""
    entries, problems = parse_list(text)
    assert [(e.address, e.name) for e in entries] == [(W["TARGET"], "Planted target"), (W["CHILD1"], "Second guy")]
    assert len(problems) == 3 and "duplicate" in problems[0] and "found 0" in problems[1] and "found 2" in problems[2]


def test_refresh_saves_reports_and_index(tmp_path, src, cfg, hubs):
    out = tmp_path / "reports"
    entries = [Entry(W["TARGET"], "target"), Entry(W["CHILD1"], None)]
    ix = refresh_list(entries, cfg, hubs, out, source=src, now_ts=src.latest_ts + 60, log=lambda s: None)
    assert [w["status"] for w in ix["wallets"]] == ["ok", "ok"]
    first = ix["wallets"][0]
    assert first["bands"]["likely"] >= 1 and first["top_score"] > 0 and first["api_calls"] > 0
    rep = json.loads((out / first["file"]).read_text())
    assert rep["target"] == W["TARGET"] and rep["candidates"]
    assert json.loads((out / "index.json").read_text()) == ix
    assert ix["totals"]["ok"] == 2 and ix["totals"]["api_calls"] == sum(w["api_calls"] for w in ix["wallets"])
    assert ix["finished_at"] is not None


def test_one_failing_wallet_does_not_stop_the_run(tmp_path, cfg, hubs):
    src = _Flaky(W["CHILD1"], *build())
    entries = [Entry(W["CHILD1"]), Entry(W["TARGET"])]
    ix = refresh_list(entries, cfg, hubs, tmp_path, source=src, now_ts=src.latest_ts + 60, log=lambda s: None)
    bad, good = ix["wallets"]
    assert bad["status"] == "error" and "simulated outage" in bad["error"] and bad["file"] is None
    assert good["status"] == "ok" and (tmp_path / good["file"]).exists()
    assert ix["totals"]["error"] == 1


def test_fresh_cached_report_is_reused_and_budget_stops_new_lookups(tmp_path, src, cfg, hubs):
    cache = Cache(tmp_path / "test_cache.sqlite")  # temp cache, never the real one
    now = src.latest_ts + 60
    entries = [Entry(W["TARGET"])]
    first = refresh_list(entries, cfg, hubs, tmp_path / "a", source=src, cache=cache, now_ts=now, log=lambda s: None)
    calls_before = src.calls
    again = refresh_list(entries, cfg, hubs, tmp_path / "b", source=src, cache=cache, now_ts=now, log=lambda s: None)
    assert again["wallets"][0]["status"] == "cached" and again["wallets"][0]["api_calls"] == 0
    assert src.calls == calls_before
    assert again["wallets"][0]["bands"] == first["wallets"][0]["bands"]
    forced = refresh_list(entries, cfg, hubs, tmp_path / "c", source=src, cache=cache, now_ts=now, refresh=True,
                          log=lambda s: None)
    assert forced["wallets"][0]["status"] == "ok"  # rebuilt (histories still come from the cache)

    budget = refresh_list([Entry(W["TARGET"]), Entry(W["CHILD1"])], cfg, hubs, tmp_path / "d", source=src,
                          now_ts=now, max_calls=1, log=lambda s: None)
    assert [w["status"] for w in budget["wallets"]] == ["ok", "skipped"]


def test_cli_refresh_then_dir_view(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a stray default cache would land here
    txs, labels = build()
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"transactions": txs, "labels": labels}))
    lst = tmp_path / "kols.txt"
    lst.write_text(f"{W['TARGET']} Planted\n{W['CHILD1']}\nbogus line\n")
    assert main(["refresh", str(lst), "--fixture", str(fx), "--out", "reports"]) == 0
    assert not (tmp_path / ".utr_cache.sqlite").exists()
    ix = json.loads((tmp_path / "reports" / "index.json").read_text())
    assert [w["name"] for w in ix["wallets"]] == ["Planted", None]

    (tmp_path / "reports" / "secret.json").write_text("{}")   # not in the index: never served
    srv = make_dir_server(tmp_path / "reports", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        home = urllib.request.urlopen(base + "/").read().decode()
        assert W["TARGET"] in home and "Planted" in home
        page = urllib.request.urlopen(f"{base}/w/{W['TARGET']}").read().decode()
        assert "All wallets" in page and '"back":"/"' in page
        api = json.loads(urllib.request.urlopen(f"{base}/w/{W['TARGET']}/api").read())
        assert api["target"] == W["TARGET"] and api["labels"][W["TARGET"]] == "Planted" and api["ranked"]
        for bad in ("/w/secret", "/w/..%2Findex", "/w/" + W["SIB1"], "/reports/index.json"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + bad)
            assert e.value.code == 404, bad
    finally:
        srv.shutdown()
        srv.server_close()
