"""Activity labels: facts about what each candidate does now; never part of the link score."""
from undertherug.links import build_link_report
from undertherug.score import score_report
from undertherug.sources import FixtureSource

from .scenario import W, build


def labels(cfg, hubs, now, **over):
    c = cfg.with_overrides(**over) if over else cfg
    rep = build_link_report(FixtureSource(*build()), W["TARGET"], c, hubs, now_ts=now)
    return rep, {x["address"]: x.get("activity") for x in rep.candidates}


def test_labels_now(cfg, hubs):
    src = FixtureSource(*build())
    now = src.latest_ts + 60
    rep, act = labels(cfg, hubs, now)
    assert act[W["CHILD1"]]["label"] == "active" and act[W["CHILD1"]]["trades_recent"] >= 1
    assert act[W["PASSTHRU"]]["label"] == "pass-through"
    assert act[W["SMALLBAL"]]["label"] == "empty"              # ~$69 is under the $100 bar
    assert act[W["SIB2"]]["label"] == "holding"                 # recent transfers, keeps 3 SOL, never trades
    s = rep.activity
    assert s["empty_below_usd"] == max(100, 0.01 * s["target_balance_usd"]) and s["sol_usd_assumed"]


class _RichTarget(FixtureSource):
    """Same data, but the target holds 1,000 SOL (a large KOL)."""

    def sol_balances(self, addresses):
        out = super().sol_balances(addresses)
        out[W["TARGET"]] = 1_000 * 10**9
        return out


def test_empty_bar_scales_with_the_target(cfg, hubs):
    now = FixtureSource(*build()).latest_ts + 60
    small = cfg.with_overrides(activity={"empty_min_usd": 50})
    rep = build_link_report(FixtureSource(*build()), W["TARGET"], small, hubs, now_ts=now)
    act = {x["address"]: x["activity"] for x in rep.candidates}
    assert act[W["SMALLBAL"]]["label"] == "holding"             # $69 counts for a small wallet...
    rep = build_link_report(_RichTarget(*build()), W["TARGET"], small, hubs, now_ts=now)
    act = {x["address"]: x["activity"] for x in rep.candidates}
    assert rep.activity["empty_below_usd"] == 1_500             # 1% of 1,000 SOL x $150
    assert act[W["SMALLBAL"]]["label"] == "empty"               # ...but is nothing to a large KOL


def test_dormant_after_a_quiet_spell(cfg, hubs):
    later = FixtureSource(*build()).latest_ts + 60 * 86_400
    _, act = labels(cfg, hubs, later)
    assert act[W["SIB2"]]["label"] == "dormant"
    assert act[W["CHILD1"]]["label"] != "active"


def test_labels_never_change_scores(cfg, hubs):
    now = FixtureSource(*build()).latest_ts + 60
    on, _ = labels(cfg, hubs, now)
    off, _ = labels(cfg, hubs, now, activity={"active_days": 0})
    s_on = {x["address"]: x["score"] for x in score_report(on.to_dict())}
    s_off = {x["address"]: x["score"] for x in score_report(off.to_dict())}
    assert s_on == s_off and off.activity is None


def test_busy_target_uses_a_higher_empty_floor(hubs):
    from .scenario import build_busy
    from .test_deep import NOW, cfg_for
    src = FixtureSource(*build_busy())
    rep = build_link_report(src, W["KOL"], cfg_for(), hubs, now_ts=NOW)
    assert rep.busy and rep.activity["busy_target"] and rep.activity["empty_below_usd"] >= 500


def test_recent_trading_volume_in_sol(cfg, hubs):
    from undertherug.activity import trade_sol
    src = FixtureSource(*build())
    rep, act = labels(cfg, hubs, src.latest_ts + 60)
    a = act[W["CHILD1"]]
    assert a["volume_sol_recent"] > 0 and a["volume_covers_window"] is True
    assert act[W["SIB2"]]["volume_sol_recent"] == 0            # never trades
    # the figure is the sum of the wallet's own SOL legs in its trades
    h = [t for t in src._by_addr[W["CHILD1"]] if t.ts >= src.latest_ts + 60 - cfg.activity.active_days * 86400]
    from undertherug.filters import trades_by
    expect = sum(trade_sol(t, W["CHILD1"]) for t in h if trades_by(t, W["CHILD1"], hubs))
    assert abs(a["volume_sol_recent"] - round(expect, 2)) < 1e-6
