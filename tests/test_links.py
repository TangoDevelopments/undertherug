import json

from undertherug.cli import main
from undertherug.context import LookupContext
from undertherug.db import connect, save_link_report
from undertherug.links import build_link_report, find_direct_links
from undertherug.render import render_links

from .scenario import BINANCE, W


def report(src, cfg, hubs, now, target="TARGET"):
    return build_link_report(src, W[target], cfg, hubs, now_ts=now)


def by_cp(r):
    return {d.counterparty: d for d in r.direct_links}


def sweep(r, dest):
    return next((s for s in r.shared_sweeps if s.destination == W[dest]), None)


def cand(r, name):
    return next((c for c in r.candidates if c["address"] == W[name]), None)


def test_direct_links_bidirectional_and_tokens(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    d = by_cp(r)
    fb = d[W["FRIEND_B"]]
    assert fb.bidirectional and fb.repeated
    assert fb.sol_amount("out") == 1.3 and fb.sol_amount("in") == 1.2
    c1 = d[W["CHILD1"]]
    assert W["TOKEN_X"] in {t.asset for t in c1.transfers}  # owner-level token transfer
    assert not any(t.asset == "SOL" and t.amount == 0.2 for t in c1.transfers)  # failed tx excluded


def test_direct_links_exclude_hubs_spam_and_busy(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    d = by_cp(r)
    for bad in (BINANCE, W["SPAMMER"], W["MERCHANT"], W["BUSY"], W["POISONER"], W["POOL"]):
        assert bad not in d
    assert r.filtered["unsolicited_token"] == 1
    assert r.filtered["degree_cap"] == 2  # BUSY, MERCHANT


def test_shared_sweep_to_cold_wallet(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    s = sweep(r, "COLD")
    assert s and s.includes_target and s.forwards_to_hub is None
    members = {m.wallet for m in s.members}
    assert members == {W["TARGET"], W["CHILD1"], W["SIB1"], W["STRANGER"]}
    assert set(s.discovered_via) == {"target_destination", "cluster_overlap"}
    # STRANGER has no funding link at all: found only via the shared destination
    st = cand(r, "STRANGER")
    assert list(st["families"]) == ["shared_sweep"]


def test_shared_deposit_address(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    s = sweep(r, "DEP")
    assert s and s.forwards_to_hub.startswith("Binance")
    assert {m.wallet for m in s.members} == {W["TARGET"], W["OTHERGUY"]}


def test_sweep_negative_controls(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    assert sweep(r, "MERCHANT") is None   # degree cap
    assert sweep(r, "OLDFRIEND") is None  # common recipient, not sweep-like
    assert sweep(r, "FRIEND_B") is None   # sends most of it back: not a sink
    assert all(s.destination != W["TARGET"] for s in r.shared_sweeps)
    assert cand(r, "OLDFUNDER") is None and cand(r, "OLDFUNDER2") is None
    assert cand(r, "SPAMMER") is None


def test_candidate_families_independence(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    assert r.candidates[0]["address"] == W["CHILD1"]
    assert cand(r, "CHILD1")["independent_families"] == ["funding", "direct_transfer", "shared_sweep"]
    assert cand(r, "SIB1")["independent_families"] == ["funding", "shared_sweep"]
    # parent's single 5 SOL transfer is both a funding and a direct-transfer fact: one independent family
    assert cand(r, "PARENT")["independent_families"] == ["funding"]
    # non-fresh receivers are not funding evidence
    assert "funding" not in cand(r, "FRIEND_B")["families"]
    assert "funding" not in cand(r, "COLD")["families"]
    sib = cand(r, "SIB1")["families"]["funding"][0]
    assert sib["kind"] == "sibling_via_parent" and sib["via"] == W["PARENT"]


def test_every_evidence_item_has_signature(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    d = json.loads(json.dumps(r.to_dict()))
    for link in d["direct_links"]:
        assert all(t["sig"] and t["url"].endswith(t["sig"]) for t in link["transfers"])
    for s in d["shared_sweeps"]:
        assert all(t["sig"] for m in s["members"] for t in m["transfers"])
    for c in d["candidates"]:
        assert c["signatures"]


def test_shared_budget_and_cache(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    # every wallet fetched at most once across funding + links (fixture counts every page call)
    assert r.api_calls == scenario_source.calls
    small = report(scenario_source, cfg.with_overrides(collect={"max_api_calls": 2}, cotrade={"max_calls": 0}), hubs, now)
    # 2 within the budget, +1 identity check (cheap, outside the budget like activity profiles)
    assert small.api_calls == 3 and any(t.startswith("budget") for t in small.truncated)
    # co-trading has its own allowance: it still runs when the lookup budget is spent, and stays within it
    spent = report(scenario_source, cfg.with_overrides(collect={"max_api_calls": 2}), hubs, now)
    assert 2 < spent.api_calls <= 2 + cfg.cotrade.max_calls and spent.api_calls_by_phase["co_trading"] > 0


def test_direct_links_standalone(scenario_source, cfg, hubs, now):
    ctx = LookupContext(scenario_source, cfg, hubs, now_ts=now)
    links = find_direct_links(ctx, W["TARGET"])
    assert links[0].bidirectional  # two-way links rank first
    # FRIEND_C and LPPOOL (day-12 negative controls) are two-way too: raw links rank them; scoring sorts them out
    assert W["FRIEND_B"] in [l.counterparty for l in links[:4]]


def test_render_db_cli(scenario_source, cfg, hubs, now, tmp_path, capsys):
    r = report(scenario_source, cfg, hubs, now)
    text = render_links(r, scenario_source.labels)
    assert "likely deposit address" in text and "BIDIRECTIONAL" in text and "same person" not in text
    conn = connect(tmp_path / "t.sqlite")
    save_link_report(conn, r)
    save_link_report(conn, r)
    types = {row[0] for row in conn.execute("SELECT DISTINCT type FROM edges")}
    assert types == {"funding", "transfer", "token_transfer", "shared_sweep"}
    n1 = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    save_link_report(conn, r)
    assert conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0] == n1

    from .scenario import main as write_fixture
    p = tmp_path / "f.json"
    write_fixture(str(p))
    assert main(["links", W["TARGET"], "--fixture", str(p), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert {"funding", "direct_links", "shared_sweeps", "candidates"} <= set(out)


def test_unlabeled_router_swap_and_in_swap_fee_are_not_links(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    d = by_cp(r)
    assert W["UPOOL"] not in d and W["FEECOLL"] not in d
    assert cand(r, "UPOOL") is None and cand(r, "FEECOLL") is None
    main = d[W["MAIN"]]
    assert main.bidirectional and {t.asset for t in main.transfers} == {W["USDC"]}


def test_identical_tiny_fees_are_not_a_sweep(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    assert sweep(r, "APPFEE") is None


def test_target_gets_deeper_history(scenario_source, cfg, hubs, now):
    small = cfg.with_overrides(collect={"max_txs_per_wallet": 10, "target_max_txs": 1000, "page_size": 10})
    r = report(scenario_source, small, hubs, now)
    assert r.funding.nodes[W["TARGET"]].tx_count > 10
    assert r.funding.nodes[W["PARENT"]].tx_count <= 10


def dep(r, name):
    return next((x for x in r.deposit_addresses if x.address == W[name]), None)


def test_service_accounts_detected(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    casino = dep(r, "CASINO_DEP")
    assert casino and casino.collector == W["CASINO_HOT"] and casino.collector_label.startswith("unlabeled hub")
    assert casino.forwarded_share == 1.0 and casino.median_forward_delay_min == 4.0
    assert casino.senders[W["TARGET"]]["n"] == 3
    assert set(casino.senders) == {W["TARGET"], W["SIDE"]}  # spam airdrop is not a depositor
    perp = dep(r, "PERP_DEP")
    assert perp and perp.collector_label.startswith("Binance") and set(perp.senders) == {W["TARGET"]}
    assert dep(r, "DEP") is not None  # the SOL deposit address from step 2
    # not side wallets: kept out of the candidate ranking, but still visible as direct links
    for n in ("CASINO_DEP", "PERP_DEP", "DEP"):
        assert cand(r, n) is None
    assert W["CASINO_DEP"] in by_cp(r)


def test_other_wallet_paying_into_same_deposit_is_a_candidate(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    s = sweep(r, "CASINO_DEP")
    assert s and s.includes_target and s.forwards_to_hub.startswith("unlabeled hub")
    assert {m.wallet for m in s.members} == {W["TARGET"], W["SIDE"]}  # spammer ignored
    side = cand(r, "SIDE")
    assert list(side["families"]) == ["shared_sweep"]
    assert side["families"]["shared_sweep"][0]["destination"] == W["CASINO_DEP"]
    assert sweep(r, "PERP_DEP") is None  # only the target deposits there
    assert cand(r, "CASINO_HOT") is None


def test_deposit_where_collector_pays_the_sweep_fee(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    g = dep(r, "GEM_DEP")
    assert g and g.reason == "collector_pays_fees" and g.collector == W["GEM_HOT"]
    assert g.forwarded_share < 0.8  # batched sweep: most of it not forwarded inside the window
    assert cand(r, "GEM_DEP") is None


def test_deposit_with_fan_in_collector(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    c2 = dep(r, "C2_DEP")
    assert c2 and c2.reason == "fan_in" and c2.collector == W["C2_COLL"]
    assert c2.collector_label.startswith("collector (32 wallets")  # 30 others + C2_DEP + TRADER


def test_trading_wallet_is_never_a_deposit_address(scenario_source, cfg, hubs, now):
    # TRADER forwards 100% of its USDC to a fan-in collector, but it trades: it is a candidate.
    r = report(scenario_source, cfg, hubs, now)
    assert dep(r, "TRADER") is None
    assert cand(r, "TRADER") is not None


def test_payout_wallet_is_not_a_co_sweeper(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    assert W["PAYOUT_HOT"] not in {m.wallet for m in sweep(r, "COLD").members}
    assert r.filtered["sweep_member_hub"] >= 1
    assert cand(r, "PAYOUT_HOT") is None


def test_target_past_the_degree_cap_keeps_its_own_sweeps(scenario_source, cfg, hubs, now):
    # An old wallet can pass the degree cap over years of history; it is still the target, not a hub.
    low = cfg.with_overrides(filters={"degree_cap": 40})  # target has 52 contacts; its destinations have < 10
    r = report(scenario_source, low, hubs, now)
    assert {s.destination for s in r.shared_sweeps if s.includes_target} >= {W["COLD"], W["CASINO_DEP"]}


def test_unchecked_sweep_destinations_are_not_evidence(scenario_source, cfg, hubs, now, monkeypatch):
    """A shared destination whose history can't be fetched (budget spent) is not evidence
    (live: Cooker cold lookup, 19 funded wallets paying each other reached likely)."""
    full = report(scenario_source, cfg, hubs, now)
    assert W["COLD"] in {s.destination for s in full.shared_sweeps}
    real = LookupContext.history
    monkeypatch.setattr(LookupContext, "history",
                        lambda self, a, **kw: None if a == W["COLD"] else real(self, a, **kw))
    r = report(scenario_source, cfg, hubs, now)
    assert W["COLD"] not in {s.destination for s in r.shared_sweeps}
    assert r.filtered.get("sweep_dest_unchecked", 0) >= 1
    assert any("not checked" in t for t in r.truncated)


def test_deposit_swept_to_several_hot_wallets(scenario_source, cfg, hubs, now):
    # Live (2026-12-10): a Coinbase deposit address swept to 11 rotating hot wallets, none over 22%: it ranked as a
    # possible side wallet. Now: >= 80% to 2+ hub wallets (known or past the degree cap) = a deposit address.
    r = report(scenario_source, cfg, hubs, now)
    rot = dep(r, "ROT_DEP")
    assert rot and rot.reason == "hub_sweeps" and rot.forwarded_share == 1.0
    assert rot.collector in (W["ROT_HOT1"], W["ROT_HOT2"], BINANCE)
    assert set(rot.senders) == {W["TARGET"], W["ROTPAYER"]}
    assert cand(r, "ROT_DEP") is None
    s = sweep(r, "ROT_DEP")  # another wallet paying into the same exchange account: a candidate
    assert s and {m.wallet for m in s.members} == {W["TARGET"], W["ROTPAYER"]}
    assert cand(r, "ROTPAYER") is not None


def test_splitting_between_people_is_not_a_deposit(scenario_source, cfg, hubs, now):
    r = report(scenario_source, cfg, hubs, now)
    assert dep(r, "SPLITTER") is None  # only a third went to a hub
    assert cand(r, "SPLITTER") is not None


def test_spread_rule_can_be_switched_off(scenario_source, cfg, hubs, now, monkeypatch):
    import undertherug.deposits as deposits
    monkeypatch.setattr(deposits, "SPREAD_MAX_DESTS", 0)
    assert dep(report(scenario_source, cfg, hubs, now), "ROT_DEP") is None


# ---------------------------------------------------------------- counterparty histories (free check)

def _busy_report(hubs, on=True):
    import undertherug.links as L
    from undertherug.score import score_report
    from undertherug.sources import FixtureSource
    from .scenario import build_busy
    from .test_deep import NOW, cfg_for
    old, L.COUNTERPARTY_CHECK = L.COUNTERPARTY_CHECK, on
    try:
        src = FixtureSource(*build_busy())
        rep = L.build_link_report(src, W["KOL"], cfg_for(), hubs, now_ts=NOW).to_dict()
    finally:
        L.COUNTERPARTY_CHECK = old
    return rep, {s["address"]: s for s in score_report(rep)}


def test_old_transfer_found_in_a_fetched_wallets_history(hubs):
    """KOL funded a fresh OLDSIDE 500 days ago: past its capped history and every scan. OLDSIDE is fetched anyway
    (it pays into the same deposit address), and that history holds the transfer, with its signature."""
    rep, s = _busy_report(hubs, on=False)
    assert s[W["OLDSIDE"]]["band"] != "likely" and "funding" not in s[W["OLDSIDE"]]["families"]
    rep, s = _busy_report(hubs)
    assert W["OLDSIDE"] in rep["counterparty_check"]["wallets"]
    edge = next(e for e in rep["funding"]["edges"] if (e["src"], e["dst"]) == (W["KOL"], W["OLDSIDE"]))
    assert edge["seen_in"] == W["OLDSIDE"] and edge["child_fresh"] is True and edge["transfers"][0]["sig"]
    assert s[W["OLDSIDE"]]["band"] == "likely"
    assert any(l["type"] == "funded_by_target" for l in s[W["OLDSIDE"]]["packet"]["links"])


def test_old_token_push_from_a_fetched_wallet_stays_spam(hubs):
    rep, s = _busy_report(hubs)
    assert "direct_transfer" not in s[W["OLDSPAM"]]["families"]
    assert rep["filtered_links"].get("counterparty_token_push", 0) >= 1


def test_counterparty_check_makes_no_api_calls(hubs):
    off, _ = _busy_report(hubs, on=False)
    on, _ = _busy_report(hubs)
    assert on["api_calls"] == off["api_calls"]


def test_counterparty_check_adds_nothing_the_target_history_has(scenario_source, cfg, hubs, now):
    """A quiet target's whole history is fetched: every transfer is already its own."""
    r = report(scenario_source, cfg, hubs, now)
    assert r.counterparty_check["wallets_read"] > 0 and r.counterparty_check["transfers"] == 0
