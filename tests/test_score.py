"""Step 3: deterministic scoring and evidence packets, on the planted scenario."""
import json

import pytest

from undertherug.cli import main
from undertherug.config import ScoringConfig
from undertherug.links import build_link_report
from undertherug.render import render_scored
from undertherug.schema_check import load_schema, validate
from undertherug.score import score_report
from undertherug.validate_cmd import validate_files

from .scenario import W


@pytest.fixture
def ranked(scenario_source, cfg, hubs, now):
    rep = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now).to_dict()
    return rep, score_report(rep, cfg.scoring)


def get(ranked, name):
    return next((s for s in ranked[1] if s["address"] == W[name]), None)


def test_planted_links_rank_likely_or_possible(ranked):
    assert get(ranked, "CHILD1")["band"] == "likely"  # fresh child that traded at once
    # fresh sibling also sweeping to COLD: was "likely" through the in-cluster sweep bonus, removed 2026-12-01
    # (owner labels: paying a wallet the target also pays is not same-owner evidence); still found, possible
    assert get(ranked, "SIB1")["band"] == "possible"
    for name in ("PARENT", "CHILD2", "SIB2", "FRIEND_B", "MAIN", "SIDE", "COLD", "VAULT"):
        assert get(ranked, name)["band"] in ("likely", "possible"), name
    assert ranked[1][0]["address"] == W["CHILD1"]


def test_negative_controls_are_weak_or_absent(ranked):
    for name in ("BUSY", "POISONER", "MERCHANT", "SPAMMER", "CASINO_HOT", "GEM_HOT", "PAYOUT_HOT",
                 "CASINO_DEP", "PERP_DEP", "GEM_DEP", "C2_DEP", "DEP", "UPOOL", "FEECOLL"):
        s = get(ranked, name)
        assert s is None or s["band"] == "weak", name
    for name in ("STRANGER", "OTHERGUY", "RELAYER", "APPFEE", "OLDFRIEND"):  # single or one-way contacts
        assert get(ranked, name)["band"] == "weak", name


def test_single_payment_into_shared_deposit_is_weak_repeated_is_not(ranked):
    side = get(ranked, "SIDE")["families"]["shared_sweep"]  # 2 payments into CASINO_DEP
    assert side["reasons"][0]["points"] == ScoringConfig().deposit_repeated
    other = get(ranked, "OTHERGUY")["families"]["shared_sweep"]  # 1 payment into DEP
    assert other["reasons"][0]["points"] == ScoringConfig().deposit_single


def test_target_passing_on_money_earns_no_relay_points(ranked):
    d = get(ranked, "OTHERGUY")["families"]["direct_transfer"]
    assert any(r["points"] == 0 and r["text"].startswith("note:") for r in d["reasons"])
    assert get(ranked, "OTHERGUY")["independence_bonus"] == 0  # a 6-point family does not earn the bonus


def test_every_point_has_signatures(ranked):
    for s in ranked[1]:
        for fam in s["families"].values():
            for r in fam["reasons"]:
                assert r["sigs"] or r["points"] == 0, (s["address"], r)


def test_packets_validate_and_cite_only_known_signatures(ranked):
    rep, scored = ranked
    schema = load_schema("evidence_packet.schema.json")
    for s in scored:
        p = s["packet"]
        assert validate(p, schema) == [], (s["address"], validate(p, schema))
        assert p["script_score"] == s["score"] and p["links"]
        assert {l["sig"] for l in p["links"]} <= set(s["signatures"]) | {
            t["sig"] for sw in rep["shared_sweeps"] if sw["destination"] == s["address"]
            for m in sw["members"] for t in m["transfers"]}


def test_shared_deposit_packet_names_the_service_account(ranked):
    p = get(ranked, "SIDE")["packet"]
    assert {l["type"] for l in p["links"]} == {"shared_deposit"}
    assert p["service_accounts"][0]["address"] == W["CASINO_DEP"]


def test_schema_validator_rejects_bad_packets():
    schema = load_schema("evidence_packet.schema.json")
    bad = {"target": "a", "candidate": "b", "candidate_profile": {"tx_count": 1, "unique_counterparties": 1},
           "links": [{"type": "same_person", "sig": "x", "ts": "t", "from": "a", "to": "b"}], "script_score": 140,
           "extra": 1}
    errs = validate(bad, schema)
    assert any("same_person" in e for e in errs) and any("maximum" in e for e in errs)
    assert any("extra" in e for e in errs)


def test_render_scored_wording(ranked):
    text = render_scored(W["TARGET"], ranked[1][:5])
    assert "strongly linked on-chain" in text and "same person" not in text.lower()
    assert "https://solscan.io/tx/" in text


def test_cli_score_from_saved_report(tmp_path, ranked, capsys):
    f = tmp_path / "links.json"
    f.write_text(json.dumps(ranked[0]))
    assert main(["score", "--from", str(f), "--json", "--top", "3"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [s["address"] for s in out["ranked"]] == [s["address"] for s in ranked[1][:3]]


def test_validate_against_ground_truth(tmp_path, ranked):
    f = tmp_path / "links.json"
    f.write_text(json.dumps(ranked[0]))
    truth = tmp_path / "truth.toml"
    truth.write_text(f'[[case]]\ntarget = "{W["TARGET"]}"\n'
                     f'linked = ["{W["CHILD1"]}", "{W["CASINO_DEP"]}"]\n'
                     f'not_linked = ["{W["STRANGER"]}", "{W["BUSY"]}"]\n')
    text, tally = validate_files(str(truth), [str(f)])
    assert tally["linked_likely_or_possible"] == 1 and tally["linked_service_account"] == 1
    assert tally["false_positive"] == 0 and tally["linked_missed"] == 0


def test_exchange_like_counterparty_is_dropped(ranked):
    rep, _ = ranked
    assert get(ranked, "EXCH_LIKE") is None
    assert rep["filtered_links"].get("service_like", 0) >= 1


def test_bag_transfers_score_as_moving_holdings(ranked):
    fam = get(ranked, "BAGGY")["families"]["direct_transfer"]
    r = fam["reasons"][0]
    assert r["text"].startswith("bag transfers: target sent it 3 different tokens")
    assert r["points"] == ScoringConfig().bag_base + 2 * ScoringConfig().bag_step


def test_funding_with_unknown_freshness_counts_less(hubs):
    from undertherug.sources import FixtureSource
    from .scenario import build_busy
    from .test_deep import NOW, cfg_for
    src = FixtureSource(*build_busy())
    rep = build_link_report(src, W["KOL"], cfg_for(), hubs, now_ts=NOW).to_dict()
    s = next(x for x in score_report(rep) if x["address"] == W["OLDFUNDER_K"])
    r = s["families"]["funding"]["reasons"][0]
    assert "freshness unknown" in r["text"] and "traded" not in r["text"]  # busy KOL: no quick-trade bonus
    assert r["points"] == ScoringConfig().fund_direct - ScoringConfig().fund_unknown_fresh_penalty


def test_destination_many_others_pay_into_is_a_service(ranked):
    rep, _ = ranked
    assert get(ranked, "PAYSVC") is None
    assert W["PAYSVC"] in rep["service_like"]
    assert rep["filtered_links"].get("sweep_dest_service_like", 0) >= 1


def test_batch_send_to_several_wallets(ranked):
    sc = ScoringConfig()
    for name in ("BATCH1", "BATCH2", "BATCH3"):
        f = get(ranked, name)["families"]["distribution"]
        assert f["independent"] and f["points"] == sc.dist_base + sc.dist_same_tx_bonus, name
        assert "in the same transaction" in f["reasons"][0]["text"]


def test_giveaway_to_many_wallets_is_not_a_batch_send(ranked):
    from .scenario import addr
    gifted = [s for s in ranked[1] if s["address"] in {addr(f"gift{i}") for i in range(20)}]
    assert gifted and all("distribution" not in s["families"] for s in gifted)


def test_token_dust_pings_are_not_candidates(ranked):
    rep, _ = ranked
    cands = {c["address"] for c in rep["candidates"]}
    for name in ("DUSTPING1", "DUSTPING2", "DUSTPING3"):
        assert W[name] not in cands, name
    assert not any(l["counterparty"] == W["DUSTPING1"] for l in rep["direct_links"])


def test_round_trip_funding_is_strong_and_one_way_is_not(ranked, cfg):
    """Busy targets (freshness unknown): a wallet the target funded AND that funded the target is a strong link
    (owner labels: 69/69 linked); one-way funding stays weak-to-possible. Planted at report level, because the
    scenario's own target is fresh, so the funding tree never records funding into it twice."""
    rep = json.loads(json.dumps(ranked[0]))
    sig_out, sig_in, sig_one = "rt" + "1" * 86, "rt" + "2" * 86, "ow" + "3" * 86
    item = lambda kind, sol, sig: {"kind": kind, "via": None, "sol": sol, "child_fresh": None,
                                   "minutes_to_first_trade": None, "sigs": [sig]}
    rep["candidates"] += [
        # as labelled live (West, Cooker): funded both ways, plus the same money moving back and forth many times
        {"address": W["T1"], "families": {"funding": [item("funded_by_target", 12, sig_out), item("funded_target", 9, sig_in)],
                                          "direct_transfer": {"n_out": 4, "n_in": 18, "bidirectional": True, "sol_out": 12,
                                                              "sol_in": 9, "relay": False, "sigs": [sig_out, sig_in]}},
         "signatures": [sig_out, sig_in], "n_families": 2, "independent_families": ["funding"], "in_funding_graph": True},
        {"address": W["T2"], "families": {"funding": [item("funded_by_target", 12, sig_one)]}, "signatures": [sig_one],
         "n_families": 1, "independent_families": ["funding"], "in_funding_graph": True}]
    out = {s["address"]: s for s in score_report(rep, cfg.scoring)}
    rt, one = out[W["T1"]], out[W["T2"]]
    assert rt["band"] == "likely" and one["band"] == "weak"
    alone = dict(rep["candidates"][-2], families={"funding": rep["candidates"][-2]["families"]["funding"]}, n_families=1)
    rep2 = dict(rep, candidates=rep["candidates"][:-2] + [alone])
    assert next(s for s in score_report(rep2, cfg.scoring) if s["address"] == W["T1"])["band"] == "possible"  # needs both
    assert rt["families"]["funding"]["reasons"][0]["text"].startswith("funding both ways")
    assert set(rt["families"]["funding"]["reasons"][0]["sigs"]) == {sig_out, sig_in}   # every edge carries its tx
    from undertherug.explain import explain_all
    sent = explain_all(rep, list(out.values()), cfg.scoring, "Cooker")[W["T1"]]["signals"][0]["sentence"]
    assert "money went both ways" in sent and "same person" not in sent


def test_pool_accounts_are_never_scored(ranked, hubs):
    """Live 2026-12-04 (PancakeSwap CLMM): pool accounts are program-derived (off the ed25519 curve, no private
    key), so they are left out of scoring even when the money looks like transfers both ways; liquidity ops
    (OPEN_POSITION / DECREASE_LIQUIDITY) are not transfers at all."""
    from undertherug.addresses import is_on_curve
    assert not is_on_curve(W["LPPOOL"]) and is_on_curve(W["TARGET"])
    assert any(c["address"] == W["LPPOOL"] for c in ranked[0]["candidates"])   # found as a counterparty...
    assert get(ranked, "LPPOOL") is None                                       # ...but never scored
    assert not any(c["address"] == W["LPV"] for c in ranked[0]["candidates"])  # liquidity txs are not links
    assert all(is_on_curve(s["address"]) for s in ranked[1])


def test_known_wallets_are_on_curve_and_pdas_are_not():
    from undertherug.addresses import is_on_curve
    for a in ("JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4", "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9"):
        assert isinstance(is_on_curve(a), bool)
    assert is_on_curve("5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9")       # Binance hot wallet: a keypair
    assert not is_on_curve("not-base58!") and not is_on_curve("1111")


def test_friend_who_sends_money_is_not_strong(ranked, cfg):
    """Live 2026-12-04: a friend (owner-confirmed separate person) sent 20 SOL, got USDC back days later, and
    traded 3 of the same tokens within seconds: it scored 85 (strong). One exchange each way in different assets
    is a payment and its settlement, and the 3-token minimum with no same-slot trade is thin."""
    f = get(ranked, "FRIEND_C")
    assert f is not None and f["band"] != "likely", f["score"]
    assert "different assets" in f["families"]["direct_transfer"]["reasons"][0]["text"]
    assert "thin" in f["families"]["co_trading"]["reasons"][0]["text"]
    assert f["families"]["co_trading"]["raw_points"] == cfg.scoring.co_thin_points
    from dataclasses import replace
    old = replace(cfg.scoring, strong_needs_trading=False, direct_swap_like_one_way=False, co_thin_points=100)
    assert next(s for s in score_report(ranked[0], old) if s["address"] == W["FRIEND_C"])["band"] == "likely"
    guard = replace(cfg.scoring, direct_swap_like_one_way=False, co_thin_points=100)  # the guard alone holds it
    held = next(s for s in score_report(ranked[0], guard) if s["address"] == W["FRIEND_C"])
    assert held["band"] == "possible" and held["held_below_strong"]["would_score"] >= cfg.scoring.likely_min


def test_money_only_needs_an_owner_pattern_to_be_strong(ranked, cfg):
    """Strong needs trading evidence or an owner-specific money pattern: repeated SOL both ways plus thin
    co-trading stops below strong; the same wallet with funding both ways (69/69 linked) is strong."""
    rep = json.loads(json.dumps(ranked[0]))
    sigs = ["mo" + str(i) * 86 for i in range(1, 7)]
    co = {"tokens": 3, "same_slot_tokens": 0, "min_tokens": 3, "buys": 3, "sells": 0, "follows_target": False,
          "median_lag_s": None, "sigs": ["ct" + "9" * 86], "matches": []}
    fam = {"direct_transfer": {"n_out": 3, "n_in": 3, "bidirectional": True, "sol_out": 6, "sol_in": 6,
                               "relay": None, "sigs": sigs}, "co_trading": co}
    base = {"address": W["T3"], "families": fam, "signatures": sigs + co["sigs"], "n_families": 2,
            "independent_families": ["direct_transfer", "co_trading"], "in_funding_graph": False}
    item = lambda kind, sig: {"kind": kind, "via": None, "sol": 2, "child_fresh": None,
                              "minutes_to_first_trade": None, "sigs": [sig]}
    rt = dict(base, address=W["T4"], families=dict(fam, funding=[item("funded_by_target", sigs[0]),
                                                                   item("funded_target", sigs[3])]))
    rep["candidates"] += [base, rt]
    from dataclasses import replace
    guard_only = replace(cfg.scoring, strong_repeat_min_transfers=0)  # the guard alone; the repeat rule has its own test
    out = {s["address"]: s for s in score_report(rep, guard_only)}
    assert out[W["T3"]]["band"] == "possible" and out[W["T3"]]["held_below_strong"]
    assert "money only" in out[W["T3"]]["held_below_strong"]["text"]
    assert out[W["T4"]]["band"] == "likely" and "held_below_strong" not in out[W["T4"]]


def test_repeated_back_and_forth_counts_as_an_owner_pattern(ranked, cfg):
    """Owner review 2026-12-04 (16 wallets held on live KOL reports, 12/13 decided were side wallets): money moving
    back and forth 4+ times in all may reach strong without trading; 3 transfers, or one exchange, may not."""
    rep = json.loads(json.dumps(ranked[0]))
    item = lambda kind, sig: {"kind": kind, "via": None, "sol": 9, "child_fresh": None,
                              "minutes_to_first_trade": None, "sigs": [sig]}

    def cand(name, n_out, n_in):
        sigs = [f"{name[:2]}{i}".ljust(88, "x") for i in range(n_out + n_in)]
        return {"address": W[name], "signatures": sigs, "n_families": 2, "in_funding_graph": True,
                "independent_families": ["funding", "direct_transfer"],
                "families": {"funding": [item("funded_target", sigs[-1])],
                             "direct_transfer": {"n_out": n_out, "n_in": n_in, "bidirectional": True, "sol_out": 50,
                                                 "sol_in": 50, "relay": None, "sigs": sigs}}}
    rep["candidates"] += [cand("T1", 3, 3), cand("T2", 2, 1)]   # 6 transfers back and forth / only 3 in all
    out = {s["address"]: s for s in score_report(rep, cfg.scoring)}
    assert out[W["T1"]]["band"] == "likely" and "held_below_strong" not in out[W["T1"]]
    assert out[W["T2"]]["band"] != "likely"
    from dataclasses import replace
    off = {s["address"]: s for s in score_report(rep, replace(cfg.scoring, strong_repeat_min_transfers=0))}
    assert off[W["T1"]]["band"] == "possible" and off[W["T1"]]["held_below_strong"]
