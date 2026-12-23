"""Co-trading: same tokens, same moment, across 3+ tokens; copy-traders discounted."""
from undertherug.config import ScoringConfig
from undertherug.links import build_link_report
from undertherug.schema_check import load_schema, validate
from undertherug.score import score_report
from undertherug.sources import FixtureSource

from .scenario import W, build_busy
from .test_deep import NOW, cfg_for


def run(hubs, **over):
    src = FixtureSource(*build_busy())
    rep = build_link_report(src, W["KOL"], cfg_for(**over), hubs, now_ts=NOW).to_dict()
    return rep, {s["address"]: s for s in score_report(rep)}


def test_side_wallet_trading_in_the_same_slot(hubs):
    rep, s = run(hubs)
    ct = s[W["SIDE_CO"]]["families"]["co_trading"]
    sc = ScoringConfig()
    assert ct["points"] == min(sc.co_base + sc.co_step * 1 + sc.co_same_slot_bonus, sc.co_cap)  # 4 tokens, same slot
    assert "co_trading" in s[W["SIDE_CO"]]["independent_families"]
    assert s[W["SIDE_CO"]]["band"] == "likely"
    assert rep["co_trading"]["with_matches"] >= 3


def test_copy_trader_is_discounted(hubs):
    _, s = run(hubs)
    ct = s[W["COPYCAT"]]["families"]["co_trading"]
    assert "copy-trader-like" in ct["reasons"][0]["text"]
    assert ct["points"] == -ScoringConfig().co_copy_penalty and s[W["COPYCAT"]]["band"] == "weak"


def test_one_shared_token_is_not_a_signal(hubs):
    _, s = run(hubs)
    ct = s[W["RANDOMBUY"]]["families"]["co_trading"]
    assert ct["points"] == 0 and ct["reasons"][0]["text"].startswith("note:")


def test_co_trade_packets_validate(hubs):
    _, s = run(hubs)
    schema = load_schema("evidence_packet.schema.json")
    p = s[W["SIDE_CO"]]["packet"]
    assert validate(p, schema) == []
    assert any(l["type"] == "co_trade" and l["slot_delta"] == 0 for l in p["links"])


def test_co_trading_can_be_switched_off(hubs):
    src = FixtureSource(*build_busy())
    cfg = cfg_for().with_overrides(cotrade={"min_tokens": 0})
    rep = build_link_report(src, W["KOL"], cfg, hubs, now_ts=NOW).to_dict()
    assert rep["co_trading"] is None
    assert all("co_trading" not in c["families"] for c in rep["candidates"])
