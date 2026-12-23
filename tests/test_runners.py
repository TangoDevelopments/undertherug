"""Daily runner board (runners.py): planted runners and negative controls, offline. KOL trades arrive through the
alerts webhook (scenario Builder transactions -> watch.Watcher.on_trade); market data is a fake source."""
import json

import pytest

from undertherug import runners as rn
from undertherug.hubs import HubRegistry
from undertherug.runners import RunnerStore, Runners, good_wallets, parse_dex, parse_gecko, record_weight, score
from undertherug.watch import Watcher, WatchStore

from .scenario import JUPITER, PUMPFUN, R, RUNNER_WALLETS, Builder, USDC_MINT, runner_market, runner_row

T0 = 1_790_000_000


class FakeMarket:
    def __init__(self, now):
        self.rows = runner_market(now)
        self.prices: dict[str, dict] = {}    # tokens(): later prices for listed tokens
        self.calls = {"trending": 0, "tokens": []}
        self.fail = False

    def trending_page(self, page):
        self.calls["trending"] += 1
        if self.fail:
            raise RuntimeError("geckoterminal HTTP 429")
        return [dict(r) for r in self.rows]   # every page alike (the board keeps one row per token)

    def tokens(self, mints):
        self.calls["tokens"].append(list(mints))
        return {m: self.prices[m] for m in mints if m in self.prices}


@pytest.fixture
def board(tmp_path):
    clock = {"t": T0}
    r = Runners(RunnerStore(tmp_path / "runners.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                clock=lambda: clock["t"], log=lambda m: None)
    return r, clock


def buy(r, wallet, mint, sol, ts, n=[0]):
    n[0] += 1
    r.on_trade(wallet, mint, "buy", sol, ts, f"sig{n[0]}")


def test_kol_buys_arrive_through_the_alerts_webhook(tmp_path):
    """Board wallets are watched without being in any cluster; their trades reach the board, nobody gets an alert."""
    store = WatchStore(tmp_path / "watch.sqlite")
    got = []
    w = Watcher(store, HubRegistry.load(), clock=lambda: T0 + 600)
    w.extra_watch = lambda: RUNNER_WALLETS.keys()
    w.on_trade = lambda *a: got.append(a)
    assert set(RUNNER_WALLETS) <= set(w.watched())
    b = Builder()
    b.swap(T0, R["KOL_A"], PUMPFUN, 2.0, R["RUN"])
    b.swap(T0 + 30, R["NOBODY"], JUPITER, 5.0, R["RUN"])    # not a board wallet: ignored
    assert w.process(b.txs) == []                            # no clusters: no alerts
    assert [(a[0], a[1], a[2]) for a in got] == [(R["KOL_A"], R["RUN"], "buy")] and got[0][3] == pytest.approx(2.0)
    # the board keeps it under the KOL's trader key
    r = Runners(RunnerStore(tmp_path / "r.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS, clock=lambda: T0)
    r.on_trade(*got[0])
    r.on_trade(R["NOBODY"], R["RUN"], "buy", 5.0, T0, "x")    # not on the list: not kept
    assert [t["trader"] for t in r.store.trades_since(0)] == ["kol_a"]


def test_planted_runner_tops_the_board_and_controls_stay_off(board):
    r, clock = board
    now = T0
    buy(r, R["KOL_A"], R["RUN"], 3.0, now - 1200)
    buy(r, R["KOL_B"], R["RUN"], 2.0, now - 900)
    buy(r, R["KOL_C"], R["RUN"], 1.5, now - 300)
    buy(r, R["KOL_B"], R["SOLO"], 2.0, now - 600)            # one trader, two wallets: counts once
    buy(r, R["KOL_B_SIDE"], R["SOLO"], 2.0, now - 500)
    buy(r, R["KOL_D"], R["DUMP"], 1.0, now - 1800)
    r.on_trade(R["KOL_D"], R["DUMP"], "sell", 2.5, now - 600, "dump-sell")
    buy(r, R["KOL_A"], R["RUG"], 1.0, now - 300)
    buy(r, R["KOL_A"], USDC_MINT, 50.0, now - 300)           # excluded mint: not even recorded
    d = r.scan()
    hot = {x["mint"]: x for x in d["hot"]}
    assert d["top"] == R["RUN"] and d["hot"][0]["score"] >= rn.LIST_SCORE
    run = hot[R["RUN"]]
    assert [k["name"] for k in run["kols"]] == ["Alpha", "Bravo", "Charlie"] and run["parts"]["public"] == 10
    assert run["listed"]["runner"] is None                    # listed, outcome open
    solo = hot[R["SOLO"]]
    assert len(solo["kols"]) == 1 and solo["kols"][0]["wallets"] == [R["KOL_B"], R["KOL_B_SIDE"]]
    assert "kols_selling" in hot[R["DUMP"]]["flags"] and hot[R["DUMP"]]["kols"][0]["sold_most"]
    assert R["RUG"] not in hot                                # thin + crashing: off the board, listed apart
    rug = next(x for x in d["filtered"] if x["mint"] == R["RUG"])
    assert {"thin", "crashing"} <= set(rug["flags"]) and rug["kols"] == 1 and not r.store.listing(R["RUG"])
    assert R["MAJOR"] not in hot and all(x["mint"] != R["MAJOR"] for x in d["volume_only"])
    assert all(x["mint"] != USDC_MINT for x in d["hot"] + d["volume_only"])
    vol = [x["mint"] for x in d["volume_only"]]
    assert vol[0] == R["VOLONLY"] and R["BOTS"] not in vol and R["RUN"] not in vol    # by score, no KOLs
    bots = next(x for x in d["filtered"] if x["mint"] == R["BOTS"])     # 2,000 trades from 170 traders: churn
    assert bots["flags"] == ["wash"] and bots["why"] == ["2,000 trades from 170 traders in 5 min (12 each)"]
    assert USDC_MINT not in {t["mint"] for t in r.store.trades_since(0)}


def test_kol_tokens_not_trending_are_fetched_and_old_buys_dont_count(board):
    r, clock = board
    quiet = R["QUIET"]
    r.market.prices[quiet] = runner_row(quiet, vol_m5=5_000, vol_h1=30_000, fdv=150_000, trending=False, now=T0)
    buy(r, R["KOL_C"], quiet, 1.0, T0 - 2 * 3600)             # 2 h ago: inside 6 h (fetched), outside the hour
    d = r.scan()
    assert [quiet] in r.market.calls["tokens"]
    assert all(x["mint"] != quiet for x in d["hot"]) and all(x["mint"] != quiet for x in d["volume_only"])


def test_outcomes_and_the_kol_record(board):
    r, clock = board
    run, dud = R["RUN"], R["DUD"]
    r.market.rows.append(runner_row(dud, vol_m5=150_000, vol_h1=200_000, fdv=500_000, now=T0, symbol="DUD"))
    buy(r, R["KOL_A"], run, 3.0, T0 - 600)
    buy(r, R["KOL_B"], run, 2.0, T0 - 500)
    buy(r, R["KOL_D"], dud, 2.0, T0 - 400)
    buy(r, R["KOL_C"], dud, 2.0, T0 - 300)
    d = r.scan()
    assert {x["mint"] for x in d["listings"]} >= {run, dud}
    # RUN goes 6x (price 0.006, mcap $2.4M) within the day; DUD drifts; both drop off the trending list
    r.market.rows = [x for x in r.market.rows if x["mint"] not in (run, dud)]
    clock["t"] = T0 + 3 * 3600
    r.market.prices = {run: runner_row(run, vol_m5=1, vol_h1=1, fdv=2_400_000, price=0.006, now=T0),
                       dud: runner_row(dud, vol_m5=1, vol_h1=1, fdv=550_000, price=0.0011, now=T0)}
    r.scan()
    assert r.store.listing(run)["runner"] == 1 and r.store.listing(dud)["runner"] is None
    clock["t"] = T0 + 25 * 3600                               # the day is over: DUD is decided as not a runner
    r.market.prices = {}
    r.scan()
    assert r.store.listing(dud)["runner"] == 0
    rec = r.record()
    assert rec["kol_a"]["runners"] == 1 and rec["kol_d"]["runners"] == 0
    assert rec["kol_a"]["weight"] > 1 > rec["kol_d"]["weight"]
    d = r.scan()
    st = d["stats"]   # VOLONLY and BOTS were listed too (volume alone can reach the listing score), and didn't run
    assert st["hot_decided"] == 2 and st["hot_runners"] == 1 and st["volume_runners"] == 0 and st["runners"] == 1
    assert next(x for x in d["listings"] if x["mint"] == run)["peak_x"] == pytest.approx(6.0)


def test_rate_limits_back_off_and_the_last_list_stays_up(board):
    r, clock = board
    buy(r, R["KOL_A"], R["RUN"], 3.0, T0 - 60)
    r.scan()                                                 # pass 1: page 1
    r.market.fail = True
    clock["t"] = T0 + 20
    d = r.scan()                                             # pass 2: 429 -> paused 60 s, page 1 (20 s old) still shown
    assert "rate-limiting" in r.errors["trending"] and "20 s ago" in r.errors["trending"]
    assert d["top"] == R["RUN"] and d["volume_only"]
    n = r.market.calls["trending"]
    clock["t"] = T0 + 50
    r.scan()                                                 # still paused: no call
    assert r.market.calls["trending"] == n
    clock["t"] = T0 + 90
    r.scan()                                                 # paused again, twice as long
    assert r.market.calls["trending"] == n + 1 and r._gecko_backoff == 120
    clock["t"] = T0 + 400                                    # page 1 is now too old: gone; KOL tokens still scored
    r.market.fail = False
    r._gecko_pause_until = 0
    d = r.scan()
    assert "trending" not in r.errors and r._gecko_backoff == 0


def test_one_page_per_pass(board):
    r, clock = board
    pages = []
    r.market.trending_page = lambda p: pages.append(p) or []
    for i in range(6):
        clock["t"] = T0 + 20 * i
        r.scan()
    assert pages == [1, 3, 1, 2, 1, 3]


def test_score_parts_and_record_weight():
    m = runner_row("x", vol_m5=500_000, vol_h1=500_000 / 12 * 4, fdv=1_000_000, buyers=300, buys=300, sells=100)
    s = score(m, [], T0)
    assert s["parts"]["volume"] == 45 and s["parts"]["spike"] == 10 and s["parts"]["public"] == 0 and s["parts"]["hidden"] == 0
    assert s["parts"]["mcap_band"] == 0 and s["total"] <= 75     # volume dominates (owner, 2026-12-10); $1M: no mcap points
    # market cap band (owner, 2026-12-14): full $50k-$500k, tapering to none at $1M
    assert [rn.mcap_points(x) for x in (None, 20_000, 40_000, 50_000, 500_000, 750_000, 1_000_000, 4_400_000)] == \
        [0, 2, 6, 10, 10, 5, 0, 0]
    assert s["wash"] == [] and "wash" not in s["flags"]
    kols = good_wallets([{"trader": "a", "name": "A", "wallet": "w", "side": "buy", "sol": 1, "ts": T0, "sig": "s"}],
                        T0 - 10, {"a": 2.0})
    assert score(m, kols, T0)["parts"]["public"] == 8.5          # a KOL with a strong record counts double
    assert record_weight(0, 0, 0.1) == 1.0 and record_weight(1, 1, 0.1) > 1 and record_weight(0, 20, 0.1) == 0.5


def test_parsers_read_real_shapes():
    g = {"data": [{"attributes": {"name": "RUN / SOL", "base_token_price_usd": "0.001", "fdv_usd": "400000",
                                  "market_cap_usd": None, "reserve_in_usd": "80000", "pool_created_at": "2026-12-10T08:02:35Z",
                                  "volume_usd": {"m5": "180000", "h1": "250000", "h24": "900000"},
                                  "transactions": {"m5": {"buys": 300, "sells": 120, "buyers": 200, "unique_traders": 260}},
                                  "price_change_percentage": {"m5": "10", "h1": "40"}, "address": "pool"},
                   "relationships": {"base_token": {"data": {"id": "solana_" + R["RUN"]}}}},
                  {"attributes": {}, "relationships": {"base_token": {"data": {"id": "solana_notamint"}}}}]}
    (row,) = parse_gecko(g)
    assert row["mint"] == R["RUN"] and row["symbol"] == "RUN" and row["vol_m5"] == 180000 and row["fdv"] == 400000
    assert row["traders_m5"] == 260 and row["created"] > 0 and row["trending"]
    d = [{"baseToken": {"address": R["RUN"], "symbol": "RUN", "name": "Run"}, "liquidity": {"usd": 1000}, "priceUsd": "0.1"},
         {"baseToken": {"address": R["RUN"], "symbol": "RUN", "name": "Run"}, "liquidity": {"usd": 90000}, "priceUsd": "0.2",
          "volume": {"m5": 10, "h1": 50}, "txns": {"m5": {"buys": 3, "sells": 1}}, "marketCap": 2e6, "pairCreatedAt": 1.7e12}]
    got = parse_dex(d)[R["RUN"]]
    assert got["price"] == 0.2 and got["liq"] == 90000 and got["created"] == 1_700_000_000 and not got["trending"]


def test_a_kol_trade_rescores_at_once_without_refetching_the_trending_list(board):
    r, clock = board
    r.scan()
    assert r.market.calls["trending"] == 1 and r.board["hot"] == []
    seq = r.events.seq
    buy(r, R["KOL_A"], R["RUN"], 3.0, T0)
    assert r._dirty.is_set()
    d = r.scan(fetch=False)                                   # what the loop runs right after a trade
    assert r.market.calls["trending"] == 1                    # no new GeckoTerminal call
    assert d["top"] == R["RUN"] and r.events.seq > seq        # open pages are woken


def test_token_pictures_are_fetched_once_from_allowed_hosts_only(board):
    r, clock = board
    fetched = []
    r._fetcher = lambda url: fetched.append(url) or (b"\x89PNG...", "image/png")
    r.scan()
    run = next(x for x in r.board["volume_only"] + r.board["hot"] if x["mint"] == R["VOLONLY"])
    assert run["img"] == f"/ti/{R['VOLONLY']}" and "image" not in run
    assert r.image(R["VOLONLY"]) == (b"\x89PNG...", "image/png") and r.image(R["VOLONLY"])[1] == "image/png"
    assert len(fetched) == 1                                  # cached after the first fetch
    assert r.image(R["NOBODY"]) is None and len(fetched) == 1 # a mint the board never saw: no fetch (no open proxy)
    r._fetcher = lambda url: fetched.append(url)              # a failure is remembered for an hour
    r.store.set_image_url(R["QUIET"], "https://cdn.dexscreener.com/q.png")
    assert r.image(R["QUIET"]) is None and r.image(R["QUIET"]) is None and fetched.count("https://cdn.dexscreener.com/q.png") == 1
    assert rn.image_url("https://evil.example/x.png") is None and rn.image_url("http://cdn.dexscreener.com/x.png") is None
    assert rn.image_url("https://assets.geckoterminal.com/missing.png") is None
    assert rn.fetch_image("https://evil.example/x.png") is None


def test_gecko_pictures_come_from_the_included_tokens():
    g = {"data": [{"attributes": {"name": "RUN / SOL"}, "relationships": {"base_token": {"data": {"id": "solana_" + R["RUN"]}}}}],
         "included": [{"id": "solana_" + R["RUN"], "type": "token",
                       "attributes": {"image_url": "https://coin-images.coingecko.com/coins/images/1/large/run.png"}}]}
    assert parse_gecko(g)[0]["image"].endswith("run.png")
    d = [{"baseToken": {"address": R["RUN"]}, "info": {"imageUrl": "https://cdn.dexscreener.com/cms/images/abc"}}]
    assert parse_dex(d)[R["RUN"]]["image"] == "https://cdn.dexscreener.com/cms/images/abc"


JUP_TOKEN = {"id": None, "symbol": "RUN", "name": "Run", "usdPrice": 0.0012, "mcap": 480000, "liquidity": 90000,
             "holderCount": 2100, "organicScore": 71, "organicScoreLabel": "high", "createdAt": "2026-12-10T05:00:00Z",
             "icon": "https://static.datapi.jup.ag/token-icons/abc.webp",
             "stats5m": {"buyVolume": 150000, "sellVolume": 60000, "numBuys": 400, "numSells": 150, "numTraders": 320,
                         "numNetBuyers": 90, "holderChange": 2.5, "priceChange": 12},
             "stats1h": {"buyVolume": 200000, "sellVolume": 90000, "priceChange": 45}}


def test_jupiter_rows():
    (row,) = rn.parse_jupiter([dict(JUP_TOKEN, id=R["RUN"]), {"id": "nope"}])
    assert row["mint"] == R["RUN"] and row["vol_m5"] == 210000 and row["vol_h1"] == 290000 and row["fdv"] == 480000
    assert row["traders_m5"] == 320 and row["organic_label"] == "high" and row["image"].startswith("https://static.datapi.jup.ag/")
    assert row["src"] == "jupiter" and row["created"] > 0
    stock = rn.parse_jupiter([dict(JUP_TOKEN, id=R["RUN"], tags=["verified", "stocks", "rwa"])])[0]
    assert rn.is_major(stock, T0) and not rn.is_major(row, T0)
    low = rn.parse_jupiter([dict(JUP_TOKEN, id=R["RUN"], organicScoreLabel="low")])[0]
    assert "bots" in score(low, [], T0)["flags"]


def test_jupiter_is_the_main_source_and_geckoterminal_fills_in(board):
    r, clock = board
    jup_calls = []
    r.market.jupiter = lambda: jup_calls.append(1) or [dict(rn.parse_jupiter([dict(JUP_TOKEN, id=R["RUN"])])[0])]
    r.scan()                                                  # Jupiter + the first GeckoTerminal page
    assert len(jup_calls) == 1 and r.market.calls["trending"] == 1
    run = next(x for x in r.board["volume_only"] if x["mint"] == R["RUN"])
    assert run["src"] == "jupiter" and run["vol_m5"] == 210000    # Jupiter's token-wide row wins over the pool's
    assert R["VOLONLY"] in {x["mint"] for x in r.board["volume_only"]}   # a GeckoTerminal-only token still shows
    clock["t"] = T0 + 15
    r.scan()                                                  # 15 s later: Jupiter only
    assert len(jup_calls) == 2 and r.market.calls["trending"] == 1
    clock["t"] = T0 + 45
    r.scan()                                                  # 40 s+ since GeckoTerminal: one more page
    assert r.market.calls["trending"] == 2

    def limited():
        raise RuntimeError("jupiter HTTP 429")
    r.market.jupiter = limited
    clock["t"] = T0 + 60
    d = r.scan()                                              # Jupiter paused: GeckoTerminal every pass meanwhile
    assert "rate-limiting" in r.errors["jupiter"] and r.market.calls["trending"] == 3 and d["volume_only"]


class FakeHolders:
    """Holder lists per mint, as Helius DAS would give them (raw amounts)."""
    def __init__(self):
        self.lists: dict[str, dict] = {}
        self.calls: list[str] = []
        self.complete = True

    def __call__(self, mint, max_pages):
        self.calls.append(mint)
        owners = dict(self.lists.get(mint, {}))
        return {"owners": owners, "accounts": {w: "acct:" + w for w in owners},
                "complete": self.complete, "pages": 1, "supply": 10 ** 6}   # 1,000 raw = 0.1%: $300 of a $300k token


@pytest.fixture
def hboard(tmp_path):
    clock = {"t": T0}
    h = FakeHolders()
    r = Runners(RunnerStore(tmp_path / "runners.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                clock=lambda: clock["t"], log=lambda m: None, holders=h)
    return r, clock, h


def test_side_wallets_found_by_the_holder_check_put_a_token_on_the_board(hboard):
    r, clock, h = hboard
    vol = R["VOLONLY"]
    h.lists[vol] = {R["KOL_A_SIDE1"]: 5_000, R["KOL_A_SIDE2"]: 7_000, R["STRANGER_HOLDER"]: 9_000}
    r.market.rows = [x for x in r.market.rows if x["mint"] in (vol, R["RUN"])]
    r.scan()                                             # pass 1: market + holder checks (hottest first)
    assert vol in h.calls and len(h.calls) <= rn.HOLDER_PER_PASS
    clock["t"] = T0 + 15
    d = r.scan(fetch=False)                              # the holdings show on the next pass
    row = next(x for x in d["hot"] if x["mint"] == vol)
    (a,) = row["hidden"]
    assert a["trader"] == "kol_a" and a["side_held"] == 2 and sorted(a["side"]) == sorted([R["KOL_A_SIDE1"], R["KOL_A_SIDE2"]])
    assert row["parts"]["hidden"] == 9 and row["parts"]["public"] == 0 and "hidden_only" in row["flags"]
    assert all(x["mint"] != vol for x in d["volume_only"])          # it moved to the hot list
    # 10 minutes later Alpha's public wallet buys: hidden first (side wallets were in 10 min earlier)
    clock["t"] = T0 + 600
    buy(r, R["KOL_A"], vol, 2.0, T0 + 600)
    d = r.scan()
    row = next(x for x in d["hot"] if x["mint"] == vol)
    assert "hidden_first" in row["flags"] and "hidden_only" not in row["flags"] and row["parts"]["public"] == 6
    packet = rn.evidence_packet(row)
    assert packet["hidden"][0]["side_wallets"] and packet["kols"][0]["signatures"]


def test_exit_warning_when_side_wallets_sell_while_the_public_wallet_is_in(hboard):
    r, clock, h = hboard
    tok = R["DUMP"]
    h.lists[tok] = {R["KOL_D"]: 1_000, R["KOL_D_SIDE"]: 50_000}
    r.market.rows = [x for x in r.market.rows if x["mint"] == tok]   # one token: checked every pass it's due
    r.scan()
    clock["t"] = T0 + rn.HOLDER_EVERY_S + 1
    h.lists[tok] = {R["KOL_D"]: 1_000}                   # the side wallet emptied (complete holder list)
    r.scan()
    d = r.scan(fetch=False)
    row = next(x for x in d["hot"] if x["mint"] == tok)
    assert "exit_warning" in row["flags"] and row["parts"]["penalties"] <= -15
    assert row["hidden"][0]["side_sold"] == [R["KOL_D_SIDE"]]


def test_an_incomplete_holder_list_never_reads_as_a_sale(hboard):
    r, clock, h = hboard
    tok = R["DUMP"]
    r.market.rows = [x for x in r.market.rows if x["mint"] == tok]
    h.lists[tok] = {R["KOL_D_SIDE"]: 50_000}
    r.scan()
    h.lists[tok], h.complete = {}, False                 # 5,000+ holders: the side wallet may be on a page not read
    clock["t"] = T0 + rn.HOLDER_EVERY_S + 1
    r.scan()
    (hold,) = r.store.holdings(tok)
    assert hold["sold_ts"] is None and hold["amount"] == 50_000
    h.lists[tok], h.complete = {R["KOL_D_SIDE"]: 10_000}, True   # a real drop below half the peak: sold
    clock["t"] = T0 + 2 * rn.HOLDER_EVERY_S + 2
    r.scan()
    (hold,) = r.store.holdings(tok)
    assert hold["sold_ts"] == clock["t"] and hold["peak"] == 50_000


def test_holder_checks_stay_inside_their_budget(hboard, monkeypatch):
    r, clock, h = hboard
    r.scan()
    assert len(h.calls) == rn.HOLDER_PER_PASS
    clock["t"] = T0 + 15
    r.scan()
    clock["t"] = T0 + 30
    r.scan()
    checked = list(h.calls)
    assert len(checked) == len(set(checked))             # no token twice inside HOLDER_EVERY_S
    monkeypatch.setattr(rn, "HOLDER_DAILY_PAGES", len(h.calls) + rn.HOLDER_MAX_PAGES - 1)
    clock["t"] = T0 + 45
    r.scan()
    assert len(h.calls) == len(checked)                  # the day's ceiling: no more checks


def test_live_watching_is_off(hboard):
    r, clock, h = hboard
    assert rn.LIVE_WATCH is False and r.watch_list() == []


def test_public_wallets_seen_by_the_holder_check_count_as_public(hboard):
    r, clock, h = hboard
    tok = R["VOLONLY"]
    h.lists[tok] = {R["KOL_C"]: 1_000}
    r.market.rows = [x for x in r.market.rows if x["mint"] == tok]
    r.scan()
    d = r.scan(fetch=False)
    row = next(x for x in d["hot"] if x["mint"] == tok)
    assert row["parts"]["public"] == 6 and row["parts"]["hidden"] == 0 and row["hidden"][0]["public_hold"]


def test_only_kol_main_wallets_are_watched_live_and_noisy_ones_drop_out(hboard, monkeypatch):
    r, clock, h = hboard
    monkeypatch.setattr(rn, "LIVE_WATCH", True)
    changed = []
    r.on_watch_change = lambda: changed.append(1)
    live = set(r.watch_list())
    assert live == {R["KOL_A"], R["KOL_B"], R["KOL_C"], R["KOL_D"]}     # side wallets never on the webhook
    for _ in range(rn.WALLET_MAX_PER_H + 1):
        r.on_touch({R["KOL_A"], R["NOBODY"]})
    assert R["KOL_A"] not in r.watch_list() and changed == [1]
    monkeypatch.setattr(rn, "BOARD_DAILY_EVENTS", r._day_events + 5)
    for _ in range(6):
        r.on_touch({R["KOL_B"]})
    assert r.watch_list() == [] and len(changed) == 2
    clock["t"] = T0 + 86400                               # a new UTC day: back on, re-synced
    assert set(r.watch_list()) == live and len(changed) == 3


def test_side_wallet_holdings_count_in_the_kol_record(hboard):
    r, clock, h = hboard
    tok = R["VOLONLY"]
    h.lists[tok] = {R["KOL_B_SIDE"]: 5_000}
    r.market.rows = [x for x in r.market.rows if x["mint"] == tok]
    r.scan()
    r.scan(fetch=False)
    assert r.store.listing(tok)
    r.market.rows = []
    clock["t"] = T0 + 25 * 3600
    r.scan()
    rec = r.record()
    assert rec["kol_b"]["tokens"] == 1 and rec["kol_b"]["runners"] == 0


# --- wash-traded rugs (owner, 2026-12-10) vs a genuine runner. UOF's figures are the real ones from 2026-12-10 ~15:30
# UTC (EFWa…3oC: Jupiter token row + its GeckoTerminal pool); the runner is a planted control.
UOF_JUP = {"id": None, "symbol": "UOF", "name": "UOF", "usdPrice": 5.5e-05, "mcap": 55062, "liquidity": 47953,
           "holderCount": 1588, "organicScore": 0, "organicScoreLabel": "low", "createdAt": "2026-12-10T15:06:07Z",
           "stats5m": {"buyVolume": 222114, "sellVolume": 220647, "numBuys": 703, "numSells": 366, "numTraders": 349,
                       "numNetBuyers": 349, "priceChange": 2.8},
           "stats1h": {"buyVolume": 1068848, "sellVolume": 1058362, "numBuys": 3498, "numSells": 1871, "numTraders": 1578,
                       "numNetBuyers": 1572, "priceChange": 43.6}}
UOF_POOL = {"attributes": {"name": "UOF / SOL", "base_token_price_usd": "0.0000545", "market_cap_usd": "54492",
                           "reserve_in_usd": "95165", "pool_created_at": "2026-12-10T15:06:10Z", "address": "pool",
                           "volume_usd": {"m5": "182513", "h1": "1950980", "h24": "1950980"},
                           "transactions": {"m5": {"buys": 309, "sells": 164, "buyers": 156, "sellers": 11, "unique_traders": 157},
                                            "h1": {"buys": 3195, "sells": 1713, "buyers": 1451, "sellers": 17,
                                                   "unique_traders": 1452}},
                           "price_change_percentage": {"m5": "3.5", "h1": "43.8"}},
            "relationships": {"base_token": {"data": {"id": None}}}}
# a real crowd: a $900k token doing $2.7M an hour (3x), $300 per trader, 9,000 traders, 1,500 sellers
RUNNER_JUP = {"id": None, "symbol": "GOOD", "name": "Good", "usdPrice": 0.0009, "mcap": 900_000, "liquidity": 120_000,
              "holderCount": 4200, "organicScore": 62, "organicScoreLabel": "medium", "createdAt": "2026-12-10T12:00:00Z",
              "stats5m": {"buyVolume": 260_000, "sellVolume": 160_000, "numBuys": 1500, "numSells": 900, "numTraders": 1300,
                          "numNetBuyers": 400, "priceChange": 18},
              "stats1h": {"buyVolume": 1_500_000, "sellVolume": 1_200_000, "numTraders": 9000, "priceChange": 160}}


def test_wash_signs_from_real_uof_figures():
    (jup,) = rn.parse_jupiter([dict(UOF_JUP, id=R["RUG"])])
    assert jup["traders_h1"] == 1578
    s = score(jup, [], T0)
    assert "wash" in s["flags"] and s["total"] <= rn.WASH_CAP and s["wash"] == ["1 h volume 39x its market cap"]
    pool = {**UOF_POOL, "relationships": {"base_token": {"data": {"id": "solana_" + R["RUG"]}}}}
    (gk,) = parse_gecko({"data": [pool]})
    assert (gk["buyers_h1"], gk["sellers_h1"], gk["sells_h1"]) == (1451, 17, 1713)
    assert "1,451 buyers but 17 sellers in 1 h (1,713 sells)" in rn.wash_signs(gk)
    # each sign alone: under 25x but $900+ per trader at 10x+; or few sellers on a token trading only 2x its cap
    assert rn.wash_signs(dict(jup, vol_h1=jup["fdv"] * 15, traders_h1=500)) == ["1 h volume 15x its market cap at $1,652 per trader"]
    assert rn.wash_signs(dict(jup, vol_h1=jup["fdv"] * 15, traders_h1=5000)) == []         # many traders: a crowd
    assert rn.wash_signs(dict(gk, vol_h1=gk["fdv"] * 2))                                   # 17 sellers: still farmed
    assert rn.wash_signs(dict(gk, vol_h1=gk["fdv"] * 2, sellers_h1=150)) == []             # 150 sellers: real two-way
    good = rn.parse_jupiter([dict(RUNNER_JUP, id=R["RUN"])])[0]
    held = rn.parse_jupiter([dict(RUNNER_JUP, id=R["RUN"], audit={"topHoldersPercentage": 85.6})])[0]
    assert "concentrated" in score(held, [], T0)["flags"] and score(held, [], T0)["total"] == pytest.approx(score(good, [], T0)["total"] - 15)


def test_a_wash_traded_rug_is_filtered_out_and_a_real_runner_ranks_first(board):
    r, clock = board
    rug, good = R["RUG"], R["RUN"]
    pool = {**UOF_POOL, "relationships": {"base_token": {"data": {"id": "solana_" + rug}}}}
    r.market.rows = parse_gecko({"data": [pool]}) + [x for x in r.market.rows if x["mint"] not in (rug, good)]
    r.market.jupiter = lambda: rn.parse_jupiter([dict(UOF_JUP, id=rug), dict(RUNNER_JUP, id=good)])
    buy(r, R["KOL_A"], rug, 2.0, T0 - 300)                    # even a KOL buy doesn't put a farmed token on the board
    d = r.scan()
    shown = [x["mint"] for x in d["hot"] + d["volume_only"]]
    assert rug not in shown and not r.store.listing(rug)
    f = next(x for x in d["filtered"] if x["mint"] == rug)
    assert f["flags"] == ["wash"] and f["kols"] == 1 and any("17 sellers" in w for w in f["why"])   # seller counts kept
    assert any("39x its market cap" in w for w in f["why"])                                         # from Jupiter's row
    assert f["fdv"] == 55062 and f["vol_m5"] == 442761                      # Jupiter's token-wide figures win
    vol = d["volume_only"]
    g = next(x for x in vol if x["mint"] == good)       # shown and listed (its $900k cap costs it the top spot now)
    assert g["score"] >= rn.LIST_SCORE and "wash" not in g["flags"]
    assert all(x["score"] >= rn.SHOW_MIN_SCORE and (x["vol_m5"] or 0) >= rn.SHOW_MIN_VOL_M5 for x in vol)
    assert r.store.listing(good)


def test_low_volume_tokens_stay_off_the_board(board):
    r, clock = board
    r.market.rows = [runner_row(R["QUIET"], vol_m5=12_000, vol_h1=60_000, fdv=300_000, now=T0, symbol="Q")]
    d = r.scan()
    assert d["volume_only"] == [] and d["below_bar"] == 1      # $12k in 5 minutes: under the bar


def test_dust_and_old_bags_never_count_as_hidden_wallets(hboard):
    """CATE / STRK (2026-12-10): side wallets holding $0.003-$30 of airdrop dust on months-old tokens put them on the
    board. Dust under HOLD_MIN_USD is never kept; on a token over a day old, wallets already holding at its first
    check are old bags; a side wallet that buys after that first check is an entry."""
    r, clock, h = hboard
    old, young = R["VOLONLY"], R["RUN"]
    r.market.rows = [dict(x, created=T0 - 90 * 86400) if x["mint"] == old else x for x in r.market.rows
                     if x["mint"] in (old, young)]
    h.lists[old] = {R["KOL_A_SIDE1"]: 5_000, R["KOL_B_SIDE"]: 1}      # $1,500 old bag + $0.30 of dust
    h.lists[young] = {R["KOL_C"]: 2_000, R["KOL_D_SIDE"]: 1}          # 3 h old token: a real entry + dust
    r.scan()
    held = {x["wallet"]: x for x in r.store.holdings(old) + r.store.holdings(young)}
    assert R["KOL_B_SIDE"] not in held and R["KOL_D_SIDE"] not in held   # dust never stored
    assert held[R["KOL_A_SIDE1"]]["baseline"] == 1 and held[R["KOL_C"]]["baseline"] == 0
    d = r.scan(fetch=False)
    assert old not in {x["mint"] for x in d["hot"]} and old in {x["mint"] for x in d["volume_only"]}
    assert young in {x["mint"] for x in d["hot"]}
    # a side wallet that buys the old token after its first check is an entry
    clock["t"] = T0 + rn.HOLDER_EVERY_S + 1
    h.lists[old] = {R["KOL_A_SIDE1"]: 5_000, R["KOL_B_SIDE"]: 4_000}
    r.scan()
    d = r.scan(fetch=False)
    row = next(x for x in d["hot"] if x["mint"] == old)
    assert [e["trader"] for e in row["hidden"] if e["side_held"]] == ["kol_b"] and row["parts"]["hidden"] == 9
    # the old bag selling still warns if the trader's public wallet is in
    clock["t"] = T0 + 2 * rn.HOLDER_EVERY_S + 2
    buy(r, R["KOL_A"], old, 1.0, clock["t"] - 60)
    h.lists[old] = {R["KOL_B_SIDE"]: 4_000}
    r.scan()
    d = r.scan(fetch=False)
    row = next(x for x in d["hot"] if x["mint"] == old)
    assert "exit_warning" in row["flags"]


def test_legacy_dust_rows_are_ignored_when_scoring(hboard):
    r, clock, h = hboard
    tok = R["VOLONLY"]
    r.market.rows = [x for x in r.market.rows if x["mint"] == tok]
    r.store.save_holdings(tok, {}, True, 1, 0, 10 ** 6, T0 - 60)          # a check with the supply
    with r.store._db:                                                    # a pre-fix dust row ($0.30)
        r.store._db.execute("INSERT INTO holding (mint, wallet, trader, name, role, amount, peak, first_seen, last_seen, "
                            "sold_ts, baseline) VALUES (?,?,?,?,?,?,?,?,?,?,0)",
                            (tok, R["KOL_A_SIDE1"], "kol_a", "Alpha", "side", 1, 1, T0 - 60, T0 - 60, None))
    h.lists[tok] = {R["KOL_A_SIDE1"]: 1}                                  # still there at the next check
    clock["t"] = T0 + rn.HOLDER_EVERY_S
    r.scan()
    d = r.scan(fetch=False)
    assert r.store.holdings(tok)[0]["amount"] == 1                      # kept (a known wallet), but not counted:
    assert tok not in {x["mint"] for x in d["hot"]} and tok in {x["mint"] for x in d["volume_only"]}


def test_churn_and_an_unknown_market_cap_keep_a_token_off():
    """CZS5…uxmY "The Manipulator" (2026-12-10, Jupiter): $229k in 5 min from 131 traders making 3,093 trades, no
    market cap. Either alone drops it; a real crowd (2,400 trades from 1,300 traders) doesn't."""
    m = runner_row("x", vol_m5=229_000, vol_h1=857_000, fdv=None, buys=1818, sells=1275, buyers=131, traders=131)
    s = score(m, [], T0)
    assert {"wash", "no_mcap"} <= set(s["flags"]) and s["total"] <= rn.WASH_CAP
    assert s["wash"] == ["3,093 trades from 131 traders in 5 min (24 each)"]
    assert "no_mcap" in score(runner_row("y", vol_m5=229_000, vol_h1=857_000, fdv=None), [], T0)["flags"]
    good = rn.parse_jupiter([dict(RUNNER_JUP, id=R["RUN"])])[0]
    assert rn.wash_signs(good) == [] and "no_mcap" not in score(good, [], T0)["flags"]


def test_jupiter_suspicious_tokens_are_dropped_even_when_only_geckoterminal_listed_them(board):
    """BZm3…sBri "ALM" (2026-12-10): only on GeckoTerminal's trending list (9.6 trades per trader, just under the churn
    line); Jupiter's audit says isSus. Rows over the bar from other sources are looked up on Jupiter, once a minute."""
    r, clock = board
    sus = R["VOLONLY"]                                                    # 150k 5 m volume, GeckoTerminal row
    looked = []
    r.market.jupiter_tokens = lambda mints: looked.append(list(mints)) or rn.parse_jupiter(
        [dict(JUP_TOKEN, id=sus, mcap=64_000, audit={"isSus": True, "devMints": 18})])
    d = r.scan()
    assert sus in looked[0] and R["SOLO"] in looked[0] and R["QUIET"] not in looked[0]   # only rows over the bar
    f = next(x for x in d["filtered"] if x["mint"] == sus)
    assert f["flags"] == ["wash"] and f["why"][0] == "Jupiter marks it suspicious"
    assert sus not in {x["mint"] for x in d["hot"] + d["volume_only"]}
    clock["t"] = T0 + 20
    r.scan()                                                              # cached: no new lookup within a minute
    assert len(looked) == 1
    clock["t"] = T0 + 61
    r.market.jupiter_tokens = lambda mints: (_ for _ in ()).throw(RuntimeError("jupiter HTTP 500"))
    d = r.scan()                                                          # a failed lookup keeps the last answer
    assert "jupiter_lookup" in r.errors and sus in {x["mint"] for x in d["filtered"]}
    assert rn.parse_jupiter([dict(JUP_TOKEN, id=sus)])[0]["sus"] is False


def test_established_tokens_never_show():
    """STONK (2026-12-10): $46M, ~140 days old, real volume, but already big: not a runner. A week-old $3M token and a
    day-old $20M one still count; anything over $50M doesn't, whatever its age."""
    day = 86400
    assert rn.is_major(runner_row("s", vol_m5=200_000, vol_h1=1e6, fdv=46_000_000, age_s=140 * day, now=T0), T0)
    assert rn.is_major(runner_row("c", vol_m5=200_000, vol_h1=1e6, fdv=6_000_000, age_s=8 * day, now=T0), T0)
    assert rn.is_major(runner_row("n", vol_m5=200_000, vol_h1=1e6, fdv=60_000_000, age_s=day // 2, now=T0), T0)
    assert not rn.is_major(runner_row("o", vol_m5=200_000, vol_h1=1e6, fdv=3_000_000, age_s=30 * day, now=T0), T0)
    assert not rn.is_major(runner_row("y", vol_m5=200_000, vol_h1=1e6, fdv=20_000_000, age_s=day, now=T0), T0)


def test_a_token_caught_early_stays_on_the_board_however_big_it_grows(board):
    """Owner (2026-12-10, a run like ANSEM's to $100M): listed while small, it stays through $50M+; an old coin that
    wakes up and is listed under $5M stays past $5M; a token already big when listed (STONK) doesn't come back."""
    r, clock = board
    run, old, big = R["RUN"], R["SOLO"], R["DUD"]
    r.market.rows = [runner_row(run, vol_m5=300_000, vol_h1=900_000, fdv=400_000, now=T0, symbol="RUN"),
                     runner_row(old, vol_m5=300_000, vol_h1=900_000, fdv=900_000, age_s=60 * 86400, now=T0, symbol="OLD"),
                     runner_row(big, vol_m5=300_000, vol_h1=900_000, fdv=46_000_000, age_s=140 * 86400, now=T0, symbol="BIG")]
    r.store.add_listing(dict(r.market.rows[2], score=60, kols=[]), T0 - 3600, "volume")   # listed under the old rule
    d = r.scan()
    assert {x["mint"] for x in d["volume_only"]} == {run, old} and r.store.listing(run) and r.store.listing(old)
    clock["t"] = T0 + 6 * 3600                                       # six hours later: $120M and $30M
    r.market.rows = [dict(r.market.rows[0], fdv=120_000_000, price=0.3), dict(r.market.rows[1], fdv=30_000_000, price=0.03),
                     r.market.rows[2]]
    d = r.scan()
    shown = {x["mint"] for x in d["volume_only"]}
    assert run in shown and old in shown and big not in shown
    assert r.store.listing(run)["runner"] == 1                       # 300x from the listing price, $120M peak
    clock["t"] = T0 + 25 * 3600                                      # a day after listing: the size cut applies again
    d = r.scan()
    assert not ({run, old} & {x["mint"] for x in d["volume_only"]})


def test_tokens_at_80_plus_are_logged_once_pinged_and_followed(board):
    """Owner (2026-12-10): log 80+ tokens as legit potential runners, see their success rate, and get an admin ping."""
    r, clock = board
    run = R["RUN"]
    pings = []
    r.on_strong = pings.append
    r.market.rows = [runner_row(run, vol_m5=500_000, vol_h1=600_000, fdv=400_000, now=T0, symbol="RUN"),
                     runner_row(R["VOLONLY"], vol_m5=150_000, vol_h1=300_000, fdv=300_000, now=T0, symbol="VOL")]
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(r, R[k], run, 2.0, T0 - 300)
    d = r.scan()
    top = d["hot"][0]
    assert top["mint"] == run and top["score"] >= rn.STRONG_SCORE
    assert [p["mint"] for p in pings] == [run] and pings[0]["row"]["vol_m5"] == 500_000
    assert sorted(json.loads(pings[0]["kols"])) == ["Alpha", "Bravo", "Charlie"]
    assert [x["mint"] for x in d["strong"]] == [run]                # VOL (volume only, under 80) isn't logged
    clock["t"] = T0 + 60
    r.scan()
    assert len(pings) == 1                                          # once a day per token
    clock["t"] = T0 + 3 * 3600                                      # 6x from the 80+ price, $2.4M: a runner
    r.market.rows = [runner_row(run, vol_m5=500_000, vol_h1=600_000, fdv=2_400_000, price=0.006, now=T0, symbol="RUN")]
    d = r.scan()
    assert d["strong"][0]["runner"] == 1 and d["stats"]["strong_decided"] == 1 and d["stats"]["strong_runners"] == 1


def test_the_80_plus_ping_reads_well():
    from undertherug.admin_bot import AdminBot

    bot = AdminBot.__new__(AdminBot)
    bot.site_url, got = "https://undertherug.io", []
    bot.notify = lambda text, buttons=(), photo=None: got.append((text, buttons))
    bot.runner_strong({"mint": R["RUN"], "symbol": "RUN", "first_score": 84.2, "first_fdv": 400_000,
                       "kols": json.dumps(["Alpha", "<b>"]), "row": {"vol_m5": 500_000, "parts": {"volume": 45, "public": 10}}})
    (text, buttons), = got
    assert "$RUN scored <b>84</b>" in text and "$500k 5m volume · $400k mcap" in text and "Alpha, &lt;b&gt;" in text
    assert buttons[1] == ("🏁 Board", "https://undertherug.io/runners")


def test_a_dexscreener_timeout_loses_one_chunk_and_clears_on_the_next_good_check(board, monkeypatch):
    """One slow DexScreener call keeps the other chunks' prices, and the board's error line clears afterwards."""
    m = rn.HttpMarket()
    from undertherug.addresses import b58encode
    mints = [b58encode(bytes([i + 1]) * 32) for i in range(40)]
    assert all(rn._valid_mint(x) for x in mints)
    calls = []

    def get(url, provider):
        calls.append(url)
        if len(calls) == 1:
            raise RuntimeError("dexscreener network error: The read operation timed out")
        return []
    monkeypatch.setattr(m, "_get", get)
    monkeypatch.setattr(rn, "parse_dex", lambda data: {"ok": {"price": 1.0}})
    assert m.tokens(mints) == {"ok": {"price": 1.0}} and len(calls) == 2   # chunk 2 of 2 kept

    def down(url, provider):
        raise RuntimeError("dexscreener network error: timed out")
    monkeypatch.setattr(m, "_get", down)
    with pytest.raises(RuntimeError):                                       # all chunks failed: still an error
        m.tokens(mints)

    r, clock = board
    buy(r, R["KOL_A"], R["RUN"], 3.0, T0 - 600)
    buy(r, R["KOL_B"], R["RUN"], 2.0, T0 - 500)
    r.scan()
    r.market.rows = []
    real = r.market.tokens
    r.market.tokens = lambda mints: down("", "")
    clock["t"] = T0 + 3600
    r.scan()
    assert "timed out" in r.errors["outcomes"]
    r.market.tokens = real
    clock["t"] = T0 + 2 * 3600
    r.scan()
    assert "outcomes" not in r.errors


def test_the_80_log_keeps_peak_score_time_at_80_and_samples(board, tmp_path, monkeypatch):
    r, clock = board
    monkeypatch.setattr(rn, "STRONG_SCORE", 40)          # the planted rows score in the 40s-80s
    r.scan()
    (st,) = [x for x in r.store.strong_since(0) if x["mint"] == R["VOLONLY"]]
    first = st["first_score"]
    assert st["peak_score"] == first and st["secs_80"] == 0
    for i in range(1, 4):                                # three more passes 15 s apart: 45 s at the bar
        clock["t"] = T0 + 15 * i
        r.scan()
    st = r.store.strong_since(0)
    st = next(x for x in st if x["mint"] == R["VOLONLY"])
    assert st["secs_80"] == 45 and st["peak_score"] >= first
    assert len(r.store.strong_samples(st["id"])) == 1     # one sample a minute
    clock["t"] = T0 + 45 + rn.STRONG_GAP_S + 30          # a long gap doesn't count as time at the bar
    r.scan()
    st = next(x for x in r.store.strong_since(0) if x["mint"] == R["VOLONLY"])
    assert st["secs_80"] == 45 and len(r.store.strong_samples(st["id"])) == 2
    # 2x: the price doubles -> "2x+" at once; the other tokens are "under 2x" only after 24 h
    r.store.see_price(R["VOLONLY"], 0.0025, 750_000, clock["t"] + 60)
    row = next(x for x in r._strong(clock["t"] + 60) if x["mint"] == R["VOLONLY"])
    assert row["two_x"] is True and row["peak_x"] == 2.5
    others = [x for x in r._strong(clock["t"] + 60) if x["mint"] != R["VOLONLY"]]
    assert others and all(x["two_x"] is None for x in others)
    assert all(x["two_x"] is False for x in r._strong(T0 + 25 * 3600) if x["mint"] != R["VOLONLY"])
    # the export reads the same log offline
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("exp", pathlib.Path(__file__).parents[1] / "scripts" / "runner_strong_export.py")
    exp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exp)
    rs = exp.rows(r.store.path, now=T0 + 25 * 3600)
    v = next(x for x in rs if x["mint"] == R["VOLONLY"])
    assert v["two_x"] == 1 and v["mins_at_80"] == 0.8 and v["samples"] == 2 and "part_volume" in v
    assert "reached 2x" in exp.summary(rs)


def test_an_old_coin_waking_up_counts_kols_who_just_bought_it(hboard):
    """Punch (2026-12-11, made in February, woke up on news): blixze bought minutes before the board's first holder
    check and was called an old bag. Now each would-be old bag's token account is read: traded in the last day =
    an entry; quiet for longer (or unknown) = old bag, as before. Only would-be old bags are looked up, biggest first."""
    r, clock, h = hboard
    old = R["VOLONLY"]
    r.market.rows = [dict(x, created=T0 - 300 * 86400) for x in r.market.rows if x["mint"] == old]
    h.lists[old] = {R["KOL_A_SIDE1"]: 5_000, R["KOL_B_SIDE"]: 4_000, R["KOL_C"]: 3_000}
    asked = []

    def activity(accts):
        asked.append(list(accts))
        return {"acct:" + R["KOL_A_SIDE1"]: T0 - 600,          # bought 10 min ago: an entry
                "acct:" + R["KOL_B_SIDE"]: T0 - 60 * 86400}    # quiet for two months: old bag; KOL_C unknown: old bag
    r.activity = activity
    r.scan()
    held = {x["wallet"]: x["baseline"] for x in r.store.holdings(old)}
    assert held == {R["KOL_A_SIDE1"]: 0, R["KOL_B_SIDE"]: 1, R["KOL_C"]: 1}
    assert asked == [["acct:" + R["KOL_A_SIDE1"], "acct:" + R["KOL_B_SIDE"], "acct:" + R["KOL_C"]]]
    d = r.scan(fetch=False)
    row = next(x for x in d["hot"] if x["mint"] == old)
    assert [e["trader"] for e in row["hidden"] if e["side_held"]] == ["kol_a"]
    # the next check (no gap) looks nothing up: holders are already known
    clock["t"] = T0 + rn.HOLDER_EVERY_S + 1
    r.scan()
    assert len(asked) == 1
    # a lookup failure keeps the old rule (old bag) and shows the error
    r2_old = R["RUN"]
    r.market.rows = [dict(x, created=T0 - 300 * 86400) for x in runner_market(T0) if x["mint"] == r2_old]
    h.lists[r2_old] = {R["KOL_D_SIDE"]: 5_000}
    r.activity = lambda accts: (_ for _ in ()).throw(RuntimeError("Helius RPC getSignaturesForAddress: timeout"))
    clock["t"] = T0 + 2 * rn.HOLDER_EVERY_S + 2
    r.scan()
    assert {x["wallet"]: x["baseline"] for x in r.store.holdings(r2_old)} == {R["KOL_D_SIDE"]: 1}
    assert "timeout" in r.errors["holders"]


def test_helius_holder_lists_give_token_accounts_and_last_activity():
    from undertherug.sources.helius import HeliusSource
    src = HeliusSource.__new__(HeliusSource)
    pages = {1: {"token_accounts": [{"owner": "W1", "address": "A1", "amount": 5}, {"owner": "W1", "address": "A2", "amount": 9},
                                    {"owner": "W2", "address": "B1", "amount": 3}]}}

    def rpc(method, params):
        if method == "getTokenAccounts":
            return pages.get(params["page"], {"token_accounts": []})
        if method == "getTokenSupply":
            return {"value": {"amount": "1000"}}
        if method == "getSignaturesForAddress":
            return [{"signature": "s", "blockTime": 1700000000}] if params[0] == "A2" else []
    src._rpc = rpc
    got = src.token_holders("M", 5)
    assert got["owners"] == {"W1": 14, "W2": 3} and got["accounts"] == {"W1": "A2", "W2": "B1"}
    assert src.last_activity(["A2", "B1"]) == {"A2": 1700000000, "B1": None}


# --- hot tokens' swaps (Solscan token/defi/activities): matched against the board's wallets, no wallet watched

WSOL = rn.WSOL


def sw(sig, wallet, mint, side, sol, ts, *, via=None, usd=None, kind="ACTIVITY_TOKEN_SWAP"):
    """One Solscan swap row: `via` = the token paid/received instead of wSOL (routed through wSOL in child_routers)."""
    other = via or WSOL
    lam, raw_tok = int(sol * 1e9), 1_000_000_000
    pay, get = ((other, 9 if other == WSOL else 6, lam if other == WSOL else int((usd or 0) * 1e6)), (mint, 6, raw_tok))
    if side == "sell":
        pay, get = get, pay
    child = []
    if via:   # the routed legs: the other token <-> wSOL, then wSOL <-> the mint (sized in SOL)
        inner = (WSOL, 9, lam)
        child = [{"token1": pay[0], "token1_decimals": pay[1], "amount1": str(pay[2]), "token2": inner[0],
                  "token2_decimals": 9, "amount2": str(lam)} if side == "buy" else
                 {"token1": inner[0], "token1_decimals": 9, "amount1": str(lam), "token2": get[0],
                  "token2_decimals": get[1], "amount2": str(get[2])},
                 {"token1": WSOL, "token1_decimals": 9, "amount1": str(lam), "token2": mint, "token2_decimals": 6,
                  "amount2": str(raw_tok)} if side == "buy" else
                 {"token1": mint, "token1_decimals": 6, "amount1": str(raw_tok), "token2": WSOL, "token2_decimals": 9,
                  "amount2": str(lam)}]
    return {"trans_id": sig, "block_time": ts, "activity_type": kind, "from_address": wallet,
            "value": usd if usd is not None else sol * 60.0,
            "routers": {"token1": pay[0], "token1_decimals": pay[1], "amount1": pay[2], "token2": get[0],
                        "token2_decimals": get[1], "amount2": get[2], "child_routers": child}}


class FakeSwaps:
    def __init__(self):
        self.rows: dict[str, list[dict]] = {}   # mint -> rows, newest first
        self.calls: list[tuple[str, int]] = []
        self.fail = False

    def __call__(self, mint, page, page_size):
        self.calls.append((mint, page))
        if self.fail:
            raise RuntimeError("Solscan HTTP 503")
        rows = sorted(self.rows.get(mint, []), key=lambda r: -r["block_time"])
        return rows[(page - 1) * page_size: page * page_size]


@pytest.fixture
def sboard(tmp_path):
    clock = {"t": T0}
    sw_ = FakeSwaps()
    r = Runners(RunnerStore(tmp_path / "runners.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                clock=lambda: clock["t"], log=lambda m: None, swaps=sw_)
    return r, clock, sw_


def test_a_hot_tokens_swaps_put_kol_buys_on_the_board(sboard):
    r, clock, s = sboard
    vol = R["VOLONLY"]
    s.rows[vol] = [
        sw("b1", R["KOL_C"], vol, "buy", 2.0, T0 - 20),                         # wSOL buy: 2 SOL
        sw("b2", R["NOBODY"], vol, "buy", 9.0, T0 - 15),                        # not a board wallet: ignored
        sw("b3", R["KOL_A_SIDE1"], vol, "sell", 1.5, T0 - 10, via=USDC_MINT, usd=90.0),   # routed: sized by its wSOL leg
        sw("b4", R["KOL_B"], vol, "buy", 0, T0 - 5, via=USDC_MINT, usd=120.0),  # no wSOL leg: USD / page's SOL price
        sw("lq", R["KOL_D"], vol, "buy", 3.0, T0 - 3, kind="ACTIVITY_TOKEN_ADD_LIQ"),     # liquidity: not a trade
        sw("arb", R["KOL_D"], vol, "buy", 1.99, T0 - 2), sw("arb", R["KOL_D"], vol, "sell", 1.99, T0 - 2),  # one tx: arb
        sw("dust", R["KOL_D"], vol, "buy", 0.001, T0 - 1),                      # dust: not "in"
    ]
    s.rows[vol][3]["routers"]["child_routers"] = []
    d = r.scan()                     # the scan reads swaps after scoring: the trades count from the quick pass
    got = {t["sig"]: t for t in r.store.trades_since(0)}
    assert set(got) == {"b1", "b3", "b4"}
    assert got["b1"]["side"] == "buy" and got["b1"]["sol"] == pytest.approx(2.0) and got["b1"]["trader"] == "kol_c"
    assert got["b3"]["side"] == "sell" and got["b3"]["sol"] == pytest.approx(1.5) and got["b3"]["trader"] == "kol_a"
    assert got["b4"]["sol"] == pytest.approx(2.0)                               # $120 at the page's $60 SOL
    assert r._dirty.is_set()
    d = r.scan(fetch=False)
    row = next(x for x in d["hot"] if x["mint"] == vol)
    assert {k["trader"] for k in row["kols"]} == {"kol_c", "kol_b"}             # kol_a only sold: not "in"
    polled = {m for m, _ in s.calls}
    assert vol in polled and R["RUG"] not in polled and R["MAJOR"] not in polled and R["BOTS"] not in polled
    assert d["live"]["swap_trades_today"] == 3 and d["live"]["swap_calls_today"] == len(s.calls)


def test_swaps_are_read_once_and_pages_stop_where_the_last_read_ended(sboard, monkeypatch):
    monkeypatch.setattr(rn, "SWAP_TOP", 1)
    monkeypatch.setattr(rn, "SWAP_PAGE", 2)
    r, clock, s = sboard
    dump = R["DUMP"]                                                            # the hottest (200k): read first
    s.rows[dump] = [sw("o1", R["KOL_D"], dump, "buy", 1.0, T0 - 50), sw("o2", R["NOBODY"], dump, "buy", 1.0, T0 - 40)]
    r.scan()
    assert s.calls == [(dump, 1)] and len(r.store.trades_since(0)) == 1        # first read: one page only
    clock["t"] = T0 + 10
    r.scan()
    assert len(s.calls) == 1                                                    # not again within SWAP_EVERY_S
    s.rows[dump] += [sw("n1", R["KOL_C"], dump, "buy", 1.0, T0 + 20), sw("n2", R["KOL_B"], dump, "buy", 1.0, T0 + 25),
                     sw("n3", R["KOL_A"], dump, "buy", 1.0, T0 + 30)]
    clock["t"] = T0 + 40
    r.scan()
    assert s.calls[1:] == [(dump, 1), (dump, 2)]                                # page 2 reaches the last read
    assert sorted(t["sig"] for t in r.store.trades_since(0)) == ["n1", "n2", "n3", "o1"]
    assert r.board["live"]["swap_gaps_today"] == 0
    s.rows[dump] += [sw(f"z{i}", R["NOBODY"], dump, "buy", 1.0, T0 + 50 + i) for i in range(7)]
    clock["t"] = T0 + 80
    r.scan()
    assert r.board["live"]["swap_gaps_today"] == 1                              # 7 new swaps > 3 pages of 2: a gap


def test_swap_reads_stay_inside_their_budget_and_survive_errors(sboard, monkeypatch):
    r, clock, s = sboard
    monkeypatch.setattr(rn, "SWAP_DAILY_CALLS", 5)
    r.scan()
    assert len(s.calls) == 4                                                    # 4 hot tokens, one first page each
    clock["t"] = T0 + 60
    r.scan()
    assert len(s.calls) == 5                                                    # the day's ceiling
    clock["t"] = T0 + 86400                                                     # next UTC day: a fresh budget
    s.fail = True
    r.scan()
    assert "swaps" in r.errors
    s.fail = False
    clock["t"] += 60
    r.scan()
    assert "swaps" not in r.errors and r.board["live"]["swap_calls_today"] == 5     # failed calls count too


def test_the_swap_thread_reads_outside_the_pass(tmp_path):
    s = FakeSwaps()
    vol = R["VOLONLY"]
    s.rows[vol] = [sw("t1", R["KOL_C"], vol, "buy", 2.0, T0 - 5)]
    r = Runners(RunnerStore(tmp_path / "r.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                clock=lambda: T0, log=lambda m: None, swaps=s)
    r._swap_threaded = True
    r.scan()
    assert s.calls == [] and r._swap_targets                                   # the pass only names the hot tokens
    assert r._read_swaps(T0) == 1 and [t["sig"] for t in r.store.trades_since(0)] == ["t1"]


def test_no_swap_reads_without_a_solscan_key(board):
    r, clock = board
    d = r.scan()
    assert d["live"]["swap_calls_today"] == 0


def test_parse_swaps_reads_the_real_solscan_shape():
    mint = "NV2RYH954cTJ3ckFUpvfqaQXU4ARqqDH3562nFSpump"
    w = R["KOL_A"]
    rows = [   # shapes from a live call (2026-12-11), amounts kept
        {"block_time": 1797010384, "trans_id": "s1", "activity_type": "ACTIVITY_TOKEN_SWAP", "from_address": w,
         "value": 29.76827407140345, "routers": {"token1": WSOL, "token1_decimals": 9, "amount1": 525783000,
                                                   "token2": mint, "token2_decimals": 6, "amount2": 8067614}},
        {"block_time": 1797010384, "trans_id": "s2", "activity_type": "ACTIVITY_TOKEN_SWAP", "from_address": w,
         "value": 0.501482, "routers": {"token1": mint, "token1_decimals": 6, "amount1": 136028511, "token2": USDC_MINT,
                                        "token2_decimals": 6, "amount2": 501482, "child_routers": [
             {"token1": mint, "token1_decimals": 6, "amount1": 69374540, "token2": WSOL, "token2_decimals": 9, "amount2": 4516331000},
             {"token1": mint, "token1_decimals": 6, "amount1": 53051119, "token2": WSOL, "token2_decimals": 9, "amount2": 3453863000},
             {"token1": WSOL, "token1_decimals": 9, "amount1": "8859803", "token2": USDC_MINT, "token2_decimals": 6, "amount2": "501482"}]}},
    ]
    a, b = rn.parse_swaps(rows, mint)    # (sizes x 1,000: the live rows were dust, under SWAP_MIN_SOL)
    assert (a["side"], round(a["sol"], 6), a["ts"]) == ("buy", 0.525783, 1797010384)
    assert b["side"] == "sell" and b["sol"] == pytest.approx(7.970194)


def test_a_token_under_half_its_call_price_is_lost_and_no_longer_followed(board):
    """Owner, 2026-12-12: "if a coin goes below 50% from call, just drop it and consider it a lost one". Under half the
    listing / 80+ price = decided at once (not a runner, under 2x), even if it pumps later; a 2x before the drop stays."""
    r, clock = board
    r.store.add_listing({"mint": "LOST", "symbol": "L", "price": 1.0, "fdv": 100_000, "score": 60, "kols": []}, T0, "volume")
    r.store.add_listing({"mint": "WON", "symbol": "W", "price": 1.0, "fdv": 100_000, "score": 60, "kols": []}, T0, "volume")
    r.store.see_price("LOST", 0.6, 60_000, T0 + 300)            # -40%: still followed
    assert r.store.listing("LOST")["runner"] is None
    r.store.see_price("LOST", 0.49, 49_000, T0 + 600)           # under half: lost
    li = r.store.listing("LOST")
    assert li["runner"] == 0 and li["lost_ts"] == T0 + 600
    r.store.see_price("LOST", 9.0, 900_000 * 9, T0 + 900)       # a later pump changes nothing
    assert r.store.listing("LOST")["runner"] == 0 and r.store.listing("LOST")["peak_price"] == 1.0
    r.store.see_price("WON", 0.7, 70_000, T0 + 300)
    r.store.see_price("WON", 6.0, 1_200_000, T0 + 600)          # a runner before any drop under half
    assert r.store.listing("WON")["runner"] == 1
    rows = {x["mint"]: x for x in r._listings(T0 + 900)}
    assert rows["LOST"]["lost"] is True and rows["WON"]["lost"] is False
    # the 80+ log: 2x first, then the drop -> 2x+ kept; a drop first -> under 2x at once, not after 24 h
    for m, p in (("TWOX", 1.0), ("DROP", 1.0)):
        r.store.add_strong({"mint": m, "symbol": m, "price": p, "fdv": 100_000, "score": 85, "kols": [], "parts": {}}, T0)
    r.store.see_price("TWOX", 2.2, 220_000, T0 + 300)
    r.store.see_price("TWOX", 0.4, 40_000, T0 + 600)
    r.store.see_price("DROP", 0.45, 45_000, T0 + 300)
    st = {x["mint"]: x for x in r._strong(T0 + 900)}
    assert st["TWOX"]["two_x"] is True and st["TWOX"]["lost"] is True
    assert st["DROP"]["two_x"] is False and st["DROP"]["runner"] == 0 and st["DROP"]["lost"] is True
    assert r.store.open_strong() == [] or all(x["mint"] not in ("TWOX", "DROP") for x in r.store.open_strong())


# --- RugCheck shadow log (README "RugCheck shadow log"): reports saved at call time, never part of the score

RC_REPORT = {"score": 3401, "score_normalised": 24, "graphInsidersDetected": 7, "launchpad": "pump.fun",
             "creatorTokens": [{"mint": "x"}, {"mint": "y"}], "rugged": False, "totalHolders": 812,
             "totalMarketLiquidity": 41_000.5,
             "risks": [{"name": "Low Liquidity", "level": "danger", "score": 3000, "description": "..."},
                       {"name": "Mutable metadata", "level": "warn", "score": 100}],
             "topHolders": [{"pct": 10.0, "owner": "a"}] * 12}


class FakeRugCheck:
    def __init__(self):
        self.calls, self.fail = [], set()

    def __call__(self, mint, kind):
        self.calls.append((mint, kind))
        if (mint, kind) in self.fail or (mint, "*") in self.fail:
            raise RuntimeError(f"rugcheck HTTP 502 {kind}")
        return dict(RC_REPORT) if kind == "report" else {"lpLockedPct": 99.5, "score_normalised": 24}


@pytest.fixture
def rboard(tmp_path):
    clock = {"t": T0}
    mono = {"t": 0.0}
    fake = FakeRugCheck()
    r = Runners(RunnerStore(tmp_path / "runners.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                clock=lambda: clock["t"], log=lambda m: None, rugcheck=fake)
    r._rug_mono = lambda: mono["t"]
    r._rug_sleep = lambda s: mono.__setitem__("t", mono["t"] + s)
    return r, clock, fake, mono


def test_rugcheck_reports_are_logged_at_listing_and_at_80_plus_without_touching_the_score(rboard, tmp_path):
    r, clock, fake, _ = rboard
    run = R["RUN"]
    r.market.rows = [runner_row(run, vol_m5=500_000, vol_h1=600_000, fdv=400_000, now=T0, symbol="RUN")]
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(r, R[k], run, 2.0, T0 - 300)
    d = r.scan()
    assert fake.calls == []                                     # never read inside the pass
    pend = r.store.rugcheck_pending()
    assert {(p["moment"], p["call_ts"]) for p in pend} == {("listing", T0), ("strong", T0)}
    # the same board without the shadow log scores the same
    plain = Runners(RunnerStore(tmp_path / "plain.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                    clock=lambda: T0, log=lambda m: None)
    plain.market.rows = r.market.rows
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(plain, R[k], run, 2.0, T0 - 300)
    assert plain.scan()["hot"][0]["score"] == d["hot"][0]["score"]
    clock["t"] = T0 + 5
    assert r.rug_pass() == 2
    assert fake.calls == [(run, "report"), (run, "summary")] * 2   # only the mint is sent
    rows = {x["moment"]: x for x in r.store.rugcheck_rows()}
    st = r.store.strong_since(0)[0]
    assert rows["strong"]["ref"] == st["id"] and rows["listing"]["ref"] == r.store.listing(run)["first_ts"]
    for x in rows.values():
        assert x["fetched_ts"] == T0 + 5 and x["score"] == 3401 and x["score_norm"] == 24 and x["insiders"] == 7
        assert x["top10_pct"] == pytest.approx(100.0) and x["creator_tokens"] == 2 and x["launchpad"] == "pump.fun"
        assert x["lp_locked_pct"] == 99.5 and x["rugged"] == 0 and x["holders"] == 812
        assert [k["name"] for k in json.loads(x["risks"])] == ["Low Liquidity", "Mutable metadata"]
    assert r.store.rugcheck_pending() == [] and "rugcheck" not in r.errors
    clock["t"] = T0 + 60
    assert r.scan()["live"]["rugcheck_saved_today"] == 2         # nothing new queued on later passes
    assert r.store.rugcheck_pending() == []


def test_rugcheck_reads_are_paced_capped_and_fail_open(rboard, monkeypatch):
    r, clock, fake, mono = rboard
    for i in range(4):
        r.store.add_rugcheck(f"M{i}", "listing", T0, T0)
    times = []
    real = fake.__call__
    fake_call = lambda m, k: (times.append(mono["t"]), real(m, k))[1]   # noqa: E731
    r.rugcheck = fake_call
    monkeypatch.setattr(rn, "RUGCHECK_DAILY_CALLS", 6)          # three reports' worth
    fake.fail = {("M1", "report")}
    assert r.rug_pass(T0 + 10) == 2                             # M0 and M2; M1 failed once; M3 over the cap
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert all(g >= rn.RUGCHECK_GAP_S for g in gaps)            # one call a second
    assert r.errors["rugcheck"].startswith("daily cap")
    left = {p["mint"]: p for p in r.store.rugcheck_pending()}
    assert set(left) == {"M1", "M3"} and left["M1"]["tries"] == 1
    clock["t"] = T0 + 86400                                     # a new UTC day: budget back
    monkeypatch.setattr(rn, "RUGCHECK_MAX_DELAY_S", 10 ** 9)
    r.rug_pass(T0 + 86400)                                      # M1 fails again: given up after RUGCHECK_TRIES
    done = {x["mint"]: x for x in r.store.rugcheck_rows()}
    assert done["M1"]["error"].startswith("rugcheck HTTP 502") and done["M1"]["fetched_ts"] is None
    assert done["M3"]["fetched_ts"] == T0 + 86400
    # a summary failure keeps the report (lpLockedPct unknown); a late row is never read
    r.store.add_rugcheck("M4", "strong", 9, T0 + 86400)
    r.store.add_rugcheck("M5", "strong", 10, T0)
    fake.fail = {("M4", "summary")}
    monkeypatch.setattr(rn, "RUGCHECK_MAX_DELAY_S", 600)
    n = len(fake.calls)
    assert r.rug_pass(T0 + 86400 + 5) == 1
    done = {x["mint"]: x for x in r.store.rugcheck_rows()}
    assert done["M4"]["score_norm"] == 24 and done["M4"]["lp_locked_pct"] is None
    assert done["M5"]["error"] == "late" and all(c[0] != "M5" for c in fake.calls[n:])


def test_no_rugcheck_reads_without_a_fetcher(board):
    r, _ = board
    r.market.rows = [runner_row(R["RUN"], vol_m5=500_000, vol_h1=600_000, fdv=400_000, now=T0, symbol="RUN")]
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(r, R[k], R["RUN"], 2.0, T0 - 300)
    r.scan()
    assert r.rug_pass() == 0 and r.store.rugcheck_rows() == []


def test_parse_rugcheck_reads_the_real_shape():
    got = rn.parse_rugcheck(RC_REPORT, {"lpLockedPct": 12.5})
    assert got["score_norm"] == 24 and got["lp_locked_pct"] == 12.5 and got["top10_pct"] == 100.0
    bare = rn.parse_rugcheck({"score": 1, "score_normalised": 1, "risks": None, "creatorTokens": None}, None)
    assert bare["risks"] == [] and bare["creator_tokens"] is None and bare["top10_pct"] is None and bare["lp_locked_pct"] is None
    with pytest.raises(ValueError):
        rn.fetch_rugcheck("not a mint/../x", "report")


def test_the_export_compares_outcomes_with_rugcheck_at_call_time(rboard, tmp_path):
    import importlib.util
    import pathlib
    r, clock, fake, _ = rboard
    spec = importlib.util.spec_from_file_location("exp", pathlib.Path(__file__).parents[1] / "scripts" / "runner_strong_export.py")
    exp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exp)
    for m in ("WIN", "DEAD"):
        r.store.add_listing({"mint": m, "symbol": m, "price": 1.0, "fdv": 100_000, "score": 60, "kols": []}, T0, "volume")
        r.store.add_rugcheck(m, "listing", T0, T0)
        st = r.store.add_strong({"mint": m, "symbol": m, "price": 1.0, "fdv": 100_000, "score": 85, "kols": [], "parts": {}}, T0)
        r.store.add_rugcheck(m, "strong", st["id"], T0)
    r.store.add_listing({"mint": "NONE", "symbol": "N", "price": 1.0, "fdv": 100_000, "score": 60, "kols": []}, T0, "volume")
    r.rug_pass(T0 + 3)
    r.store.see_price("WIN", 6.0, 1_200_000, T0 + 600)
    r.store.see_price("DEAD", 0.4, 40_000, T0 + 600)
    db = str(tmp_path / "runners.sqlite")
    rs = {x["symbol"]: x for x in exp.rows(db, now=T0 + 900)}
    assert rs["WIN"]["rc_score_norm"] == 24 and rs["WIN"]["rc_delay_s"] == 3 and "Low Liquidity (danger)" in rs["WIN"]["rc_risks"]
    assert rs["DEAD"]["lost"] == 1 and rs["DEAD"]["rc_top10_pct"] == 100.0
    text = exp.summary(list(rs.values()))
    assert "RugCheck at call time" in text and "rc_score_norm" in text and "Low Liquidity" in text and "lost" in text
    ls = {x["symbol"]: x for x in exp.listing_rows(db)}
    assert ls["N"]["rc_missing"] == "not logged" and ls["WIN"]["rc_insiders"] == 7
    lt = exp.listing_summary(list(ls.values()))
    assert "1 runners" in lt and "1 lost" in lt and "Mutable metadata" in lt
    assert exp.main(["x", "--listings", db, str(tmp_path / "l.csv")]) == 0 and (tmp_path / "l.csv").read_text().count("\n") == 4


def test_a_runner_keeps_its_peak_followed_until_its_window_ends(board):
    """Owner, 2026-12-12 (CALYPSO froze at $1.07M when it became a runner): a runner stays a runner, but its peak keeps
    rising for the rest of its 24 h; a drop under half afterwards changes nothing; after the window nothing moves."""
    r, clock = board
    r.store.add_listing({"mint": "CAL", "symbol": "CAL", "price": 1.0, "fdv": 200_000, "score": 60, "kols": []}, T0, "volume")
    r.store.add_strong({"mint": "CAL", "symbol": "CAL", "price": 1.0, "fdv": 200_000, "score": 85, "kols": [], "parts": {}}, T0)
    r.store.add_listing({"mint": "DUD", "symbol": "D", "price": 1.0, "fdv": 100_000, "score": 60, "kols": []}, T0, "volume")
    r.store.see_price("DUD", 0.4, 40_000, T0 + 60)                    # lost: never followed again
    r.store.see_price("CAL", 5.5, 1_100_000, T0 + 600)               # a runner at 5.5x / $1.1M
    assert r.store.listing("CAL")["runner"] == 1 and r.store.strong_since(0)[0]["runner"] == 1
    assert {x["mint"] for x in r.store.open_listings(T0 + 700)} == {"CAL"}
    assert [x["mint"] for x in r.store.open_strong(T0 + 700)] == ["CAL"] and r.store.open_strong() == []
    r.store.see_price("CAL", 20.0, 4_000_000, T0 + 3600)             # keeps running: peak follows
    r.store.see_price("CAL", 0.3, 60_000, T0 + 7200)                 # dumps: still a runner, not lost
    li, st = r.store.listing("CAL"), r.store.strong_since(0)[0]
    for row in (li, st):
        assert row["runner"] == 1 and row["peak_price"] == 20.0 and row["peak_fdv"] == 4_000_000 and row["peak_ts"] == T0 + 3600
        assert not row["lost_ts"]
    r.store.see_price("DUD", 50.0, 5_000_000, T0 + 7200)
    assert r.store.listing("DUD")["peak_price"] == 1.0
    r.store.see_price("CAL", 99.0, 9_900_000, T0 + 25 * 3600)        # past the window: frozen
    assert r.store.listing("CAL")["peak_price"] == 20.0 and r.store.strong_since(0)[0]["peak_price"] == 20.0
    assert r.store.open_listings(T0 + 25 * 3600) == [] and r.store.open_strong(T0 + 25 * 3600) == []
    assert next(x for x in r._listings(T0 + 7200) if x["mint"] == "CAL")["peak_x"] == 20.0
    # outcome checks (DexScreener) include the open runner
    r.market.prices = {"CAL": {"price": 30.0, "fdv": 6_000_000}}
    clock["t"] = T0 + 2 * 3600
    r._last_outcomes = 0
    r._outcomes(T0 + 2 * 3600, set())
    assert ["CAL"] in r.market.calls["tokens"] and r.store.listing("CAL")["peak_price"] == 30.0


def test_a_drained_pool_is_lost_and_its_dust_prices_never_make_a_runner(board):
    """2026-12-14: rugged copycats (WEIGHTS 5yYf…, BROK Jk4i…) had their pools emptied; the last dust trades printed
    $575B market caps and were counted as 10,000x runners. Thin or suspicious prices never raise a peak; a pool under
    DRAINED_LIQ is decided at once as lost; a runner made before a drain stays a runner."""
    r, clock = board
    for m in ("RUG", "THIN", "SUS", "REAL", "NOLIQ"):
        r.store.add_listing({"mint": m, "symbol": m, "price": 1.0, "fdv": 50_000, "score": 60, "kols": []}, T0, "volume")
    r.store.add_strong({"mint": "RUG", "symbol": "RUG", "price": 1.0, "fdv": 50_000, "score": 85, "kols": [], "parts": {}}, T0)
    r.store.see_price("RUG", 14_000.0, 575_800_000_000, T0 + 600, liq=0.0)        # drained: lost, no peak
    r.store.see_price("THIN", 9_000.0, 450_000_000, T0 + 600, liq=2_500)          # thin: ignored, still open
    r.store.see_price("SUS", 9_000.0, 450_000_000, T0 + 600, liq=90_000, sus=True)
    r.store.see_price("REAL", 6.0, 1_200_000, T0 + 600, liq=80_000)               # a real runner
    r.store.see_price("REAL", 0.01, 2_000_000_000, T0 + 900, liq=0.0)            # rugged later: stays a runner
    r.store.see_price("NOLIQ", 6.0, 1_200_000, T0 + 600)                          # liquidity unknown: counts as before
    li = {m: r.store.listing(m) for m in ("RUG", "THIN", "SUS", "REAL", "NOLIQ")}
    assert li["RUG"]["runner"] == 0 and li["RUG"]["drained_ts"] == T0 + 600 and li["RUG"]["lost_ts"] == T0 + 600
    assert li["RUG"]["peak_price"] == 1.0
    st = r.store.strong_since(0)[0]
    assert st["runner"] == 0 and st["drained_ts"] == T0 + 600 and st["peak_fdv"] == 50_000
    for m in ("THIN", "SUS"):
        assert li[m]["runner"] is None and li[m]["peak_price"] == 1.0 and li[m]["peak_fdv"] == 50_000
    assert li["REAL"]["runner"] == 1 and li["REAL"]["peak_price"] == 6.0 and li["REAL"]["peak_fdv"] == 1_200_000
    assert not li["REAL"]["drained_ts"] and not li["REAL"]["lost_ts"]
    assert li["NOLIQ"]["runner"] == 1
    # the board passes each row's pool liquidity and Jupiter flag along
    seen = []
    r.store.see_price = lambda *a, **k: seen.append(a)
    r.market.rows = [runner_row(R["RUN"], vol_m5=500_000, vol_h1=600_000, fdv=400_000, now=T0, symbol="RUN")]
    r.store.add_listing({"mint": R["RUN"], "symbol": "RUN", "price": 1.0, "fdv": 50_000, "score": 60, "kols": []}, T0, "volume")
    r.scan()
    assert any(a[0] == R["RUN"] and len(a) == 6 and a[4] == r.market.rows[0].get("liq") for a in seen)


# --- red-flag holders shadow log (README "Red-flag holders"): who was early at each call moment, the share of supply
# they held, flagged traders marked; never part of the score. The list here is a planted one ("Alpha" + a handle).

def _seed_holders(r, mint, now):
    """Alpha's two side wallets bought in (5% + 2% of a 1,000,000 supply); Delta's side wallet holds an old bag (a
    1-day-old token at its first check, no recent trade); Bravo's side wallet holds dust (under $200: never kept)."""
    who = {w: rn_w for w, rn_w in RUNNER_WALLETS.items()}
    r.store.save_holdings(mint, {R["KOL_A_SIDE1"]: (50_000, who[R["KOL_A_SIDE1"]]),
                                 R["KOL_A_SIDE2"]: (20_000, who[R["KOL_A_SIDE2"]]),
                                 R["KOL_D_SIDE"]: (90_000, who[R["KOL_D_SIDE"]]),
                                 R["KOL_B_SIDE"]: (100, who[R["KOL_B_SIDE"]])},
                          True, 1, 40, 10 ** 6, now - 120, created=now - 2 * 86400, fdv=400_000,
                          recent={R["KOL_A_SIDE1"], R["KOL_A_SIDE2"]})


def test_red_flag_rows_are_saved_at_listing_and_80_plus_without_touching_the_score(tmp_path, monkeypatch):
    run = R["RUN"]

    def make(name, flags):
        r = Runners(RunnerStore(tmp_path / f"{name}.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                    clock=lambda: T0, log=lambda m: None, red_flags=flags)
        r.market.rows = [runner_row(run, vol_m5=500_000, vol_h1=600_000, fdv=400_000, now=T0, symbol="RUN")]
        _seed_holders(r, run, T0)
        for k in ("KOL_A", "KOL_B", "KOL_C"):
            buy(r, R[k], run, 2.0, T0 - 300)
        buy(r, R["KOL_D"], run, 5.0, T0 - 7 * 3600)          # over 6 h before the call: not early
        return r
    r = make("flags", lambda: {"alpha", "somebodyelse"})
    d = r.scan()
    rows = {x["moment"]: x for x in r.store.redflag_rows()}
    assert set(rows) == {"listing", "strong"}
    assert rows["listing"]["ref"] == r.store.listing(run)["first_ts"] and rows["strong"]["ref"] == r.store.strong_since(0)[0]["id"]
    for x in rows.values():
        assert x["call_ts"] == T0 and x["flags_n"] == 2 and x["supply"] == 10 ** 6 and x["checked_ts"] == T0 - 120
        assert x["flagged_n"] == 1 and json.loads(x["flagged"]) == ["Alpha"]
        assert x["flagged_share"] == pytest.approx(7.0)            # both side wallets, 70,000 of 1,000,000
        assert x["other_n"] == 2 and x["other_share"] == 0           # Bravo + Charlie bought; old bag, dust, late buy out
        tr = {t["trader"]: t for t in json.loads(x["traders"])}
        assert set(tr) == {"kol_a", "kol_b", "kol_c"}
        assert tr["kol_a"]["flagged"] and tr["kol_a"]["wallets"] == 3 and tr["kol_a"]["side_wallets"] == 2
        assert tr["kol_a"]["buy_sol"] == 2.0 and not tr["kol_b"]["flagged"]
    assert d["live"]["red_flag_rows"] == 2
    # the score is the same with no list and with the shadow log switched off
    plain = make("plain", None)
    assert plain.scan()["hot"][0]["score"] == d["hot"][0]["score"]
    assert {x["flagged_n"] for x in plain.store.redflag_rows()} == {0}
    monkeypatch.setattr(rn, "RED_FLAGS_ON", False)
    off = make("off", lambda: {"alpha"})
    assert off.scan()["hot"][0]["score"] == d["hot"][0]["score"] and off.store.redflag_rows() == []
    # a broken list never stops the board
    monkeypatch.setattr(rn, "RED_FLAGS_ON", True)
    bad = make("bad", lambda: 1 / 0)
    assert bad.scan()["hot"] and "red_flags" in bad.errors and bad.store.redflag_rows() == []


def test_the_red_flag_list_matches_names_handles_and_keys_and_is_reread_on_change(tmp_path):
    f = tmp_path / "red_flags.local.txt"
    f.write_text("# trusted trader's list\n@Some_Trader\nGolfy   # name\n\nkol_b\n")
    rf = rn.RedFlagFile(f)
    assert rf() == {"sometrader", "golfy", "kolb"}
    assert rn.is_flagged("some_trader", None, rf()) and rn.is_flagged("x", "Golfy", rf())
    assert rn.is_flagged("kol_b", "Bravo", rf()) and not rn.is_flagged("kol_a", "Alpha", rf())
    assert not rn.is_flagged("", None, rf()) and not rn.is_flagged("some", "Some", rf())   # exact, not a prefix
    f.write_text("alpha\nlonger list now\n")
    assert rf() == {"alpha", "longerlistnow"}
    f.unlink()
    assert rf() == set() and rn.RedFlagFile(tmp_path / "none.txt")() == set()


def test_exit_record_counts_outcomes_and_sell_speed_per_trader():
    L = rn.KOL_LOOKBACK_S
    lis = [{"mint": "A", "first_ts": T0, "first_price": 1.0, "peak_price": 6.0, "runner": 1, "lost_ts": None},
           {"mint": "B", "first_ts": T0, "first_price": 1.0, "peak_price": 1.5, "runner": 0, "lost_ts": T0 + 900},
           {"mint": "C", "first_ts": T0, "first_price": 1.0, "peak_price": 2.5, "runner": 0, "lost_ts": None},
           {"mint": "D", "first_ts": T0, "first_price": 1.0, "peak_price": 1.2, "runner": 0, "lost_ts": None},
           {"mint": "OPEN", "first_ts": T0, "first_price": 1.0, "peak_price": 9.0, "runner": None, "lost_ts": None}]

    def t(mint, trader, side, ts):
        return {"mint": mint, "trader": trader, "name": trader.title(), "side": side, "ts": ts, "sol": 1.0, "wallet": "w"}
    trades = {"A": [t("A", "dumpy", "buy", T0 - 600), t("A", "dumpy", "sell", T0 - 300), t("A", "steady", "buy", T0 - 600)],
              "B": [t("B", "dumpy", "buy", T0 - 60), t("B", "dumpy", "sell", T0 + 600)],
              "C": [t("C", "late", "buy", T0 + 2 * 3600)],                 # after RECORD_EARLY_S: not early
              "D": [t("D", "dumpy", "buy", T0 - L - 60)],                  # over 6 h before: not early
              "OPEN": [t("OPEN", "steady", "buy", T0 - 60)]}               # undecided: left out
    hold = {"C": [{"mint": "C", "trader": "dumpy", "name": "Dumpy", "wallet": "s", "role": "side", "baseline": 0,
                   "first_seen": T0 - 1800, "sold_ts": T0 + 3 * 3600, "amount": 0, "peak": 10}],
            "D": [{"mint": "D", "trader": "steady", "name": "Steady", "wallet": "s2", "role": "side", "baseline": 1,
                   "first_seen": T0 - 1800, "sold_ts": T0 + 60, "amount": 0, "peak": 10}]}   # an old bag: never counts
    rec = rn.exit_record(lis, trades, hold, flags={"dumpy"})
    assert set(rec) == {"dumpy", "steady"}
    d, s = rec["dumpy"], rec["steady"]
    assert d["flagged"] and not s["flagged"]
    assert (d["tokens"], d["runners"], d["two_x"], d["under_2x"], d["lost"]) == (3, 1, 2, 0, 1)
    assert d["sold"] == 3 and d["quick_exits"] == 2 and d["median_hold_min"] == 11.0   # 5, 11, 210 min
    assert (s["tokens"], s["runners"], s["sold"], s["median_hold_min"]) == (1, 1, 0, None)


def test_the_export_compares_flagged_other_kols_and_no_kol(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "rse", Path(__file__).resolve().parents[1] / "scripts" / "runner_strong_export.py")
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    run, vol = R["RUN"], R["VOLONLY"]
    r = Runners(RunnerStore(tmp_path / "runners.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                clock=lambda: T0, log=lambda m: None, red_flags=lambda: {"alpha"})
    r.market.rows = [runner_row(run, vol_m5=500_000, vol_h1=600_000, fdv=400_000, now=T0, symbol="RUN"),
                     runner_row(vol, vol_m5=400_000, vol_h1=500_000, fdv=300_000, now=T0, symbol="VOL")]
    _seed_holders(r, run, T0)
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(r, R[k], run, 2.0, T0 - 300)
    r.scan()
    r.store.add_listing({"mint": "OLD", "symbol": "OLD", "price": 1.0, "fdv": 100_000, "score": 60, "kols": []},
                        T0 - 3 * 86400, "hot")                       # listed before the shadow log: rebuilt from trades
    r.store.add_trade("s1", R["KOL_B"], "OLD", "buy", 1.0, T0 - 3 * 86400 - 60, "kol_b", "Bravo")
    db = str(tmp_path / "runners.sqlite")
    ls = {x["symbol"]: x for x in ex.listing_rows(db, flags={"bravo"})}
    assert ls["RUN"]["rf_group"] == "flagged in" and ls["RUN"]["rf_flagged_share"] == pytest.approx(7.0)
    assert ls["RUN"]["rf_source"] == "call time" and ls["RUN"]["rf_flagged"] == "Alpha; Bravo"   # saved marks + --flags
    assert ls["OLD"]["rf_source"] == "rebuilt" and ls["OLD"]["rf_group"] == "flagged in"
    assert ls["OLD"]["rf_flagged_share"] is None                     # amounts at the call are unknown for rebuilt rows
    if "VOL" in ls:
        assert ls["VOL"]["rf_group"] == "no KOL"
    st = ex.rows(db, now=T0 + 60)
    assert st and st[0]["rf_group"] == "flagged in" and st[0]["rf_other_n"] == 2
    text = ex.listing_summary(list(ls.values()), ex.exit_rows(db, flags={"alpha"}))
    assert "Red-flag holders at call time" in text and "flagged in" in text and "Exit record" in text
    assert "supply share held by flagged traders" in ex.summary(st)


# --- beta for users (owner, 2026-12-14): only 80+ calls; no second call after a 2x; a $1M+ cap costs the mcap points

def _strong_board(r, mint, fdv=400_000, price=0.001):
    r.market.rows = [runner_row(mint, vol_m5=500_000, vol_h1=600_000, fdv=fdv, now=r.clock(), price=price, symbol="RUN")]
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(r, R[k], mint, 2.0, int(r.clock()) - 300)


def test_a_token_whose_80_plus_call_reached_2x_is_not_called_again_within_48_h(board):
    r, clock = board
    run = R["RUN"]
    _strong_board(r, run)
    r.scan()
    (st,) = r.store.strong_since(0)
    r.store.see_price(run, 0.0025, 1_000_000, T0 + 600)            # 2.5x
    clock["t"] = T0 + 25 * 3600                                    # its 24 h are over; it scores 80+ again
    _strong_board(r, run, fdv=450_000, price=0.0026)
    d = r.scan()
    assert len(r.store.strong_since(0)) == 1                       # no second call
    row = next(x for x in d["hot"] if x["mint"] == run)
    assert row["score"] >= rn.STRONG_SCORE and "second_wave" in row["flags"]
    assert all(c["ts"] == T0 for c in r.public_board()["calls"])
    clock["t"] = T0 + 49 * 3600                                    # 48 h later it can be called again
    _strong_board(r, run, fdv=450_000, price=0.0026)
    r.scan()
    assert len(r.store.strong_since(0)) == 2


def test_a_call_that_never_reached_2x_can_be_called_again_a_day_later(board):
    r, clock = board
    run = R["RUN"]
    _strong_board(r, run)
    r.scan()
    clock["t"] = T0 + 25 * 3600
    _strong_board(r, run)
    r.scan()
    assert len(r.store.strong_since(0)) == 2


def test_users_see_only_80_plus_calls_with_outcomes_and_a_track_record(board):
    r, clock = board
    run = R["RUN"]
    _strong_board(r, run)
    r.market.rows.append(runner_row(R["VOLONLY"], vol_m5=150_000, vol_h1=300_000, fdv=300_000, now=T0, symbol="VOL"))
    d = r.scan()
    assert any(x["mint"] == R["VOLONLY"] for x in d["volume_only"])   # on the admin board, under 80
    p = r.public_board()
    assert [c["mint"] for c in p["calls"]] == [run]
    (c,) = p["calls"]
    assert c["open"] and c["result"] is None and not c["hot"] and c["x_now"] == 1.0 and set(c["kols"]) == {"Alpha", "Bravo", "Charlie"}
    assert not {"parts", "score", "hidden", "wallets"} & set(c)       # no wallet details, no score parts
    assert p["record"] == {"two_x": 0, "decided": 0, "runners": 0, "since": T0}
    assert p["watching"]["tokens"] >= 2 and p["watching"]["wallets"] == len(RUNNER_WALLETS)   # the empty state's counts
    # off the board: the last price seen (DexScreener check) still drives it; no stamp while it is live
    r.market.rows = []
    clock["t"] = T0 + 1200
    r.store.see_price(run, 0.00065, 260_000, T0 + 1200)
    c = r.public_board()["calls"][0]
    assert c["open"] and c["result"] is None and c["x_now"] == 0.65 and c["fdv_now"] == 260_000
    r.store.see_price(run, 0.00045, 180_000, T0 + 1500)              # under half: closed, Lost (-55%)
    clock["t"] = T0 + 1500
    p = r.public_board()
    assert p["calls"][0]["result"] == "lost" and p["calls"][0]["pct"] == -55 and not p["calls"][0]["open"]
    assert p["record"]["decided"] == 1 and p["record"]["two_x"] == 0


def test_closed_leads_are_solved_or_lost_and_live_ones_heating_up_are_hot(board):
    r, clock = board
    run = R["RUN"]
    r.market.rows = [runner_row(run, vol_m5=400_000, vol_h1=480_000, fdv=400_000, now=T0, price=0.001, symbol="RUN")]
    for k in ("KOL_A", "KOL_B"):                                   # a lead at ~80
        buy(r, R[k], run, 2.0, T0 - 300)
    r.scan()
    (st,) = r.store.strong_since(0)
    assert not r.public_board()["calls"][0]["hot"] and st["hot_ts"] is None
    # heating up: more KOLs and volume push the live score 2+ points over its score at the lead, to 83+
    clock["t"] = T0 + 120
    r.market.rows = [runner_row(run, vol_m5=900_000, vol_h1=900_000, fdv=420_000, now=T0, price=0.0012, symbol="RUN")]
    for k in ("KOL_C", "KOL_D"):
        buy(r, R[k], run, 3.0, T0 + 100)
    d = r.scan()
    row = next(x for x in d["hot"] if x["mint"] == run)
    want = rn.is_hot(row["score"], st["first_score"])
    assert want, (row["score"], st["first_score"])   # the planted heat-up must reach Hot
    c = r.public_board()["calls"][0]
    assert c["hot"] is want
    if want:
        st = r.store.strong_since(0)[0]
        assert st["hot_ts"] == T0 + 120 and st["hot_price"] == 0.0012
    assert rn.is_hot(85, 80) and not rn.is_hot(84, 83) and not rn.is_hot(82, 79) and not rn.is_hot(None, 80)
    # 2.5x, then its day ends: Solved (+150%)
    r.store.see_price(run, 0.0025, 1_000_000, T0 + 600)
    r.market.rows = []
    clock["t"] = T0 + 25 * 3600
    r.store.see_price(run, 0.0009, 360_000, T0 + 25 * 3600)
    c = r.public_board()["calls"][0]
    assert not c["open"] and not c["hot"] and c["result"] == "solved" and c["pct"] == 150
    # a lead that never hit 2x and closed up 20%: "lost" with pct +20 (the page says "No 2x (+20%)")
    r.store.add_strong({"mint": "UP", "symbol": "UP", "price": 1.0, "fdv": 100_000, "score": 81, "kols": [], "parts": {}}, T0)
    r.store.see_price("UP", 1.2, 120_000, T0 + 25 * 3600)
    c = next(x for x in r.public_board()["calls"] if x["mint"] == "UP")
    assert c["result"] == "lost" and c["pct"] == 20


def test_a_lead_closes_when_the_buying_stops_under_water_but_not_while_it_holds(board):
    """Owner, 2026-12-14: close on volume + price. Quiet (5 m volume under 20% of the lead's) AND under the lead price
    for 30 min = closed; quiet but holding above the lead price stays open (BROK ran 4x after ~2 h like that); off
    the board an hour with the last price under water = closed."""
    r, clock = board
    run = R["RUN"]
    _strong_board(r, run)                                            # the lead: $500k 5 m volume
    r.scan()
    (st,) = r.store.strong_since(0)
    assert st["lead_vol"] == 500_000 and st["closed_ts"] is None

    def at(t, vol, price):
        clock["t"] = t
        r.market.rows = [runner_row(run, vol_m5=vol, vol_h1=vol * 12, fdv=400_000 * price / 0.001, now=T0, price=price,
                                    symbol="RUN")]
        r.scan()
        return r.store.strong_since(0)[0]
    # quiet but holding above the lead price: stays open
    for k in range(0, 45 * 60, 300):
        st = at(T0 + 300 + k, 40_000, 0.0013)
    assert st["closed_ts"] is None and st["quiet_since"] is None and r.public_board()["calls"][0]["open"]
    # volume back, then quiet AND under water: closes after 30 min, at its price then
    st = at(T0 + 3600, 300_000, 0.0009)
    assert st["quiet_since"] is None
    st = at(T0 + 3900, 50_000, 0.0008)
    assert st["quiet_since"] == T0 + 3900 and st["closed_ts"] is None
    st = at(T0 + 3900 + 1700, 50_000, 0.0008)
    assert st["closed_ts"] is None
    st = at(T0 + 3900 + 1800, 50_000, 0.0008)
    assert st["closed_ts"] == T0 + 5700
    c = r.public_board()["calls"][0]
    assert not c["open"] and c["result"] == "lost" and c["pct"] == -20
    st = at(T0 + 6000, 50_000, 0.0006)                              # later moves don't change its closing price
    assert st["last_price"] == 0.0008 and r.public_board()["calls"][0]["pct"] == -20


def test_a_lead_that_drifts_off_the_board_under_water_closes_after_an_hour(board):
    r, clock = board
    run = R["RUN"]
    _strong_board(r, run)
    r.scan()
    r.market.rows = [runner_row(R["VOLONLY"], vol_m5=150_000, vol_h1=300_000, fdv=300_000, now=T0, symbol="VOL")]   # RUN is gone from the board
    r.store.see_price(run, 0.0007, 280_000, T0 + 600)                # outcome check: under water
    for t in (T0 + 1800, T0 + 3500):
        clock["t"] = t
        r.scan()
    assert r.store.strong_since(0)[0]["closed_ts"] is None
    clock["t"] = T0 + 3700
    r.scan()
    st = r.store.strong_since(0)[0]
    assert st["closed_ts"] == T0 + 3700 and r.public_board()["calls"][0]["result"] == "lost"


def test_a_lead_off_the_board_but_above_its_price_stays_open(board):
    r, clock = board
    run = R["RUN"]
    _strong_board(r, run)
    r.scan()
    r.market.rows = [runner_row(R["VOLONLY"], vol_m5=150_000, vol_h1=300_000, fdv=300_000, now=T0, symbol="VOL")]
    r.store.see_price(run, 0.0015, 600_000, T0 + 600)
    clock["t"] = T0 + 3 * 3600
    r.scan()
    assert r.store.strong_since(0)[0]["closed_ts"] is None and r.public_board()["calls"][0]["open"]


# --- Sherlock 3x posts (README "Sherlock 3x posts"): one X draft per lead, the first time its peak reaches 3x

def test_a_lead_at_3x_is_handed_on_once(board, tmp_path):
    r, clock = board
    got = []
    r.on_three_x = got.append
    for m in ("TRIPLE", "NEAR", "SUS"):
        r.store.add_strong({"mint": m, "symbol": m, "price": 1.0, "fdv": 100_000, "score": 85,
                            "kols": [{"trader": "a"}, {"trader": "b"}], "parts": {}}, T0)
    r.store.see_price("TRIPLE", 2.9, 290_000, T0 + 60)
    r.store.see_price("NEAR", 2.99, 299_000, T0 + 60)              # under 3x: nothing
    r.store.see_price("SUS", 9.0, 900_000, T0 + 60, sus=True)       # isSus / drained prices never raise a peak
    r._three_x(T0 + 60)
    assert got == []
    r.store.see_price("TRIPLE", 3.1, 310_000, T0 + 120)
    r._three_x(T0 + 120)
    assert [g["mint"] for g in got] == ["TRIPLE"] and got[0]["x3_ts"] == T0 + 120
    r.store.see_price("TRIPLE", 5.0, 500_000, T0 + 180)             # higher still: not again
    r._three_x(T0 + 180)
    assert len(got) == 1
    # a hook that fails doesn't stop the board, and the lead isn't retried
    r.on_three_x = lambda st: 1 / 0
    r.store.see_price("NEAR", 3.0, 300_000, T0 + 240)
    r._three_x(T0 + 240)
    assert r.store.claim_three_x(T0 + 300) == []


def test_leads_already_at_3x_before_the_column_are_not_sent(tmp_path):
    p = tmp_path / "old.sqlite"
    s = RunnerStore(p)
    s.add_strong({"mint": "OLD", "symbol": "OLD", "price": 1.0, "fdv": 100_000, "score": 85, "kols": [], "parts": {}}, T0)
    s.see_price("OLD", 4.0, 400_000, T0 + 60)
    with s._db:
        s._db.execute("ALTER TABLE strong DROP COLUMN x3_ts")      # as on the server before this change
    s2 = RunnerStore(p)
    assert s2.claim_three_x(T0 + 120) == []


def test_the_3x_post_passes_the_checker_and_the_card_draws():
    from undertherug import leadpost, sharecard
    from undertherug.xdrafts import tweet_len
    st = {"id": 1, "mint": "M" * 44, "symbol": "CALYPSO", "first_ts": T0, "first_price": 1.0, "peak_price": 3.27,
          "first_fdv": 172_602, "peak_fdv": 564_000, "kols": json.dumps(["Some Trader", "x"] * 3)}
    f = leadpost.facts(st)
    assert f["lead_mcap"] == "$173k" and f["peak_mcap"] == "$564k" and f["x"] == "3.2x" and f["kols"] == 6
    d = leadpost.draft(f)
    t = d["tweets"][0]
    assert d["errors"] == [] and "$CALYPSO became a Sherlock lead" in t and "6 KOL wallets in" in t
    assert "https://undertherug.io/?src=x" in t and t.endswith("Not financial advice.")
    assert "Some Trader" not in t and "M" * 44 not in t and " call" not in t.lower()
    long = leadpost.draft(leadpost.facts(dict(st, symbol="AVERYLONGTOKENNAMEHERE", kols="[]")))
    assert long["errors"] == [] and tweet_len(long["tweets"][0]) <= 280
    assert leadpost.draft(leadpost.facts(dict(st, symbol="PUMP")))["errors"]   # banned word in the symbol: by hand
    if sharecard.available():
        from PIL import Image
        import io
        png = leadpost.draw(f, None)
        assert Image.open(io.BytesIO(png)).size == (1600, 900)


# --- bundle shadow log (README "Bundle %")

def bsw(slot, wallet, mint, side, tokens, n=[0]):
    """One oldest-first Solscan swap row in `slot` (raw token amount `tokens`, paid in wSOL)."""
    n[0] += 1
    leg = (mint, 6, str(tokens))
    pay = (WSOL, 9, "1000000000")
    a, b = (pay, leg) if side == "buy" else (leg, pay)
    return {"activity_type": "ACTIVITY_TOKEN_SWAP", "block_id": slot, "block_time": 1_000 + slot, "trans_id": f"bt{n[0]}",
            "from_address": wallet, "routers": {"token1": a[0], "token1_decimals": a[1], "amount1": a[2],
                                                "token2": b[0], "token2_decimals": b[1], "amount2": b[2]}}


class FakeFirstSwaps:
    def __init__(self):
        self.rows: dict[str, list[dict]] = {}
        self.calls: list[tuple[str, int]] = []
        self.fail = False

    def __call__(self, mint, page, page_size):
        self.calls.append((mint, page))
        if self.fail:
            raise RuntimeError("Solscan HTTP 503")
        rows = sorted(self.rows.get(mint, []), key=lambda r: r["block_id"])
        return rows[(page - 1) * page_size: page * page_size]


class FakeBalances:
    def __init__(self):
        self.held: dict[str, dict[str, int]] = {}
        self.calls: list[tuple[str, list]] = []

    def __call__(self, mint, owners):
        self.calls.append((mint, list(owners)))
        h = self.held.get(mint, {})
        return {"owners": {o: h.get(o, 0) for o in owners}, "supply": 1_000_000}


@pytest.fixture
def bboard(tmp_path):
    clock = {"t": T0}
    fs, fb = FakeFirstSwaps(), FakeBalances()
    r = Runners(RunnerStore(tmp_path / "runners.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                clock=lambda: clock["t"], log=lambda m: None, first_swaps=fs, balances=fb)
    return r, clock, fs, fb


def test_launch_bundle_takes_the_first_buy_slot_and_the_next_two():
    m = R["RUN"]
    rows = [bsw(100, "SELLER111111111111111111111111111111111111", m, "sell", 50),   # a sell first: not the launch
            bsw(101, R["NOBODY"], m, "buy", 200), bsw(101, R["KOL_A"], m, "buy", 100), bsw(101, R["KOL_A"], m, "buy", 50),
            bsw(102, R["KOL_B"], m, "buy", 70), bsw(103, R["KOL_C"], m, "buy", 30),
            bsw(104, R["KOL_A_SIDE1"], m, "buy", 999),                              # 3 slots after: outside
            bsw(101, R["KOL_A_SIDE2"], USDC_MINT, "buy", 5)]                        # another token: ignored
    b = rn.launch_bundle(rows, m)
    assert b["launch_slot"] == 101 and b["launch_ts"] == 1_101
    assert b["wallets"] == {R["NOBODY"]: {"slot": 0, "bought": 200}, R["KOL_A"]: {"slot": 0, "bought": 150},
                            R["KOL_B"]: {"slot": 1, "bought": 70}, R["KOL_C"]: {"slot": 2, "bought": 30}}
    s = rn.bundle_summary(b["wallets"], {R["NOBODY"]: 100, R["KOL_A"]: 0, R["KOL_B"]: 20}, 1_000)
    assert (s["n1"], s["n3"]) == (2, 4)
    assert s["held1_pct"] == 10.0 and s["held3_pct"] == 12.0 and s["bought1_pct"] == 35.0 and s["bought3_pct"] == 45.0
    assert s["unknown_n"] == 1                                    # KOL_C's balance unknown: not counted as held
    assert rn.launch_bundle([], m)["launch_slot"] is None and rn.bundle_summary({}, {}, None)["held3_pct"] is None


def test_bundle_is_logged_at_listing_and_at_80_plus_without_touching_the_score(bboard, tmp_path):
    r, clock, fs, fb = bboard
    run = R["RUN"]
    r.market.rows = [runner_row(run, vol_m5=500_000, vol_h1=600_000, fdv=400_000, now=T0, symbol="RUN")]
    fs.rows[run] = [bsw(500, R["NOBODY"], run, "buy", 90_000), bsw(500, R["KOL_A_SIDE1"], run, "buy", 60_000),
                    bsw(501, R["KOL_A_SIDE2"], run, "buy", 40_000), bsw(520, R["STRANGER_HOLDER"], run, "buy", 1)]
    fb.held[run] = {R["NOBODY"]: 80_000, R["KOL_A_SIDE2"]: 30_000}
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(r, R[k], run, 2.0, T0 - 300)
    d = r.scan()
    assert fs.calls == [] and fb.calls == []                      # never read inside the pass
    assert {(p["moment"], p["call_ts"]) for p in r.store.bundle_pending()} == {("listing", T0), ("strong", T0)}
    plain = Runners(RunnerStore(tmp_path / "plain.sqlite"), FakeMarket(T0), wallets=lambda: RUNNER_WALLETS,
                    clock=lambda: T0, log=lambda m: None)
    plain.market.rows = r.market.rows
    for k in ("KOL_A", "KOL_B", "KOL_C"):
        buy(plain, R[k], run, 2.0, T0 - 300)
    assert plain.scan()["hot"][0]["score"] == d["hot"][0]["score"]
    assert plain.store.bundle_pending() == []                     # no sources: nothing queued
    clock["t"] = T0 + 5
    assert r.bundle_pass() == 2
    assert fs.calls == [(run, 1)]                                 # the launch wallets are read once per mint
    assert len(fb.calls) == 2 and fb.calls[0][1][:2] == [R["NOBODY"], R["KOL_A_SIDE1"]]   # launch block first
    rows = {x["moment"]: x for x in r.store.bundle_rows()}
    assert rows["strong"]["ref"] == r.store.strong_since(0)[0]["id"]
    for x in rows.values():
        assert x["launch_slot"] == 500 and x["n1"] == 2 and x["n3"] == 3 and x["cut"] == 0 and x["supply"] == 1_000_000
        assert x["held1_pct"] == 8.0 and x["held3_pct"] == 11.0 and x["bought1_pct"] == 15.0 and x["bought3_pct"] == 19.0
        assert json.loads(x["wallets"])[R["KOL_A_SIDE1"]] == {"slot": 0, "bought": 60_000, "held": 0}
    assert "bundle" not in r.errors
    clock["t"] = T0 + 60
    live = r.scan()["live"]
    assert live["bundle_saved_today"] == 2 and live["bundle_calls_today"] == 1 and live["bundle_wallets_today"] == 6
    assert r.store.bundle_pending() == []


def test_bundle_reads_page_on_capped_and_fail_open(bboard, monkeypatch):
    r, clock, fs, fb = bboard
    monkeypatch.setattr(rn, "BUNDLE_PAGE", 2)
    m = "M" + "1" * 43
    fs.rows[m] = [bsw(10, R["KOL_A"], m, "buy", 5), bsw(10, R["KOL_B"], m, "buy", 5),
                  bsw(11, R["KOL_C"], m, "buy", 5), bsw(11, R["NOBODY"], m, "buy", 5)]   # 2 full pages, window open
    r.store.add_bundle(m, "listing", T0, T0)
    assert r.bundle_pass(T0 + 1) == 1
    x = r.store.bundle_rows()[0]
    assert fs.calls == [(m, 1), (m, 2)] and x["cut"] == 1 and x["n3"] == 4   # window may go on past the read: cut
    # Solscan down: tried twice, then given up; a late row is never read
    fs.fail = True
    r.store.add_bundle("M2" + "1" * 42, "listing", T0, T0)
    r.bundle_pass(T0 + 2)
    assert r.errors["bundle"].startswith("Solscan HTTP 503") and r.store.bundle_pending()[0]["tries"] == 1
    r.bundle_pass(T0 + 3)
    assert r.store.bundle_pending() == [] and [x["error"] for x in r.store.bundle_rows() if x["fetched_ts"] is None]
    r.store.add_bundle("M3" + "1" * 42, "strong", 7, T0)
    n = len(fs.calls)
    r.bundle_pass(T0 + rn.BUNDLE_MAX_DELAY_S + 1)
    assert len(fs.calls) == n and r.store.bundle_rows()[-1]["error"] == "late"
    # the daily Solscan cap: rows wait
    fs.fail = False
    monkeypatch.setattr(rn, "BUNDLE_DAILY_CALLS", r._bun_calls)
    r.store.add_bundle("M4" + "1" * 42, "listing", T0 + 10, T0 + 10)
    assert r.bundle_pass(T0 + 11) == 0 and r.errors["bundle"].startswith("daily cap")
    assert [p["mint"][:2] for p in r.store.bundle_pending()] == ["M4"]


def test_the_export_buckets_outcomes_by_bundle_share_at_call_time(bboard, tmp_path):
    import importlib.util
    import pathlib
    r, clock, fs, fb = bboard
    spec = importlib.util.spec_from_file_location("exp", pathlib.Path(__file__).parents[1] / "scripts" / "runner_strong_export.py")
    exp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exp)
    for m, held in (("WIN", 20_000), ("DEAD", 300_000)):
        fs.rows[m] = [bsw(9, R["NOBODY"], m, "buy", 400_000)]
        fb.held[m] = {R["NOBODY"]: held}
        r.store.add_listing({"mint": m, "symbol": m, "price": 1.0, "fdv": 100_000, "score": 60, "kols": []}, T0, "volume")
        r.store.add_bundle(m, "listing", T0, T0)
        st = r.store.add_strong({"mint": m, "symbol": m, "price": 1.0, "fdv": 100_000, "score": 85, "kols": [], "parts": {}}, T0)
        r.store.add_bundle(m, "strong", st["id"], T0)
    assert r.bundle_pass(T0 + 3) == 4 and len(fs.calls) == 2      # one Solscan read per mint
    r.store.see_price("WIN", 6.0, 1_200_000, T0 + 600)
    r.store.see_price("DEAD", 0.4, 40_000, T0 + 600)
    db = str(tmp_path / "runners.sqlite")
    rs = {x["symbol"]: x for x in exp.rows(db, now=T0 + 900)}
    assert rs["WIN"]["bn_held1_pct"] == 2.0 and rs["WIN"]["bn_bought1_pct"] == 40.0 and rs["DEAD"]["bn_held1_pct"] == 30.0
    text = exp.summary(list(rs.values()))
    assert "Launch bundle still holding" in text and "under 5%" in text and "over 10%" in text
    ls = exp.listing_summary(exp.listing_rows(db))
    assert "over 10%" in ls
