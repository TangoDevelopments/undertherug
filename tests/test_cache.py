"""History cache: reuse, top-up of new activity, hubs, and busy-target scans."""

from undertherug.cache import Cache, tx_from_json, tx_to_json
from undertherug.links import build_link_report
from undertherug.sources import FixtureSource

from .scenario import BASE_TS, W, Builder, addr, build, build_busy
from .test_deep import NOW, cfg_for


def cands(rep):
    return {c["address"] for c in rep.candidates}


def test_tx_round_trip():
    src = FixtureSource(*build())
    for tx in src.get_transactions(W["TARGET"], limit=100):
        back = tx_from_json(tx_to_json(tx))
        assert back == tx and back.swap_shaped == tx.swap_shaped


def test_repeat_lookup_uses_no_api_calls(tmp_path, cfg, hubs, now):
    cache = Cache(tmp_path / "c.sqlite")
    cold_src = FixtureSource(*build())
    cold = build_link_report(cold_src, W["TARGET"], cfg, hubs, now_ts=now, cache=cache)
    warm_src = FixtureSource(*build())
    warm = build_link_report(warm_src, W["TARGET"], cfg, hubs, now_ts=now, cache=cache)
    assert cold_src.calls > 0 and warm_src.calls == 0
    assert warm.to_dict()["candidates"] == cold.to_dict()["candidates"]
    assert warm.cache["hit"] + warm.cache["hub_hit"] > 0 and warm.cache["miss"] == 0


def _with_new_side_wallet():
    txs, labels = build()
    b = Builder()
    b.slot = 400_000_000
    newest = max(t["timestamp"] for t in txs)
    new = b.transfer(newest + 3600, W["TARGET"], addr("NEWSIDE"), 3)
    new["signature"] = "NEW" + new["signature"][3:]
    return txs + [new], labels


def test_top_up_fetches_only_new_activity(tmp_path, cfg, hubs, now):
    cache = Cache(tmp_path / "c.sqlite")
    build_link_report(FixtureSource(*build()), W["TARGET"], cfg, hubs, now_ts=now, cache=cache)
    stale = cfg.with_overrides(collect={"cache_max_age_hours": 0})
    later = now + 2 * 3600
    warm_src = FixtureSource(*_with_new_side_wallet())
    warm = build_link_report(warm_src, W["TARGET"], stale, hubs, now_ts=later, cache=cache)
    cold_src = FixtureSource(*_with_new_side_wallet())
    cold = build_link_report(cold_src, W["TARGET"], stale, hubs, now_ts=later)
    assert addr("NEWSIDE") in cands(warm)                    # the new transfer was picked up
    assert cands(warm) == cands(cold)                          # same answer as a fresh lookup
    assert warm.cache["topup"] > 0 and warm_src.calls < cold_src.calls


def test_cached_hub_is_not_topped_up(tmp_path, cfg, hubs, now):
    cache = Cache(tmp_path / "c.sqlite")
    build_link_report(FixtureSource(*build()), W["TARGET"], cfg, hubs, now_ts=now, cache=cache)
    assert cache.meta(W["BUSY"]).stop_reason == "degree_cap"
    stale = cfg.with_overrides(collect={"cache_max_age_hours": 0})
    rep = build_link_report(FixtureSource(*build()), W["TARGET"], stale, hubs, now_ts=now + 3600, cache=cache)
    assert rep.cache["hub_hit"] >= 1 and W["BUSY"] not in cands(rep)


def test_counterparty_cached_then_looked_up_as_target(tmp_path, cfg, hubs, now):
    """A wallet first cached as someone's counterparty (windowed fetch) is deepened when it becomes the target."""
    cache = Cache(tmp_path / "c.sqlite")
    build_link_report(FixtureSource(*build()), W["TARGET"], cfg, hubs, now_ts=now, cache=cache)
    assert cache.meta(W["CHILD1"]) is not None
    via_cache = build_link_report(FixtureSource(*build()), W["CHILD1"], cfg, hubs, now_ts=now, cache=cache)
    fresh = build_link_report(FixtureSource(*build()), W["CHILD1"], cfg, hubs, now_ts=now)
    assert cands(via_cache) == cands(fresh)


def test_busy_target_scans_are_reused_then_incremental(tmp_path, hubs):
    cache = Cache(tmp_path / "c.sqlite")
    cfg = cfg_for()
    src = FixtureSource(*build_busy())
    cold = build_link_report(src, W["KOL"], cfg, hubs, now_ts=NOW, solscan=src, cache=cache)
    assert cold.recent_scan and cold.year_scan and cache.scan_meta(W["KOL"], "year")
    warm_src = FixtureSource(*build_busy())
    warm = build_link_report(warm_src, W["KOL"], cfg, hubs, now_ts=NOW, solscan=warm_src, cache=cache)
    assert set(warm.cache["scans_reused"]) >= {"recent", "year"}
    assert warm.busy == cold.busy and cands(warm) == cands(cold)
    assert warm_src.calls == 0
    stale = cfg_for(cache_max_age_hours=0)
    inc_src = FixtureSource(*build_busy())
    inc = build_link_report(inc_src, W["KOL"], stale, hubs, now_ts=NOW + 3600, solscan=inc_src, cache=cache)
    assert set(inc.cache["scans_incremental"]) >= {"recent", "year"}
    assert cands(inc) == cands(cold)
    assert inc.year_scan["rows"] < cold.year_scan["rows"]   # only the period since the cached scan


def test_budget_cut_history_is_continued_next_time(tmp_path, cfg, hubs, now):
    cache = Cache(tmp_path / "c.sqlite")
    tight = cfg.with_overrides(collect={"max_api_calls": 12})
    build_link_report(FixtureSource(*build()), W["TARGET"], tight, hubs, now_ts=now, cache=cache)
    cut = [a for a in (W[n] for n in W) if (m := cache.meta(a)) and m.stop_reason == "budget"]
    rep = build_link_report(FixtureSource(*build()), W["TARGET"], cfg, hubs, now_ts=now, cache=cache)
    fresh = build_link_report(FixtureSource(*build()), W["TARGET"], cfg, hubs, now_ts=now)
    assert cands(rep) == cands(fresh)
    assert all(cache.meta(a).stop_reason != "budget" for a in cut)


def test_cli_returns_cached_report_until_refresh(tmp_path, capsys):
    import json
    from undertherug.cli import main
    from .scenario import build as b
    f = tmp_path / "fx.json"
    txs, labels = b()
    f.write_text(json.dumps({"labels": labels, "transactions": txs}))
    db = str(tmp_path / "c.sqlite")
    args = ["links", W["TARGET"], "--fixture", str(f), "--cache", db, "--json"]
    assert main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert main(args) == 0
    cap = capsys.readouterr()
    second = json.loads(cap.out)
    assert "cached report" in cap.err and second["candidates"] == first["candidates"]
    assert main(args + ["--refresh"]) == 0
    cap = capsys.readouterr()
    assert "cached report" not in cap.err


def test_target_with_more_new_activity_than_it_keeps_is_not_fetched_twice(tmp_path, cfg, hubs, now):
    """A busy trader looked up days ago: more new txs than the target keeps. The top-up's pages are the newest
    ones, so they are kept rather than thrown away and fetched again."""
    cache = Cache(tmp_path / "c.sqlite")
    small = cfg.with_overrides(collect={"target_max_txs": 200, "cache_max_age_hours": 0})
    build_link_report(FixtureSource(*build()), W["TARGET"], small, hubs, now_ts=now, cache=cache)
    txs, labels = build()
    b = Builder()
    b.slot = 500_000_000
    newest = max(t["timestamp"] for t in txs)
    for i in range(250):  # an hour apart: lots of new activity, still not "busy" by the first-page rule
        t = b.transfer(newest + 3600 * (i + 1), W["TARGET"], addr("PAYEE"), 0.01)
        t["signature"] = f"NEWTX{i:04d}" + t["signature"][9:]
        txs.append(t)
    later = newest + 3600 * 251

    class Counting(FixtureSource):
        target_pages = 0

        def get_transactions(self, address, **kw):
            if address == W["TARGET"]:
                Counting.target_pages += 1
            return super().get_transactions(address, **kw)

    src = Counting(txs, labels)
    rep = build_link_report(src, W["TARGET"], small, hubs, now_ts=later, cache=cache)
    assert Counting.target_pages == 2                          # 200 kept / 100 per page, fetched once
    hist = cache.history(W["TARGET"])
    assert len(hist.txs) == 200 and hist.txs[0].signature.startswith("NEWTX0249")
    assert rep.cache["refetch"] == 0


def test_stats_counts_transactions_without_a_table_scan(tmp_path):
    """stats()["txs"] reads MAX(rowid) (one page) instead of COUNT(*) (a 58 s full scan of the server's 5 GB cache):
    still exact, including after repeat inserts of the same transactions."""
    cache = Cache(tmp_path / "c.sqlite")
    assert cache.stats()["txs"] == 0                                         # empty cache
    txs = FixtureSource(*build()).get_transactions(W["TARGET"], limit=100)
    with cache._lock:
        cache._put_txs(txs[:5])
        cache._put_txs(txs)                                                  # repeats are ignored, not re-numbered
        cache._put_txs(txs[:3])
        true = cache._db.execute("SELECT COUNT(*) FROM tx").fetchone()[0]
    assert true == len({t.signature for t in txs}) and cache.stats()["txs"] == true
