"""Dormant wallets, early busy detection, parallel fetching, pool skipping in the year scan."""
from undertherug.collect import Budget, fetch_history
from undertherug.config import CollectConfig, Config
from undertherug.context import LookupContext
from undertherug.links import build_link_report
from undertherug.sources import FixtureSource
from undertherug.yearscan import year_scan

from .scenario import BASE_TS, W, build, build_busy
from .test_deep import NOW, cfg_for


def test_dormant_target_is_still_looked_up(scenario_source, cfg, hubs, now):
    active = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now)
    later = build_link_report(FixtureSource(*build()), W["TARGET"], cfg, hubs, now_ts=BASE_TS + 200 * 86_400)
    assert later.funding.nodes[W["TARGET"]].tx_count == active.funding.nodes[W["TARGET"]].tx_count
    assert {c["address"] for c in later.candidates} == {c["address"] for c in active.candidates}


def test_dormant_counterparty_keeps_its_latest_txs(scenario_source):
    # 1-day window that ends long after OLDFRIEND's activity: without window_min_txs it would come back empty.
    c = CollectConfig(window_days=1)
    late = BASE_TS + 300 * 86_400
    assert fetch_history(scenario_source, W["OLDFRIEND"], c, Budget(10), now_ts=late).txs == []
    h = fetch_history(scenario_source, W["OLDFRIEND"], c, Budget(10), now_ts=late, window_min_txs=200)
    assert h.txs and h.stop_reason == "exhausted"


def test_parallel_fetching_gives_the_same_report(cfg, hubs, now):
    one = build_link_report(FixtureSource(*build()), W["TARGET"], cfg.with_overrides(collect={"fetch_workers": 1}),
                            hubs, now_ts=now).to_dict()
    many = build_link_report(FixtureSource(*build()), W["TARGET"], cfg.with_overrides(collect={"fetch_workers": 6}),
                             hubs, now_ts=now).to_dict()
    for k in ("candidates", "direct_links", "shared_sweeps", "service_accounts"):
        assert many[k] == one[k], k


def test_busy_target_detected_from_first_page(hubs):
    src = FixtureSource(*build_busy())
    cfg = cfg_for(busy_first_page_days=30, busy_target_max_txs=60, deep_window_days=30)
    rep = build_link_report(src, W["KOL"], cfg, hubs, now_ts=NOW, solscan=src)
    assert rep.busy == "first_page" and rep.recent_scan and rep.year_scan
    assert rep.deep_scan["api_calls"] <= 20  # with Solscan, only a short deep scan runs beside the recent scan
    names = {c["address"] for c in rep.candidates}
    for n in ("SIDE_K1", "SIDE_K2", "SIDE_K3", "SIDE_K4", "OLDFUNDER_K", "BAGS"):
        assert W[n] in names, n
    assert W["SMALL2"] not in names and W["POOL"] not in names
    assert "target" in rep.timings and "total" in rep.timings


def test_quiet_target_is_not_busy(scenario_source, cfg, hubs, now):
    rep = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now)
    assert rep.busy is None and rep.deep_scan is None and rep.year_scan is None


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def big_transfers(self, address, *, since_ts, mins):
        return self.rows, 1, False


def test_year_scan_skips_pool_counterparties_both_ways(hubs):
    me, pool, side = W["KOL"], W["POOL"], W["SIDE_K3"]
    row = lambda i, a, b: {"trans_id": f"sig{i}", "block_time": NOW - i, "from_address": a, "to_address": b,
                           "flow": "out" if a == me else "in"}
    rows = [row(i, me, pool) if i % 2 else row(i, pool, me) for i in range(10)] + [row(50, me, side), row(51, me, side),
                                                                                   row(52, me, side)]
    src = FixtureSource(*build_busy())
    ctx = LookupContext(src, Config().with_overrides(collect={"year_pool_min_rows": 5}), hubs, now_ts=NOW)
    hist = ctx._fetch(me)[0]
    _, scan = year_scan(ctx, hist, _Rows(rows))
    assert scan.pool_txs_skipped == 10 and scan.candidate_txs == 3   # one-way SIDE_K3 rows are never "pool"


def test_recent_scan_drops_swaps_small_and_spam_before_helius(hubs):
    src = FixtureSource(*build_busy())
    rep = build_link_report(src, W["KOL"], cfg_for(), hubs, now_ts=NOW, solscan=src)
    r = rep.recent_scan
    assert r and r["stop_reason"] == "done"
    assert r["swaps_dropped"] > 0 and r["trades_dropped"] == 0   # swaps never reach Helius
    assert r["small_dropped"] >= 1                               # 0.5 SOL to SMALLGUY
    assert r["spam_dropped"] >= 1                                # SPAMMER's airdrop
    names = {c["address"] for c in rep.candidates}
    for n in ("SIDE_K1", "SIDE_K2", "BAGS", "OLDFUNDER_K"):      # OLDFUNDER_K (day -40) comes from the year scan
        assert W[n] in names, n
    assert W["SMALLGUY"] not in names and W["SPAMMER"] not in names


def test_without_solscan_the_deep_scan_still_runs(hubs):
    src = FixtureSource(*build_busy())
    rep = build_link_report(src, W["KOL"], cfg_for(), hubs, now_ts=NOW)
    assert rep.deep_scan and rep.recent_scan is None


def test_recent_scan_alone_when_cross_check_off(hubs):
    src = FixtureSource(*build_busy())
    rep = build_link_report(src, W["KOL"], cfg_for(deep_max_calls_with_recent=0), hubs, now_ts=NOW, solscan=src)
    assert rep.recent_scan and rep.deep_scan is None
