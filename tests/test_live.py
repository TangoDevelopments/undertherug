"""Live lookup page (`utr view ADDRESS`): progress while the lookup runs, then the review page. Offline."""
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from undertherug.cli import main
from undertherug.links import build_link_report
from undertherug.progress import NullProgress, Progress
from undertherug.score import score_report
from undertherug.sources import FixtureSource
from undertherug.view import LiveLookup, make_live_server

from .scenario import W, build


class _Slow(FixtureSource):
    """Each page takes a few ms, like a (very fast) network, so steps can be seen running."""

    def get_transactions(self, address, **kw):
        time.sleep(0.004)
        return super().get_transactions(address, **kw)


def _run_with(src, cfg, hubs):
    def run(progress):
        rep = build_link_report(src, W["TARGET"], cfg, hubs, now_ts=src.latest_ts + 60, progress=progress).to_dict()
        return rep, src.labels, False
    return run


def _get(url):
    with urllib.request.urlopen(url) as r:
        return r.read().decode()


def test_progress_never_changes_the_result(cfg, hubs):
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    plain = build_link_report(src, W["TARGET"], cfg, hubs, now_ts=now).to_dict()
    p = Progress(W["TARGET"], cfg)
    watched = build_link_report(src, W["TARGET"], cfg, hubs, now_ts=now, progress=p).to_dict()
    score = lambda r: [(s["address"], s["score"], s["band"]) for s in score_report(r, cfg.scoring)]
    assert score(watched) == score(plain)
    assert p.preview_stage == "activity" and p.preview_counts["likely"] >= 1
    p.finish()
    snap = p.snapshot()
    assert snap["done"] and snap["fraction"] == 1.0
    assert {s["key"]: s["status"] for s in snap["steps"]} == {
        "history": "done", "scans": "skipped", "funding": "done", "direct": "done", "sweeps": "done",
        "co_trading": "done", "activity": "done", "identity": "done"}
    NullProgress().start("anything")  # no-op


def test_live_server_shows_progress_then_results(cfg, hubs):
    src = _Slow(*build())
    live = LiveLookup(W["TARGET"], _run_with(src, cfg, hubs), cfg.scoring, cfg)
    srv = make_live_server(live, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        first = _get(base + "/")
        assert "Looking up" in first and "/api/progress" in first      # progress page before the lookup runs
        with pytest.raises(urllib.error.HTTPError):                     # no report yet
            _get(base + "/api/report")
        live.start()
        seen_running, seen_preview, snap = set(), False, None
        deadline = time.time() + 60
        while time.time() < deadline:
            snap = json.loads(_get(base + "/api/progress"))
            seen_running |= {s["key"] for s in snap["steps"] if s["status"] == "running"}
            seen_preview |= bool(snap["preview"]) and not snap["done"]
            if snap["done"] or snap["error"]:
                break
            time.sleep(0.01)
        assert snap["done"] and not snap["error"], snap
        assert seen_running, "no step was ever seen running"
        assert 0 < snap["calls"] and snap["fraction"] == 1.0
        final = _get(base + "/")
        assert 'data-page="results"' in final and 'data-page="live"' not in final
        assert json.loads(_get(base + "/api/report"))["ranked"][0]["address"] == W["CHILD1"]
        assert seen_preview or snap["preview"]  # wallets were visible before the final page
    finally:
        srv.shutdown()
        srv.server_close()


def test_failed_lookup_is_shown_not_raised(cfg):
    def boom(progress):
        progress.start("history")
        raise RuntimeError("Helius said no")
    live = LiveLookup(W["TARGET"], boom, cfg.scoring, cfg).start()
    live.thread.join(5)
    snap = live.progress.snapshot()
    assert snap["error"] == "RuntimeError: Helius said no" and not snap["done"] and live.page is None


def test_cli_view_address_runs_live(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a stray default cache would land here
    txs, labels = build()
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"transactions": txs, "labels": labels}))
    import undertherug.view as view
    got = {}

    def fake_serve_live(live, host, port, open_browser=False):
        got.update(host=host, port=port)
        live._work()  # run the lookup here instead of behind a server
        got["snap"] = live.progress.snapshot()
        got["data"] = live.data
        return 0
    monkeypatch.setattr(view, "serve_live", fake_serve_live)
    assert main(["view", W["TARGET"], "--fixture", str(fx), "--port", "0"]) == 0
    assert got["host"] == "127.0.0.1" and got["snap"]["done"]
    assert got["data"]["ranked"][0]["address"] == W["CHILD1"] and got["data"]["labels"]
    assert not (tmp_path / ".utr_cache.sqlite").exists()


def test_busy_target_scans_step_running_then_reused(tmp_path, cfg, hubs):
    from undertherug.cache import Cache
    from .scenario import build_busy
    from .test_cache import NOW, cfg_for
    cfg = cfg_for()  # the busy-target settings the cache tests use
    src = FixtureSource(*build_busy())
    cache = Cache(tmp_path / "test_cache.sqlite")  # temp cache, never the real one
    steps = {}
    for run in ("first", "second"):
        p = Progress(W["KOL"], cfg)
        build_link_report(src, W["KOL"], cfg, hubs, now_ts=NOW, solscan=src, cache=cache, progress=p)
        p.finish()
        steps[run] = {s["key"]: s for s in p.snapshot()["steps"]}
    assert "busy" in steps["first"]["history"]["detail"]
    assert steps["first"]["scans"]["status"] == "done" and steps["first"]["scans"]["detail"].startswith("done:")
    assert steps["second"]["scans"]["status"] == "done" and "reused" in steps["second"]["scans"]["detail"]


def test_per_wallet_events_with_sentences_and_map_points(cfg, hubs):
    src = FixtureSource(*build())
    p = Progress(W["TARGET"], cfg, "Planted")
    build_link_report(src, W["TARGET"], cfg, hubs, now_ts=src.latest_ts + 60, progress=p)
    p.finish()
    kinds = {e["kind"] for e in p.events}
    assert {"check", "found", "evidence", "drop", "activity"} <= kinds
    found = {e["a"]: e for e in p.events if e["kind"] == "found"}
    child = found[W["CHILD1"]]
    assert "Planted" in child["text"] and child["point"]["a"] == W["CHILD1"] and child["stage"] == "funding"
    assert any(e["kind"] == "drop" and "Binance" in e["text"] for e in p.events)        # ruled out, with a reason
    # a wallet's band only goes where the final result says
    final = {s["address"]: s["band"] for s in score_report(
        build_link_report(src, W["TARGET"], cfg, hubs, now_ts=src.latest_ts + 60).to_dict(), cfg.scoring)}
    last = {}
    for e in p.events:
        if e["kind"] in ("found", "evidence"):
            last[e["a"]] = e["band"]
    assert last[W["CHILD1"]] == "s" and final[W["CHILD1"]] == "likely"
    # incremental reads
    snap = p.snapshot(since=p.seq - 5)
    assert [e["seq"] for e in snap["events"]] == list(range(p.seq - 4, p.seq + 1)) and snap["seq"] == p.seq
    assert p.snapshot()["events"] == []                         # no "since": no event backlog in the payload
