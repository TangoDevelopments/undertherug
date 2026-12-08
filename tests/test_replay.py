"""Replay source: rebuild a lookup from a history cache with no API calls (budget tuning offline)."""
import os

from undertherug.cache import Cache
from undertherug.links import build_link_report
from undertherug.score import score_report
from undertherug.sources.replay import ReplaySource

from .scenario import W


def test_replay_from_cache_matches_live_and_never_writes(tmp_path, scenario_source, cfg, hubs, now):
    path = tmp_path / "test_cache.sqlite"  # temp cache, never the real one
    live = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now, cache=Cache(path)).to_dict()
    before = os.path.getmtime(path), os.path.getsize(path)

    src = ReplaySource.from_cache(path)
    rep = build_link_report(src, W["TARGET"], cfg, hubs, now_ts=now, solscan=src, cache=None).to_dict()
    assert (os.path.getmtime(path), os.path.getsize(path)) == before
    assert rep["api_calls"] == src.calls > 0
    assert set(rep["api_calls_by_phase"]) >= {"funding", "direct", "sweeps", "co_trading", "activity"}
    band = lambda r: {s["address"]: s["band"] for s in score_report(r, cfg.scoring)}
    b_live, b_rep = band(live), band(rep)
    for name in ("CHILD1", "SIB1", "FRIEND_B", "BAGGY", "BATCH1"):
        assert b_rep[W[name]] == b_live[W[name]], name


def test_cotrading_gets_its_own_allowance_after_budget_is_spent(scenario_source, cfg, hubs, now):
    tight = cfg.with_overrides(collect={"max_api_calls": 20, "busy_extra_calls": 0})
    rep = build_link_report(scenario_source, W["TARGET"], tight, hubs, now_ts=now).to_dict()
    assert any(t.startswith("budget") for t in rep["truncated"])
    assert 0 < rep["api_calls_by_phase"]["co_trading"] <= cfg.cotrade.max_calls
