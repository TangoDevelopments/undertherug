import json

from undertherug.cli import main
from undertherug.db import cached_lookup, connect, save_funding_graph
from undertherug.funding import build_funding_graph
from undertherug.render import render_tree

from .scenario import BINANCE, JITO_TIP, W


def graph(src, cfg, hubs, now):
    return build_funding_graph(src, W["TARGET"], cfg, hubs, now_ts=now)


def edge(g, a, b):
    return next(e for e in g.edges if (e.src, e.dst) == (W.get(a, a), W.get(b, b)))


def test_planted_cluster_found(scenario_source, cfg, hubs, now):
    g = graph(scenario_source, cfg, hubs, now)
    N = g.nodes
    # hop 1
    assert N[W["PARENT"]].hop == 1 and not N[W["PARENT"]].is_hub
    for c in ("CHILD1", "CHILD2"):
        assert N[W[c]].hop == 1
    # hop 2: siblings through the shared parent
    for s in ("SIB1", "SIB2"):
        assert N[W[s]].hop == 2
        assert edge(g, "PARENT", s).child_fresh is True
    # first funder is the parent, and target's history is complete so it's the true first
    assert g.first_funder["address"] == W["PARENT"]
    assert g.first_funder["is_earliest_in_full_history"] is True
    assert g.first_non_hub_funder["address"] == W["PARENT"]


def test_child_freshness_and_time_to_trade(scenario_source, cfg, hubs, now):
    g = graph(scenario_source, cfg, hubs, now)
    c1 = edge(g, "TARGET", "CHILD1")
    assert c1.child_fresh is True and c1.child_funding_rank == 1
    assert c1.minutes_to_first_trade == 3.0
    assert c1.sol_total == 2.0  # failed 0.2 SOL transfer excluded
    assert edge(g, "TARGET", "CHILD2").minutes_to_first_trade == 120.0
    old = edge(g, "TARGET", "OLDFRIEND")
    assert old.child_fresh is False


def test_hubs_shown_but_not_expanded(scenario_source, cfg, hubs, now):
    g = graph(scenario_source, cfg, hubs, now)
    N = g.nodes
    # Binance: deposit from target (hop 1) and funder of parent; labeled, never fetched
    assert N[BINANCE].is_hub and N[BINANCE].hub_reason == "known_label" and not N[BINANCE].fetched
    assert edge(g, "TARGET", BINANCE).hub_side.startswith("Binance")
    # BUSY: degree cap -> hub, edge kept for transparency, its 300 counterparties not added
    assert N[W["BUSY"]].is_hub and N[W["BUSY"]].hub_reason == "degree_cap"
    assert not N[W["BUSY"]].expanded
    assert len(N) < 30
    # noise never becomes a node
    for noise in (W["POISONER"], W["POOL"], W["WSOL_ACCT"], W["TOKEN_ACCT"], JITO_TIP):
        assert noise not in N


def test_max_hops_1(scenario_source, cfg, hubs, now):
    g = graph(scenario_source, cfg.with_overrides(graph={"max_hops": 1}), hubs, now)
    assert max(n.hop for n in g.nodes.values()) == 1
    assert W["SIB1"] not in g.nodes


def test_budget_truncation_is_reported(scenario_source, cfg, hubs, now):
    g = graph(scenario_source, cfg.with_overrides(collect={"max_api_calls": 3}), hubs, now)
    assert g.api_calls == 3
    assert any(t.startswith("budget") for t in g.truncated)


def test_negative_control_busy_wallet(scenario_source, cfg, hubs, now):
    g = build_funding_graph(scenario_source, W["BUSY"], cfg, hubs, now_ts=now)
    assert any("counterparties" in w for w in g.warnings)
    assert len(g.truncated) > 0  # fanout cap kicks in instead of exploding


def test_render_and_json(scenario_source, cfg, hubs, now):
    g = graph(scenario_source, cfg, hubs, now)
    text = render_tree(g, scenario_source.labels)
    assert "PARENT" in text and "SIB1" in text and "receiver FRESH" in text
    assert "same person" not in text
    d = json.loads(json.dumps(g.to_dict()))
    assert all(t["url"].startswith("https://solscan.io/tx/") for e in d["edges"] for t in e["transfers"])


def test_db_roundtrip(scenario_source, cfg, hubs, now, tmp_path):
    g = graph(scenario_source, cfg, hubs, now)
    conn = connect(tmp_path / "t.sqlite")
    save_funding_graph(conn, g)
    save_funding_graph(conn, g)  # idempotent on edges
    n_transfers = sum(len(e.transfers) for e in g.edges)
    assert conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0] == n_transfers
    assert conn.execute("SELECT is_hub FROM wallets WHERE address=?", (BINANCE,)).fetchone()[0] == 1
    assert cached_lookup(conn, W["TARGET"], max_age_s=60)["target"] == W["TARGET"]


def test_cli_fixture(tmp_path, capsys):
    from .scenario import main as write_fixture
    p = tmp_path / "f.json"
    write_fixture(str(p))
    assert main(["funding", W["TARGET"], "--fixture", str(p), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["first_funder"]["address"] == W["PARENT"]


def test_cli_rejects_bad_address(capsys):
    assert main(["funding", "nope"]) == 2


def test_target_keeps_all_funding_edges_but_expands_only_top(scenario_source, cfg, hubs, now):
    from undertherug.funding import build_funding_graph
    from .scenario import W
    small = cfg.with_overrides(graph={"max_counterparties_per_node": 2})
    g = build_funding_graph(scenario_source, W["TARGET"], small, hubs, now_ts=now)
    full = build_funding_graph(scenario_source, W["TARGET"], cfg, hubs, now_ts=now)
    target_edges = lambda gr: {(e.src, e.dst) for e in gr.edges_of(W["TARGET"])}
    assert target_edges(g) == target_edges(full)       # every target edge is evidence: none dropped
    hop1_expanded = [n for n in g.nodes.values() if n.hop == 1 and n.expanded]
    assert len(hop1_expanded) <= 2                      # only the top 2 are fetched and expanded
    assert any("all kept as edges" in t for t in g.truncated)
