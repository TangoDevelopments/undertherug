# Daily runner board: plan (2026-12-10; approved with the changes in section 8, v1 being built)

Goal: spot, early, the token most likely to be the day's big runner, from on-chain volume plus KOL activity.
Scripts set every number; an AI layer (later, when the Claude key arrives) only re-ranks the top few and explains
them, citing transactions. Never "calls", "buy signal" or "insider": the board shows **where KOL money and volume
are moving right now**, with "not financial advice".

## 0. Owner's input (2026-12-10): volume first, good wallets confirm

"I've had the most success catching the daily runner by scanning the trending tokens based on 5 minute volume. If I
see a coin pop up with huge volume, it could be a good bid, assuming other good wallets are in too."
So the board starts from **every token trending on 5-minute volume** (not only tokens KOLs touched), and KOL /
side-wallet buys are the confirmation. Checked live 2026-12-10: GeckoTerminal's free
`/networks/solana/trending_pools?duration=5m` returns 20 pools a page with 5 m / 1 h volume, buys, sells, unique
buyers and traders, FDV and pool age. The same page shows why filters matter: a pool with $117k 5 m volume at a
$20 FDV, and one with 2,006 trades from 170 traders (bots churning).

## 1. Where the data comes from

| Data | Source | Cost |
|---|---|---|
| **Trending by 5 m volume** (volume m5/h1, buys/sells, unique buyers/traders, FDV, pool age) | GeckoTerminal public API, trending pools `duration=5m`, 3 pages (60 pools) every minute | $0 (limit ~30 calls/min; check their terms before charging for the board) |
| **Good wallets in?** KOL buys/sells (who, token, SOL, market cap at the trade) | the existing Helius webhook + `watch.py`, extended to every KOL wallet and their strong side wallets | 1 Helius credit per delivered transaction |
| Which wallet belongs to which KOL | `kols/` (1,179 KOL wallets) + strong side wallets of saved reports | 0 (never calls CabalSpy) |
| Volume for KOL-bought tokens not on the trending list | DexScreener public API (`/tokens/v1/solana/<up to 30 mints>`) | $0 |
| Holder count over time | Solscan token meta (already used by alerts) | 100 Solscan CU a call |
| Price history for the evaluation | GeckoTerminal OHLCV | $0 |

**The big change:** today the webhook only watches wallets in someone's cluster. To know "good wallets are in",
every KOL wallet is watched all the time. The board's wallet list is added to the same webhook; alert rules still
only fire for clusters, so users see no change.

## 2. Signals and the score (0-100, every part shown)

Every minute: the trending list plus every token a KOL bought in the last 6 hours. Side wallets count as their
KOL (one trader = one vote, grouped by X handle).

| Part | Max | How |
|---|---|---|
| **5 m volume** | 40 | 5 m USD volume (log scale, 25) + spike: 5 m volume x 12 vs the 1 h volume (15) |
| **Good wallets in** | 35 | distinct KOL traders who bought in the last 60 min: 1 = 12, 2 = 22, 3 = 29, 4+ = 35; halved for a trader who already sold most of it |
| Real buyers | 15 | unique buyers in 5 m (log) and trades per trader (many trades from few traders = bots) |
| Market cap band | 10 | full points $50k-$5M; fewer under $30k or over $20M |
| Penalties | -40 | FDV under $10k or liquidity under $10k (-20); over 10 trades per trader (-10); KOLs net selling (-10) |

Excluded outright: stablecoins, SOL/LSTs and big established tokens (pool over 30 days old and over $50M FDV).
**Two lists on the board:** "Hot + good wallets in" (score, needs at least one KOL buy) and "Hot, no good wallets
yet" (your scan, by 5 m volume, so you see it the moment volume pops; a token moves up when a KOL buys).
"Today's top runner" = the highest score at that moment. All weights are module constants in `runners.py`.
Later (phase 2): "good wallets" beyond KOLs, learned from the replay: wallets that were repeatedly early in past
runners (only wallets, never names; same "strongly linked on-chain" wording rules).

## 3. Cost per day

- **Helius webhook events** (the only real cost): KOL wallets in the local cache average ~20-200 transactions a
  day when active (histories capped, so busy ones are higher); many of the 1,179 are quiet. Estimate
  **50k-200k events a day = 1.5-6M credits a month = ~$8-30/month** at $5/M. To start safely: the 61 KOLs with
  reports + their strong side wallets (~400 wallets, ~$2-8/month), then the rest of `kols/` once a day's real
  count is seen. The meter gains a `webhook_event` count so /admin shows the real number from day one.
- GeckoTerminal + DexScreener: $0 (3 trending pages a minute = ~4,300 calls a day, well under the free limit).
- Solscan holders: top 10 every 15 min = ~1,000 calls/day = ~100k CU/day (~3M of the 20M monthly CU).
- Server: one thread, a few ms per pass. **Total: ~$2-30/month depending on how many KOLs are watched.**

## 4. Where it shows, and who gets it

- **A board page `/runners`** (Case File look: a "hot sheet" of index cards, stamps for status, no pills/dots):
  top 10 live, each with its score parts, KOL names, entry market cap, current market cap, Chart / Solscan / Copy CA.
  Below it: **yesterday's top picks and how they did** (peak multiple after the flag), the honest track record.
- **Telegram** (alerts bot): opt-in push when a token first crosses score 70 (at most ~5 a day), plus a daily
  admin-bot X draft "Yesterday's top runner on the board" with its numbers (posted by hand, like the build log).
- **Tiers** (suggestion, matches Silent movers in pricing.md): Rookie sees the board with a 30-min delay +
  the track record; Detective live board; Chief live + Telegram push + (later) the AI explanations. Not enforced
  during the beta unless you want it now.

## 5. How it is checked

- **What counts as a runner:** from the moment the board first lists a token (score >= 50), its price reaches
  **>= 5x within 24 h** and its peak market cap is **>= $1M**. "The day's runner" = the token with the biggest peak
  multiple among all tokens KOLs touched that UTC day.
- **Metrics:** hit rate of the #1 pick and of the top 3 (how often they turn into runners), how many of the day's
  real runners the board listed at all (and on which list), **lead time** (market cap when flagged vs the peak), and the rug rate
  (picks that fell 80% within 6 h). Baselines to beat: 5 m volume alone (your scan) and "most KOLs bought it" alone; the score should beat both.
- **Replay now:** KOL trades from the saved reports' cached histories (61 KOLs) + GeckoTerminal 5-min candles
  for volume at the time and the outcome. Limits: histories stop at each report's last refresh and busy KOLs are
  capped, so this is a rough first check (`scripts/runner_replay.py`, offline after one download).
- **Forward test:** the board records every pass (30 days kept); after 7-14 live days the real hit rate goes on
  /admin and the weights get tuned once. No public claims about accuracy before that.
- Offline tests: planted runners (several KOLs, rising volume) and negative controls (one KOL's side wallets only,
  a KOL dumping, a big established token, a tiny-liquidity rug) in `tests/scenario.py` + fake DexScreener data.

## 6. The AI layer later (slots in, never creates a pick)

- Input: an evidence packet per top-5 token (score parts, KOL trades with signatures, DexScreener figures, the
  token's own links/description). Output (JSON schema): a re-rank that may move a token at most 2 places, and a
  2-3 sentence "why" that must cite signatures from the packet; anything else is dropped.
- Cached per packet hash; runs when the top 5 changes, at most every 15 min. **Haiku 5.5** ($0.10/$0.50 per M
  tokens): ~100 runs/day x ~6k tokens = **~$0.10/day (~$3/month)**. Sonnet 5.5 only for the daily pick (~$0.30/day).
- **Narrative and media** needs a news source, which doesn't exist yet. Cheapest route: the Claude API's own web
  search tool, only for a token entering the top 3 (~$10 per 1,000 searches; cap 30/day = **~$9/month**), plus the
  token's own X/website/Telegram links from DexScreener. The model answers: what the narrative is, whether it's in
  the news/on X right now, and whether other tokens ride the same story. X's own API (search) costs $200+/month:
  not worth it yet. Media text is untrusted: the model summarises it, it never changes the scripts' numbers.
- Before shipping: the same replay as section 5, AI re-rank vs scripts-only on the same days.

## 7. Build order (after approval)

1. `runners.py`: trending 5 m scan (GeckoTerminal) + KOL-bought tokens (DexScreener), score, a `runner_snapshot` table (30 days).
2. Webhook watches the board wallet list (starting set from section 3); meter counts webhook events.
3. `/runners` page + `/api/runners`; yesterday's track record.
4. Telegram opt-in push + admin X draft.
5. Replay script + offline tests; README, CLAUDE.md, build-log post. Deploy only with your OK.

## Decisions needed

1. Start with the 61 reported KOLs (+ side wallets) or all 1,179 `kols/` wallets?
2. Runner definition: 5x within 24 h and peak >= $1M, OK?
3. Tiers: Rookie 30-min delay / Detective live / Chief push + AI, or open to all during the beta?
4. Telegram push to users now, or board-only first?

## 8. Owner's decisions (2026-12-10)

- **Good wallets need a track record.** Keep each KOL's history with the board's tokens: every token they bought
  while it was on the board, and whether it became a runner. A KOL's buys then weigh by their record (hit rate,
  shrunk toward the average until they have ~10 board tokens, so one lucky hit doesn't make a "good wallet").
  v1 records it from day one and shows it on the board; the weights use it once a KOL has enough history.
- **Board open to everyone, Telegram alerts need a sign-in, all free.** No plan tiers for this feature.
- **For now the board is admin-only** (404 for everyone else) while it's tested.
- Defaults taken (not answered yet): start with the KOLs that have saved reports + their strong side wallets on the
  webhook, all `kols/` wallets later; runner = >= 5x within 24 h of first listing and peak >= $1M (constants).
