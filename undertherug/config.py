"""Typed config with defaults. Load overrides from a TOML file; secrets come from env."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path


@dataclass(frozen=True)
class CollectConfig:
    window_days: int = 90
    max_txs_per_wallet: int = 1000
    target_max_txs: int = 3000  # the target gets a deeper history than the wallets around it
    page_size: int = 100
    max_api_calls: int = 200
    cache_max_age_hours: float = 6   # cached history newer than this is reused with no API calls; older is topped up
    hub_max_age_days: float = 30
    result_max_age_hours: float = 24  # a finished report this recent is returned as is (`--refresh` to redo)     # a cached hub (past the degree cap) is reused this long without a top-up
    window_min_txs: int = 200      # always keep a wallet's newest N txs, however old (dormant wallets); then the window
    target_window_min_txs: int = 500  # the target keeps at least its newest N txs, then window_days applies
    fetch_workers: int = 6         # wallets fetched at the same time (Helius answers 3 parallel calls as fast as 1)
    # Busy target: detected from its first page (100 txs spanning < busy_first_page_days). Then the full
    # history is capped lower (mostly trades), and the deep + year scans start at once, side by side.
    busy_first_page_days: float = 3.0
    busy_target_max_txs: int = 1000
    busy_extra_calls: int = 50    # added to max_api_calls for a busy target (counterparties need profiling)
    deep_max_calls_with_year: int = 40  # the deep scan is what finds memecoin bag transfers; 15 lost 4 of 10 (Cooker)
    # Deep transfer scan (busy targets): when the target's full history stops at target_max_txs, page on
    # through transfers only (no swaps), keeping transfers worth >= deep_min_usd. See deep.py.
    deep_transfers: str = "busy"   # "busy" (only when target history hit the tx cap) | "always" | "never"
    deep_window_days: int = 365
    deep_max_calls: int = 40       # taken from max_api_calls
    deep_min_usd: float = 1000
    sol_usd: float = 0             # SOL price for the $ cut on SOL; 0 = unset (SOL kept above min_funding_sol)
    # Year scan (busy targets, needs SOLSCAN_API_KEY): Solscan lists the target's large SOL/wSOL/stablecoin
    # movements over year_window_days (fast, parallel pages); Helius parses those txs by signature so the
    # normal filters can drop the trades. Runs alongside the deep scan. See yearscan.py.
    year_scan: str = "busy"        # "busy" | "always" | "never"
    year_window_days: int = 365
    year_min_sol: float = 5.0      # SOL/wSOL legs at least this big (used when sol_usd is 0)
    year_parse_workers: int = 3    # concurrent Helius parse calls
    year_max_parse_calls: int = 120  # Helius parse calls (100 signatures each), taken from max_api_calls
    # A target that isn't busy but whose history stopped at window_days (an active trader, not a bot-speed one)
    # would otherwise never have its older large transfers looked at: run the year scan for it too, with its
    # own small allowance of Helius parse calls added to the budget.
    year_scan_window_cut: bool = True
    year_cut_parse_calls: int = 30
    # Recent scan (busy targets with Solscan): replaces the deep scan. Solscan lists every transfer leg over
    # recent_window_days in parallel; swaps, small moves and airdrop spam are dropped from the rows, the
    # rest is parsed by Helius. See recentscan.py.
    recent_scan: str = "busy"      # "busy" | "always" | "never" (never: use the Helius deep scan)
    recent_window_days: int = 30
    recent_max_solscan_calls: int = 400
    recent_max_parse_calls: int = 60
    deep_max_calls_with_recent: int = 20  # short Helius deep scan beside the recent scan: Solscan's index misses
                                          # some token transfers Helius sees (live: 7nBe, 2026-11-04); 0 = off
    year_pool_min_rows: int = 300  # counterparty with this many large legs in BOTH directions = trading pool: not parsed


@dataclass(frozen=True)
class GraphConfig:
    max_hops: int = 2
    max_nodes: int = 60
    max_counterparties_per_node: int = 25
    profile_leaves: bool = True


@dataclass(frozen=True)
class FilterConfig:
    dust_sol: float = 0.001
    dust_token_amount: float = 1e-5  # token transfers below this many units are dust (live: West, 118 wallets pinged 1e-06 of a pump token)
    min_funding_sol: float = 0.01
    degree_cap: int = 200
    rent_lamports: tuple[int, ...] = (890_880, 2_039_280)
    fresh_rank: int = 3


@dataclass(frozen=True)
class LinksConfig:
    max_direct_links: int = 200  # costs no API calls (only profile_direct_links are fetched)
    profile_direct_links: int = 10   # fetch history of top-N direct counterparties (degree cap, profile)
    light_profile_links: int = 50    # (was 150; no recall loss in replay) the rest get a quick profile: newest 100 txs, 1 call each (extra budget)
    light_service_min: int = 50      # quick profile: this many distinct non-trade counterparties in 100 txs =
                                     # exchange / payout-like wallet, dropped like a hub
    sweep_dest_fetch: int = 20       # fetch top-N target outbound destinations (sweeps + deposit addresses)
    max_sweep_members: int = 25
    sweep_share: float = 0.5         # >= this share of a wallet's outbound SOL to one address = sweep-like
    forward_to_hub_share: float = 0.5  # destination forwarding >= this share to a CEX = likely deposit address
    sink_max_out_share: float = 0.25   # a sweep destination must keep most of what it receives (unless a deposit address)
    deposit_forward_share: float = 0.8  # deposit address: forwards >= this share of its main inflow to one hub
    deposit_max_trades: int = 0  # a deposit address never trades; more trades than this => personal wallet
    deposit_collector_min_senders: int = 20  # ...or to a collector that gathers that asset from this many wallets
    dest_service_min_senders: int = 10  # a destination that this many OTHER wallets pay into is a service
                                        # (live: Gacha, 24 senders); a deposit address is one user's: few senders
    sweep_member_fetch: int = 8  # per destination: fetch top-N other senders to drop service/payout wallets
    value_mints: tuple[str, ...] = (
        "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
        "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
        "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB",   # USD1
        "So11111111111111111111111111111111111111112",   # wSOL
    )
    min_value_token_amount: float = 1.0  # smallest stablecoin transfer that counts (other senders into a deposit)
    relay_window_min: float = 30       # inflow -> matching outflow within this many minutes = relay episode
    relay_tolerance_pct: float = 0.01  # amounts match within max(pct, sol) (fees, rent)
    relay_tolerance_sol: float = 0.002


@dataclass(frozen=True)
class ScoringConfig:
    """Deterministic score (build-order step 3). Placeholder weights from the brief, tuned on validation
    cases. Each family is capped; independent families earn a bonus; a family whose txs are all already
    counted by another family is the same fact and earns only `dependent_factor` of its points."""
    likely_min: float = 60
    possible_min: float = 25
    independent_family_bonus: float = 10   # per independent family beyond the first...
    bonus_min_family_points: float = 10    # ...counting only families worth at least this much
    dependent_factor: float = 0.5
    # funding (fresh receiver only), cap 40
    funding_cap: float = 40
    fund_direct: float = 25        # funded_by_target / funded_target
    fund_sibling: float = 20       # sibling_via_parent
    fund_two_hop: float = 15       # grandchild_via_child / grandparent
    fund_fresh_bonus: float = 10   # receiver's history confirms this was its first funding
    fund_unknown_fresh_penalty: float = 10  # receiver's freshness unknown (history incomplete): funding is
                                            # strong only for a fresh receiver (brief); a busy KOL is never fresh
    fund_quick_trade_bonus: float = 5      # only for a confirmed-fresh receiver: a busy trader trades after anything
    fund_quick_trade_min: float = 60
    fund_extra_item: float = 2
    fund_round_trip: float = 30    # funding both ways (the target funded it AND it funded the target), on top of
                                   # the cap: owner labels 2026-12-01, 69/69 such wallets linked (West 45,
                                   # Cooker 24) while one-way funding is everywhere (hundreds of weak wallets)
    # direct transfers: one-way is weak (payments, payouts); bidirectional is strong
    direct_one_way_base: float = 6
    direct_one_way_step: float = 2
    direct_one_way_cap: float = 15
    direct_bidir_base: float = 25
    direct_bidir_step: float = 3
    direct_bidir_cap: float = 35
    direct_relay_bonus: float = 5
    # bag transfers: the target sends one wallet several different tokens (not SOL / stablecoins), one way.
    # That is moving holdings, not paying someone (live: Cooker -> 2asL, HJiHq, both confirmed side wallets).
    bag_min_mints: int = 2
    bag_base: float = 10
    bag_step: float = 4            # per extra distinct token
    bag_cap: float = 25
    # shared destinations: paying into the same deposit address = same service account
    # batch sends: the target sends the same token to several wallets within dist_window_min (live: Cooker sent
    # one token to 5-7 confirmed side wallets in the same minute, often in one tx). Splitting a position across
    # its own wallets. More than dist_max_recipients = a giveaway, not scored.
    dist_window_min: float = 60
    dist_max_recipients: int = 15
    dist_base: float = 15
    dist_step: float = 5           # per extra batch the wallet was in
    dist_same_tx_bonus: float = 5  # sent in the very same transaction as another wallet's share
    dist_cap: float = 30
    # co-trading (brief: 40): 3+ tokens traded with the target within seconds
    co_base: float = 25
    co_step: float = 5             # per extra token
    co_same_slot_bonus: float = 10 # 2+ tokens in the very same slot as the target (same bundle / same hands)
    co_cap: float = 40
    co_copy_penalty: float = 10    # copy-trader-like (always lags, never same slot): evidence of a separate
                                   # follower, so co-trading scores 0 and this comes off the total
    co_thin_points: float = 15     # only the minimum token count and none in the same slot: two busy memecoin
                                   # traders hit that by chance (live 2026-12-04: a friend matched 3 tokens with a
                                   # 1,080-trade target; every confirmed co-trader matched 4+). Not trading evidence.
    # Strong needs trading evidence or an owner-specific money pattern (owner, 2026-12-04: a friend who just sends
    # money was ranked strong). Trading evidence: real co-trading (not thin, not copy-trader), batch sends, bag
    # transfers. Owner-specific money: funding both ways (69/69 linked), a confirmed-fresh wallet the target
    # funded, a shared destination (same deposit address / cold wallet). Otherwise the score stops below likely.
    strong_needs_trading: bool = True
    strong_repeat_min_transfers: int = 4  # owner turned on 2026-12-04 (0 = off). Money going back and forth this many times in all (both ways, not one
                                          # exchange) is an owner pattern too: owner review 2026-12-04 of the 16
                                          # wallets the guard held on live KOL reports, 12/13 decided were side wallets
    # One exchange each way in different assets (SOL in, USDC back) is a payment and its settlement between two
    # people, not one owner moving money around: scored as one-way. Every confirmed 1-and-1 link moved SOL both ways.
    direct_swap_like_one_way: bool = True
    sweep_cap: float = 30
    deposit_repeated: float = 25   # >= 2 payments into the same deposit address
    deposit_single: float = 12     # one payment: could be a P2P payment or a one-off
    sweep_like_base: float = 10
    sweep_base: float = 5
    sweep_step: float = 2
    sweep_step_cap: float = 8
    sweep_dest_per_member: float = 5    # candidate IS the shared destination: per other sender besides the target
    sweep_in_cluster_bonus: float = 0   # the shared destination is itself in the target's funding cluster. Was 10;
                                        # owner labels 2026-12-01: paying a wallet the target also pays (West's
                                        # side wallet matsu) is not evidence of the same owner (2 false positives)


@dataclass(frozen=True)
class CoTradeConfig:
    """Co-trading (cotrade.py): same token, same side, within window_s of the target, across min_tokens tokens."""
    window_s: int = 30
    min_tokens: int = 3            # brief: repeated across 3+ tokens
    copy_after_share: float = 0.9  # this share of matches lagging the target (none in its slot) = copy-trader-like
    max_candidates: int = 200      # candidates checked (in candidate order); cheap once histories are cached
    max_pages: int = 5             # history pages per candidate to reach back to the target's trading window
    max_calls: int = 250           # its own allowance, granted even when the lookup budget is spent; strongest
                                   # candidates first (cold lookups used to leave co-trading 0 calls)


@dataclass(frozen=True)
class ActivityConfig:
    """Activity labels (what a candidate wallet is doing now), shown beside the link score; they never change it."""
    active_days: int = 30          # traded within this many days = active
    empty_min_usd: float = 100     # balance below max(this, empty_share x target's balance) = empty
    empty_share: float = 0.01      # ...so "empty" scales with the KOL: $69 is empty for Cooker, not for a small wallet
    empty_min_usd_busy: float = 500  # busy target (KOL): a KOL's wealth sits in memecoins and other wallets, so
                                     # its SOL+stablecoin balance understates scale (Cooker: $2.8k); use this floor
    sol_usd: float = 0             # manual override for valuing balances; 0 = live price (prices), then
                                   # collect.sol_usd (a cut-off price, possibly conservative), then $150
    pass_through_max_txs: int = 20 # never traded, few txs, emptied = pass-through (funded, then moved on)
    pass_through_out_share: float = 0.8  # ...and sent on at least this share of what it received
    max_profiles: int = 60         # quick profiles (1 call each) for candidates with no history; the rest: unknown
    max_balance_checks: int = 200  # stablecoin balance calls (only for wallets whose SOL alone is under the bar)


@dataclass(frozen=True)
class PricesConfig:
    source: str = "coinmarketcap"  # "coinmarketcap" | "none"
    max_age_min: float = 10        # reuse a fetched price this long
    api_key: str | None = field(default=None, repr=False)  # from CMC_API_KEY env only


@dataclass(frozen=True)
class HeliusConfig:
    base_url: str = "https://api.helius.xyz"
    timeout_s: float = 20.0
    rpc_url: str = "https://mainnet.helius-rpc.com"  # standard Solana RPC (balances); separate rate limit
    rpc_max_rps: float = 8.0
    max_rps: float = 1.5   # Enhanced API requests/s across threads. Free plan limit is 2 (2.0 still drew 429s); Developer 10
    api_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SolscanConfig:
    base_url: str = "https://pro-api.solscan.io"
    timeout_s: float = 30.0
    workers: int = 10      # concurrent page requests (Lite plan: 1,000 requests / 60 s)
    max_calls: int = 300   # per lookup
    api_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Config:
    collect: CollectConfig = CollectConfig()
    graph: GraphConfig = GraphConfig()
    filters: FilterConfig = FilterConfig()
    links: LinksConfig = LinksConfig()
    scoring: ScoringConfig = ScoringConfig()
    activity: ActivityConfig = ActivityConfig()
    cotrade: CoTradeConfig = CoTradeConfig()
    prices: PricesConfig = PricesConfig()
    helius: HeliusConfig = HeliusConfig()
    solscan: SolscanConfig = SolscanConfig()

    def with_overrides(self, **sections: dict) -> "Config":
        """Config().with_overrides(graph={"max_hops": 1})"""
        out = self
        for name, values in sections.items():
            out = replace(out, **{name: replace(getattr(out, name), **values)})
        return out


def _section(cls, raw: dict):
    known = {f.name for f in fields(cls)}
    unknown = set(raw) - known
    if unknown:
        raise ValueError(f"unknown {cls.__name__} keys: {sorted(unknown)}")
    vals = {k: tuple(v) if isinstance(v, list) else v for k, v in raw.items()}
    return cls(**vals)


def load_config(path: str | Path | None = None) -> Config:
    raw: dict = {}
    if path:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    helius_raw = dict(raw.get("helius", {}))
    helius_raw.pop("api_key", None)  # never from file
    helius = _section(HeliusConfig, helius_raw)
    helius = replace(helius, api_key=os.environ.get("HELIUS_API_KEY"))
    prices_raw = dict(raw.get("prices", {}))
    prices_raw.pop("api_key", None)  # never from file
    prices = replace(_section(PricesConfig, prices_raw), api_key=os.environ.get("CMC_API_KEY"))
    solscan_raw = dict(raw.get("solscan", {}))
    solscan_raw.pop("api_key", None)  # never from file
    solscan = replace(_section(SolscanConfig, solscan_raw), api_key=os.environ.get("SOLSCAN_API_KEY"))
    return Config(
        collect=_section(CollectConfig, raw.get("collect", {})),
        graph=_section(GraphConfig, raw.get("graph", {})),
        filters=_section(FilterConfig, raw.get("filters", {})),
        links=_section(LinksConfig, raw.get("links", {})),
        scoring=_section(ScoringConfig, raw.get("scoring", {})),
        activity=_section(ActivityConfig, raw.get("activity", {})),
        cotrade=_section(CoTradeConfig, raw.get("cotrade", {})),
        prices=prices,
        helius=helius,
        solscan=solscan,
    )
