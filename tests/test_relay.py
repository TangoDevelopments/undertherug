from undertherug.collect import Budget, fetch_history
from undertherug.config import CollectConfig
from undertherug.links import LinkTransfer, build_link_report
from undertherug.relay import detect_relays

from .scenario import BINANCE, W


def T(src, dst, amt, ts):
    return LinkTransfer(src, dst, "SOL", amt, ts, ts, f"s{ts}")


def detect(ts, **kw):
    kw = {"window_s": 1800, "tol_pct": 0.01, "tol_sol": 0.002, **kw}
    return detect_relays(ts, "W", **kw)


def test_one_to_one_aggregate_split():
    eps = detect([T("A", "W", 1.0, 0), T("W", "B", 0.9995, 60),           # one -> one
                  T("A", "W", 0.3, 5000), T("C", "W", 0.2, 5100), T("W", "B", 0.4994, 5200),  # agg
                  T("A", "W", 2.0, 9000), T("W", "B", 1.5, 9050), T("W", "D", 0.4995, 9060)])  # split
    assert [(len(e.ins), len(e.outs)) for e in eps] == [(1, 1), (2, 1), (1, 2)]
    assert eps[0].delay_min == 1.0


def test_rejects_mismatch_and_slow():
    assert detect([T("A", "W", 0.5, 0), T("W", "B", 0.3, 60)]) == []
    assert detect([T("A", "W", 0.5, 0), T("W", "B", 0.4995, 4000)]) == []


def test_only_latest_inflows_need_explaining():
    # an older unrelated inflow in the same burst doesn't block the match
    eps = detect([T("X", "W", 3.0, 0), T("A", "W", 1.0, 600), T("W", "B", 0.999, 700)])
    assert len(eps) == 1 and [t.src for t in eps[0].ins] == ["A"]


def test_target_relay_profile(scenario_source, cfg, hubs, now):
    r = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now)
    p = r.relay
    assert len(p.episodes) == 3
    rec = {x["address"]: x for x in p.recipients}
    assert rec[W["VAULT"]]["n"] == 3 and rec[W["CHILD2"]]["n"] == 1
    assert W["FRIEND_B"] not in rec  # mismatched amount
    src = {x["address"]: x for x in p.sources}
    assert src[BINANCE]["label"].startswith("Binance") and W["OTHERGUY"] in src
    d = {x.counterparty: x for x in r.direct_links}
    assert d[W["VAULT"]].relay["target_forwards_to_it"]["n_episodes"] == 3
    assert d[W["OTHERGUY"]].relay["target_forwards_from_it"]["n_episodes"] == 1
    assert d[W["RELAYER"]].relay["it_forwards_to_target"]["n_episodes"] == 1
    assert d[W["FRIEND_B"]].relay is None
    vault = next(c for c in r.candidates if c["address"] == W["VAULT"])
    assert vault["families"]["direct_transfer"]["relay"]["target_forwards_to_it"]["sol"] == 2.7989


def test_early_stop_on_degree_cap(scenario_source, cfg, hubs, now):
    h = fetch_history(scenario_source, W["BUSY"], CollectConfig(), Budget(100), now_ts=now, degree_cap=200)
    assert h.stop_reason == "degree_cap" and len(h.txs) == 300 and h.api_calls == 3
    r = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now)
    busy = r.funding.nodes[W["BUSY"]]
    assert busy.is_hub and busy.stop_reason == "degree_cap"
    # the target itself is never cut short by the degree cap
    assert r.funding.nodes[W["TARGET"]].stop_reason == "exhausted"


def test_active_trader_with_sponsored_fees_is_not_a_hub(cfg, hubs):
    """Hundreds of swaps across different pools, fees paid by an app relayer: still a person, not a hub."""
    from undertherug.context import LookupContext
    from undertherug.funding import build_funding_graph
    from undertherug.sources import FixtureSource

    from .scenario import BASE_TS, JUPITER, TOKEN_PROGRAM, Builder, addr

    b, trader, relayer = Builder(), addr("TRADER"), addr("APP_RELAYER")
    b.transfer(BASE_TS, W["PARENT"], trader, 5)
    for i in range(300):
        pool = addr(f"pool{i}")
        b._tx(BASE_TS + 60 + i, relayer, type_="SWAP", source="JUPITER",
              native=[(trader, pool, 10_000_000)],
              tokens=[{"fromUserAccount": pool, "toUserAccount": trader, "fromTokenAccount": addr(f"pta{i}"),
                       "toTokenAccount": addr(f"tta{i}"), "tokenAmount": 1.0, "mint": addr(f"mint{i}")}],
              programs=(JUPITER, TOKEN_PROGRAM))
    b.transfer(BASE_TS + 1000, W["TARGET"], trader, 1)
    src = FixtureSource(b.txs)
    ctx = LookupContext(src, cfg, hubs, now_ts=BASE_TS + 86_400)
    g = build_funding_graph(src, W["TARGET"], cfg, hubs, ctx=ctx)
    n = g.nodes[trader]
    assert not n.is_hub and n.unique_counterparties == 2  # PARENT, TARGET; pools don't count
    assert n.trade_count == 300
    assert next(e for e in g.edges if e.dst == trader and e.src == W["PARENT"]).minutes_to_first_trade == 1.0
