"""Daily runner board (docs/design/daily-runner-plan.md): tokens trending on 5-minute volume, confirmed by KOL buys.

Scripts set every number here; nothing is a prediction or a "call". Each minute:
  1. the tokens trending on Solana by 5-minute volume (GeckoTerminal, free) plus every token a board wallet bought in
     the last 6 hours (DexScreener, free, for the ones not trending);
  2. a 0-100 score per token with every part shown (`score`): 5 m volume + spike, good wallets in (KOL traders who
     bought in the last hour, weighted by their record), real buyers, market cap band, penalties;
  3. tokens that reach LIST_SCORE are "listed"; their price is followed for 24 h to see whether they ran
     (RUNNER_MULT x from the listing price and a peak of RUNNER_PEAK_FDV or more), which builds each KOL's record:
     how often the tokens they bought early became runners.

Board wallets: every KOL with a saved report + its strong side wallets (the beta app builds the list); side wallets
count as their KOL (one trader, one vote). Their trades arrive through the alerts webhook (`watch.Watcher.on_trade`).
The AI layer (later) only reads `evidence_packet` rows: it may re-rank and explain, citing signatures, never add one.
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

# --- settings (module constants, never config fields: config fields feed the saved-report cache key)
SCAN_EVERY_S = 15                   # two Jupiter calls a pass (top 100 traded + top 100 trending, 5 m); 8 a minute
QUICK_PASS_MIN_S = 3                # a KOL trade re-scores the board at once (cached market data), at most this often
TRENDING_PAGES = 3                  # 20 pools a page
# GeckoTerminal's free API allows far less than its documented 30/min (measured 2026-12-10: ~5 quick calls, then
# HTTP 429 for a while). So one page a pass (3 calls a minute): page 1 every other pass, pages 2-3 in turn between; a page is used until it's PAGE_MAX_AGE_S old; a 429 pauses all calls (60 s, doubling up to 10 min).
PAGE_MAX_AGE_S = 180
GECKO_EVERY_S = 40                  # with Jupiter working, one GeckoTerminal page this often (~1.5 calls a minute)
GECKO_PAUSE_S, GECKO_PAUSE_MAX_S = 60, 600
KOL_LOOKBACK_S = 6 * 3600           # tokens a board wallet bought this recently are scored even if not trending
GOOD_WINDOW_S = 3600                # "good wallets in": KOL buys in the last hour
LIST_SCORE = 50                     # a token at or above this is listed and followed for its outcome
# "Legit potential runners" (owner, 2026-12-10): a token on the board at STRONG_SCORE+ is logged once (again only a
# day after the last time), followed for 24 h from that moment with the same runner rule, and pinged to the admin bot.
STRONG_SCORE = 80
SECOND_WAVE_S = 48 * 3600           # a token whose 80+ call reached 2x in this window is not called again ("second
                                    # wave": BEAT ran 11x, its second call at $819k was lost; owner, 2026-12-14)
# Sherlock closes a lead early when the buying has stopped and it's under water (owner, 2026-12-14): 5 m volume under
# QUIET_VOL of its volume at the lead AND its price under the lead price, both for QUIET_S; or off the board for
# OFF_BOARD_S with its last price under the lead price. Replay of the 16 leads with samples: no lead that hit 2x was
# closed before it did (BROK traded at 1.2-1.9x on 2-16% volume for ~2 h, then ran: it stays open); half close within 6 h.
QUIET_VOL, QUIET_S, OFF_BOARD_S = 0.2, 1800, 3600
HOT_SCORE, HOT_RISE = 83.0, 2.0      # Sherlock "Hot" (owner, 2026-12-14): a live lead now scoring 83+ and 2+ points above
                                    # its score at the lead ("heating up"). In the 80+ log to 12-14, 3 of the 4 leads that
                                    # did this hit 2x vs 2 of 14 others; leads already 83+ AT the lead hit 2x 0 of 4.
                                    # Tiny sample: strong.hot_ts / hot_price log when it first showed, to check it.
# Peak score and samples for the 80+ log (owner, 2026-12-11: "filter out the < 2x coins from the profitable ones"):
# every pass, each open 80+ token on the board raises its peak score and adds to its time at 80+ (gaps over
# STRONG_GAP_S between passes don't count), and every STRONG_SAMPLE_S its score, parts and market figures are saved
# (`strong_sample`, 90 days) so 2x+ and under-2x tokens can be compared (scripts/runner_strong_export.py).
STRONG_SAMPLE_S = 60
STRONG_GAP_S = 60
TWO_X = 2.0
THREE_X = 3.0                       # owner, 2026-12-14: a lead whose peak reaches 3x its lead price inside its 24 h gets
                                    # one ready-to-post X draft in the admin bot (`strong.x3_ts`, `Runners.on_three_x`)
RUNNER_MULT = 5.0                   # a runner: >= 5x from the listing price ...
RUNNER_PEAK_FDV = 1_000_000         # ... with a peak market cap (FDV) of $1M or more ...
RUNNER_WINDOW_S = 24 * 3600         # ... within 24 h of being listed
# Runners keep their peak followed (owner, 2026-12-12, on CALYPSO frozen at $1.07M, the moment it became a runner):
# a row decided as a runner stays a runner, but its peak price / market cap keep rising until its 24 h window ends.
# Drained pools (2026-12-14, owner: "how has runner detection been"): most listing "runners" were rugged copycats
# whose pool was emptied (DexScreener liquidity $0, Jupiter isSus); the last dust trades against an empty pool print
# absurd prices (WEIGHTS 5yYf…: $575 billion), counted as 10,000x peaks. A price only raises a peak when its pool holds
# PEAK_MIN_LIQ or more (unknown liquidity counts, as before) and the token isn't flagged suspicious; a pool under
# DRAINED_LIQ = rugged: decided at once as lost (`drained_ts`), unless it was already a runner (that stays).
PEAK_MIN_LIQ = 5_000
DRAINED_LIQ = 1_000
LOST_BELOW = 0.5                    # owner, 2026-12-12: under half the call price (listing / 80+ moment) = lost: decided
                                    # at once (not a runner, not 2x unless it got there first) and no longer followed
SNAPSHOT_EVERY_S = 600              # the board saved this often (kept 2 days)
OUTCOME_EVERY_S = 300               # listed tokens' prices re-checked this often (DexScreener, 30 a call)
KEEP_DAYS = 30
RECORD_PRIOR_N = 10                 # a KOL's record counts fully after ~10 listed tokens (shrunk to the average before)
RECORD_EARLY_S = 3600               # a KOL "had" a listed token if they bought it up to 1 h after it was listed
# An established token, not a runner (2026-12-10, owner on STONK, $46M and ~140 days old: "a massive token already"):
# older than MAJOR_AGE_DAYS with a market cap over MAJOR_FDV, or over MAJOR_ANY_FDV at any age. Was 30 days / $50M.
MAJOR_AGE_DAYS, MAJOR_FDV, MAJOR_ANY_FDV = 7, 5_000_000, 50_000_000
BOARD_ALL_KOLS = False              # True: every kols/ wallet in the holder check (KOL main wallets watched live)
# Hidden wallets (2026-12-10, after watching 1,042 wallets live flooded the webhook): side wallets are never watched
# live. Instead the top hot tokens' holders are read (Helius DAS getTokenAccounts, 10 credits a page of 1,000) and
# matched against every KOL and side wallet. Only KOL main wallets are watched live, under two ceilings.
HOLDER_TOP = 8                      # the hottest tokens checked
HOLDER_EVERY_S = 240                # each at most this often
HOLDER_PER_PASS = 2                 # holder checks per 15 s pass (spreads the calls)
HOLDER_MAX_PAGES = 5                # up to 5,000 holders a check; past that, absence doesn't mean "sold"
HOLDER_DAILY_PAGES = 10_000         # hard ceiling: 100k credits a day (~$15/month at most)
SELL_DROP = 0.5                     # a wallet holding under half its peak has sold
# Dust and old bags (2026-12-10, CATE/STRK on the board from side wallets holding $0.003-$30 airdrop dust, months old):
HOLD_MIN_USD = 200                  # a holding worth less (share of supply x market cap, at its peak) never counts
BASELINE_AGE_S = 24 * 3600          # a token older than this at its first check: the wallets already holding it are
BASELINE_GAP_S = 3600               # old bags ("baseline"), not entries; likewise after a gap of an hour between checks
# Old coins waking up (2026-12-11, Punch NV2R…pump, made in February: blixze bought into the news minutes before the
# first check and was counted as an old bag). Before calling a holder an old bag, its token account's last
# transaction is read (1 credit each, at most ENTRY_CHECK_MAX a check): traded in the last RECENT_ENTRY_S = an entry.
RECENT_ENTRY_S = 24 * 3600
ENTRY_CHECK_MAX = 25
# Live watching is OFF (2026-12-10, second incident): the ~80 KOL main wallets alone sent ~31 webhook events a second,
# which this server can't process (the site timed out within minutes, before any ceiling below could act). The
# holder check covers KOL main wallets too (role "kol" -> "public wallet in"). Keep False unless the ingest gets a
# separate, much cheaper path.
LIVE_WATCH = False
WALLET_MAX_PER_H = 300              # a live-watched KOL wallet with more webhook events an hour is dropped for the day
BOARD_DAILY_EVENTS = 20_000         # all board wallets leave the webhook for the rest of the UTC day past this
# Hot-token swaps (2026-12-12, owner: "no wallet tracking for the board until a token meets the 5m volume criteria"):
# instead of watching wallets, the board reads each hot token's newest swaps from Solscan (token/defi/activities,
# 100 CU a call, 100 swaps a call ~ 30-60 s of a $150k/5 m token) and matches them against its wallets locally, so a
# KOL or side wallet buying or selling a hot token shows within ~30 s, at no cost per wallet. Holder checks stay (they
# catch wallets that bought before the token got hot). CabalSpy was measured for this and dropped (too expensive).
SWAP_TOP = 6                        # the hottest tokens over the bar (by 5 m volume) whose swaps are read
SWAP_EVERY_S = 30                   # each at most this often
SWAP_PAGE = 100
SWAP_MAX_PAGES = 3                  # a token busier than 300 swaps in 30 s leaves a gap (counted)
SWAP_WORKERS = 3                    # tokens read at once (a Solscan call takes ~1-4 s), on the board's own swap thread
SWAP_TICK_S = 5                     # the swap thread looks for due tokens this often
SWAP_DAILY_CALLS = 2_500            # hard ceiling: 250k CU a day (Lite plan 20M a month; lookups use ~285k a day)
SWAP_MIN_SOL = 0.1                  # smaller swaps are dust (a 0.001 SOL "buy" seen live), not a KOL getting in
WSOL = "So11111111111111111111111111111111111111112"
HOT_SHOWN, VOLUME_SHOWN = 10, 15
# What makes the board (owner, 2026-12-10: "the vast majority of it is not worthy"; "around 150k vol in the past 5
# minutes is when we should start actually paying attention"): a score of SHOW_MIN_SCORE or more and SHOW_MIN_VOL_M5
# of 5-minute volume, on both lists; only such tokens are listed or holder-checked. Thin, crashing and wash-traded
# tokens never show; the biggest of them are listed apart ("filtered", with the reason) for the admin.
SHOW_MIN_SCORE = 35
SHOW_MIN_VOL_M5 = 150_000
DROP_FLAGS = {"thin", "crashing", "wash", "no_mcap"}   # no_mcap: unknown market cap, the wash checks can't run
FILTERED_SHOWN = 10
# Wash-traded rugs (owner, 2026-12-10, on EFWa…3oC "UOF"): bots churn a ~$50k token for millions an hour. Measured on
# that day's trending list (README "Wash-traded tokens"), the farmed family (UOF, AU79, NETs, QuantBULL, Trumprx, TWO,
# ALM, END THE FED...) traded 35-85x its market cap in an hour, ~$900-3,200 per trader, and 1,000-2,000 buyers met
# only 10-30 sellers; tokens with real crowds traded 1-18x, $150-760 per trader, and had 100+ sellers. Any one sign:
WASH_TURNOVER_H1 = 25.0             # 1 h volume >= 25x the market cap
WASH_TURNOVER_SOFT_H1 = 10.0        # ... or >= 10x with ...
WASH_USD_PER_TRADER_H1 = 900        # ... $900+ of 1 h volume per trader (Jupiter's 1 h trader count)
WASH_SELLERS_MAX_H1 = 40            # ... or (GeckoTerminal, per pool) at most 40 sellers in the hour, against
WASH_BUYERS_PER_SELLER = 10         # 10+ buyers per seller,
WASH_SELLS_MIN_H1 = 300             # over 300+ sells: a few wallets sell everything the fresh "buyers" buy
# Churn (2026-12-10, CZS5…uxmY "The Manipulator": 3,093 trades from 131 traders in 5 min, then -100%): on that day's
# data every token at 10+ trades per trader (300+ trades) was a farmed memecoin or a tokenized stock (left out
# anyway); real crowds trade ~1-4 times each in 5 minutes.
WASH_TX_PER_TRADER_M5 = 10.0
WASH_TX_MIN_M5 = 300
# Jupiter's own audit flag (2026-12-10, BZm3…sBri "ALM", a GeckoTerminal-only row): on that day's data all 16 tokens
# Jupiter marked isSus were the farm families (ALM, Trumprx, AU79, durio, ALON copies, DOG...). Tokens over the bar that
# only GeckoTerminal/DexScreener reported are looked up on Jupiter (one search call for up to 100, each mint at most
# every JUP_LOOKUP_EVERY_S) so the flag and token-wide figures are known before they can show.
JUP_LOOKUP_EVERY_S = 60
WASH_CAP = 5.0                      # a wash-traded token's score: never listed, never on the board
TOP_HOLDERS_MAX = 50.0              # Jupiter's audit: the top 10 holders own 50%+ of the supply -> "concentrated", -15

# never runners: SOL, stablecoins, liquid staking tokens
EXCLUDED = {
    "So11111111111111111111111111111111111111112",   # wSOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "J1toso1uCk3RLmjorhTtrVwY9HJ7X8V9yYac6Y7kGCPn",  # jitoSOL
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So",   # mSOL
    "bSo13r4TkiE4KumL71LsHTPpL2euBYLFx6h9HP3piy1",   # bSOL
    "jupSoLaHXQiZZTSfEWMTRRgpnyFm8f6sZdosWBjx93v",   # JupSOL
    "USD1ttGY1N17NEEHLmELoaybftRBUSErhqYiQzvEmuB",   # USD1
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo",  # PYUSD
}

# Jupiter Tokens API v2 (main source, 2026-12-10): the top 100 tokens trending over 5 minutes in one call, with 5 m /
# 1 h volume, trades, traders, holder change, an "organic" (bot-filtered) score, market cap, liquidity and icon.
# JUPITER_API_KEY (env only) -> api.jup.ag with the key; without one, the keyless lite-api.jup.ag.
JUP_TRENDING = "{base}/tokens/v2/{kind}/5m?limit=100"   # kinds: toptraded (by volume, the owner's scan), toptrending
JUP_BASE, JUP_LITE = "https://api.jup.ag", "https://lite-api.jup.ag"
JUP_SEARCH = "{base}/tokens/v2/search?query={mints}"   # up to 100 mints, comma-separated
# Jupiter tags that mark a token as not a memecoin (tokenized stocks, bridged DeFi tokens, staked SOL, stablecoins)
NOT_MEME_TAGS = {"stocks", "xstocks", "equities", "rwa", "defi", "lst", "stablecoin"}
GECKO_TRENDING = "https://api.geckoterminal.com/api/v2/networks/solana/trending_pools?duration=5m&page={page}&include=base_token"
# token pictures are fetched only from these hosts (the URLs come from the two market APIs), served from our own site
IMAGE_HOSTS = ("static.datapi.jup.ag", "coin-images.coingecko.com", "assets.coingecko.com", "assets.geckoterminal.com", "cdn.dexscreener.com",
               "dd.dexscreener.com")
IMAGE_MAX_BYTES = 512 * 1024
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}   # never SVG (it can carry script)
IMAGE_RETRY_S = 3600                # a picture that failed is tried again after an hour
DEX_TOKENS = "https://api.dexscreener.com/tokens/v1/solana/{mints}"
# RugCheck shadow log (2026-12-12, owner asked whether RugCheck risk scores could improve the score). A report read
# today leaks the outcome (a dead token's liquidity is gone, so it scores "Low Liquidity"), so instead each token's
# RugCheck report is saved AT CALL TIME (when it is listed and when it enters the 80+ log), on a thread of its own,
# and compared with outcomes later (scripts/runner_strong_export.py). NOTHING here feeds the board score.
# Free, no key; ~1.2 s a call; two calls a report (the full report + its summary, which alone has lpLockedPct).
# Only the mint is ever sent.
RUGCHECK_ON = True                  # False: no reports read (the board is unchanged either way)
RUGCHECK_REPORT = "https://api.rugcheck.xyz/v1/tokens/{mint}/report"
RUGCHECK_SUMMARY = "https://api.rugcheck.xyz/v1/tokens/{mint}/report/summary"
RUGCHECK_DAILY_CALLS = 1_500        # hard ceiling (UTC day); ~750 reports
RUGCHECK_GAP_S = 1.0                # at most one call a second
RUGCHECK_MAX_DELAY_S = 600          # a report read later than this after the call moment is not "at call time": skipped
RUGCHECK_TRIES = 2                  # a failed read is tried once more (inside the delay)
RUGCHECK_TICK_S = 2

# Red-flag holders shadow log (2026-12-14, owner; README "Red-flag holders"). At each call moment (listing, 80+) the
# board saves which traders were early in and the share of supply their wallets held, with each trader marked when
# they are on the owner's private list. NOT in the score: a later task decides any penalty from ~2 weeks of rows.
RED_FLAGS_ON = True
RED_FLAGS_FILE = "red_flags.local.txt"   # one name / X handle / trader key per line, # comments; the app's working
                                         # folder (server: /opt/undertherug/); UTR_RED_FLAGS overrides; never committed
QUICK_EXIT_S = 3600                      # exit record: a position sold within an hour of its entry is a quick exit

# Bundle shadow log (2026-12-15, owner trades only tokens whose launch bundle holds 10% or less; README "Bundle %").
# No source gives a bundle % ready-made (Jupiter audit, RugCheck: checked 2026-12-15), so the board works it out at
# each call moment (listing, 80+), on its own thread: the token's OLDEST swaps (Solscan, ascending, 100 CU a call)
# give the wallets that bought in its launch block (the first slot with a buy) and in the next BUNDLE_SLOTS-1 slots;
# Helius (DAS getTokenAccounts by owner + mint, 10 credits a wallet) gives what those wallets hold now.
# bundle % = their holdings / supply (launch block alone, and the launch window); bought % = what they bought / supply
# (from the swap rows' amounts). Wallets the bundle moved its tokens to are NOT counted (a floor, not a ceiling).
# NOT in the score.
BUNDLE_ON = True
BUNDLE_SLOTS = 3                    # the launch window: the launch block and the next two slots
BUNDLE_PAGE = 100
BUNDLE_MAX_PAGES = 2                # a launch window busier than 200 swaps is marked `cut`
BUNDLE_MAX_WALLETS = 40             # balances read per token (launch block first, then by size bought)
BUNDLE_DAILY_CALLS = 400            # Solscan calls a UTC day (40k CU); a mint's wallets are read once and reused
BUNDLE_DAILY_WALLETS = 3_000        # Helius balance reads a UTC day (~30k credits)
BUNDLE_MAX_DELAY_S = 600            # read later than this after the call moment: given up ("late"), like RugCheck
BUNDLE_TRIES = 2
BUNDLE_TICK_S = 2
BUNDLE_MAX_PCT = 10.0               # the owner's line ("over 10%" in the export)


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ts(iso) -> int | None:
    if not isinstance(iso, str):
        return None
    try:
        from datetime import datetime
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _clean(s, n: int = 40) -> str | None:
    """Token names come from outside: plain text, capped."""
    if not isinstance(s, str):
        return None
    s = "".join(ch for ch in s if ch.isprintable()).strip()
    return s[:n] or None


def _valid_mint(m) -> bool:
    from .addresses import is_valid_address
    return isinstance(m, str) and is_valid_address(m)


# --- market data (pure parsers + a small stdlib HTTP source)

def parse_gecko(payload) -> list[dict]:
    """GeckoTerminal trending pools -> market rows (one per pool; base token = the token traded)."""
    out = []
    images = {}
    for t in (payload or {}).get("included") or []:
        try:
            images[t["id"]] = (t.get("attributes") or {}).get("image_url")
        except (TypeError, AttributeError):
            continue
    for p in (payload or {}).get("data") or []:
        try:
            a = p["attributes"]
            tid = p["relationships"]["base_token"]["data"]["id"]
            mint = tid.split("_", 1)[1]
        except (KeyError, TypeError, IndexError, AttributeError):
            continue
        if not _valid_mint(mint):
            continue
        tx5 = ((a.get("transactions") or {}).get("m5") or {})
        tx1 = ((a.get("transactions") or {}).get("h1") or {})
        vol, chg = a.get("volume_usd") or {}, a.get("price_change_percentage") or {}
        name = a.get("name") or ""
        out.append({"mint": mint, "symbol": _clean(name.split(" / ")[0], 20), "name": None, "pool": a.get("address"),
                    "price": _num(a.get("base_token_price_usd")), "fdv": _num(a.get("market_cap_usd")) or _num(a.get("fdv_usd")),
                    "liq": _num(a.get("reserve_in_usd")), "vol_m5": _num(vol.get("m5")), "vol_h1": _num(vol.get("h1")),
                    "vol_h24": _num(vol.get("h24")), "buys_m5": _num(tx5.get("buys")), "sells_m5": _num(tx5.get("sells")),
                    "buyers_m5": _num(tx5.get("buyers")), "traders_m5": _num(tx5.get("unique_traders")),
                    "buyers_h1": _num(tx1.get("buyers")), "sellers_h1": _num(tx1.get("sellers")),
                    "sells_h1": _num(tx1.get("sells")), "traders_h1": _num(tx1.get("unique_traders")),
                    "chg_m5": _num(chg.get("m5")), "chg_h1": _num(chg.get("h1")), "created": _ts(a.get("pool_created_at")),
                    "src": "geckoterminal", "trending": True, "image": image_url(images.get(tid))})
    return out


def parse_jupiter(payload) -> list[dict]:
    """Jupiter /tokens/v2/toptrending/5m -> market rows (token-level: every pool together)."""
    out = []
    for t in payload if isinstance(payload, list) else []:
        if not isinstance(t, dict) or not _valid_mint(t.get("id")):
            continue
        s5, s1, s24 = (t.get("stats5m") or {}), (t.get("stats1h") or {}), (t.get("stats24h") or {})
        vol = lambda s: ((_num(s.get("buyVolume")) or 0) + (_num(s.get("sellVolume")) or 0)) if s else None
        label = t.get("organicScoreLabel")
        out.append({"mint": t["id"], "symbol": _clean(t.get("symbol"), 20), "name": _clean(t.get("name")), "pool": None,
                    "price": _num(t.get("usdPrice")), "fdv": _num(t.get("mcap")) or _num(t.get("fdv")),
                    "liq": _num(t.get("liquidity")), "vol_m5": vol(s5), "vol_h1": vol(s1), "vol_h24": vol(s24),
                    "buys_m5": _num(s5.get("numBuys")), "sells_m5": _num(s5.get("numSells")),
                    "buyers_m5": _num(s5.get("numTraders")), "traders_m5": _num(s5.get("numTraders")),
                    "net_buyers_m5": _num(s5.get("numNetBuyers")), "traders_h1": _num(s1.get("numTraders")),
                    "top_holders_pct": _num((t.get("audit") or {}).get("topHoldersPercentage")),
                    "sus": (t.get("audit") or {}).get("isSus") is True,
                    "holders": _num(t.get("holderCount")),
                    "holder_chg_m5": _num(s5.get("holderChange")), "organic": _num(t.get("organicScore")),
                    "organic_label": label if label in ("low", "medium", "high") else None,
                    "chg_m5": _num(s5.get("priceChange")), "chg_h1": _num(s1.get("priceChange")),
                    "created": _ts(t.get("createdAt")), "src": "jupiter", "trending": True,
                    "not_meme": bool(NOT_MEME_TAGS & {x for x in (t.get("tags") or []) if isinstance(x, str)}),
                    "image": image_url(t.get("icon"))})
    return out


def parse_dex(payload) -> dict[str, dict]:
    """DexScreener /tokens/v1 pairs -> one market row per token (its most liquid pair)."""
    best: dict[str, dict] = {}
    for p in payload if isinstance(payload, list) else []:
        try:
            mint = p["baseToken"]["address"]
        except (KeyError, TypeError):
            continue
        if not _valid_mint(mint):
            continue
        liq = _num((p.get("liquidity") or {}).get("usd"))
        if mint in best and (best[mint]["liq"] or 0) >= (liq or 0):
            continue
        tx5 = ((p.get("txns") or {}).get("m5") or {})
        vol, chg = p.get("volume") or {}, p.get("priceChange") or {}
        created = _num(p.get("pairCreatedAt"))
        best[mint] = {"mint": mint, "symbol": _clean((p.get("baseToken") or {}).get("symbol"), 20),
                      "name": _clean((p.get("baseToken") or {}).get("name")), "pool": p.get("pairAddress"),
                      "price": _num(p.get("priceUsd")), "fdv": _num(p.get("marketCap")) or _num(p.get("fdv")), "liq": liq,
                      "vol_m5": _num(vol.get("m5")), "vol_h1": _num(vol.get("h1")), "vol_h24": _num(vol.get("h24")),
                      "buys_m5": _num(tx5.get("buys")), "sells_m5": _num(tx5.get("sells")), "buyers_m5": None,
                      "traders_m5": None, "chg_m5": _num(chg.get("m5")), "chg_h1": _num(chg.get("h1")),
                      "created": int(created / 1000) if created else None, "src": "dexscreener", "trending": False,
                      "image": image_url((p.get("info") or {}).get("imageUrl"))}
    return best


def image_url(u) -> str | None:
    """A token picture URL we may fetch: https, on an allowed host; else None (GeckoTerminal's "missing.png" too)."""
    from urllib.parse import urlsplit
    if not isinstance(u, str) or len(u) > 500 or "missing" in u:
        return None
    try:
        p = urlsplit(u)
    except ValueError:
        return None
    return u if p.scheme == "https" and p.hostname in IMAGE_HOSTS else None


def fetch_image(url: str, timeout: float = 8) -> tuple[bytes, str] | None:
    """(bytes, content type) for an allowed picture, or None. Small, raster only, no redirects off the list."""
    if image_url(url) is None:
        return None
    from . import meter
    meter.add("tokenimage", "api")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return super().redirect_request(req, fp, code, msg, headers, newurl) if image_url(newurl) else None
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "undertherug/0.1", "Accept": "image/*"})
    try:
        with opener.open(req, timeout=timeout) as r:
            ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            data = r.read(IMAGE_MAX_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    if ctype not in IMAGE_TYPES or not data or len(data) > IMAGE_MAX_BYTES:
        return None
    return data, ctype


def fetch_rugcheck(mint: str, kind: str, timeout: float = 15) -> dict:
    """One RugCheck call: kind "report" (full) or "summary". Raises on any failure (the caller fails open)."""
    if not _valid_mint(mint) or kind not in ("report", "summary"):
        raise ValueError("bad rugcheck request")
    from . import meter
    meter.add("rugcheck", "api")
    url = (RUGCHECK_REPORT if kind == "report" else RUGCHECK_SUMMARY).format(mint=mint)
    req = urllib.request.Request(url, headers={"User-Agent": "undertherug/0.1", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read(8 * 1024 * 1024))
    if not isinstance(data, dict):
        raise ValueError("rugcheck: not an object")
    return data


def parse_rugcheck(report: dict, summary: dict | None) -> dict:
    """The fields the shadow log keeps from a RugCheck report (+ summary). Missing fields stay None."""
    def num(x):
        return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None
    risks = [{"name": _clean(k.get("name"), 80), "level": _clean(k.get("level"), 20), "score": num(k.get("score"))}
             for k in (report.get("risks") or []) if isinstance(k, dict)]
    top = [h for h in (report.get("topHolders") or []) if isinstance(h, dict)]
    pcts = [num(h.get("pct")) for h in top[:10]]
    ct = report.get("creatorTokens")
    lp = num((summary or {}).get("lpLockedPct"))
    if lp is None:
        lp = num(report.get("lpLockedPct"))
    return {"score": num(report.get("score")), "score_norm": num(report.get("score_normalised")), "risks": risks,
            "insiders": num(report.get("graphInsidersDetected")),
            "top10_pct": round(sum(p for p in pcts if p is not None), 3) if top else None,
            "creator_tokens": len(ct) if isinstance(ct, list) else None,   # null in RugCheck: unknown, not 0
            "launchpad": _clean(report.get("launchpad") if isinstance(report.get("launchpad"), str)
                                else (report.get("launchpad") or {}).get("name") if isinstance(report.get("launchpad"), dict)
                                else None, 60),
            "lp_locked_pct": lp, "rugged": int(bool(report.get("rugged"))) if "rugged" in report else None,
            "holders": num(report.get("totalHolders")), "liquidity": num(report.get("totalMarketLiquidity"))}


class HttpMarket:
    """Jupiter (main: top 100 trending over 5 m), GeckoTerminal (backup), DexScreener (any token, 30 a call).
    Only Jupiter takes a key (JUPITER_API_KEY, from the environment; optional)."""

    def __init__(self, timeout: float = 15, jupiter_key: str | None = None):
        import os
        self.timeout = timeout
        self._jup_key = (jupiter_key if jupiter_key is not None else os.environ.get("JUPITER_API_KEY", "")).strip() or None

    def jupiter(self) -> list[dict]:
        """Top 100 by 5 m volume plus top 100 trending over 5 m (Jupiter's own ranking), one row per token."""
        base, hdr = (JUP_BASE, {"x-api-key": self._jup_key}) if self._jup_key else (JUP_LITE, None)
        rows: dict[str, dict] = {}
        for kind in ("toptraded", "toptrending"):
            for r in parse_jupiter(self._get(JUP_TRENDING.format(base=base, kind=kind), "jupiter", hdr)):
                rows.setdefault(r["mint"], r)
        return list(rows.values())

    def jupiter_tokens(self, mints: list[str]) -> list[dict]:
        """Jupiter's token rows (audit, organic score, token-wide stats) for up to 100 mints in one call."""
        mints = [m for m in dict.fromkeys(mints) if _valid_mint(m)][:100]
        if not mints:
            return []
        base, hdr = (JUP_BASE, {"x-api-key": self._jup_key}) if self._jup_key else (JUP_LITE, None)
        return [dict(r, trending=True) for r in parse_jupiter(self._get(JUP_SEARCH.format(base=base, mints=",".join(mints)), "jupiter", hdr))]

    def _get(self, url: str, provider: str, extra: dict | None = None):
        from . import meter
        meter.add(provider, "api")
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "undertherug/0.1",
                                                   **(extra or {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{provider} HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise RuntimeError(f"{provider} network error: {getattr(e, 'reason', e)}") from None

    def trending_page(self, page: int) -> list[dict]:
        return parse_gecko(self._get(GECKO_TRENDING.format(page=page), "geckoterminal"))

    def trending(self, pages: int = TRENDING_PAGES) -> list[dict]:
        out = []
        for page in range(1, pages + 1):
            out += parse_gecko(self._get(GECKO_TRENDING.format(page=page), "geckoterminal"))
        return out

    def tokens(self, mints: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        mints = [m for m in dict.fromkeys(mints) if _valid_mint(m)]
        failed: Exception | None = None
        for i in range(0, len(mints), 30):
            try:  # one slow chunk must not cost the others
                out.update(parse_dex(self._get(DEX_TOKENS.format(mints=",".join(mints[i:i + 30])), "dexscreener")))
            except Exception as e:  # noqa: BLE001
                failed = e
        if failed and not out:
            raise failed
        return out


# --- the score

def _lerp(x: float, pts: list[tuple[float, float]]) -> float:
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def _logpart(v: float | None, lo: float, hi: float, pts: float) -> float:
    if not v or v <= lo:
        return 0.0
    return pts * min(1.0, math.log10(v / lo) / math.log10(hi / lo))


GOOD_POINTS = [(0, 0), (1, 12), (2, 22), (3, 29), (4, 35)]   # (older single "good wallets" part, kept for reference)
# Weights (2026-12-10, owner: "a much higher scoring weight on volume"): 5 m volume 45 (was 25), spike 10 (15),
# hidden wallets 15 (20), public KOL buys 10 (15), buyers 10 (15), market cap band 10; penalties below.
VOLUME_PTS, VOLUME_LO, VOLUME_HI = 45, 5_000, 500_000      # log scale: $5k 5 m volume = 0, $500k+ = 45
SPIKE_PTS, BUYERS_PTS, PRESSURE_PTS = 10, 7, 3
MCAP_PTS, MCAP_FULL_LO, MCAP_FULL_HI, MCAP_ZERO = 10.0, 50_000, 500_000, 1_000_000   # mcap_points
HIDDEN_POINTS = [(0, 0), (1, 9), (2, 13), (3, 15)]           # traders whose side wallets hold it
PUBLIC_POINTS = [(0, 0), (1, 6), (2, 8.5), (3, 10)]          # traders whose public wallets bought it in the last hour


def good_wallets(trades: list[dict], since: int, weights: dict[str, float] | None = None) -> list[dict]:
    """KOL traders in a token since `since`: one entry per trader (side wallets count as their KOL), buys first.
    `trades`: {trader, name, wallet, side, sol, ts, sig}. A trader who sold half or more of what they bought counts
    half; `weights` (their record) multiplies."""
    by: dict[str, dict] = {}
    for t in sorted(trades, key=lambda t: t["ts"]):
        if t["ts"] < since:
            continue
        e = by.setdefault(t["trader"], {"trader": t["trader"], "name": t.get("name"), "bought": 0.0, "sold": 0.0,
                                        "first": t["ts"], "wallets": [], "sigs": []})
        e["bought" if t["side"] == "buy" else "sold"] += t["sol"]
        if t["wallet"] not in e["wallets"]:
            e["wallets"].append(t["wallet"])
        e["sigs"].append(t["sig"])
    out = []
    for e in by.values():
        if e["bought"] <= 0:
            continue  # only sold in the window: not "in"
        e["sold_most"] = e["sold"] >= 0.5 * e["bought"]
        e["weight"] = round((weights or {}).get(e["trader"], 1.0) * (0.5 if e["sold_most"] else 1.0), 3)
        e["bought"], e["sold"] = round(e["bought"], 4), round(e["sold"], 4)
        out.append(e)
    return sorted(out, key=lambda e: e["first"])


def wash_signs(m: dict) -> list[str]:
    """Why a market row looks like bot-farmed (wash) volume, in words; [] when it doesn't. Only figures the trending
    sources already give (no extra calls): turnover against market cap, volume per trader, sellers against buyers."""
    out = ["Jupiter marks it suspicious"] if m.get("sus") else []
    fdv, v1 = m.get("fdv"), m.get("vol_h1") or 0
    turn = v1 / fdv if fdv and fdv > 0 else None
    if turn is not None and turn >= WASH_TURNOVER_H1:
        out.append(f"1 h volume {turn:.0f}x its market cap")
    tr = m.get("traders_h1")
    if turn is not None and WASH_TURNOVER_SOFT_H1 <= turn < WASH_TURNOVER_H1 and tr and v1 / tr >= WASH_USD_PER_TRADER_H1:
        out.append(f"1 h volume {turn:.0f}x its market cap at ${v1 / tr:,.0f} per trader")
    txs, traders = (m.get("buys_m5") or 0) + (m.get("sells_m5") or 0), m.get("traders_m5")
    if traders and txs >= WASH_TX_MIN_M5 and txs / traders >= WASH_TX_PER_TRADER_M5:
        out.append(f"{txs:,.0f} trades from {traders:,.0f} traders in 5 min ({txs / traders:.0f} each)")
    buyers, sellers, sells = m.get("buyers_h1"), m.get("sellers_h1"), m.get("sells_h1")
    if (buyers is not None and sellers is not None and (sells or 0) >= WASH_SELLS_MIN_H1 and sellers <= WASH_SELLERS_MAX_H1
            and buyers >= WASH_BUYERS_PER_SELLER * max(1, sellers)):
        out.append(f"{buyers:,.0f} buyers but {sellers:,.0f} sellers in 1 h ({sells:,.0f} sells)")
    return out


def mcap_points(fdv) -> float:
    """Market cap band (owner, 2026-12-14): every 80+ token that reached 2x was called between $86k and $456k; none
    called above ~$500k did, and listings over $500k reached 2x 0-11% of the time. Full points $50k-$500k, tapering
    to none at $1M and above (a handicap, not a ban: a $1M+ token with every other part near full still reaches 80)."""
    if not fdv:
        return 0.0
    if fdv < MCAP_FULL_LO:
        return 6.0 if fdv >= 30_000 else 2.0
    if fdv <= MCAP_FULL_HI:
        return MCAP_PTS
    if fdv >= MCAP_ZERO:
        return 0.0
    return round(MCAP_PTS * (MCAP_ZERO - fdv) / (MCAP_ZERO - MCAP_FULL_HI), 1)


def score(m: dict, kols: list[dict], now: int, hidden: list[dict] | None = None) -> dict:
    """Score a market row. `kols`: public buys (from `good_wallets`); `hidden`: per-trader side-wallet holdings
    (from `hidden_wallets`). Returns {total, parts, flags, spike_x, wash}."""
    parts: dict[str, float] = {}
    v5, v1 = m.get("vol_m5") or 0, m.get("vol_h1") or 0
    parts["volume"] = round(_logpart(v5, VOLUME_LO, VOLUME_HI, VOLUME_PTS), 1)
    ratio = (v5 * 12 / v1) if v1 > 0 else (4.0 if v5 > 0 else 0.0)   # 1 = steady, 4+ = the last 5 min is a spike
    parts["spike"] = round(SPIKE_PTS * min(1.0, max(0.0, (ratio - 1) / 3)), 1)
    hidden = hidden or []
    parts["hidden"] = round(_lerp(sum(h["weight"] for h in hidden if h["side_held"]), HIDDEN_POINTS), 1)
    # public: a live public buy in the last hour, or (holder check) a public wallet that started holding in the hour
    pub = {k["trader"]: k["weight"] for k in kols}
    pub.update({h["trader"]: h["weight"] for h in hidden
                if h["public_hold"] and h["public_first"] and now - h["public_first"] <= GOOD_WINDOW_S})
    parts["public"] = round(_lerp(sum(pub.values()), PUBLIC_POINTS), 1)
    b, s = m.get("buys_m5") or 0, m.get("sells_m5") or 0
    buyers = m.get("buyers_m5") if m.get("buyers_m5") is not None else (b or None)
    parts["buyers"] = round(_logpart(buyers, 10, 300, BUYERS_PTS)
                            + (PRESSURE_PTS * min(1.0, max(0.0, (b / (b + s) - 0.5) / 0.2)) if b + s else 0), 1)
    fdv = m.get("fdv")
    parts["mcap_band"] = mcap_points(fdv)
    flags, pen = [], 0.0
    if not fdv:
        flags.append("no_mcap")   # unknown market cap: turnover can't be checked, so it isn't shown
    if (fdv is not None and fdv < 10_000) or (m.get("liq") is not None and m["liq"] < 10_000):
        flags.append("thin")      # tiny market cap or liquidity: volume there means little
        pen += 20
    if (m.get("chg_h1") or 0) <= -60:
        flags.append("crashing")  # down 60%+ in the hour
        pen += 20
    traders, txs = m.get("traders_m5"), b + s
    if m.get("organic_label") == "low" or (traders and txs / traders > 10):
        flags.append("bots")      # many trades from few traders: churned volume
        pen += 10
    if kols and sum(k["sold"] for k in kols) > sum(k["bought"] for k in kols):
        flags.append("kols_selling")
        pen += 10
    if any(h["exit_warning"] for h in hidden):
        flags.append("exit_warning")   # side wallets selling while the trader's public wallet is in
        pen += 15
    if (m.get("top_holders_pct") or 0) >= TOP_HOLDERS_MAX:
        flags.append("concentrated")   # a few wallets hold most of the supply: they can dump it on the buyers
        pen += 15
    wash = wash_signs(m)
    if wash:
        flags.append("wash")      # bot-farmed volume on a small token (wash_signs): dropped from the board
    if any(h["hidden_first"] for h in hidden):
        flags.append("hidden_first")   # side wallets were in before the trader's public wallet (no points: a label)
    if any(h["side_held"] and not h["public_in"] for h in hidden):
        flags.append("hidden_only")
    parts["penalties"] = -pen
    total = max(0.0, min(100.0, sum(parts.values())))
    if "thin" in flags or "crashing" in flags:
        total = min(total, 10.0)  # a $20 market cap or a -99% hour is never a runner, whatever the volume says
    if wash:
        total = min(total, WASH_CAP)
    return {"total": round(total, 1), "parts": parts, "flags": flags, "spike_x": round(ratio, 2), "wash": wash}


def holding_usd(amount, supply, fdv) -> float | None:
    """A holding's dollar value: its share of the supply x the market cap. None when either is unknown."""
    if not amount or not supply or not fdv or supply <= 0:
        return None if not supply or not fdv else 0.0
    return amount / supply * fdv


def real_holdings(rows: list[dict], supply, fdv) -> list[dict]:
    """Holder-check rows minus dust: worth under HOLD_MIN_USD at their peak (unknown value: kept)."""
    out = []
    for h in rows:
        v = holding_usd(h["peak"], supply, fdv)
        if v is None or v >= HOLD_MIN_USD:
            out.append(h)
    return out


def hidden_wallets(holdings: list[dict], public: list[dict], now: int, weights: dict[str, float] | None = None
                   ) -> list[dict]:
    """Per trader, from the holder check (`holdings`: RunnerStore rows) and the live public buys (`public`, from
    `good_wallets`): which side wallets hold it and since when, whether the public wallet is in, and the two
    patterns: hidden first (side wallets in 5+ min before the public wallet) and exit warning (a side wallet sold
    in the last hour while the public wallet holds or bought). Side wallets are "strongly linked on-chain"."""
    by: dict[str, dict] = {}
    pub = {k["trader"]: k for k in public}
    for h in holdings:
        e = by.setdefault(h["trader"], {"trader": h["trader"], "name": h["name"], "side": [], "side_held": 0,
                                        "side_first": None, "side_sold": [], "public_hold": False, "public_first": None})
        held = (h["amount"] or 0) > 0 and h["sold_ts"] is None
        if h.get("baseline"):         # an old bag: shown, never an entry; a sale still counts (exit warning)
            if held:
                e["old"] = e.get("old", 0) + 1
            elif h["role"] == "side" and h["sold_ts"] and now - h["sold_ts"] <= GOOD_WINDOW_S:
                e["side_sold"].append(h["wallet"])
            continue
        if h["role"] == "side":
            if held:
                e["side"].append(h["wallet"])
                e["side_held"] += 1
                e["side_first"] = min(filter(None, [e["side_first"], h["first_seen"]]))
            if h["sold_ts"] and now - h["sold_ts"] <= GOOD_WINDOW_S:
                e["side_sold"].append(h["wallet"])
        elif held:
            e["public_hold"] = True
            e["public_first"] = min(filter(None, [e["public_first"], h["first_seen"]]))
    for t, k in pub.items():
        e = by.setdefault(t, {"trader": t, "name": k.get("name"), "side": [], "side_held": 0, "side_first": None,
                              "side_sold": [], "public_hold": False, "public_first": None})
        e["public_first"] = min(filter(None, [e["public_first"], k["first"]]))
    out = []
    for e in by.values():
        e["public_in"] = e["public_hold"] or e["trader"] in pub
        e["hidden_first"] = bool(e["side_first"] and e["public_first"] and e["side_first"] <= e["public_first"] - 300)
        e["exit_warning"] = bool(e["side_sold"] and e["public_in"])
        e["weight"] = (weights or {}).get(e["trader"], 1.0)
        e.setdefault("old", 0)
        if e["side_held"] or e["side_sold"] or e["public_hold"] or e["trader"] in pub:
            out.append(e)
    return sorted(out, key=lambda e: (-e["side_held"], e["side_first"] or now))


def parse_swaps(rows: list[dict], mint: str) -> list[dict]:
    """Solscan token/defi/activities rows -> [{sig, wallet, side, sol, ts}] for `mint` (swaps only; liquidity left out).
    SOL size: the swap's wSOL leg (direct, or the routed legs that pair the token with wSOL); a swap paid in another
    token is sized by its USD value over the SOL price implied by this page's wSOL swaps (none: left out). Dust
    (under SWAP_MIN_SOL) and arbitrage (a buy and a sell by one wallet in one transaction) are left out."""
    out, px = [], []

    def amt(x, dec):
        try:
            return float(x) / 10 ** int(dec or 0)
        except (TypeError, ValueError):
            return None
    for r in rows:
        if r.get("activity_type") not in ("ACTIVITY_TOKEN_SWAP", "ACTIVITY_AGG_TOKEN_SWAP"):
            continue
        ro, w, sig, ts = r.get("routers") or {}, r.get("from_address"), r.get("trans_id"), r.get("block_time")
        if not (_valid_mint(w) and isinstance(sig, str) and isinstance(ts, (int, float))):
            continue
        if ro.get("token2") == mint and ro.get("token1") != mint:
            side, other, oamt, odec = "buy", ro.get("token1"), ro.get("amount1"), ro.get("token1_decimals")
        elif ro.get("token1") == mint and ro.get("token2") != mint:
            side, other, oamt, odec = "sell", ro.get("token2"), ro.get("amount2"), ro.get("token2_decimals")
        else:
            continue
        sol = amt(oamt, odec) if other == WSOL else None
        if sol is None:
            legs = [c for c in ro.get("child_routers") or [] if isinstance(c, dict) and {c.get("token1"), c.get("token2")} == {mint, WSOL}]
            got = [amt(c.get("amount1"), c.get("token1_decimals")) if c.get("token1") == WSOL
                   else amt(c.get("amount2"), c.get("token2_decimals")) for c in legs]
            sol = sum(x for x in got if x) or None
        usd = _num(r.get("value"))
        if sol and usd and other == WSOL:
            px.append(usd / sol)
        out.append({"sig": sig, "wallet": w, "side": side, "sol": sol, "usd": usd, "ts": int(ts)})
    sol_usd = sorted(px)[len(px) // 2] if px else None
    for t in out:
        if t["sol"] is None and t["usd"] and sol_usd:
            t["sol"] = t["usd"] / sol_usd
    # a buy and a sell by one wallet in one transaction = an arbitrage route through the token, not a position
    # (seen live 2026-12-12: ApRn… buying and selling Punch for ~1.99 SOL in each of four transactions)
    both = {(t["sig"], t["wallet"]) for t in out if t["side"] == "buy"} & {(t["sig"], t["wallet"]) for t in out if t["side"] == "sell"}
    return [t for t in out if t["sol"] and t["sol"] >= SWAP_MIN_SOL and (t["sig"], t["wallet"]) not in both]


def _shown(r: dict) -> bool:
    """On the board: score SHOW_MIN_SCORE+, 5 m volume SHOW_MIN_VOL_M5+, not thin / crashing / wash-traded."""
    return r["score"] >= SHOW_MIN_SCORE and (r.get("vol_m5") or 0) >= SHOW_MIN_VOL_M5 and not DROP_FLAGS & set(r["flags"])


def _in_hot(r: dict) -> bool:
    """KOL wallets in: a public buy in the hour, or side/public wallets that entered it (old bags alone don't count)."""
    return bool(r["kols"]) or any(h["side_held"] or h["public_hold"] or h["side_sold"] for h in r["hidden"])


def _filtered(r: dict) -> dict:
    """A token kept off the board, for the "filtered" list: what it is and why (wash signs, thin, crashing)."""
    why = list(r.get("wash") or [])
    if "thin" in r["flags"]:
        why.append("tiny market cap or liquidity")
    if "crashing" in r["flags"]:
        why.append("down 60%+ in the hour")
    if "no_mcap" in r["flags"]:
        why.append("market cap unknown")
    return {"mint": r["mint"], "symbol": r.get("symbol"), "vol_m5": r.get("vol_m5"), "vol_h1": r.get("vol_h1"),
            "fdv": r.get("fdv"), "flags": [f for f in r["flags"] if f in DROP_FLAGS], "why": why,
            "kols": len(r["kols"]) + sum(1 for h in r["hidden"] if h["side_held"])}


def is_major(m: dict, now: int) -> bool:
    if m["mint"] in EXCLUDED or m.get("not_meme"):
        return True
    created = m.get("created")
    fdv = m.get("fdv") or 0
    return fdv > MAJOR_ANY_FDV or bool(created and now - created > MAJOR_AGE_DAYS * 86400 and fdv > MAJOR_FDV)


def caught_early(li: dict | None, m: dict) -> bool:
    """A token the board listed in the last day while it was not yet established stays on the board however big it
    grows (owner, 2026-12-10: a run to $100M must stay visible; an old coin waking up too). Tokens that were already
    established when listed (STONK, CATE under the old rule) don't."""
    if li is None or m["mint"] in EXCLUDED or m.get("not_meme"):
        return False
    return not is_major(dict(m, fdv=li["first_fdv"]), li["first_ts"])


def record_weight(hits: int, n: int, base: float) -> float:
    """A trader's runner rate shrunk toward the average (`base`) until ~RECORD_PRIOR_N tokens, as a 0.5-2 multiplier."""
    base = min(max(base, 0.02), 0.9)
    rate = (hits + RECORD_PRIOR_N * base) / (n + RECORD_PRIOR_N)
    return round(min(2.0, max(0.5, rate / base)), 3)


def is_hot(score, first_score) -> bool:
    return score is not None and first_score is not None and score >= HOT_SCORE and score >= first_score + HOT_RISE


def flag_key(s) -> str:
    """A name, X handle or trader key as the red-flag list matches it: lower case, letters and digits only."""
    return "".join(ch for ch in str(s).lower() if ch.isalnum()) if s else ""


def load_red_flags(path) -> set[str]:
    """The owner's red-flag list: one entry per line (# starts a comment). Missing file: an empty list."""
    try:
        text = Path(path).read_text()
    except OSError:
        return set()
    return {k for k in (flag_key(line.split("#", 1)[0]) for line in text.splitlines()) if k}


class RedFlagFile:
    """Callable -> the list, re-read when the file changes (the owner edits it without a restart)."""

    def __init__(self, path):
        self.path, self._seen, self._flags = Path(path), None, set()

    def __call__(self) -> set[str]:
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        if stamp != self._seen:
            self._seen, self._flags = stamp, load_red_flags(self.path) if stamp else set()
        return self._flags


def is_flagged(trader, name, flags) -> bool:
    return bool(flags) and bool({flag_key(trader), flag_key(name)} & set(flags) - {""})


def early_traders(trades: list[dict], holdings: list[dict], call_ts: int, supply, fdv, flags=()) -> list[dict]:
    """Per trader early in a token at its call moment: board-wallet buys in the KOL_LOOKBACK_S up to the call
    (kol_trade), and holder-check rows seen by then that are entries (not old bags, not dust) and not sold by then.
    share_pct: the share of the supply their wallets held at the last holder check (supply unknown: None; buys only,
    never seen holding: 0). flagged: on the owner's red-flag list. Side wallets count as their trader."""
    by: dict[str, dict] = {}

    def entry(trader, name):
        return by.setdefault(trader, {"trader": trader, "name": name, "flagged": is_flagged(trader, name, flags),
                                      "buys": 0, "buy_sol": 0.0, "first_ts": None, "wallets": set(), "side_wallets": 0,
                                      "held_raw": 0})
    for t in trades:
        if t["side"] != "buy" or not call_ts - KOL_LOOKBACK_S <= t["ts"] <= call_ts:
            continue
        e = entry(t["trader"], t.get("name"))
        e["buys"] += 1
        e["buy_sol"] += t["sol"]
        e["wallets"].add(t["wallet"])
        e["first_ts"] = min(filter(None, [e["first_ts"], t["ts"]]))
    for h in real_holdings(holdings, supply, fdv):
        if h.get("baseline") or h["first_seen"] > call_ts or (h["sold_ts"] is not None and h["sold_ts"] <= call_ts):
            continue
        e = entry(h["trader"], h.get("name"))
        if h["wallet"] not in e["wallets"] and h.get("role") == "side":
            e["side_wallets"] += 1
        e["wallets"].add(h["wallet"])
        e["held_raw"] += h["amount"] or 0
        e["first_ts"] = min(filter(None, [e["first_ts"], h["first_seen"]]))
    out = []
    for e in by.values():
        e["wallets"] = len(e["wallets"])
        e["buy_sol"] = round(e["buy_sol"], 3)
        e["share_pct"] = round(100 * e["held_raw"] / supply, 4) if supply else None
        out.append(e)
    return sorted(out, key=lambda e: (-(e["share_pct"] or 0), -e["buy_sol"]))


def red_flag_summary(early: list[dict]) -> dict:
    """early_traders rows -> the columns saved per call moment: flagged vs other traders, count and supply share."""
    def part(rows):
        shares = [r["share_pct"] for r in rows if r["share_pct"] is not None]
        return len(rows), (round(sum(shares), 4) if shares or not rows else None)
    fl = [e for e in early if e["flagged"]]
    ot = [e for e in early if not e["flagged"]]
    (fn, fs), (on, os_) = part(fl), part(ot)
    return {"flagged_n": fn, "flagged_share": fs, "other_n": on, "other_share": os_,
            "flagged": [e.get("name") or e["trader"] for e in fl]}


def exit_record(listings: list[dict], trades: dict[str, list[dict]], holdings: dict[str, list[dict]],
                flags=()) -> dict[str, dict]:
    """Per trader, from our own data (not the red-flag list): of the decided listed tokens they were early in (bought
    or held up to RECORD_EARLY_S after the listing, as `Runners.record`), how many ran, reached 2x, stayed under 2x
    or were lost (under half the call price); and how fast they sold: entry (first buy / first seen holding) to the
    first sell (kol_trade sell, or a holder check showing the position sold) within the 24 h window. Sells are only
    seen on hot tokens (swap reads) and holder-checked tokens, so an unseen exit is not proof of holding."""
    out: dict[str, dict] = {}
    for li in listings:
        if li.get("runner") is None:
            continue
        lo, hi, end = li["first_ts"] - KOL_LOOKBACK_S, li["first_ts"] + RECORD_EARLY_S, li["first_ts"] + RUNNER_WINDOW_S
        mult = (li["peak_price"] / li["first_price"]) if li.get("first_price") and li.get("peak_price") else None
        per: dict[str, dict] = {}
        ts_ = trades.get(li["mint"], [])
        for t in ts_:
            if t["side"] == "buy" and lo <= t["ts"] <= hi:
                p = per.setdefault(t["trader"], {"name": t.get("name"), "entry": t["ts"], "exit": None})
                p["entry"] = min(p["entry"], t["ts"])
        for h in holdings.get(li["mint"], []):
            if not h.get("baseline") and h["first_seen"] <= hi:
                p = per.setdefault(h["trader"], {"name": h.get("name"), "entry": h["first_seen"], "exit": None})
                p["entry"] = min(p["entry"], h["first_seen"])
        for trader, p in per.items():
            sells = [t["ts"] for t in ts_ if t["trader"] == trader and t["side"] == "sell" and p["entry"] <= t["ts"] <= end]
            sells += [h["sold_ts"] for h in holdings.get(li["mint"], []) if h["trader"] == trader and not h.get("baseline")
                      and h["sold_ts"] and p["entry"] <= h["sold_ts"] <= end]
            p["exit"] = min(sells) if sells else None
            e = out.setdefault(trader, {"trader": trader, "name": p["name"], "flagged": is_flagged(trader, p["name"], flags),
                                        "tokens": 0, "runners": 0, "two_x": 0, "under_2x": 0, "lost": 0, "sold": 0,
                                        "quick_exits": 0, "hold_mins": []})
            e["tokens"] += 1
            e["runners"] += li["runner"] == 1
            e["lost"] += bool(li.get("lost_ts"))
            if mult and mult >= TWO_X:
                e["two_x"] += 1
            elif not li.get("lost_ts"):
                e["under_2x"] += 1
            if p["exit"] is not None:
                e["sold"] += 1
                e["quick_exits"] += p["exit"] - p["entry"] <= QUICK_EXIT_S
                e["hold_mins"].append(round((p["exit"] - p["entry"]) / 60, 1))
    for e in out.values():
        hm = sorted(e.pop("hold_mins"))
        e["median_hold_min"] = (hm[len(hm) // 2] if len(hm) % 2 else (hm[len(hm) // 2 - 1] + hm[len(hm) // 2]) / 2) if hm else None
    return out


def launch_bundle(rows: list[dict], mint: str, slots: int = BUNDLE_SLOTS) -> dict:
    """A token's oldest swap rows (Solscan, ascending) -> its launch bundle: {"launch_slot", "launch_ts", "wallets":
    {wallet: {"slot": slots after the launch block, "bought": raw tokens bought in the window}}, "last_slot": the
    latest slot read}. The launch block = the first slot with a buy of `mint`; the window = it and the next
    `slots`-1 slots. Sells and other tokens' swaps are left out. No buy: launch_slot None, no wallets."""
    buys = []
    last = None
    for r in rows:
        slot, w = r.get("block_id"), r.get("from_address")
        if not isinstance(slot, int):
            continue
        last = slot if last is None else max(last, slot)
        ro = r.get("routers") or {}
        if r.get("activity_type") not in ("ACTIVITY_TOKEN_SWAP", "ACTIVITY_AGG_TOKEN_SWAP") or not _valid_mint(w):
            continue
        if ro.get("token2") != mint or ro.get("token1") == mint:
            continue
        try:
            amt = int(str(ro.get("amount2") or 0).split(".")[0])
        except ValueError:
            amt = 0
        buys.append((slot, w, amt, r.get("block_time")))
    if not buys:
        return {"launch_slot": None, "launch_ts": None, "wallets": {}, "last_slot": last}
    first = min(b[0] for b in buys)
    ts = next((b[3] for b in buys if b[0] == first and isinstance(b[3], (int, float))), None)
    wallets: dict[str, dict] = {}
    for slot, w, amt, _ in buys:
        if slot - first >= slots:
            continue
        e = wallets.setdefault(w, {"slot": slot - first, "bought": 0})
        e["slot"] = min(e["slot"], slot - first)
        e["bought"] += max(amt, 0)
    return {"launch_slot": first, "launch_ts": int(ts) if ts else None, "wallets": wallets, "last_slot": last}


def bundle_summary(wallets: dict[str, dict], held: dict[str, int], supply) -> dict:
    """Launch-bundle wallets + what each holds now (raw; a wallet missing from `held` = unknown) -> the logged
    figures: n1/n3 (wallets in the launch block / the window), held1_pct/held3_pct (their holdings, % of supply),
    bought1_pct/bought3_pct, unknown_n. Percentages None without a supply."""
    sup = supply if isinstance(supply, (int, float)) and supply > 0 else None
    one = [w for w, e in wallets.items() if e["slot"] == 0]

    def pct(ws, f):
        return round(100.0 * sum(f(w) for w in ws) / sup, 3) if sup else None
    return {"n1": len(one), "n3": len(wallets),
            "held1_pct": pct(one, lambda w: held.get(w, 0)), "held3_pct": pct(wallets, lambda w: held.get(w, 0)),
            "bought1_pct": pct(one, lambda w: wallets[w]["bought"]),
            "bought3_pct": pct(wallets, lambda w: wallets[w]["bought"]),
            "unknown_n": sum(1 for w in wallets if w not in held)}


def evidence_packet(row: dict) -> dict:
    """What the AI layer will read for one board token (later): the scripts' numbers and the KOL trades with their
    signatures. The model may only re-rank within bounds and explain, citing these signatures."""
    return {"mint": row["mint"], "symbol": row.get("symbol"), "score": row["score"], "parts": row["parts"],
            "flags": row["flags"], "market": {k: row.get(k) for k in ("fdv", "liq", "vol_m5", "vol_h1", "buyers_m5",
                                                                       "chg_m5", "chg_h1", "created")},
            "kols": [{"trader": k["trader"], "name": k.get("name"), "bought_sol": k["bought"], "sold_sol": k["sold"],
                      "first_ts": k["first"], "signatures": k["sigs"][:10]} for k in row["kols"]],
            "hidden": [{"trader": h["trader"], "name": h.get("name"), "side_wallets": h["side"],
                        "first_seen": h["side_first"], "sold_wallets": h["side_sold"], "public_in": h["public_in"]}
                       for h in row.get("hidden", [])]}


# --- storage

def _decide(r: dict, price: float | None, now: int) -> dict:
    """An open listing / 80+ row (peak already raised by this price): runner once it made RUNNER_MULT x with a
    RUNNER_PEAK_FDV peak; lost once it trades under LOST_BELOW of its call price; not a runner once the window ends."""
    first, peak = r.get("first_price"), r.get("peak_price")
    if first and peak and peak / first >= RUNNER_MULT and (r.get("peak_fdv") or 0) >= RUNNER_PEAK_FDV:
        return {"runner": 1}
    if first and price is not None and price < first * LOST_BELOW and now - r["first_ts"] <= RUNNER_WINDOW_S:
        return {"runner": 0, "lost_ts": now}
    if now - r["first_ts"] > RUNNER_WINDOW_S:
        return {"runner": 0}
    return {}


class RunnerStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._db:
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS kol_trade (sig TEXT NOT NULL, wallet TEXT NOT NULL, mint TEXT NOT NULL,
                  side TEXT NOT NULL, sol REAL NOT NULL, ts INTEGER NOT NULL, trader TEXT NOT NULL, name TEXT,
                  PRIMARY KEY (sig, wallet, mint, side));
                CREATE INDEX IF NOT EXISTS kol_trade_mint ON kol_trade (mint, ts);
                CREATE INDEX IF NOT EXISTS kol_trade_ts ON kol_trade (ts);
                CREATE TABLE IF NOT EXISTS listing (mint TEXT PRIMARY KEY, symbol TEXT, first_ts INTEGER NOT NULL,
                  first_price REAL, first_fdv REAL, first_score REAL, kols TEXT, peak_price REAL, peak_fdv REAL,
                  peak_ts INTEGER, last_check INTEGER, runner INTEGER, list TEXT);
                CREATE TABLE IF NOT EXISTS snapshot (ts INTEGER PRIMARY KEY, board TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS token_image (mint TEXT PRIMARY KEY, url TEXT, data BLOB, ctype TEXT,
                  fetched INTEGER);
                CREATE TABLE IF NOT EXISTS holding (mint TEXT NOT NULL, wallet TEXT NOT NULL, trader TEXT NOT NULL,
                  name TEXT, role TEXT NOT NULL, amount INTEGER NOT NULL, peak INTEGER NOT NULL, first_seen INTEGER NOT NULL,
                  last_seen INTEGER NOT NULL, sold_ts INTEGER, PRIMARY KEY (mint, wallet));
                CREATE TABLE IF NOT EXISTS strong (id INTEGER PRIMARY KEY, mint TEXT NOT NULL, symbol TEXT,
                  first_ts INTEGER NOT NULL, first_score REAL, first_price REAL, first_fdv REAL, kols TEXT, parts TEXT,
                  peak_price REAL, peak_fdv REAL, peak_ts INTEGER, last_check INTEGER, runner INTEGER);
                CREATE INDEX IF NOT EXISTS strong_mint ON strong (mint, first_ts);
                CREATE TABLE IF NOT EXISTS holder_check (mint TEXT PRIMARY KEY, ts INTEGER NOT NULL,
                  complete INTEGER NOT NULL, pages INTEGER NOT NULL, holders INTEGER NOT NULL, supply INTEGER);
                CREATE TABLE IF NOT EXISTS rugcheck (mint TEXT NOT NULL, moment TEXT NOT NULL, ref INTEGER NOT NULL,
                  call_ts INTEGER NOT NULL, fetched_ts INTEGER, tries INTEGER NOT NULL DEFAULT 0, error TEXT,
                  score REAL, score_norm REAL, risks TEXT, insiders INTEGER, top10_pct REAL, creator_tokens INTEGER,
                  launchpad TEXT, lp_locked_pct REAL, rugged INTEGER, holders INTEGER, liquidity REAL,
                  PRIMARY KEY (mint, moment, ref));
                CREATE TABLE IF NOT EXISTS bundle (mint TEXT NOT NULL, moment TEXT NOT NULL, ref INTEGER NOT NULL,
                  call_ts INTEGER NOT NULL, fetched_ts INTEGER, tries INTEGER NOT NULL DEFAULT 0, error TEXT,
                  launch_slot INTEGER, launch_ts INTEGER, cut INTEGER, supply INTEGER, n1 INTEGER, n3 INTEGER,
                  held1_pct REAL, held3_pct REAL, bought1_pct REAL, bought3_pct REAL, unknown_n INTEGER,
                  wallets TEXT, PRIMARY KEY (mint, moment, ref));
                CREATE TABLE IF NOT EXISTS redflag (mint TEXT NOT NULL, moment TEXT NOT NULL, ref INTEGER NOT NULL,
                  call_ts INTEGER NOT NULL, flags_n INTEGER NOT NULL, supply INTEGER, checked_ts INTEGER,
                  flagged_n INTEGER NOT NULL, flagged_share REAL, flagged TEXT, other_n INTEGER NOT NULL,
                  other_share REAL, traders TEXT, PRIMARY KEY (mint, moment, ref));
            """)
            self._db.execute("CREATE TABLE IF NOT EXISTS strong_sample (strong_id INTEGER NOT NULL, ts INTEGER NOT NULL, "
                             "score REAL, price REAL, fdv REAL, liq REAL, vol_m5 REAL, spike_x REAL, buyers_m5 REAL, "
                             "kols INTEGER, hidden INTEGER, parts TEXT, flags TEXT, PRIMARY KEY (strong_id, ts))")
            scols = {r[1] for r in self._db.execute("PRAGMA table_info(strong)")}
            for col, ddl in (("peak_score", "REAL"), ("peak_score_ts", "INTEGER"), ("secs_80", "INTEGER NOT NULL DEFAULT 0"),
                             ("last_seen", "INTEGER"), ("last_sample", "INTEGER"), ("flags", "TEXT"),
                             ("last_price", "REAL"), ("last_fdv", "REAL"), ("last_price_ts", "INTEGER"),
                             ("hot_ts", "INTEGER"), ("hot_price", "REAL"), ("lead_vol", "REAL"), ("quiet_since", "INTEGER"),
                             ("closed_ts", "INTEGER")):
                if col not in scols:   # rows from before peak scores: start from the score at the flag
                    self._db.execute(f"ALTER TABLE strong ADD COLUMN {col} {ddl}")
            if "lost_ts" not in scols:
                self._db.execute("ALTER TABLE strong ADD COLUMN lost_ts INTEGER")
            if "x3_ts" not in scols:   # leads already at 3x before this column: marked done, so nothing old is sent
                self._db.execute("ALTER TABLE strong ADD COLUMN x3_ts INTEGER")
                self._db.execute("UPDATE strong SET x3_ts=COALESCE(peak_ts, first_ts) WHERE first_price>0 AND "
                                 "peak_price>=first_price*?", (THREE_X,))
            lcols = {r[1] for r in self._db.execute("PRAGMA table_info(listing)")}
            if "lost_ts" not in lcols:
                self._db.execute("ALTER TABLE listing ADD COLUMN lost_ts INTEGER")
            for tb, have in (("listing", lcols), ("strong", scols)):
                if "drained_ts" not in have:
                    self._db.execute(f"ALTER TABLE {tb} ADD COLUMN drained_ts INTEGER")
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(holding)")}
            if "baseline" not in cols:   # rows from before the old-bags rule: treated as old bags
                self._db.execute("ALTER TABLE holding ADD COLUMN baseline INTEGER NOT NULL DEFAULT 1")

    def add_trade(self, sig, wallet, mint, side, sol, ts, trader, name) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO kol_trade VALUES (?,?,?,?,?,?,?,?)",
                             (sig, wallet, mint, side, float(sol), int(ts), trader, name))

    def trades_since(self, since: int) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM kol_trade WHERE ts>=? ORDER BY ts", (since,))]

    def trades_of(self, mint: str, lo: int, hi: int) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT * FROM kol_trade WHERE mint=? AND ts>=? AND ts<=? ORDER BY ts", (mint, lo, hi))]

    def listing(self, mint: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM listing WHERE mint=?", (mint,)).fetchone()
        return dict(r) if r else None

    def add_listing(self, row: dict, now: int, which: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO listing (mint, symbol, first_ts, first_price, first_fdv, first_score, "
                             "kols, peak_price, peak_fdv, peak_ts, last_check, list) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                             (row["mint"], row.get("symbol"), now, row.get("price"), row.get("fdv"), row["score"],
                              json.dumps([k["trader"] for k in row["kols"]]), row.get("price"), row.get("fdv"), now, now, which))

    def open_listings(self, now: int) -> list[dict]:
        """Undecided listings, and runners still inside their window (their peak is still followed)."""
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM listing WHERE runner IS NULL OR (runner=1 AND first_ts>=?)",
                                                     (now - RUNNER_WINDOW_S,))]

    def add_strong(self, row: dict, now: int) -> dict | None:
        """Log a token at STRONG_SCORE+ (once a day per token). Returns the new log row, or None if already logged."""
        with self._lock, self._db:
            last = self._db.execute("SELECT first_ts FROM strong WHERE mint=? ORDER BY first_ts DESC LIMIT 1",
                                    (row["mint"],)).fetchone()
            if last and now - last[0] < RUNNER_WINDOW_S:
                return None
            traders = [k.get("name") or k["trader"] for k in row.get("kols", [])]
            traders += [h.get("name") or h["trader"] for h in row.get("hidden", []) if h.get("side_held") or h.get("public_in")
                        if (h.get("name") or h["trader"]) not in traders]
            cur = self._db.execute(
                "INSERT INTO strong (mint, symbol, first_ts, first_score, first_price, first_fdv, kols, parts, peak_price, "
                "peak_fdv, peak_ts, last_check, peak_score, peak_score_ts, flags, lead_vol, last_price, last_fdv, last_price_ts) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["mint"], row.get("symbol"), now, row["score"], row.get("price"), row.get("fdv"), json.dumps(traders),
                 json.dumps(row.get("parts") or {}), row.get("price"), row.get("fdv"), now, now, row["score"], now,
                 json.dumps(row.get("flags") or []), row.get("vol_m5"), row.get("price"), row.get("fdv"), now))
            return dict(self._db.execute("SELECT * FROM strong WHERE id=?", (cur.lastrowid,)).fetchone())

    def track_strong(self, rows: list[dict], now: int) -> None:
        """This pass's board rows -> the open 80+ log entries (within 24 h of their flag): peak score, time at 80+,
        and a sample every STRONG_SAMPLE_S. One transaction a pass."""
        by = {r["mint"]: r for r in rows}
        with self._lock, self._db:
            open_ = [dict(x) for x in self._db.execute("SELECT * FROM strong WHERE first_ts>=?", (now - RUNNER_WINDOW_S,))]
            for st in open_:
                r = by.get(st["mint"])
                is_open = st["runner"] is None and st["closed_ts"] is None
                if r is None:   # off the board: closed once it's been gone OFF_BOARD_S with its last price under water
                    seen = st["last_seen"] or st["first_ts"]
                    if is_open and now - seen >= OFF_BOARD_S and st["last_price"] and st["first_price"] \
                            and st["last_price"] < st["first_price"]:
                        self._db.execute("UPDATE strong SET closed_ts=? WHERE id=?", (now, st["id"]))
                    continue
                upd = {"last_seen": now}
                if r.get("price") and st["runner"] != 0 and st["closed_ts"] is None:   # frozen once closed
                    upd.update(last_price=r["price"], last_fdv=r.get("fdv"), last_price_ts=now)
                if is_open:
                    quiet = (st["lead_vol"] and (r.get("vol_m5") or 0) < QUIET_VOL * st["lead_vol"]
                             and r.get("price") and st["first_price"] and r["price"] < st["first_price"])
                    upd["quiet_since"] = (st["quiet_since"] or now) if quiet else None
                    if quiet and now - upd["quiet_since"] >= QUIET_S:
                        upd["closed_ts"] = now   # the buying stopped and it's under water: closed
                if st["hot_ts"] is None and is_open and is_hot(r["score"], st["first_score"]):
                    upd.update(hot_ts=now, hot_price=r.get("price"))   # when Sherlock first showed it as Hot
                if st["peak_score"] is None or r["score"] > st["peak_score"]:
                    upd.update(peak_score=r["score"], peak_score_ts=now)
                if r["score"] >= STRONG_SCORE and st["last_seen"] and 0 < now - st["last_seen"] <= STRONG_GAP_S:
                    upd["secs_80"] = (st["secs_80"] or 0) + now - st["last_seen"]
                if st["last_sample"] is None or now - st["last_sample"] >= STRONG_SAMPLE_S:
                    upd["last_sample"] = now
                    self._db.execute("INSERT OR IGNORE INTO strong_sample VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                     (st["id"], now, r["score"], r.get("price"), r.get("fdv"), r.get("liq"), r.get("vol_m5"),
                                      r.get("spike_x"), r.get("buyers_m5"), len(r.get("kols") or []),
                                      sum(1 for h in r.get("hidden") or [] if h.get("side_held")),
                                      json.dumps(r.get("parts") or {}), json.dumps(r.get("flags") or [])))
                self._db.execute("UPDATE strong SET " + ", ".join(f"{k}=?" for k in upd) + " WHERE id=?",
                                 (*upd.values(), st["id"]))

    def second_wave(self, mint: str, now: int) -> bool:
        """A new 80+ call would be due (the last one is over RUNNER_WINDOW_S old) but a call in the last SECOND_WAVE_S
        already reached 2x: it isn't called again."""
        with self._lock:
            last = self._db.execute("SELECT MAX(first_ts) FROM strong WHERE mint=?", (mint,)).fetchone()[0]
            if last is None or now - last < RUNNER_WINDOW_S:
                return False
            return self._db.execute("SELECT 1 FROM strong WHERE mint=? AND first_ts>=? AND first_price>0 AND "
                                    "peak_price>=first_price*?", (mint, now - SECOND_WAVE_S, TWO_X)).fetchone() is not None

    def claim_three_x(self, now: int) -> list[dict]:
        """80+ log rows whose peak first reached THREE_X their lead price inside their window: stamped x3_ts=now and
        returned, each once ever (the peak only rises from real pools: drained / isSus prices never count)."""
        with self._lock, self._db:
            rows = [dict(r) for r in self._db.execute(
                "SELECT * FROM strong WHERE x3_ts IS NULL AND first_ts>=? AND first_price>0 AND peak_price>=first_price*?",
                (now - RUNNER_WINDOW_S, THREE_X))]
            for r in rows:
                self._db.execute("UPDATE strong SET x3_ts=? WHERE id=? AND x3_ts IS NULL", (now, r["id"]))
                r["x3_ts"] = now
        return rows

    def strong_samples(self, strong_id: int) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM strong_sample WHERE strong_id=? ORDER BY ts",
                                                     (strong_id,))]

    def open_strong(self, now: int | None = None) -> list[dict]:
        """Undecided 80+ rows; with `now`, also runners still inside their window (peak still followed)."""
        with self._lock:
            if now is None:
                return [dict(r) for r in self._db.execute("SELECT * FROM strong WHERE runner IS NULL")]
            return [dict(r) for r in self._db.execute("SELECT * FROM strong WHERE runner IS NULL OR (runner=1 AND first_ts>=?)",
                                                     (now - RUNNER_WINDOW_S,))]

    def strong_since(self, since: int) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM strong WHERE first_ts>=? ORDER BY first_ts DESC",
                                                     (since,))]

    def strong_decided(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM strong WHERE runner IS NOT NULL")]

    @staticmethod
    def _price_update(r: dict, price: float | None, fdv: float | None, now: int, liq: float | None, sus: bool) -> dict:
        """One open row (listing or 80+) and a newer price -> the columns to update: peak (only from a pool with real
        liquidity), then the decision (runner / lost / drained / window over)."""
        upd: dict = {"last_check": now}
        drained = liq is not None and liq < DRAINED_LIQ
        real = not sus and (liq is None or liq >= PEAK_MIN_LIQ)
        if now - r["first_ts"] <= RUNNER_WINDOW_S and real:
            if price is not None and (r["peak_price"] is None or price > r["peak_price"]):
                upd.update(peak_price=price, peak_ts=now)
            if fdv is not None and (r["peak_fdv"] is None or fdv > r["peak_fdv"]):
                upd["peak_fdv"] = fdv
        r = {**r, **upd}
        if r["runner"] is None and drained and now - r["first_ts"] <= RUNNER_WINDOW_S:
            dec = _decide(r, None, now)          # a runner made before the drain stays a runner
            return {**upd, **(dec or {"runner": 0, "lost_ts": now, "drained_ts": now})}
        return {**upd, **_decide(r, price if real else None, now)}

    def _see_strong(self, mint: str, price: float | None, fdv: float | None, now: int, liq: float | None = None,
                    sus: bool = False) -> None:
        """The 80+ log's open rows for this token: same runner rule as listings, from the 80+ moment's price."""
        with self._lock, self._db:
            for r in [dict(x) for x in self._db.execute("SELECT * FROM strong WHERE mint=? AND (runner IS NULL OR "
                                                        "(runner=1 AND first_ts>=?))", (mint, now - RUNNER_WINDOW_S))]:
                upd = self._price_update(r, price, fdv, now, liq, sus)
                if price is not None and r.get("closed_ts") is None:
                    upd.update(last_price=price, last_fdv=fdv, last_price_ts=now)
                self._db.execute("UPDATE strong SET " + ", ".join(f"{k}=?" for k in upd) + " WHERE id=?",
                                 (*upd.values(), r["id"]))

    def see_price(self, mint: str, price: float | None, fdv: float | None, now: int, liq: float | None = None,
                  sus: bool = False) -> None:
        """A newer price for a listed token: raise its peak; decide it (runner / not) when it can be decided.
        `liq` (USD in the pool the price came from) and `sus` (Jupiter's audit flag) guard against drained pools."""
        self._see_strong(mint, price, fdv, now, liq, sus)
        li = self.listing(mint)
        if li is None or li["runner"] == 0 or li["runner"] == 1 and now - li["first_ts"] > RUNNER_WINDOW_S:
            return   # decided; a runner's peak is still followed inside its window
        upd = self._price_update(li, price, fdv, now, liq, sus)
        with self._lock, self._db:
            self._db.execute("UPDATE listing SET " + ", ".join(f"{k}=?" for k in upd) + " WHERE mint=?",
                             (*upd.values(), mint))

    def listings_since(self, since: int) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM listing WHERE first_ts>=? ORDER BY first_ts DESC",
                                                     (since,))]

    def decided(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM listing WHERE runner IS NOT NULL")]

    def save_snapshot(self, now: int, board: dict) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO snapshot VALUES (?,?)", (now, json.dumps(board, separators=(",", ":"))))

    def last_snapshot(self) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT board FROM snapshot ORDER BY ts DESC LIMIT 1").fetchone()
        return json.loads(r[0]) if r else None

    def set_image_urls(self, pairs: list[tuple[str, str]]) -> None:
        """Many tokens' picture URLs in one transaction (one commit a pass, not one per token)."""
        pairs = [(m, u) for m, u in pairs if u]
        if not pairs:
            return
        with self._lock, self._db:
            self._db.executemany("INSERT INTO token_image (mint, url) VALUES (?,?) ON CONFLICT(mint) DO UPDATE SET "
                                 "url=excluded.url, data=CASE WHEN token_image.url=excluded.url THEN token_image.data END, "
                                 "fetched=CASE WHEN token_image.url=excluded.url THEN token_image.fetched END "
                                 "WHERE token_image.url IS NOT excluded.url", pairs)

    def last_holder_check(self, mint: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM holder_check WHERE mint=?", (mint,)).fetchone()
        return dict(r) if r else None

    def save_holdings(self, mint: str, found: dict[str, tuple[int, dict]], complete: bool, pages: int, holders: int,
                      supply: int | None, now: int, created: int | None = None, fdv: float | None = None,
                      recent: set[str] | None = None) -> None:
        """One holder check: `found` = board wallets holding it {wallet: (raw amount, {trader, name, role})}.
        New holders start now; a holder under SELL_DROP of its peak, or (on a complete list) gone, has sold.
        A new holder worth under HOLD_MIN_USD is dust and not kept; one found on a token's first check (or after a
        gap) when the token is over a day old is an old bag (baseline = 1): it may sell, it never counts as an entry.
        Wallets in `recent` traded the token lately (last_activity) and are entries, never old bags."""
        recent = recent or set()
        with self._lock, self._db:
            old = {r["wallet"]: dict(r) for r in self._db.execute("SELECT * FROM holding WHERE mint=?", (mint,))}
            fresh, old_token = self._baseline_check(mint, now, created)
            for w, (amt, who) in found.items():
                o = old.get(w)
                if o is None or o["sold_ts"] is not None and amt > (o["amount"] or 0):
                    if holding_usd(amt, supply, fdv) is not None and holding_usd(amt, supply, fdv) < HOLD_MIN_USD:
                        continue   # dust (airdrops, leftovers): not a position
                    first, peak, sold = (now if o is None or (o["amount"] or 0) == 0 else o["first_seen"]), amt, None
                    base = int(fresh and old_token and w not in recent)
                else:
                    first, peak = o["first_seen"], max(o["peak"], amt)
                    sold = o["sold_ts"] or (now if amt < SELL_DROP * peak else None)
                    base = o["baseline"]
                self._db.execute("INSERT OR REPLACE INTO holding (mint, wallet, trader, name, role, amount, peak, first_seen, "
                                 "last_seen, sold_ts, baseline) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                 (mint, w, who["trader"], who.get("name"), who.get("role", "kol"), amt, peak, first, now, sold, base))
            if complete:
                for w, o in old.items():
                    if w not in found and (o["amount"] or 0) > 0:
                        self._db.execute("UPDATE holding SET amount=0, sold_ts=COALESCE(sold_ts, ?) WHERE mint=? AND wallet=?",
                                         (now, mint, w))
            self._db.execute("INSERT OR REPLACE INTO holder_check VALUES (?,?,?,?,?,?)",
                             (mint, now, int(complete), pages, holders, supply))

    def _baseline_check(self, mint: str, now: int, created: int | None) -> tuple[bool, bool]:
        prev = self._db.execute("SELECT ts FROM holder_check WHERE mint=?", (mint,)).fetchone()
        return (prev is None or now - prev[0] > BASELINE_GAP_S), (created is None or now - created > BASELINE_AGE_S)

    def baseline_candidates(self, mint: str, wallets: list[str], now: int, created: int | None) -> list[str]:
        """The wallets a check would call old bags: new holders (or re-buyers) on a first check or after a gap, when
        the token is over a day old."""
        with self._lock:
            fresh, old_token = self._baseline_check(mint, now, created)
            if not (fresh and old_token):
                return []
            held = {r[0] for r in self._db.execute("SELECT wallet FROM holding WHERE mint=? AND sold_ts IS NULL "
                                                     "AND amount > 0", (mint,))}
        return [w for w in wallets if w not in held]

    def supplies(self, mints: list[str]) -> dict[str, int]:
        """Raw supply per mint from the last holder checks (for holding values)."""
        if not mints:
            return {}
        with self._lock:
            return {r[0]: r[1] for r in self._db.execute(
                f"SELECT mint, supply FROM holder_check WHERE supply IS NOT NULL AND mint IN ({','.join('?' * len(mints))})", mints)}

    def holdings(self, mint: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM holding WHERE mint=?", (mint,))]

    def holdings_for(self, mints: list[str]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        if not mints:
            return out
        with self._lock:
            for r in self._db.execute(f"SELECT * FROM holding WHERE mint IN ({','.join('?' * len(mints))})", mints):
                out.setdefault(r["mint"], []).append(dict(r))
        return out

    def set_image_url(self, mint: str, url: str | None) -> None:
        """Remember where a token's picture is (from the market data); a changed URL drops the cached copy."""
        if not url:
            return
        with self._lock, self._db:
            self._db.execute("INSERT INTO token_image (mint, url) VALUES (?,?) ON CONFLICT(mint) DO UPDATE SET "
                             "url=excluded.url, data=CASE WHEN token_image.url=excluded.url THEN token_image.data END, "
                             "fetched=CASE WHEN token_image.url=excluded.url THEN token_image.fetched END", (mint, url))

    def image(self, mint: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM token_image WHERE mint=?", (mint,)).fetchone()
        return dict(r) if r else None

    def save_image(self, mint: str, data: bytes | None, ctype: str | None, now: int) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE token_image SET data=?, ctype=?, fetched=? WHERE mint=?", (data, ctype, now, mint))

    # RugCheck shadow log: one row per (mint, moment, ref): moment "listing" (ref = listing first_ts) or "strong"
    # (ref = the 80+ log row id). Pending until read (fetched_ts) or given up (error).
    def add_rugcheck(self, mint: str, moment: str, ref: int, call_ts: int) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO rugcheck (mint, moment, ref, call_ts) VALUES (?,?,?,?)",
                             (mint, moment, int(ref), int(call_ts)))

    def rugcheck_pending(self, limit: int = 20) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT * FROM rugcheck WHERE fetched_ts IS NULL AND error IS NULL ORDER BY call_ts LIMIT ?", (limit,))]

    def save_rugcheck(self, mint: str, moment: str, ref: int, now: int, got: dict | None = None,
                      error: str | None = None, tried: bool = True) -> None:
        """A read report (`got`, from parse_rugcheck), or a final error, or (error None, got None) one more try used."""
        with self._lock, self._db:
            if got is not None:
                self._db.execute(
                    "UPDATE rugcheck SET fetched_ts=?, tries=tries+1, error=NULL, score=?, score_norm=?, risks=?, insiders=?, "
                    "top10_pct=?, creator_tokens=?, launchpad=?, lp_locked_pct=?, rugged=?, holders=?, liquidity=? "
                    "WHERE mint=? AND moment=? AND ref=?",
                    (now, got["score"], got["score_norm"], json.dumps(got["risks"]), got["insiders"], got["top10_pct"],
                     got["creator_tokens"], got["launchpad"], got["lp_locked_pct"], got["rugged"], got["holders"],
                     got["liquidity"], mint, moment, int(ref)))
            else:
                self._db.execute("UPDATE rugcheck SET tries=tries+?, error=? WHERE mint=? AND moment=? AND ref=?",
                                 (int(tried), error, mint, moment, int(ref)))

    def rugcheck_rows(self, moment: str | None = None) -> list[dict]:
        with self._lock:
            q, a = ("SELECT * FROM rugcheck WHERE moment=?", (moment,)) if moment else ("SELECT * FROM rugcheck", ())
            return [dict(r) for r in self._db.execute(q + " ORDER BY call_ts", a)]

    # Red-flag holders shadow log: one row per (mint, moment, ref), same keys as the RugCheck log, written at the
    # call moment from the board's own tables (no API calls).
    def add_redflag(self, mint: str, moment: str, ref: int, call_ts: int, early: list[dict], flags_n: int,
                    supply, checked_ts) -> None:
        s = red_flag_summary(early)
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO redflag VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (mint, moment, int(ref), int(call_ts), flags_n, supply, checked_ts, s["flagged_n"],
                              s["flagged_share"], json.dumps(s["flagged"]), s["other_n"], s["other_share"],
                              json.dumps(early, separators=(",", ":"))))

    def redflag_rows(self, moment: str | None = None) -> list[dict]:
        with self._lock:
            q, a = ("SELECT * FROM redflag WHERE moment=?", (moment,)) if moment else ("SELECT * FROM redflag", ())
            return [dict(r) for r in self._db.execute(q + " ORDER BY call_ts", a)]

    # Bundle shadow log: one row per (mint, moment, ref), same keys as the RugCheck log; pending until read.
    def add_bundle(self, mint: str, moment: str, ref: int, call_ts: int) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO bundle (mint, moment, ref, call_ts) VALUES (?,?,?,?)",
                             (mint, moment, int(ref), int(call_ts)))

    def bundle_pending(self, limit: int = 20) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT * FROM bundle WHERE fetched_ts IS NULL AND error IS NULL ORDER BY call_ts LIMIT ?", (limit,))]

    def bundle_known(self, mint: str) -> dict | None:
        """A read row of this mint (its launch wallets don't change: reused, no Solscan call)."""
        with self._lock:
            r = self._db.execute("SELECT * FROM bundle WHERE mint=? AND fetched_ts IS NOT NULL AND launch_slot IS NOT NULL "
                                 "ORDER BY fetched_ts DESC LIMIT 1", (mint,)).fetchone()
        return dict(r) if r else None

    def save_bundle(self, mint: str, moment: str, ref: int, now: int, got: dict | None = None,
                    error: str | None = None, tried: bool = True) -> None:
        with self._lock, self._db:
            if got is not None:
                self._db.execute(
                    "UPDATE bundle SET fetched_ts=?, tries=tries+1, error=NULL, launch_slot=?, launch_ts=?, cut=?, "
                    "supply=?, n1=?, n3=?, held1_pct=?, held3_pct=?, bought1_pct=?, bought3_pct=?, unknown_n=?, wallets=? "
                    "WHERE mint=? AND moment=? AND ref=?",
                    (now, got["launch_slot"], got["launch_ts"], int(bool(got["cut"])), got["supply"], got["n1"],
                     got["n3"], got["held1_pct"], got["held3_pct"], got["bought1_pct"], got["bought3_pct"],
                     got["unknown_n"], json.dumps(got["wallets"], separators=(",", ":")), mint, moment, int(ref)))
            else:
                self._db.execute("UPDATE bundle SET tries=tries+?, error=? WHERE mint=? AND moment=? AND ref=?",
                                 (int(tried), error, mint, moment, int(ref)))

    def bundle_rows(self, moment: str | None = None) -> list[dict]:
        with self._lock:
            q, a = ("SELECT * FROM bundle WHERE moment=?", (moment,)) if moment else ("SELECT * FROM bundle", ())
            return [dict(r) for r in self._db.execute(q + " ORDER BY call_ts", a)]

    def trades_for(self, mints: list[str]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        if not mints:
            return out
        with self._lock:
            for r in self._db.execute(f"SELECT * FROM kol_trade WHERE mint IN ({','.join('?' * len(mints))}) ORDER BY ts", mints):
                out.setdefault(r["mint"], []).append(dict(r))
        return out

    def prune(self, now: int) -> None:
        cut = now - KEEP_DAYS * 86400
        with self._lock, self._db:
            self._db.execute("DELETE FROM kol_trade WHERE ts<?", (cut,))
            self._db.execute("DELETE FROM listing WHERE first_ts<?", (cut,))
            self._db.execute("DELETE FROM strong WHERE first_ts<?", (now - 90 * 86400,))   # the 80+ log: 90 days
            self._db.execute("DELETE FROM strong_sample WHERE ts<?", (now - 90 * 86400,))
            self._db.execute("DELETE FROM snapshot WHERE ts<?", (now - 2 * 86400,))
            self._db.execute("DELETE FROM token_image WHERE fetched IS NOT NULL AND fetched<?", (cut,))
            self._db.execute("DELETE FROM holding WHERE last_seen<?", (cut,))
            self._db.execute("DELETE FROM holder_check WHERE ts<?", (cut,))
            self._db.execute("DELETE FROM rugcheck WHERE call_ts<?", (now - 90 * 86400,))   # kept as long as the 80+ log
            self._db.execute("DELETE FROM redflag WHERE call_ts<?", (now - 90 * 86400,))
            self._db.execute("DELETE FROM bundle WHERE call_ts<?", (now - 90 * 86400,))


# --- the board

class Runners:
    """`wallets()` -> {address: {"trader": key, "name": display name, "role": "kol" | "side"}} (the board's wallets,
    from the beta app: KOL wallets and their strong side wallets). `market`: .jupiter(), .trending_page(n) and
    .tokens(mints) (HttpMarket, or a fake in tests). `holders(mint, max_pages)` -> {owners, complete, pages, supply}
    (Helius DAS; None: no holder checks)."""

    def __init__(self, store: RunnerStore, market, wallets=None, *, clock=time.time, log=None, holders=None, swaps=None,
                 rugcheck=None, red_flags=None, first_swaps=None, balances=None):
        self.store, self.market, self.clock = store, market, clock
        # Bundle shadow log: first_swaps(mint, page, page_size) -> Solscan rows, oldest first; balances(mint, owners)
        # -> {"owners": {owner: raw}, "supply": raw} (Helius). Both needed, else no bundle log. Own thread.
        self.first_swaps, self.balances = first_swaps, balances
        self._bun_day, self._bun_calls, self._bun_wallets, self._bun_saved = "", 0, 0, 0
        # red_flags() -> the owner's red-flag list (flag_key set; RedFlagFile). None: start() reads RED_FLAGS_FILE.
        self.red_flags = red_flags
        self._rf_saved = 0
        # rugcheck(mint, "report" | "summary") -> dict (fetch_rugcheck, or a fake in tests); None: no shadow log.
        # start() fills in fetch_rugcheck when RUGCHECK_ON. Read on its own thread, never inside a pass.
        self.rugcheck = rugcheck
        self._rug_day, self._rug_calls, self._rug_saved = "", 0, 0
        self._rug_last = -10 ** 9            # monotonic time of the last call (pacing)
        self._rug_mono, self._rug_sleep = time.monotonic, time.sleep
        self.holders = holders
        self.swaps = swaps                   # swaps(mint, page, page_size) -> Solscan rows (None: no swap reads)
        self._swap_seen: dict[str, tuple[int, set]] = {}   # mint -> (newest swap time read, its signatures)
        self._swap_polled: dict[str, int] = {}
        self._swap_day, self._swap_calls, self._swap_matched, self._swap_gaps = "", 0, 0, 0
        self._swap_targets: list[str] = []   # the hot tokens of the last pass, hottest first
        self._swap_lock = threading.Lock()
        self._swap_threaded = False          # start(): swaps are read on their own thread, never inside a pass
        # last_activity of the same source as the holder lists (Helius), when it has one
        self.activity = getattr(getattr(holders, "__self__", None), "last_activity", None)
        self.on_watch_change = None          # the beta app: re-sync the webhook when the live list changes
        self.on_strong = None                # the beta app: an admin-bot ping for each new 80+ token
        self.on_three_x = None               # the beta app: an X draft for a lead that reached 3x (own thread)
        self._threaded = False               # start(): hooks that draw or send run on their own thread
        self._touch: dict[str, int] = {}     # live-watched wallet -> webhook events this hour
        self._touch_hour, self._touch_day, self._day_events = 0, "", 0
        self._muted: set[str] = set()        # noisy wallets, off the webhook until the next UTC day
        self._capped = False                 # the day's event ceiling was hit: no board wallets on the webhook
        self._holder_day, self._holder_pages = "", 0
        self.wallets = wallets or (lambda: {})
        self.log = log or (lambda msg: print(f"runners: {msg}", file=sys.stderr, flush=True))
        self.board: dict | None = None
        self.errors: dict[str, str] = {}
        self._last_outcomes = 0
        self._last_snapshot = 0
        self._stop = threading.Event()
        from .watch import Broadcast
        self.events = Broadcast()           # open board pages (/api/runners/stream) wake on every new board
        self._market: dict[str, dict] = {}  # the last trending pass (a quick pass re-scores it without fetching)
        self._dirty = threading.Event()     # a KOL traded: re-score now
        self._fetcher = fetch_image
        self._pages: dict[int, tuple[int, list[dict]]] = {}   # GeckoTerminal page -> (fetched at, rows)
        self._passes, self._gecko_backoff, self._gecko_pause_until = 0, 0, 0
        self._jup_backoff, self._jup_pause_until, self._last_gecko = 0, 0, -10 ** 9
        self._jup_seen: dict[str, tuple[int, dict | None]] = {}   # mint -> (looked up at, Jupiter row or None)

    # --- live watching: KOL main wallets only, under a per-wallet and a daily ceiling

    def watch_list(self) -> list[str]:
        """The wallets the board adds to the alerts webhook: KOL main wallets, minus noisy ones, none past the cap."""
        self._roll_day()
        if self._capped or not LIVE_WATCH:
            return []
        return [a for a, w in self.wallets().items() if w.get("role", "kol") == "kol" and a not in self._muted]

    def _roll_day(self) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if day != self._touch_day:
            changed = bool(self._muted) or self._capped
            self._touch_day, self._day_events, self._muted, self._capped = day, 0, set(), False
            if changed and self.on_watch_change:
                self.on_watch_change()

    def on_touch(self, addrs) -> None:
        """Every delivered transaction's watched addresses (watch.Watcher): counts the board's own wallets' events;
        a wallet past WALLET_MAX_PER_H in an hour is muted for the day; past BOARD_DAILY_EVENTS all are."""
        self._roll_day()
        ws = self.wallets()
        mine = [a for a in addrs if a in ws and ws[a].get("role", "kol") == "kol"]
        if not mine or self._capped:
            return
        hour = int(self.clock()) // 3600
        if hour != self._touch_hour:
            self._touch_hour, self._touch = hour, {}
        changed = False
        for a in mine:
            self._day_events += 1
            self._touch[a] = self._touch.get(a, 0) + 1
            if self._touch[a] > WALLET_MAX_PER_H and a not in self._muted:
                self._muted.add(a)
                changed = True
                self.log(f"muted a noisy KOL wallet for the day: {a[:4]}…{a[-4:]} ({self._touch[a]} events this hour)")
        if self._day_events > BOARD_DAILY_EVENTS and not self._capped:
            self._capped, changed = True, True
            self.log(f"board wallets off the webhook until tomorrow: {self._day_events} events today")
        if changed and self.on_watch_change:
            self.on_watch_change()

    # --- holder checks: which KOL and side wallets hold the hottest tokens

    def _check_holders(self, now: int, rows: list[dict]) -> int:
        """Up to HOLDER_PER_PASS checks this pass, hottest first, each token at most every HOLDER_EVERY_S, never past
        HOLDER_DAILY_PAGES pages a day. Returns how many ran."""
        if self.holders is None:
            return 0
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if day != self._holder_day:
            self._holder_day, self._holder_pages = day, 0
        cand = sorted((r for r in rows if not DROP_FLAGS & set(r["flags"]) and (r.get("vol_m5") or 0) >= SHOW_MIN_VOL_M5),
                      key=lambda r: -((r.get("vol_m5") or 0) + 1e9 * bool(r["kols"])))[:HOLDER_TOP]
        ws, done = self.wallets(), 0
        for r in cand:
            if done >= HOLDER_PER_PASS or self._holder_pages + HOLDER_MAX_PAGES > HOLDER_DAILY_PAGES:
                break
            last = self.store.last_holder_check(r["mint"])
            if last and now - last["ts"] < HOLDER_EVERY_S:
                continue
            try:
                got = self.holders(r["mint"], HOLDER_MAX_PAGES)
            except Exception as e:  # noqa: BLE001
                self.errors["holders"] = str(e)[:200]
                break
            self.errors.pop("holders", None)
            self._holder_pages += got.get("pages") or 1
            owners = got.get("owners") or {}
            found = {w: (amt, ws[w]) for w, amt in owners.items() if w in ws}
            recent = self._recent_entries(r["mint"], found, got.get("accounts") or {}, now, r.get("created"))
            self.store.save_holdings(r["mint"], found, bool(got.get("complete")), got.get("pages") or 1, len(owners),
                                     got.get("supply"), now, created=r.get("created"), fdv=r.get("fdv"), recent=recent)
            done += 1
        return done

    def _swap_candidates(self, rows: list[dict]) -> list[str]:
        """The SWAP_TOP hottest tokens over the bar (by 5 m volume), not thin / crashing / wash / unknown cap."""
        return [r["mint"] for r in sorted((r for r in rows if not DROP_FLAGS & set(r["flags"])
                                           and (r.get("vol_m5") or 0) >= SHOW_MIN_VOL_M5),
                                          key=lambda r: -(r.get("vol_m5") or 0))[:SWAP_TOP]]

    def _roll_swap_day(self) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if day != self._swap_day:
            self._swap_day, self._swap_calls, self._swap_matched, self._swap_gaps = day, 0, 0, 0

    def _swap_budget(self) -> bool:
        """Takes one call from the day's budget (False: none left)."""
        with self._swap_lock:
            self._roll_swap_day()
            if self._swap_calls >= SWAP_DAILY_CALLS:
                return False
            self._swap_calls += 1
            return True

    def _read_token(self, mint: str) -> tuple[list[dict], bool, bool]:
        """One hot token's new swaps: pages back until the newest swap already read (first read: one page).
        Returns (rows, reached the last read, budget ran out)."""
        last, got = self._swap_seen.get(mint), []
        for page in range(1, SWAP_MAX_PAGES + 1):
            if not self._swap_budget():
                return got, False, True
            batch = self.swaps(mint, page, SWAP_PAGE)
            got += batch
            tss = [b["block_time"] for b in batch if isinstance(b.get("block_time"), (int, float))]
            if last is None or len(batch) < SWAP_PAGE or not tss or min(tss) <= last[0]:
                return got, True, False
        return got, False, False

    def _read_swaps(self, now: int) -> int:
        """Hot tokens' newest swaps (Solscan), matched against the board's wallets: each match is a KOL trade, like a
        webhook one. The last pass's SWAP_TOP hot tokens, each every SWAP_EVERY_S, SWAP_WORKERS at once, never past
        SWAP_DAILY_CALLS a day. Returns the trades added."""
        if self.swaps is None:
            return 0
        with self._swap_lock:
            self._roll_swap_day()
        targets = list(self._swap_targets)
        for m in [m for m in self._swap_seen if m not in targets and now - self._swap_polled.get(m, 0) > 3600]:
            self._swap_seen.pop(m, None)
            self._swap_polled.pop(m, None)
        due = [m for m in targets if now - self._swap_polled.get(m, 0) >= SWAP_EVERY_S]
        if not due:
            return 0
        from concurrent.futures import ThreadPoolExecutor

        def one(mint):
            try:
                return mint, self._read_token(mint), None
            except Exception as e:  # noqa: BLE001
                return mint, None, str(e)[:200]
        with ThreadPoolExecutor(max_workers=min(SWAP_WORKERS, len(due))) as ex:
            results = list(ex.map(one, due))
        ws, added = self.wallets(), 0
        for mint, res, err in results:
            if err is not None:
                self.errors["swaps"] = err
                continue
            got, reached, out_of_budget = res
            if out_of_budget and not reached:
                continue                # read again once there is budget; nothing marked as seen
            self.errors.pop("swaps", None)
            self._swap_polled[mint] = now
            last = self._swap_seen.get(mint)
            if last is not None and not reached:
                self._swap_gaps += 1    # busier than the pages read: some swaps in between were not seen
            trades = parse_swaps(got, mint)
            if last is not None:
                trades = [t for t in trades if t["ts"] > last[0] or (t["ts"] == last[0] and t["sig"] not in last[1])]
            tss = [b["block_time"] for b in got if isinstance(b.get("block_time"), (int, float))]
            if tss:
                top = max(tss)
                sigs = {b.get("trans_id") for b in got if b.get("block_time") == top}
                if last is None or top > last[0]:
                    self._swap_seen[mint] = (int(top), sigs)
                elif top == last[0]:
                    self._swap_seen[mint] = (last[0], last[1] | sigs)
            elif last is None:
                self._swap_seen[mint] = (now, set())
            for t in trades:
                who = ws.get(t["wallet"])
                if who is None or mint in EXCLUDED:
                    continue
                self.store.add_trade(t["sig"], t["wallet"], mint, t["side"], t["sol"], t["ts"], who["trader"], who.get("name"))
                added += 1
        self._swap_matched += added
        if added:
            self._dirty.set()           # re-score at once with the new trades
        return added

    def _swap_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._read_swaps(int(self.clock()))
            except Exception as e:  # noqa: BLE001 - one bad round must not stop the reads
                self.log(f"swap read failed: {str(e)[:200]}")
            self._stop.wait(SWAP_TICK_S)

    def _recent_entries(self, mint: str, found: dict, accounts: dict[str, str], now: int, created: int | None) -> set[str]:
        """Of the holders this check would call old bags, those whose token account traded in the last RECENT_ENTRY_S
        (biggest holdings first, at most ENTRY_CHECK_MAX lookups). Unknown = old bag, as before."""
        if self.activity is None:
            return set()
        cand = [w for w in self.store.baseline_candidates(mint, list(found), now, created) if accounts.get(w)]
        cand = sorted(cand, key=lambda w: -found[w][0])[:ENTRY_CHECK_MAX]
        if not cand:
            return set()
        try:
            last = self.activity([accounts[w] for w in cand])
        except Exception as e:  # noqa: BLE001
            self.errors["holders"] = str(e)[:200]
            return set()
        return {w for w in cand if (last.get(accounts[w]) or 0) >= now - RECENT_ENTRY_S}

    # --- RugCheck shadow log (README "RugCheck shadow log"): reports at call time, never part of the score

    def _rug_budget(self, n: int) -> bool:
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if day != self._rug_day:
            self._rug_day, self._rug_calls, self._rug_saved = day, 0, 0
        if self._rug_calls + n > RUGCHECK_DAILY_CALLS:
            return False
        self._rug_calls += n
        return True

    def _rug_call(self, mint: str, kind: str) -> dict:
        wait = self._rug_last + RUGCHECK_GAP_S - self._rug_mono()
        if wait > 0:
            self._rug_sleep(wait)
        try:
            return self.rugcheck(mint, kind)
        finally:
            self._rug_last = self._rug_mono()

    def rug_pass(self, now: int | None = None) -> int:
        """Reads the pending reports (oldest first), one call a second, inside the day's budget. A row older than
        RUGCHECK_MAX_DELAY_S is given up ("late": a later report could leak the outcome). Fails open: errors go to
        errors["rugcheck"] and the row is tried RUGCHECK_TRIES times. Returns the reports saved."""
        if self.rugcheck is None:
            return 0
        saved = 0
        for p in self.store.rugcheck_pending():
            if self._stop.is_set():
                break
            now_ = int(self.clock()) if now is None else now
            key = (p["mint"], p["moment"], p["ref"])
            if now_ - p["call_ts"] > RUGCHECK_MAX_DELAY_S:
                self.store.save_rugcheck(*key, now_, error="late", tried=False)
                continue
            if not self._rug_budget(2):
                self.errors["rugcheck"] = f"daily cap reached ({RUGCHECK_DAILY_CALLS} calls)"
                break   # pending rows wait; past the delay they are given up as "late"
            try:
                report = self._rug_call(p["mint"], "report")
                try:
                    summary = self._rug_call(p["mint"], "summary")
                except Exception:  # noqa: BLE001 - the summary only adds lpLockedPct
                    summary = None
                got = parse_rugcheck(report, summary)
            except Exception as e:  # noqa: BLE001
                err = str(e)[:200] or type(e).__name__
                self.errors["rugcheck"] = err
                self.store.save_rugcheck(*key, now_, error=err if p["tries"] + 1 >= RUGCHECK_TRIES else None)
                continue
            self.store.save_rugcheck(*key, now_, got=got)
            self.errors.pop("rugcheck", None)
            self._rug_saved += 1
            saved += 1
        return saved

    def _bundles_on(self) -> bool:
        return BUNDLE_ON and self.first_swaps is not None and self.balances is not None

    def _rug_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.rug_pass()
            except Exception as e:  # noqa: BLE001 - one bad round must not stop the reads
                self.log(f"rugcheck read failed: {str(e)[:200]}")
            self._stop.wait(RUGCHECK_TICK_S)

    # --- bundle shadow log (README "Bundle %"): the launch bundle's share at call time, never part of the score

    def _bun_budget(self, calls: int, wallets: int) -> bool:
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if day != self._bun_day:
            self._bun_day, self._bun_calls, self._bun_wallets, self._bun_saved = day, 0, 0, 0
        if self._bun_calls + calls > BUNDLE_DAILY_CALLS or self._bun_wallets + wallets > BUNDLE_DAILY_WALLETS:
            return False
        self._bun_calls, self._bun_wallets = self._bun_calls + calls, self._bun_wallets + wallets
        return True

    def _launch(self, mint: str) -> dict | None:
        """The mint's launch bundle: from an earlier read row, else the oldest swaps (up to BUNDLE_MAX_PAGES pages,
        a page more only while the window isn't over). None: the day's Solscan budget is spent."""
        known = self.store.bundle_known(mint)
        if known is not None:
            ws = json.loads(known["wallets"] or "{}")
            return {"launch_slot": known["launch_slot"], "launch_ts": known["launch_ts"], "cut": bool(known["cut"]),
                    "wallets": {w: {"slot": e["slot"], "bought": e["bought"]} for w, e in ws.items()}}
        rows: list[dict] = []
        for page in range(1, BUNDLE_MAX_PAGES + 1):
            if not self._bun_budget(1, 0):
                return None
            batch = self.first_swaps(mint, page, BUNDLE_PAGE)
            rows += batch
            got = launch_bundle(rows, mint)
            if len(batch) < BUNDLE_PAGE or got["launch_slot"] is None and page > 1:
                return dict(got, cut=False)
            if got["launch_slot"] is not None and got["last_slot"] - got["launch_slot"] >= BUNDLE_SLOTS:
                return dict(got, cut=False)
        return dict(launch_bundle(rows, mint), cut=True)   # the window may go on past what was read

    def bundle_pass(self, now: int | None = None) -> int:
        """Reads the pending bundle rows (oldest first) inside the day's budgets. Fails open: errors go to
        errors["bundle"], a row is tried BUNDLE_TRIES times, a row older than BUNDLE_MAX_DELAY_S is given up as
        "late". Returns the rows saved."""
        if self.first_swaps is None or self.balances is None:
            return 0
        saved = 0
        for p in self.store.bundle_pending():
            if self._stop.is_set():
                break
            now_ = int(self.clock()) if now is None else now
            key = (p["mint"], p["moment"], p["ref"])
            if now_ - p["call_ts"] > BUNDLE_MAX_DELAY_S:
                self.store.save_bundle(*key, now_, error="late", tried=False)
                continue
            try:
                launch = self._launch(p["mint"])
                if launch is None:
                    self.errors["bundle"] = f"daily cap reached ({BUNDLE_DAILY_CALLS} Solscan calls)"
                    break
                ws = launch["wallets"]
                pick = sorted(ws, key=lambda w: (ws[w]["slot"] > 0, -ws[w]["bought"], w))[:BUNDLE_MAX_WALLETS]
                if not self._bun_budget(0, len(pick)):
                    self.errors["bundle"] = f"daily cap reached ({BUNDLE_DAILY_WALLETS} balance reads)"
                    break
                bal = self.balances(p["mint"], pick) if pick else {"owners": {}, "supply": None}
                held = {w: int(v) for w, v in (bal.get("owners") or {}).items() if w in ws}
                supply = bal.get("supply")
                summary = bundle_summary(ws, held, supply)
                detail = {w: {"slot": e["slot"], "bought": e["bought"], "held": held.get(w)} for w, e in ws.items()}
                got = dict(summary, launch_slot=launch["launch_slot"], launch_ts=launch["launch_ts"], cut=launch["cut"],
                           supply=supply, wallets=detail)
            except Exception as e:  # noqa: BLE001 - a shadow log must never stop the board
                err = str(e)[:200] or type(e).__name__
                self.errors["bundle"] = err
                self.store.save_bundle(*key, now_, error=err if p["tries"] + 1 >= BUNDLE_TRIES else None)
                continue
            self.store.save_bundle(*key, now_, got=got)
            self.errors.pop("bundle", None)
            self._bun_saved += 1
            saved += 1
        return saved

    def _bundle_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.bundle_pass()
            except Exception as e:  # noqa: BLE001 - one bad round must not stop the reads
                self.log(f"bundle read failed: {str(e)[:200]}")
            self._stop.wait(BUNDLE_TICK_S)

    # --- red-flag holders shadow log (README "Red-flag holders"): never part of the score

    def _log_red_flags(self, row: dict, moment: str, ref: int, now: int) -> None:
        """Who was early in this token at its call moment and how much of the supply they held, flagged traders
        marked. Board tables only (no API calls); fails open."""
        if not RED_FLAGS_ON:
            return
        try:
            flags = set(self.red_flags()) if self.red_flags is not None else set()
            mint = row["mint"]
            chk = self.store.last_holder_check(mint) or {}
            early = early_traders(self.store.trades_of(mint, now - KOL_LOOKBACK_S, now), self.store.holdings(mint), now,
                                  chk.get("supply"), row.get("fdv"), flags)
            self.store.add_redflag(mint, moment, ref, now, early, len(flags), chk.get("supply"), chk.get("ts"))
            self._rf_saved += 1
            self.errors.pop("red_flags", None)
        except Exception as e:  # noqa: BLE001 - a shadow log must never stop the board
            self.errors["red_flags"] = str(e)[:200]

    def exit_record(self) -> dict[str, dict]:
        """Per trader: outcomes of the listed tokens they were early in, and how fast they sold (`exit_record`)."""
        done = self.store.decided()
        mints = [li["mint"] for li in done]
        flags = set(self.red_flags()) if self.red_flags is not None else set()
        return exit_record(done, self.store.trades_for(mints), self.store.holdings_for(mints), flags)

    # trades from the alerts webhook (watch.Watcher.on_trade)
    def on_trade(self, wallet: str, mint: str, side: str, sol: float, ts: int, sig: str) -> None:
        who = self.wallets().get(wallet)
        if who is None or mint in EXCLUDED:
            return
        self.store.add_trade(sig, wallet, mint, side, sol, ts, who["trader"], who.get("name"))
        self._dirty.set()

    def record(self) -> dict[str, dict]:
        """Per trader: listed tokens they bought early (before listing or up to RECORD_EARLY_S after), how many ran."""
        done = self.store.decided()
        base = (sum(li["runner"] for li in done) / len(done)) if done else 0.1
        out: dict[str, dict] = {}
        for li in done:
            seen = set()
            early = [(t["trader"], t["name"]) for t in self.store.trades_of(li["mint"], li["first_ts"] - KOL_LOOKBACK_S,
                                                                             li["first_ts"] + RECORD_EARLY_S) if t["side"] == "buy"]
            early += [(h["trader"], h["name"]) for h in self.store.holdings(li["mint"])
                      if h["first_seen"] <= li["first_ts"] + RECORD_EARLY_S and not h["baseline"]]   # side wallets count
            for trader, name in early:
                if trader in seen:
                    continue
                seen.add(trader)
                e = out.setdefault(trader, {"trader": trader, "name": name, "tokens": 0, "runners": 0})
                e["tokens"] += 1
                e["runners"] += li["runner"]
        for e in out.values():
            e["weight"] = record_weight(e["runners"], e["tokens"], base)
        return out

    def _fetch_trending(self, now: int) -> None:
        """Jupiter's top 100 this pass; if Jupiter fails (or is paused after a 429), one GeckoTerminal page instead
        (page 1, then 2 or 3 every other pass), unless GeckoTerminal is paused too."""
        jup = getattr(self.market, "jupiter", None)
        if jup is not None and now >= self._jup_pause_until:
            try:
                self._pages[0] = (now, jup())
                self._jup_backoff = 0
                self.errors.pop("jupiter", None)
                if now - self._last_gecko < GECKO_EVERY_S:
                    return  # GeckoTerminal adds the fresh launches Jupiter leaves out, at a pace it accepts
            except Exception as e:  # noqa: BLE001 - fall back to GeckoTerminal below
                msg = str(e)[:200]
                if "429" in msg:
                    self._jup_backoff = min(GECKO_PAUSE_MAX_S, (self._jup_backoff or GECKO_PAUSE_S // 2) * 2)
                    self._jup_pause_until = now + self._jup_backoff
                    msg = f"Jupiter is rate-limiting us; next try in {self._jup_backoff} s (GeckoTerminal meanwhile)"
                self.errors["jupiter"] = msg
        if now < self._gecko_pause_until:
            return
        self._passes += 1
        self._last_gecko = now
        page = 1 if self._passes % 2 else 2 + (self._passes // 2) % (TRENDING_PAGES - 1) if TRENDING_PAGES > 1 else 1
        try:
            self._pages[page] = (now, self.market.trending_page(page))
            self._gecko_backoff = 0
            self.errors.pop("trending", None)
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:200]
            if "429" in msg:  # rate limited: wait, longer each time it happens again
                self._gecko_backoff = min(GECKO_PAUSE_MAX_S, (self._gecko_backoff or GECKO_PAUSE_S // 2) * 2)
                self._gecko_pause_until = now + self._gecko_backoff
                fresh = [t for t, _ in self._pages.values() if now - t <= PAGE_MAX_AGE_S]
                msg = (f"GeckoTerminal is rate-limiting us; next try in {self._gecko_backoff} s"
                       + (f", showing the list from {now - max(fresh)} s ago" if fresh else ""))
            self.errors["trending"] = msg

    def image(self, mint: str) -> tuple[bytes, str] | None:
        """A token's picture for /ti/<mint>: cached bytes, else one fetch from its market-data URL (failures are
        remembered for IMAGE_RETRY_S). Only mints the board has seen have a URL, so this is no open proxy."""
        row = self.store.image(mint)
        if row is None or not row["url"]:
            return None
        if row["data"]:
            return bytes(row["data"]), row["ctype"]
        now = int(self.clock())
        if row["fetched"] and now - row["fetched"] < IMAGE_RETRY_S:
            return None
        got = self._fetcher(row["url"])
        self.store.save_image(mint, got[0] if got else None, got[1] if got else None, now)
        return got

    def scan(self, fetch: bool = True) -> dict:
        """One pass: market data, scores, listings, outcomes. Keeps the last good board when a source fails.
        fetch=False (a KOL just traded): re-score the last trending list at once; only tokens it lacks are fetched."""
        now = int(self.clock())
        recent = self.store.trades_since(now - KOL_LOOKBACK_S)
        by_mint: dict[str, list[dict]] = {}
        for t in recent:
            by_mint.setdefault(t["mint"], []).append(t)
        market: dict[str, dict] = {}
        if fetch:
            self._fetch_trending(now)
        for page, rows_ in sorted(self._pages.items(), reverse=True):  # GeckoTerminal pages, then Jupiter (page 0)
            if now - rows_[0] > PAGE_MAX_AGE_S:
                continue
            for m in rows_[1]:
                if page == 0 and m["mint"] in market:   # Jupiter's token-wide figures win over one pool's
                    old = market[m["mint"]]                # ... and the pool's fill what Jupiter lacks: seller
                    market[m["mint"]] = {**old, **{k: v for k, v in m.items() if v is not None}}   # counts, a mcap
                elif m["mint"] not in market or (m.get("vol_m5") or 0) > (market[m["mint"]].get("vol_m5") or 0):
                    market[m["mint"]] = m
        missing = [x for x in by_mint if x not in market]
        if missing:
            try:
                market.update(self.market.tokens(missing))
                self.errors.pop("tokens", None)
            except Exception as e:  # noqa: BLE001
                self.errors["tokens"] = str(e)[:200]
        self._jupiter_lookup(market, now)
        if not market and self.board is not None:
            if fetch:
                self._outcomes(now, set())   # listed tokens still get decided
            return self.board  # both sources down: keep showing the last board
        self._market = market
        self.store.set_image_urls([(m["mint"], m.get("image")) for m in market.values()])
        rec = self.record()
        weights = {k: v["weight"] for k, v in rec.items()}
        rows = []
        held = self.store.holdings_for(list(market))
        supply = self.store.supplies(list(held))
        caught = {li["mint"]: li for li in self.store.listings_since(now - RUNNER_WINDOW_S)}
        for mint, m in market.items():
            m = {k: v for k, v in m.items() if k != "image"}
            m["img"] = f"/ti/{mint}" if self.store.image(mint) else None
            if is_major(m, now) and not caught_early(caught.get(mint), m):
                continue
            kols = good_wallets(by_mint.get(mint, []), now - GOOD_WINDOW_S, weights)
            hidden = hidden_wallets(real_holdings(held.get(mint, []), supply.get(mint), m.get("fdv")), kols, now, weights)
            s = score(m, kols, now, hidden)
            rows.append(dict(m, score=s["total"], parts=s["parts"], flags=s["flags"], spike_x=s["spike_x"], kols=kols,
                             hidden=hidden, listed=None, wash=s["wash"]))
        for r in rows:
            which = "hot" if (r["kols"] or r["hidden"]) else "volume"
            li = self.store.listing(r["mint"])
            if li is None and r["score"] >= LIST_SCORE and r.get("price") and _shown(r):
                self.store.add_listing(r, now, which)
                li = self.store.listing(r["mint"])
                if li is not None and self.rugcheck is not None:
                    self.store.add_rugcheck(r["mint"], "listing", li["first_ts"], now)   # read on the rugcheck thread
                if li is not None:
                    self._log_red_flags(r, "listing", li["first_ts"], now)
                if li is not None and self._bundles_on():
                    self.store.add_bundle(r["mint"], "listing", li["first_ts"], now)   # read on the bundle thread
            elif li is not None:
                self.store.see_price(r["mint"], r.get("price"), r.get("fdv"), now, r.get("liq"), bool(r.get("sus")))
                li = self.store.listing(r["mint"])
            if li is not None:
                r["listed"] = {"ts": li["first_ts"], "price": li["first_price"], "runner": li["runner"]}
            if r["score"] >= STRONG_SCORE and _shown(r) and r.get("price"):
                if self.store.second_wave(r["mint"], now):
                    r["flags"].append("second_wave")   # shown to admins; never a new call, never in the users' view
                    continue
                new = self.store.add_strong(r, now)
                if new is not None and self.rugcheck is not None:
                    self.store.add_rugcheck(r["mint"], "strong", new["id"], now)
                if new is not None:
                    self._log_red_flags(r, "strong", new["id"], now)
                if new is not None and self._bundles_on():
                    self.store.add_bundle(r["mint"], "strong", new["id"], now)
                if new is not None and self.on_strong is not None:
                    try:
                        self.on_strong(dict(new, row=r))
                    except Exception as e:  # noqa: BLE001 - a failed ping must not stop the board
                        self.log(f"80+ ping failed: {str(e)[:200]}")
        self.store.track_strong(rows, now)   # peak score, time at 80+, samples
        if fetch:
            self._outcomes(now, {r["mint"] for r in rows})
            self._check_holders(now, rows)   # results show from the next pass
            self._swap_targets = self._swap_candidates(rows)   # read on the swap thread; a match re-scores at once
            if not self._swap_threaded:
                self._read_swaps(now)        # no thread (tests, tools): read here
        self._three_x(now)                   # leads whose peak just reached 3x: one X draft each (own thread)
        ok = [r for r in rows if _shown(r)]
        hot = sorted((r for r in ok if _in_hot(r)), key=lambda r: -r["score"])[:HOT_SHOWN]
        vol = sorted((r for r in ok if not _in_hot(r) and r.get("trending")), key=lambda r: -r["score"])[:VOLUME_SHOWN]
        dropped = sorted((r for r in rows if DROP_FLAGS & set(r["flags"])), key=lambda r: -(r.get("vol_m5") or 0))
        board = {"updated": now, "hot": hot, "volume_only": vol, "top": hot[0]["mint"] if hot else None,
                 "filtered": [_filtered(r) for r in dropped[:FILTERED_SHOWN]], "filtered_n": len(dropped),
                 "below_bar": sum(1 for r in rows if not _shown(r) and not DROP_FLAGS & set(r["flags"])),
                 "listings": self._listings(now), "strong": self._strong(now), "record": sorted(rec.values(), key=lambda e: (-e["runners"], -e["tokens"]))[:30],
                 "stats": self._stats(), "errors": dict(self.errors), "wallets": len(self.wallets()),
                 "live": {"watched": len(self.watch_list()), "muted": len(self._muted), "capped": self._capped,
                          "events_today": self._day_events, "holder_pages_today": self._holder_pages,
                          "swap_calls_today": self._swap_calls, "swap_calls_cap": SWAP_DAILY_CALLS,
                          "swap_trades_today": self._swap_matched, "swap_gaps_today": self._swap_gaps,
                          "swap_tokens": len(self._swap_seen),
                          "rugcheck_calls_today": self._rug_calls, "rugcheck_calls_cap": RUGCHECK_DAILY_CALLS,
                          "rugcheck_saved_today": self._rug_saved, "red_flag_rows": self._rf_saved,
                          "bundle_calls_today": self._bun_calls, "bundle_calls_cap": BUNDLE_DAILY_CALLS,
                          "bundle_wallets_today": self._bun_wallets, "bundle_saved_today": self._bun_saved},
                 "kol_trades_6h": len(recent), "rules": {"list_score": LIST_SCORE, "strong_score": STRONG_SCORE, "show_score": SHOW_MIN_SCORE,
                                                         "show_vol_m5": SHOW_MIN_VOL_M5, "runner_mult": RUNNER_MULT,
                                                         "runner_peak_fdv": RUNNER_PEAK_FDV, "window_h": RUNNER_WINDOW_S // 3600}}
        self.board = board
        self.events.publish(["*"])
        if now - self._last_snapshot >= SNAPSHOT_EVERY_S:  # for restarts and later replays; every pass would be ~150 MB
            self._last_snapshot = now
            self.store.save_snapshot(now, board)
            self.store.prune(now)
        return board

    def _jupiter_lookup(self, market: dict[str, dict], now: int) -> None:
        """Rows over the volume bar that no Jupiter list gave: Jupiter's row for them (audit "isSus", organic score,
        market cap), merged in like a page-0 row. Cached per mint for JUP_LOOKUP_EVERY_S; failures leave rows as they are."""
        look = getattr(self.market, "jupiter_tokens", None)
        if look is None:
            return
        need = [m for m, r in market.items() if r.get("src") != "jupiter" and (r.get("vol_m5") or 0) >= SHOW_MIN_VOL_M5]
        due = [m for m in need if now - self._jup_seen.get(m, (-10 ** 9, None))[0] >= JUP_LOOKUP_EVERY_S]
        if due and now >= self._jup_pause_until:
            try:
                got = {r["mint"]: r for r in look(due[:100])}
                self.errors.pop("jupiter_lookup", None)
            except Exception as e:  # noqa: BLE001
                self.errors["jupiter_lookup"] = str(e)[:200]
                got = None
            if got is not None:
                for m in due[:100]:
                    self._jup_seen[m] = (now, got.get(m))
        for m in need:
            j = self._jup_seen.get(m, (0, None))[1]
            if j:
                market[m] = {**market[m], **{k: v for k, v in j.items() if v is not None}}
        if len(self._jup_seen) > 5000:
            self._jup_seen = {m: v for m, v in self._jup_seen.items() if now - v[0] < 3600}

    def _three_x(self, now: int) -> None:
        """Leads whose peak just reached 3x: each handed to `on_three_x` once, on its own thread (a pass never waits
        on the drawing or Telegram)."""
        for st in self.store.claim_three_x(now):
            self.log(f"lead ${st.get('symbol') or st['mint'][:6]} reached 3x")
            if self.on_three_x is None:
                continue

            def run(st=st):
                try:
                    self.on_three_x(st)
                except Exception as e:  # noqa: BLE001 - a failed draft must not stop the board
                    self.log(f"3x draft failed: {str(e)[:200]}")
            if self._threaded:
                threading.Thread(target=run, name="utr-runner-3x", daemon=True).start()
            else:
                run()            # no threads (tests, tools): run here

    def _outcomes(self, now: int, seen: set[str]) -> None:
        """Listed tokens not seen in this pass: re-check their price every OUTCOME_EVERY_S (DexScreener)."""
        open_ = [li for li in self.store.open_listings(now) if li["mint"] not in seen]
        listed = {li["mint"] for li in open_}
        open_ += [st for st in self.store.open_strong(now) if st["mint"] not in seen and st["mint"] not in listed]
        if not open_ or now - self._last_outcomes < OUTCOME_EVERY_S:
            for li in open_:
                if now - li["first_ts"] > RUNNER_WINDOW_S:
                    self.store.see_price(li["mint"], None, None, now)  # window over: decide on the peak we saw
            return
        self._last_outcomes = now
        try:
            got = self.market.tokens([li["mint"] for li in open_])
            self.errors.pop("outcomes", None)  # a later good check clears an old timeout
        except Exception as e:  # noqa: BLE001
            self.errors["outcomes"] = str(e)[:200]
            got = {}
        for li in open_:
            m = got.get(li["mint"]) or {}
            self.store.see_price(li["mint"], m.get("price"), m.get("fdv"), now, m.get("liq"), bool(m.get("sus")))

    def _listings(self, now: int) -> list[dict]:
        out = []
        for li in self.store.listings_since(now - 48 * 3600):
            mult = (li["peak_price"] / li["first_price"]) if li["first_price"] and li["peak_price"] else None
            out.append({"mint": li["mint"], "symbol": li["symbol"], "ts": li["first_ts"], "score": li["first_score"],
                        "fdv": li["first_fdv"], "peak_fdv": li["peak_fdv"], "peak_x": round(mult, 2) if mult else None,
                        "runner": li["runner"], "list": li["list"], "kols": json.loads(li["kols"] or "[]"),
                        "lost": bool(li.get("lost_ts"))})
        return out

    def _strong(self, now: int) -> list[dict]:
        out = []
        for st in self.store.strong_since(now - 7 * 86400):
            mult = (st["peak_price"] / st["first_price"]) if st["first_price"] and st["peak_price"] else None
            done = now - st["first_ts"] > RUNNER_WINDOW_S
            # 2x+ any time before it was decided; under 2x once the day is over or it was lost (under half the call)
            two = True if mult and mult >= TWO_X else (False if done or st["runner"] is not None else None)
            out.append({"mint": st["mint"], "symbol": st["symbol"], "ts": st["first_ts"], "score": st["first_score"],
                        "fdv": st["first_fdv"], "peak_fdv": st["peak_fdv"], "peak_x": round(mult, 2) if mult else None,
                        "runner": st["runner"], "kols": json.loads(st["kols"] or "[]"),
                        "peak_score": st.get("peak_score") if st.get("peak_score") is not None else st["first_score"],
                        "mins_80": round((st.get("secs_80") or 0) / 60), "two_x": two, "lost": bool(st.get("lost_ts"))})
        return out

    def _stats(self) -> dict:
        strong = self.store.strong_decided()
        done = self.store.decided()
        by = {w: [li for li in done if li["list"] == w] for w in ("hot", "volume")}
        return {"decided": len(done), "runners": sum(li["runner"] for li in done),
                "strong_decided": len(strong), "strong_runners": sum(st["runner"] for st in strong),
                **self._two_x_stats(),
                **{f"{w}_decided": len(v) for w, v in by.items()},
                **{f"{w}_runners": sum(li["runner"] for li in v) for w, v in by.items()}}

    def _two_x_stats(self) -> dict:
        """80+ tokens in the last 90 days: how many reached 2x within 24 h, and how many are known to have missed."""
        now = int(self.clock())
        hit = miss = 0
        for st in self.store.strong_since(now - 90 * 86400):
            mult = (st["peak_price"] / st["first_price"]) if st["first_price"] and st["peak_price"] else None
            if mult and mult >= TWO_X:
                hit += 1
            elif now - st["first_ts"] > RUNNER_WINDOW_S or st["runner"] is not None:
                miss += 1
        return {"strong_2x": hit, "strong_under_2x": miss}

    def public_board(self) -> dict:
        """Sherlock, what signed-in users see (owner, 2026-12-14: users only see/are alerted on 80+ tokens, "leads"):
        the leads of the last 7 days (newest first), each with its market cap at the lead, where it is now, its best
        move and the KOLs in (names only). Live leads carry only a Hot flag (`is_hot`); closed ones a result: solved
        (hit 2x: pct = best move) or lost (pct = where it closed). Plus the track record. No scores, no wallet
        addresses, no filtered lists. Second-wave tokens are never leads, so never here."""
        now = int(self.clock())
        b = self.board or {}
        live = {r["mint"]: r for r in (b.get("hot") or []) + (b.get("volume_only") or [])}
        calls = []
        for st in self.store.strong_since(now - 7 * 86400):
            row, first = live.get(st["mint"]), st["first_price"]
            done = st["runner"] is not None or st.get("closed_ts") is not None or now - st["first_ts"] > RUNNER_WINDOW_S
            if not done and row and row.get("price") and (b.get("updated") or 0) >= (st.get("last_price_ts") or 0):
                price, fdv = row["price"], row.get("fdv")      # the board's own row is the newest price
            else:
                price, fdv = st.get("last_price"), st.get("last_fdv")
            x_now = round(price / first, 2) if price and first else None
            peak_x = round(st["peak_price"] / first, 2) if first and st["peak_price"] else None
            # closed: Solved (hit 2x; + its best move) or Lost (+/- where it closed; under half: at least -50%)
            result = pct = None
            if done:
                if peak_x and peak_x >= TWO_X:
                    result, pct = "solved", round(100 * (peak_x - 1))
                else:
                    close = round(st["last_price"] / first, 4) if st.get("last_price") and first else None
                    result, pct = "lost", (round(100 * (close - 1)) if close is not None else (-50 if st.get("lost_ts") else None))
            hot = not done and row is not None and is_hot(row.get("score"), st["first_score"])
            img = self.store.image(st["mint"])
            calls.append({"mint": st["mint"], "symbol": st["symbol"], "img": f"/ti/{st['mint']}" if img and img.get("data") else None,
                          "ts": st["first_ts"], "fdv": st["first_fdv"], "fdv_now": fdv, "x_now": x_now, "peak_x": peak_x,
                          "peak_fdv": st["peak_fdv"], "open": not done, "hot": hot, "result": result, "pct": pct,
                          "kols": json.loads(st["kols"] or "[]")[:6]})
        hit = miss = ran = 0
        log = self.store.strong_since(now - 90 * 86400)
        for st in log:
            mult = (st["peak_price"] / st["first_price"]) if st["first_price"] and st["peak_price"] else None
            if mult and mult >= TWO_X:
                hit += 1
            elif now - st["first_ts"] > RUNNER_WINDOW_S or st["runner"] is not None:
                miss += 1
            ran += st["runner"] == 1
        # what Sherlock is watching right now (counts only, for the empty state): tokens scored this pass, board wallets
        scanned = len(b.get("hot") or []) + len(b.get("volume_only") or []) + (b.get("filtered_n") or 0) + (b.get("below_bar") or 0)
        return {"updated": b.get("updated"), "calls": calls, "watching": {"tokens": scanned, "wallets": b.get("wallets") or 0},
                "record": {"two_x": hit, "decided": hit + miss, "runners": ran, "since": min((st["first_ts"] for st in log), default=None)},
                "rules": {"two_x": TWO_X, "runner_mult": RUNNER_MULT, "runner_peak_fdv": RUNNER_PEAK_FDV,
                          "window_h": RUNNER_WINDOW_S // 3600}}

    def latest(self) -> dict | None:
        if self.board is None:
            self.board = self.store.last_snapshot()
        return self.board

    # lifecycle
    def start(self) -> "Runners":
        if self.rugcheck is None and RUGCHECK_ON:
            self.rugcheck = fetch_rugcheck   # before the first pass, so its listings are queued too
        if self.red_flags is None and RED_FLAGS_ON:
            import os
            self.red_flags = RedFlagFile(os.environ.get("UTR_RED_FLAGS") or RED_FLAGS_FILE)
        self._threaded = True
        threading.Thread(target=self._loop, name="utr-runners", daemon=True).start()
        if self.swaps is not None:
            self._swap_threaded = True
            threading.Thread(target=self._swap_loop, name="utr-runner-swaps", daemon=True).start()
        if self.rugcheck is not None:
            threading.Thread(target=self._rug_loop, name="utr-runner-rugcheck", daemon=True).start()
        if self._bundles_on():
            threading.Thread(target=self._bundle_loop, name="utr-runner-bundles", daemon=True).start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        """A full pass every SCAN_EVERY_S; in between, a KOL trade re-scores the board at once (QUICK_PASS_MIN_S
        apart), so a buy shows on open pages within seconds."""
        next_full = 0.0
        while not self._stop.is_set():
            full = time.monotonic() >= next_full
            if full or self._dirty.is_set():
                self._dirty.clear()
                try:
                    self.scan(fetch=full)
                except Exception as e:  # noqa: BLE001 - one bad pass must not stop the board
                    self.log(f"scan failed: {str(e)[:200]}")
                if full:
                    next_full = time.monotonic() + SCAN_EVERY_S
                self._stop.wait(QUICK_PASS_MIN_S)
                continue
            self._dirty.wait(timeout=max(0.5, next_full - time.monotonic()))
