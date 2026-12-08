# UnderTheRug: Side Wallet Finder

Give it one Solana wallet; get back wallets **strongly linked on-chain** to it, each backed by transaction signatures.
Project brief: [docs/BRIEF.md](docs/BRIEF.md). Status: **build-order steps 1–3** (funding tree; direct transfers; shared sweep destinations; deterministic scoring + evidence view). The AI judge (step 4) is next.

## Quick start

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -q
# offline demo on the planted cluster
.venv/bin/utr funding 5A4SAAvbeiMTGkeyUyegPNPcLKYqner5AbVvp1nYnoEj --fixture examples/demo_fixture.json
.venv/bin/utr links 5A4SAAvbeiMTGkeyUyegPNPcLKYqner5AbVvp1nYnoEj --fixture examples/demo_fixture.json
.venv/bin/utr score 5A4SAAvbeiMTGkeyUyegPNPcLKYqner5AbVvp1nYnoEj --fixture examples/demo_fixture.json
# re-score a saved lookup (no API calls), and check saved lookups against ground truth
.venv/bin/utr score --from out.json
.venv/bin/utr validate validation/known_links.local.toml out.json out2.json
.venv/bin/utr label out.json out2.json              # label ranked wallets (ground truth for validate)
# review a saved lookup in the browser (local page)
.venv/bin/utr view --from out.json
# live (Helius enhanced transactions)
HELIUS_API_KEY=... .venv/bin/utr links <ADDRESS> --json --db undertherug.sqlite
```

Flags: `--config FILE` (see `config.example.toml`), `--max-hops N`, `--json`, `--no-links`, `--db FILE`, `--hubs FILE`.

## Layout

| Path | Role |
|---|---|
| `undertherug/sources/base.py` | `DataSource` protocol: one call = one page of normalized `Tx`, newest first |
| `undertherug/sources/helius.py`, `helius_normalize.py` | Live Helius adapter + raw→`Tx` mapping (owner wallets, not token accounts) |
| `undertherug/sources/fixture.py` | Offline source over a JSON file of raw Helius txs (used by tests) |
| `undertherug/collect.py` | Bounded paging: window days, max txs per wallet, per-lookup API budget |
| `undertherug/filters.py` | Drops trades, wSOL wrap/unwrap, rent, dust, Jito tips/fees, failed txs (counted) |
| `undertherug/hubs.py`, `data/hubs.toml` | Known hubs: DEX programs, Jito tips, CEX hot wallets, bridges |
| `undertherug/funding.py` | BFS funding graph to `max_hops`; degree-cap hubs; child freshness + time-to-first-trade |
| `undertherug/context.py` | `LookupContext`: one API budget + history cache shared by all signal families |
| `undertherug/links.py` | Step 2: direct SOL/token transfers, shared sweep destinations, per-candidate family index |
| `undertherug/relay.py` | Relay (pass-through) detection: SOL in, ~same SOL out within minutes |
| `undertherug/render.py` | Text views; `.to_dict()` on every result for JSON |
| `undertherug/schema.sql`, `db.py` | SQLite: `wallets`, `edges` (one row per signature), `lookups` cache, `verdicts` (reserved) |
| `schemas/*.schema.json` | Evidence packet + AI verdict contracts for step 4 |
| `tests/scenario.py` | Planted cluster + noise + negative control; regenerates `examples/demo_fixture.json` |

## What step 1 outputs

- `first_funder` / `first_non_hub_funder` (flagged whether the target's full history was seen)
- Funding edges in both directions, up to 2 hops (siblings via a shared parent, grandchildren, co-funders)
- Per edge: all transfers with Solscan links, `child_fresh`, `child_funding_rank`, `minutes_to_first_trade`, `hub_side`
- Counts of everything filtered, every cap that truncated the search, and API calls used

## What step 2 adds (`utr links`)

- **Direct transfers**: every non-trade SOL/token flow between target and a counterparty; `bidirectional`, `repeated`.
  Hubs, degree-capped wallets and unsolicited inbound token pushes (airdrop spam) are dropped.
- **Shared sweeps**: a destination that ≥2 wallets sweep SOL into. It must be a *sink* (keeps ≥75% of inflow) with
  ≥2 sweep-like senders (≥2 transfers or ≥50% of their outbound SOL), **or** forward mostly to a CEX, which marks
  it as a likely shared exchange deposit address. Found from the target's top destinations (fetching their other
  senders, which surfaces wallets with no funding link) and from overlap among already-fetched cluster wallets.
- **Candidates**: evidence grouped per wallet by family. Funding counts only fresh-receiver funding (plus
  siblings via a parent, grandchildren, grandparents). `independent_families` drops a family whose signatures are
  all already used by another, so one transaction never counts twice.

## Relays and budget (after the first live test)

- **Relay detection**: an inflow (or a burst of inflows) followed within 30 min by outflows matching it to within
  max(1%, 0.002 SOL). Handles one→one, aggregation and splits. `relay` in the report gives the target's episodes,
  share of inbound SOL forwarded, recipients and sources; each direct link says whether the target forwards to it,
  from it, or whether it forwards into the target. Treated as a property of the direct-transfer family, not a new
  independent family (same signatures).
- **Early stop on hubs**: non-target wallets stop paging once they exceed `degree_cap` unique counterparties
  (`stop_reason: "degree_cap"`), instead of fetching up to 1000 txs just to confirm they're busy. The target is
  always fetched in full for its window.

## Lessons from live tests (FOMO trading wallet)

- **Swap-shaped trades**: a tx where one owner both sends and receives across 2+ assets (SOL == wSOL) is a trade,
  whatever program it uses. This removes swap legs through unlabeled routers and the app fees paid inside them.
- **Sweep minimum**: sweep transfers must be >= `min_funding_sol`; identical tiny payments from many wallets are fees.
- **Deeper target history**: `target_max_txs` (3000) for the lookup target; other wallets keep `max_txs_per_wallet`.
- **Degree cap ignores trades**, and trades are credited by value moved, not fee payer (apps sponsor fees).
- **Service accounts (deposit addresses)**: an address that forwards >= 80% of its main inflow (SOL or a token) to
  one hub (a known label, or a wallet past the degree cap) is a per-user deposit address at an exchange, casino,
  broker or perp venue. Reported under `service_accounts`, flagged in direct links, and kept out of `candidates`
  (the service holds the key). Any *other* wallet paying into the same deposit address becomes a shared-sweep
  candidate: same account at the service.
- **Deposit rules from real data** (`reason` field): `collector_pays_fees` (another wallet pays the fee to pull
  the funds to itself: custody, even when sweeps are batched outside the window), `known_hub`, `degree_cap`, or
  `fan_in` (collector gathers the asset from >= 20 wallets while staying under the degree cap).
  Guard: a wallet that trades is never a deposit address (`deposit_max_trades = 0`). Live false positive: the
  FOMO trading wallet forwards all its USDC to the owner's MetaMask, which receives USDC from 21 wallets.
- **Other senders are hub-checked**: before counting a wallet as a co-sender into a destination, the top
  `sweep_member_fetch` unknown ones are fetched and service/payout wallets dropped.
- `utr inspect ADDRESS` prints one page of a wallet's txs as the tool sees them, with full counterparty addresses.
- **Token deposits count**: sweep/deposit matching includes tokens the cluster sent itself, plus stablecoins
  (USDC, USDT, USD1, wSOL; `value_mints`) of at least `min_value_token_amount` from other senders. Other tokens
  from unknown senders are ignored (spam).
- Ground truth from the owner lives in `validation/known_links.local.toml` (gitignored).

## Step 3: scoring and evidence view (`utr score`)

`undertherug/score.py` weighs the families `index_candidates` found; it never adds a link. It runs on the
JSON of a links report, so saved lookups can be re-scored offline. Weights live in `[scoring]` (config.py).

| Family | How points are earned | Cap |
|---|---|---|
| funding | 25 for target ⇄ fresh wallet (20 sibling, 15 two-hop); +10 if the receiver is confirmed fresh; +5 if it traded within 60 min | 40 |
| direct transfers | one-way: 6 + 2 per extra transfer (cap 15). Both ways: 25 + 3 per extra (cap 35). +5 relay into/out of the target | 35 |
| shared destinations | same **deposit address**: 25 if paid in ≥ 2×, 12 if once. Same ordinary wallet: 10 sweep-like / 5, +2 per extra, +10 if that wallet is in the funding cluster. Candidate *is* the shared destination: 10 + 5 per other sender | 30 |

- +10 per extra independent family worth ≥ 10 points. A family whose txs are all counted elsewhere scores half.
- Bands: **likely** ≥ 60 (strongly linked on-chain), **possible** ≥ 25, **weak** below.
- Each reason lists its signatures; `--json` adds an evidence packet per candidate
  (`schemas/evidence_packet.schema.json`, checked by the stdlib validator in `schema_check.py`).
- Tuned on the owner's ground truth: a single payment into a shared deposit stays weak (a real non-link did
  exactly that), the target passing a sender's money on earns no relay points, and funding through a deposit
  address (the custodian pulling its own deposit) is not funding.
- Validation (2026-11-29, saved real lookups): 6/6 known links found (4 likely/possible, 2 as service
  accounts), 0/4 known non-links above weak.

## Busy targets: deep transfer scan

A KOL can burn `target_max_txs` (3,000) in a week of swaps (live: Cooker, 6.9 days), so older funding
and side-wallet transfers are never fetched. When the target's history stops at that cap, `deep.py` pages
on through **plain transfers only** (Helius `type=TRANSFER`, no swaps) up to `deep_window_days` and keeps
transfers worth >= `deep_min_usd` ($1k, like a manual Solscan filter):

- stablecoins (USDC, USDT, USD1): exact; SOL / wSOL: amount x `sol_usd` (one fixed price, `--sol-price`;
  approximate over long windows); other tokens: no price, **kept** and counted as "unknown value".
- The cut only decides what to fetch from older history; the recent full history is untouched and scoring
  is unchanged. Output: a `deep_scan` block in JSON and one line in the text views.
- Helius scans a window per type-filtered call, so pages can be short or empty; when a window has no match
  it answers with an error naming the signature to continue from (handled in `sources/helius.py`).
- Transfers inside other tx types (e.g. a transfer bundled into an UNKNOWN tx) are not in the deep scan.

## Busy targets: year scan (Solscan + Helius)

Needs `SOLSCAN_API_KEY` (paid plan; Lite works). With it, a busy target also gets a year scan, run alongside
the deep scan (`yearscan.py`):

1. Solscan `account/transfer` lists the target's large legs over `year_window_days`: SOL / wSOL >=
   `year_min_sol` (or `deep_min_usd / sol_usd`), USDC / USDT / USD1 >= `deep_min_usd`. Pages are numbered, so
   they're fetched in parallel (live: a year of Cooker in 27 s, 160 calls).
2. Those rows include trade legs (a swap's SOL leg is an ordinary transfer to Solscan; its `activity_type`
   doesn't say "swap"). Helius parses the transactions by signature (`POST /v0/transactions`, 100 per call).
3. The normal trade test drops the trades; the plain transfers join the target's history.

Live findings on Solscan (2026-11-30): the documented USD `value[]` filter is ignored (every range returns
the same rows); the per-token `amount[]` filter works; rows carry a `value` field (-1 = no price).
Memecoin transfers can't be size-filtered, so the year scan skips them; the Helius deep scan covers them for
recent history.

## Busy targets: recent scan (Solscan + Helius, replaces the deep scan)

With Solscan available, a busy target's last `recent_window_days` (30) are listed by Solscan in parallel
(every non-zero transfer leg) instead of paging Helius one page at a time. From the rows alone, before any
Helius call: swap-shaped txs are dropped (the target sends one asset and receives another; SOL == wSOL),
small SOL / stablecoin moves are dropped (the $1k cut), and tokens pushed in by wallets the target never sent
to are dropped as airdrop spam. The rest (memecoin bags sent by the target, big transfers, tokens from known
contacts) is parsed by Helius and filtered by the normal trade test. Without Solscan the deep scan runs.
Solscan's index misses some token transfers that Helius sees (and vice versa; live: 7nBe on 2026-11-04), so a
short deep scan (`deep_max_calls_with_recent`, 20 calls) runs beside it; it is hidden behind the year scan.
Probe (Cooker, one page): 82 txs in 3.3 h, 79 of them single-leg inbound rows (mostly zero-amount spam,
removed server-side with `exclude_amount_zero`).

## Local cache (`.utr_cache.sqlite`)

Live lookups keep what they fetch in a local SQLite file (`--cache PATH`, `--no-cache`; fixtures use no cache
unless `--cache` is given). `cache.py`:
- every fetched wallet history; within `cache_max_age_hours` (6) it is reused with no API calls, after that it is
  **topped up**: pages from the newest tx until one already cached, so only new activity is fetched;
- hubs (stopped at the degree cap) are reused for `hub_max_age_days` (30) without a top-up;
- a busy target's scan results (recent / year / deep): reused while fresh, else re-run only for the period since
  the last run (one day of overlap) and merged with the cached results;
- a wallet first cached as a counterparty is deepened (no window, target cap) when it becomes a target.
- finished reports: a repeat lookup within `result_max_age_hours` (24) returns the saved report (`--refresh` redoes it);
- histories cut short by a lookup's budget are saved and continued by the next lookup, so no fetch work is lost.
Live (Cooker, Developer plan): cold 226 s / 350 calls; next run 185 s (budget went to 56 more counterparties);
third 147 s / 265 calls (budget no longer exhausted); cached report 0.14 s. Transactions are stored zlib-compressed:
~1.5 KB each, ~108 MB after these Cooker runs, so at hundreds of KOLs this belongs in a server database.
The JSON `cache` block and the text view report reused / topped up / fetched counts. The file holds only public
on-chain data already fetched; it is gitignored and stays local.

## Speed and dormant wallets

- **Parallel fetching**: Helius takes ~3 s per call but answers several at once as fast as one. Funding-tree
  frontiers, direct-link profiles, sweep destinations and sweep members are fetched `fetch_workers` at a time.
- **Busy targets are spotted from page 1** (100 txs in < `busy_first_page_days`): the full history is capped at
  `busy_target_max_txs` (mostly trades), and the deep scan (from now, `deep_max_calls_with_year` calls) and the
  year scan start at once, beside it. The budget grows by `busy_extra_calls` so counterparties get profiled.
- **Year scan skips pools**: a counterparty with >= `year_pool_min_rows` large legs in both directions is a
  trading pool; its txs aren't sent to Helius. One-way contacts (payments, side wallets) are never skipped.
- **Dormant wallets**: the target ignores the time window (it is bounded by the tx cap). Other wallets keep at
  least `window_min_txs` newest txs however old, and keep paging past the window while they are nearing the
  degree cap, so an old hub is still recognised. Before this, a target quiet for 90+ days returned nothing.
- `timings` (seconds per phase) and `busy` are in the JSON and the text view.
- **The Helius plan sets the floor.** Free: 2 Enhanced API requests/s and 100 credits per request. A busy
  lookup (Cooker, 2026-11-30) makes ~350 calls: >= ~3-4 min and ~35k of the 1M monthly credits however it is
  parallelised (pacing at 2.0/s still drew 116 429s; default `max_rps` is 1.5). Developer ($49/mo): 10/s,
  10M credits. Cutting the deep scan to 15 calls lost 4 of 10 known Cooker side wallets (they were found via
  memecoin transfers), so it stays at 40.

## Precision for busy targets (2026-11-30)

- **Funding with unknown freshness** scores `fund_unknown_fresh_penalty` (10) less, and the "traded soon after"
  bonus needs a confirmed-fresh receiver: funding is strong only for a fresh child (brief), and a busy KOL trades
  minutes after anything. Cooker: possible+ 116 -> 53; the cost is FTX2/AgyyoB/3Tih (one large SOL transfer
  each) falling to weak. A size bonus for large funding (+7 for >= 25 SOL) brings them back but adds ~24
  unknown possibles; left off until there are known non-links for a busy target.
- **Bag transfers**: one-way sends of 2+ different tokens (not SOL/stablecoins) score 10 + 4 per extra token
  (cap 25): moving holdings, not paying (Cooker -> 2asL, HJiHq: both confirmed).
- **Quick profiles**: direct counterparties beyond the top 10 get their newest 100 txs (1 call each, extra
  budget unless the cap is already reached). Any profiled wallet with >= `light_service_min` (50) different
  wallets in its newest 100 txs (trades excluded) is exchange/payout-like: dropped from direct links and treated
  as a hub in the funding tree, though under the 200 degree cap.

- **Service destinations**: a shared destination that >= `dest_service_min_senders` (10) other wallets pay into
  is a service (live: Gacha, 24 senders; user-confirmed not linked). It is not a candidate and paying into it is
  not evidence. A deposit address is one user's and has few senders, so it is unaffected.
- Validation after these (Cooker, user-checked 2026-11-30): top 7 all confirmed side wallets, next 6 wallets the
  user calls dead/abandoned; 11 of 15 confirmed at possible or better; 0 false positives across all three cases.

## Activity labels (`activity.py`)

Each candidate gets a label beside its score (never part of it; a dead wallet can still be strongly linked):
**active** (traded in the last `active_days`, 30), **holding** (recent transfers, no trades, still has funds),
**dormant** (nothing for 30 days, still has funds), **empty** (balance under the bar), **pass-through** (never traded,
few txs, sent on >= 80% of what it got), **unknown**. Facts shown: last seen, recent trades, balance (SOL for every
candidate in one batched RPC call per 100; USDC/USDT only where SOL alone is under the bar).
- "Empty" scales with the target: bar = max(floor, 1% of the target's SOL+stablecoin balance), floor $100, or
  `empty_min_usd_busy` ($500) for a busy target, because a KOL's wealth sits in memecoins and other wallets
  (Cooker holds ~$1.4k in SOL+stablecoins).
- Balances are valued at `activity.sol_usd` (the current price; set it in config.local.toml), not the
  conservative `collect.sol_usd` cut-off price.
- Live (Cooker, 2026-11-30): all 4 wallets confirmed by matching buys -> active; every wallet the user called
  dead -> empty (3xGa: $87 here vs $69 on Solscan, SOL price estimate); FTX2/AgyyoB/3Tih (weak scores) -> active.
  Labelling took ~30 s (quick profiles + ~117 stablecoin checks).

## Co-trading (step 5, `cotrade.py`)

Each candidate's swaps are matched to the target's on the same token and side within `window_s` (30 s); the
signal is distinct tokens matched, 3+ (brief). Score: 25 for 3 tokens, +5 per extra, +10 if 2+ are in the very
same slot, cap 40; an independent family like the others. Only existing candidates are checked (it confirms,
it doesn't discover); each one's history is extended just far enough (<= `max_pages`) to cover the target's
own trading window (for a busy target, its newest 1,000 txs).
- **Copy-traders**: a bot that copies a KOL buys seconds after him, every time, never in his slot. When >= 90%
  of matches lag the target and none share a slot, co-trading scores 0 and 10 comes off the total (evidence of a
  separate follower) and it never counts toward the independence bonus.
- Evidence packets get `co_trade` links: candidate sig, target sig, token, side, seconds and slot delta.
- Live (Cooker, 2026-11-30): all 15 confirmed side wallets reach possible or better (13 likely), 0 false
  positives across all cases. FTX2 / AgyyoB / 3Tih (one funding transfer each, weak before) now co-trade 16-56
  tokens with him. The 9 unknown wallets that also co-traded at full points were all confirmed side wallets.
  After that: 24 confirmed side wallets; the likely band is 15 of 15 confirmed; the top 30 hold 23 confirmed,
  6 the user calls dead, 1 unknown. ~60 s with a warm cache.

## Batch sends (`score.py`, family `distribution`)

The target sends the same token (not SOL / stablecoins) to 2-15 wallets within `dist_window_min` (60): it is
splitting a position across wallets. 15 points, +5 per extra batch, +5 if in the very same transaction, cap 30;
independent of the transfer itself (the fact is about the other wallets' shares). More than 15 recipients is a
giveaway, not scored. Computed from the target's own outgoing transfers at scoring time (re-scores offline).
Live (Cooker): 6 tokens went to 2-7 wallets each, mostly in the same minute or transaction; all 13 recipients
are confirmed side wallets. Likely band after this: 20 of 20 confirmed.

Fixes found while re-running all cases live (2026-11-30):
- The target is never treated as a hub in its own lookup (an old wallet passed the 200 degree cap over years of
  history, which dropped its own outgoing transfers from the shared-destination check).
- The target keeps at least `target_window_min_txs` (500) newest txs, then `window_days` applies (instead of no
  window): dormant wallets still get a history; old wallets aren't fetched back for years (old wallet: 165 -> 88 s).
- Target destinations are ranked by value first (SOL + stablecoins), so memecoin giveaways don't crowd out
  deposit addresses from the `sweep_dest_fetch` (now 20) checked.

## Internal web view (`utr view`, `view.py`)

A local page for reviewing one lookup without reading JSON. It shows what `score_report` produced; it never
scores or adds anything itself.

```bash
.venv/bin/utr view --from out_cooker20.json          # saved lookup, no API calls -> http://localhost:8765/
.venv/bin/utr view <ADDRESS> --config config.local.toml   # live: progress page at once, results when done (--refresh)
.venv/bin/utr view --from out.json --out page.html   # write the page to a file instead of serving
```

- One row per wallet: rank, band (likely = strongly linked on-chain / possible / weak), score, which signals
  scored, activity label and when last seen. Click a row for the breakdown: each reason with its points and its
  txs (one tx links straight to `solscan.io/tx/…`; several open as a list), plus last seen, trades and balance.
- "no trades seen" beside the activity label: no swaps in the txs fetched for that wallet (a stash, payment
  or OTC wallet rather than a trader; the tooltip gives how many txs were checked). Not part of the score.
- Controls: Likely / Likely + possible (default) / All, hide dead wallets (empty / pass-through; shown dimmed
  otherwise), find by address. The choice is remembered in the browser.
- Folded at the bottom: deposit addresses, service-like wallets, and lookup details (API calls, time, busy
  flag, scans, cache, filter counts, truncations).
- **Live lookups** (`utr view ADDRESS`, `progress.py`): the page opens at once and shows the lookup as it runs:
  each step (wallet history, a year of large transfers, funding tree, direct transfers, shared destinations,
  matching trades, activity) with a spinner, a tick, its time and what it found; a progress bar (calls used vs
  the budget plus allowances still to come, or the steps' usual share of the time, whichever is further);
  time left; and "found so far": candidates scored on the evidence gathered up to that step. When it finishes
  the page turns into the review page. The page polls `/api/progress` once a second; the lookup runs in a
  background thread and its result is the same with or without anyone watching (tested). A fresh cached report
  finishes at once; a failed lookup shows the error on the page. Live (Cooker, warm cache): 34 calls, 44 s
  (31 s of it activity balance checks); 24/24 confirmed found, likely band = the 20 confirmed.
- Stdlib `http.server`, bound to 127.0.0.1 by default (`--host` / `--port`, `--port 0` = any free port,
  `--open` opens a browser). One self-contained page (inline CSS/JS, data embedded, strict CSP, no CDNs);
  the same data is at `/api/report`. Validation ground truth is not shown.

## Batch lookups (`utr refresh`, `refresh.py`)

Looks up every wallet in a list and saves each report, then `utr view --dir` browses them.

```bash
.venv/bin/utr refresh kols.txt --config config.local.toml              # -> reports/<address>.json + reports/index.json
.venv/bin/utr refresh kols.txt --config config.local.toml --max-calls 2000
.venv/bin/utr view --dir reports                                       # list page; click a wallet for its view
```

- List file: one wallet per line, an address and an optional name before or after it (`Cooker 8deJ…`);
  `#` comments. Lines without exactly one valid address, and duplicates, are reported and skipped.
- Targets run one at a time over one Helius source, one rate limit (`helius.max_rps`) and one history cache,
  so wallets shared between KOLs are fetched once. A report still fresh in the cache
  (`result_max_age_hours`, 24) is reused with no calls; `--refresh` redoes them (histories still come from the cache).
- `--max-calls N`: no new lookup starts once the run has used N API calls (checked between wallets, so one
  lookup can go past it; the rest are marked `skipped`).
- A failing wallet is recorded as `error` with the message and the run goes on (exit code 1 at the end).
  `index.json` is rewritten after every wallet, so an interrupted run keeps what it finished.
- `index.json`, per wallet: name, status (`ok` / `cached` / `error` / `skipped`), file, API calls, seconds,
  likely / possible / weak counts, top score, busy flag; plus run totals.
- `utr view --dir FOLDER` serves the list at `/` and each report at `/w/<address>` (names from the list are
  shown), reading the folder on each request, so a refresh still running shows up as it goes. Only addresses
  in `index.json` are served (a folder without one: any `utr links --json` files in it).
- `reports/` is gitignored. Fixtures use no cache unless `--cache` is given.
- `utr refresh` rewrites `index.json` with only the wallets in the list it's given. To add wallets to the site's
  `reports/` without redoing the rest, look each one up and add it with `refresh.add_to_list` (what the beta app does).
  On 2026-12-02 this added 42 leaderboard KOLs to the server in one run (13,255 Helius calls, 0 failures).

## Second KOL: West (2026-11-30, live)

`JDd3…CJPN`, no ground truth yet (owner confirms by hand).
First run: 500 calls, 183 s, busy; 9 likely, 193 possible. Two fixes from it:
- **Token dust** (`filters.dust_token_amount`, 0.00001 units): 118 "possible" wallets were pings of 0.000001 of
  one pump token from the target, each sent straight back (2-tx wallets). Token transfers below the bar are
  dust, like SOL under `dust_sol`. Planted control: DUSTPING1..3 in `tests/scenario.py`.
- **Gacha** is in `hubs.toml` (`accounts.service`): owner-confirmed service on Cooker; here it had too few
  senders to be caught per lookup and ranked #9 likely.
After: 434 calls, 140 s; 9 likely (6 with batch sends, 3 co-trading), 79 possible (mostly funding + two-way SOL
with wallets now empty). Saved cases have no token transfers under the bar; validation unchanged.

## Cost per lookup: cold lookups and replay (2026-11-30)

The saved Cooker report came from its 20th run, each building on the cache. A first lookup of a big KOL
(what a beta user runs) is different: the budget always gets spent (whatever one phase leaves, the next uses),
and before this change the funding tree, direct links and sweeps used all of it, leaving co-trading 0 calls.
Cold, Cooker found 15/24 confirmed side wallets.

- **Replay** (`sources/replay.py`, `scripts/replay_grid.py`): rebuilds a lookup from `.utr_cache.sqlite`
  (read only) as if cold, counting every page as a call, so settings can be compared on real targets with no
  API calls. It sees the union of every earlier run, so it overstates bands for Cooker; compare settings with
  each other, then confirm the winner with one live run.
- `api_calls_by_phase` in every report: funding (target + scans + tree), direct, sweeps, co_trading, activity.
- **Co-trading has its own allowance** (`cotrade.max_calls`, 250), granted even when the lookup budget is
  spent, strongest candidates first. Replay, Cooker: 100 -> 17/24, 150 -> 21/24, 250 -> 23/24.
- `links.light_profile_links` 150 -> 50 and `collect.busy_extra_calls` 150 -> 50: ~200 fewer calls, no
  recall loss in replay. Activity quick profiles are capped (`activity.max_profiles`, 60; labels never change
  a score). Fewer funding counterparties per node (25 -> 10) didn't lower the total, so it stays 25.
- **Unchecked shared destinations are not evidence**: with the budget spent before a destination's history
  could be fetched, its sink / service / hub checks never ran, but it still counted. Live cold Cooker: 19
  wallets he funded that pay each other reached likely that way. Now dropped (`sweep_dest_unchecked`, noted in
  `truncated`). A cold busy lookup therefore has no shared-destination evidence; co-trading covers it.
- Live, cold (`--no-cache`), Cooker: **458 calls, 130 s, 24/24 confirmed found** (20 likely, all confirmed, once
  unchecked destinations are removed; `out_cooker_cold1.json` predates that fix). Replay at the same settings:
  West 586 calls 5/5, FOMO 142 calls 3/3, old wallet 231 calls 3/3; no known non-link above weak.
- A big KOL still costs ~450-600 calls cold (~45-60k credits), so the floor is set by design, not settings:
  look up on demand and cache, or a cheap first pass with the full lookup only for wallets someone opens.

## Private beta (`utr serve`, `app.py`, `deploy/`)

The web app for invited testers at undertherug.io: they browse the KOL list (`utr refresh` output) and run a few
lookups of their own, watching each one live.

```bash
cp beta.example.toml beta.local.toml        # one random code per tester (gitignored)
.venv/bin/utr serve --config config.local.toml          # local: http://localhost:8765/
```

- **Invites**: `beta.local.toml`, `[invites] "<code>" = { name, plan, daily_lookups, admin }`. Codes are 12+ characters
  and checked in constant time; sign-in sets an HMAC-signed HttpOnly SameSite=Lax cookie for 30 days (`UTR_SECRET`
  env var, required on a server). Editing the file applies on the next request; removing a code revokes it.
  10 sign-in attempts per client per 10 minutes.
- **Allowance**: the user's plan sets new lookups per UTC day (Rookie 1, Detective 2, Chief 10; see "Plans"
  below); `daily_lookups` overrides it; admins unlimited. Saved reports (the KOL
  list, anything already looked up) are free to view; a fresh report (< `result_max_age_hours`) is never looked up
  again; a failed lookup is refunded. `beta_usage.sqlite` keeps the counts and who looked up what.
- **Queue**: one lookup at a time, in order, so the provider rate limits hold. Two testers asking for the same
  wallet share one job (the second isn't charged); the live page shows the place in line.
- **Pages**: sign-in, home (search, allowance, KOL list, your recent lookups), "no report yet" with a lookup
  button, the live progress page, the review page (with "look up again" once a report is stale).
- **Security**: POSTs need a same-origin `Origin` header, and lookups a JSON body; strict CSP with
  `frame-ancestors 'none'`; addresses validated before use; report files only from the KOL index. The app binds to
  127.0.0.1; `--behind-proxy` trusts `X-Forwarded-Proto` / `CF-Connecting-IP` from the proxy (secure cookies,
  per-client sign-in limits). The validation ground truth is never read.
- **Deploy**: `deploy/DEPLOY.md`: a small Ubuntu server, `systemd` unit (hardened, writes only to the app folder),
  keys and `UTR_SECRET` in a root-only env file, and a Cloudflare Tunnel for https://undertherug.io (no inbound
  ports).
- Tests: `tests/test_app.py` (real HTTP server on a free port, planted scenario, temp cache): sign-in, tampered and
  revoked sessions, origin/JSON checks, lookup -> live -> report, daily limit, admin, free KOL reports, shared jobs,
  refunds, sign-in rate limit.

## Frontend (2026-11-30)

One design for every page, in both `utr view` (local) and `utr serve` (beta): dark, Solana purple, Cabinet Grotesk
headlines and Satoshi text (free ITF licence: self-hosting on our own site allowed, redistribution and editing of the
files not, so keep `undertherug/static/fonts/` out of any public copy of the code). Mockups in `design/mockup.html`.

- **Files**: `static/app.css` (styles), `static/app.js` (all pages: wallet map, live feed, results list, home,
  landing), `pages.py` (skeleton markup; data embedded as JSON, filled by app.js with textContent only),
  `explain.py` (plain-language evidence), `progress.py` (live events). Served at `/static/...` (four whitelisted
  files); CSP `script-src 'self'`. `utr view --out page.html` inlines everything (fonts too) into one file.
- **Wallet map**: distance from the centre = link strength (score), size = SOL traded in the last 30 days
  (`activity.volume_sol_recent`, a lower bound marked "+" when the fetched history doesn't reach back 30 days; balance
  for wallets that hold but don't trade), colour = band. Bubbles float, push each other apart, calm down while the
  pointer is over the map and freeze on hover; 22+ px invisible hit areas; drag, hover / keyboard focus for a facts
  card, click to open the wallet's row. Reduced motion: still, but interactive.
- **Names**: the looked-up wallet is shown by name with its address ("Cooker (8deJ…XhU6)") when known: the KOL list
  (`utr refresh` names), fixture labels, or `utr view --name`. Linked wallets always show addresses.
- **Plain language** (`explain.py`): one sentence per signal from the facts, e.g. "Bought or sold the same 57 tokens
  within seconds of Cooker, 16 times in the very same block", with the transactions behind it.
- **Live lookups**: every wallet the lookup reads is a `check` event; after each step the evidence so far is scored
  and compared with the previous step, giving `found` / `evidence` events (sentence, score, band, map point, "now
  strong"), `drop` events for wallets ruled out (exchanges, busy hubs, services, deposit addresses) and `activity`
  events (label, 30-day volume). The page polls `/api/progress?since=N` once a second; the map adds wallets as they're
  found and moves them inward as their score rises. Results are identical with or without anyone watching (tested).
- **Landing showcase**: `UTR_SHOWCASE=<wallet>` (server env) makes the landing map show that wallet's own lookup, as
  "A Top KOL" with that KOL's real picture lightly blurred (a recognisable teaser), served at `/showcase-avatar` so no
  address-bearing file name or real name reaches the page. Unset: the first KOL, unnamed.
- **Beta app**: `/` is the public landing page when signed out. Its hero map is a real KOL lookup with every wallet
  address replaced by an opaque id (tested: no real address in the page). The app keeps each finished lookup's report
  itself, so a run without a history cache still shows its result (bug found in the browser).

## KOL names and pictures (`utr kols`, `kols.py`)

CabalSpy's list endpoint (`GET https://api.cabalspy.xyz/v1/wallets?blockchain=solana&type=kol`, key in
`CABALSPY_API_KEY`, sent as a Bearer header) returns every KOL wallet it tracks with a name, avatar URL and socials.

```bash
CABALSPY_API_KEY=... .venv/bin/utr kols sync            # list -> kols/cabalspy.json, avatars -> kols/avatars/
.venv/bin/utr kols sync --types kol,smart               # more categories; --no-avatars to skip pictures
.venv/bin/utr kols sync --demo                          # keyless demo server, 5 sample rows
.venv/bin/utr kols show
```

- Any looked-up wallet CabalSpy lists gets its name and picture: results header (with an @handle link to X), live
  page, the map's centre bubble, KOL cards. Your own names (KOL list, `--name`) win. Search boxes accept a name or
  @handle (`/api/find`, exact match or a unique prefix; no guess when ambiguous). As you type, both search boxes
  suggest KOLs from the whole synced CabalSpy list plus your KOL list (`/api/kols?q=`, signed in only): picture,
  name, @handle, short address; ranked name start > handle start > a later word > anywhere, or a 4+ character
  address prefix. Picking one opens its page ("Look up CookDoc?", with name and picture) and never starts a lookup.
- In the beta app, a looked-up wallet that CabalSpy lists as a KOL joins the KOL list (report file, index row, a
  line in `kols.txt`) when its lookup finishes or when its results are first opened. Recent lookups show KOLs' names
  and pictures; other wallets get a default picture.
- A linked wallet that CabalSpy itself lists as a KOL wallet is tagged with that name ("Listed on CabalSpy as ...").
  Only the looked-up wallet gets a picture; labels are CabalSpy's public ones, never a claim about who owns a wallet.
- Untrusted data: addresses validated, names cleaned (control and bidi characters removed, 60 chars), handles taken
  only from x.com / twitter.com URLs, avatars only from https://cabalspy.xyz, at most 1 MB, kept only if the bytes are
  PNG / JPEG / WebP / GIF (the file type is taken from the bytes: live avatars are JPEGs behind `.png` URLs), and
  served from `/avatars/<address>.<ext>` only for files the list recorded. `kols/` is gitignored.
- Live check (demo server, 2026-11-30): 5 rows, all 5 avatars downloaded and passed the checks.

## Labelling ground truth (`utr label`, `labels.py`, `label_view.py`, 2026-12-01)

Before an AI judge can be trusted, we need to measure it, and the truth file mostly holds confirmed *links*. The
possible band (about 120 wallets across the saved lookups) was almost unlabelled, so its precision was unknown.

- `utr label out_west1.json out_cooker20.json ...` (or `reports/*.json`) opens a local page on 127.0.0.1:8766:
  a tab per lookup, every strong + possible wallet (`--bands`) with the same plain-English evidence and Solscan
  links as `utr view`, and what the truth file already says. Label each one Linked / Not linked / Unsure, with an
  optional note. Keys: J/K move, Y/N/U label (and move on), O opens Solscan. "Unlabelled only" hides finished ones.
- Labels go to `validation/labels.local.json` (gitignored; JSON because a TOML writer would destroy the truth
  file's comments). Each label records the band and score the tool gave at the time.
- `utr validate` picks the labels up automatically (labels.local.json next to the truth file, or `--labels`).
  A label wins over the TOML for that wallet; Unsure takes it out of the count. The output ends with
  **precision by band**: of the labelled wallets in each band, how many are linked. That is the baseline a scoring
  change or the AI judge has to beat.
- The page is owner-only and local: it reads saved files only (no API calls), accepts writes only for wallets
  shown on it, as JSON, from this machine (Host and Origin checked, so other sites can't post to it).
- Baseline on 2026-12-01 (truth file only): likely 28/28 linked, possible 5/5, weak 0/2. Few labels for the
  possible band, so that 100% says little.

## Known identities (Helius wallet identity, `identity.py`, 2026-12-01)

Solscan's account labels need a higher Solscan plan (our key gets HTTP 401 on `account/metadata`). Helius, which
we already use, has `POST /v1/wallet/batch-identity`: 100 wallets per call, naming exchanges, trading bots,
market makers, fee and protocol accounts, and some public people ("Kev @Kevsznx").

- Every lookup now ends with an **identity** step over all candidates (1 call per 100; cached 30 days in
  `.utr_cache.sqlite`, table `identity`, unknown wallets too). The report keeps the known ones under `identities`.
- `score_report` leaves out wallets Helius names as a company or protocol account (exchanges, trading apps/bots,
  trading firms, market makers, fees, authorities). Kept and scored on the evidence: individuals, and flagged
  wallets such as "Pump.fun Serial Deployer" (category "Exploiter, Hackers & Scams"), which a trader may run on the
  side. Results pages list the left-out services by name under "Service-like wallets".
- Names of people and flags are shown only on the local label page, never on public pages.
- `utr identify FILE...` adds identities to saved lookups in place (needs HELIUS_API_KEY).
- Reports saved before the identity check (the result cache, `reports/` files) get it when they are served
  (`identity.ensure_identities`: beta app pages, `utr refresh`/`links` reusing a cached result). First open of an
  old report costs one call per 100 candidates; after that the identity cache answers. The report's age is kept.
  (Found live: West's server report still ranked "Jupiter Perps Vault Authority" #89 possible.)
- First run (saved lookups): West 21 of 384 candidates known (16 services, all weak except "Jupiter Perps Vault
  Authority", which was in the possible band: now gone); Cooker 2 of 139; matsu (confirmed) is known as an
  individual and stays strongly linked. Coverage is sparse, so this removes obvious services but is no
  substitute for labels.

## Scoring from owner labels (2026-12-01)

95 owner labels (West 58, Cooker 37) plus the truth file, broken down by evidence pattern rather than score:

- **Funding both ways** (the target funded the wallet AND the wallet funded the target): 69/69 linked across both
  traders. One-way funding is everywhere (hundreds of wallets, mostly weak) and was never labelled false, but
  it is far less specific. New `fund_round_trip` = 30, added on top of the funding cap; the explanation says
  "...: money went both ways". With the transfers that come with it, these wallets now rank strong.
- **Paying a wallet the target also pays** (West: both payers into matsu, a confirmed side wallet) was labelled
  not linked. The bonus for a shared destination inside the target's funding cluster (`sweep_in_cluster_bonus`,
  was 10) is now 0.
- A score cutoff does not separate links from non-links (3 false at 35-37, 2 true at 29.5); the evidence type does.

Replay on the saved lookups (offline, `utr validate`): strong 28/28 -> **96/96**, possible 84/90 -> 16/20,
false positives 6 -> 4, no confirmed link lost. Bands across the 4 lookups: strong 33 -> 112, possible 130 -> 54.
What stays in possible is the genuinely uncertain part (one-off payments, shared exchange deposit addresses):
the AI judge's job. The scenario's fresh sibling SIB1 drops from strong to possible (it relied on the cluster
bonus); a report-level test plants a round trip (strong) and one-way funding (weak).

## Emptied wallets fold away (results page, 2026-12-01)

With round-trip funding ranking strong, most strong links of a busy KOL are emptied burners (West: 71 of 89
strong + possible wallets are empty or pass-through; 18 still hold or trade). They are good evidence but not
where the action is, so the results page now:

- lists wallets that still hold or trade first; emptied ones (activity label empty or pass-through) fold into one
  row at the end, "71 emptied wallets · still linked, nothing left in them now", which opens to dimmed rows
  (searching an address, or clicking an emptied wallet on the map, opens it);
- says so in the header ("18 still hold or trade; 71 have been emptied") and shows "Still active" as a KPI;
- gives active wallets first claim on the map's 70 bubbles and its name labels; emptied bubbles and their spokes
  are faint;
- adds a sort: Strongest link (default, the evidence order) or Most active (30-day SOL traded, then trades, then
  balance).

Nothing is hidden or re-scored: bands and ranks are unchanged.

## Other KOLs are not side wallets (results page, 2026-12-01)

A linked wallet that is publicly listed as ANOTHER trader's (the CabalSpy KOL list, or a Helius identity naming a
person with an X handle) is shown apart: "Other KOLs linked on-chain", with its evidence and strength, and left
out of the side-wallet list, the map, the counts and the landing demo. A wallet listed under the looked-up
trader's own handle stays a side wallet. Scores don't change, so `utr validate` is unaffected.

The headline and the KOL cards (beta home page, `utr view --dir` list) count side wallets the same way, from
`summary.side_bands` of the report as scored now; `index.json` keeps the counts from when a report was saved,
which went stale after the scoring change (found live: cards disagreed with their results pages).

Names shown there come only from the KOL list (as the KOL chips already did); a person known only to Helius is
shown as "Another trader's public wallet", unnamed. West: matsu (@matsu_sol) and Kev (@Kevsznx) move there
(62 strong side wallets instead of 64). matsu is also an owner-confirmed link (likely West under another alias),
but the owner's call (2026-12-01): a listed KOL is shown as a separate trader. It stays "linked" in the truth
file, so validation still counts it; only the page groups it apart.

## Refresh button (results page, beta app, 2026-12-01)

Under the headline: "Looked up 21 h ago" (bold, white) and a Refresh button. A refresh re-runs the lookup without
the saved-result shortcut, so it is incremental: cached wallet histories are only topped up with transactions
since their last fetch, and a busy trader's scans re-run only for the period since their last run (live, Cooker
warm: ~34 calls / 44 s vs ~350 cold). Wallets seen for the first time are still fetched in full.

- A refresh counts as one lookup against the daily allowance (admins unlimited); the tooltip says so.
- Not within an hour of the last lookup (`BetaApp.REFRESH_MIN_AGE_S`): the button is disabled and the server
  answers "ready" without charging or calling any API.
- `utr identify` keeps each file's modified time: pages show a report's age from it.

## CabalSpy credits (2026-12-02)
CabalSpy credits ran out mid-month, so the app now spends fewer and survives without them:
- **The check before each lookup** (`kols.match_wallet`) never calls CabalSpy (2026-12-03, owner: lookups must
  spend no CabalSpy credits). Before, every lookup of a wallet not on the saved list (most non-KOL lookups, their
  Refreshes and the nightly refresh) cost one `/v1/wallets/lookup` call. Now the name and picture come only from the
  saved list (`utr kols sync`, run by hand); a wallet that isn't on it gets no name or picture, and the live feed says
  "Not on the saved KOL list". `UTR_CABALSPY_LOOKUPS` is gone (nothing left to switch off). Guarded by
  `tests/test_kols.py::test_lookups_and_refreshes_make_no_cabalspy_calls` (lookups + refreshes through the app, with a
  key set: fails on any CabalSpy request or `cabalspy` meter count).
- **What still calls CabalSpy** (owner kept these, 2026-12-03): the `/leaderboard` page and the home page's PnL sort
  (one leaderboard fetch per period, 10 credits, cached 3/6/12 h: at most ~14 a day), and `utr kols sync`.
- **The leaderboard** keeps its last good board per period in the usage DB (`kv` table). A restart, or a failed
  fetch (no credits), shows the saved board with "showing the last update". Before, a restart left the page empty
  until CabalSpy answered again.
- When credits reset, run `utr kols sync` on the server (deploy/DEPLOY.md) to refresh names, pictures and new KOLs.

## Leaderboard (beta app, `/leaderboard`, 2026-12-01)

A signed-in page (link in the app bar) of Solana KOL wallets by realized profit over 24 h / 7 d / 30 d, from
CabalSpy's `GET /v1/wallets/leaderboard?blockchain=solana&type=kol&period=...` (`kols.fetch_leaderboard`; every
row validated like the KOL list). CabalSpy ranks by volume; we sort by profit, volume or win rate (5+ closed
trades) on the page and show the top 100 of all wallets that traded in the period (~357 for 7 d).

- Cost: one request (10 CabalSpy credits) per period, fetched only when someone opens the page, then cached
  3 h (24 h board), 6 h (7 d) and 12 h (30 d): at most ~14 requests a day, inside the free plan's 10,000
  credits a month. If CabalSpy fails, the last good board stays up with a note.
- Each row opens our page for that wallet; KOLs with a saved report show their strong side-wallet count
  (West: #1 by volume this week, -$6.6k on his listed wallet, 62 strong side wallets).
- Profit is the listed wallet's only; "Silent movers" (profit including side wallets) is marked Coming soon.
- CabalSpy's docs state no terms for public display; the page stays signed-in only until that's confirmed.

## Your own wallet names (beta app, 2026-12-01)

A tester can name any wallet that isn't a listed KOL: on its results page the big button reads "Save wallet" until it
has a name (a popup asks for one), then turns back into "Watch <name>"; the pencil next to the name renames it in
place. Names are saved per invite (`Usage` table `wallet_name`, in the usage sqlite) and shown only to that
tester: results page title, home "recent" list, search suggestions ("Your name"), `/api/find`, the not-yet and live
pages, and the KOL label in their own clusters and alerts (`WatchStore.relabel`). Listed KOLs keep their public name
(`POST /api/wallet/name` returns 409); an empty name clears it. Names are cleaned like cluster names (40 characters,
no control or direction characters).

### Landing links and cache-busting (2026-12-01)
Landing section links scroll smoothly without adding `#how` etc. to the address; the page also rewrites `/login`
(where a wrong code lands) and any old `#section` to plain `/`. Sign-out and signed-out pages redirect to `/`.
`/static/app.js` and `app.css` are linked as `?v=<content hash>` (`pages.asset_v`): static files are cached for an
hour, so without it a deploy left browsers running the old script against new pages for up to an hour.

### Copy pass (2026-12-01)
Landing: hero mentions alerts, nav has an Alerts anchor, a new Alerts section (clusters, your rule, instant on site and
Telegram), step 03 is "Review, then watch", and the lookup time reads 1-4 min (a busy first lookup is ~3-4 min on the
free Helius plan; the old "~1-2 min" was optimistic) plus "a refresh only reads what's new". Home lists "Your saved
wallets" (private names). Alerts intro covers sells, Telegram, speed and rule-outs. Results back link reads "Lookup"
in the beta app ("All wallets" in `utr view --dir`).

## Admin bot (`admin_bot.py`, 2026-12-02)
A second Telegram bot, only for admins (`TELEGRAM_ADMIN_BOT_TOKEN`; it must differ from the alerts bot's token, or
the app turns it off with a message). Set up: deploy/DEPLOY.md section 8.
- **Linking:** /admin > "Admin bot" > Connect opens `t.me/<bot>?start=<code>`. The code is single-use, expires after
  1 hour, and only admins can make one. Anyone else who messages the bot gets "This bot is private.". A chat whose
  admin is no longer an admin is forgotten.
- **Messages** (queued, sent from a background thread):
  - a waitlist signup: handle, place in line, referrer, Telegram, the trader they want;
  - an invited tester's first sign-in;
  - a failed lookup or refresh, with the error;
  - a Today's three pick whose refresh finished ("ready to publish").
- **Commands:** `/stats`, `/waitlist` (top 8), `/today`, `/stop` (unlink this chat), anything else: help.
- On /admin: Send a test, Disconnect. Tables `admin_chat` and `admin_link` live in the usage DB.

### Invites approved in the admin bot, delivered on Telegram (2026-12-02)
The owner wanted to approve an invite with one tap and have it sent. X DMs were considered and set aside: they need
a paid, metered X API app, many crypto accounts don't accept DMs from strangers, and automated DMs from a new account
risk a spam flag. The Telegram flow instead:
1. After joining the waitlist, the page's first thing is **Last step: get your invite on Telegram** ("Open Telegram
   and press Start"), above the place in line. The admin bot posts "📲 @handle connected Telegram" (with Invite / Remove)
   the first time they press Start. The link is the alerts bot with
   `start=wl_<ref>`. Pressing Start links that chat to the signup (`waitlist.tg_chat`); the bot confirms their place
   in line, and the page switches to "✓ Telegram connected" by itself.
2. The admin bot's signup message has **✅ Invite** and **🗑 Remove** buttons (Telegram callback queries). Only linked
   admin chats can use them, and a second tap says "Already invited".
3. On Invite, the tester is created and the alerts bot sends them "You're in!" with a **🔑 Sign in** button
   (`https://undertherug.io/#code=<code>`; the fragment never reaches the server or link previews, and the landing page
   signs in with it and clears the address bar). Their alerts are linked to that chat, so Telegram needs no
   connecting later. The admin message is edited to "Invited · sent to them on Telegram".
4. A signup who didn't connect Telegram: the edited message shows their code to send by hand on X. Invite on /admin
   works the same way and says whether it was delivered.
Tests: `tests/test_watch.py::test_waitlist_invite_approved_in_admin_bot_arrives_on_telegram`.

### One link per KOL, open while in the rotation (2026-12-02, owner's call)

> **Retired 2026-12-03** (owner): every saved report is now public at `/w/<address>` with a server-drawn card; see "Every report is public" below. Old `/r/` links redirect.
Replaces "every published report stays up at /r/<id>-<slug>": one link per KOL, no versions.
- **`/r/<kol>`** (e.g. `/r/cooker`) shows the KOL's newest published report while they're in the **current rotation**
  (the newest published day's reports). Once a newer day is published without them, the same link shows a
  **not-in-rotation page**: name and picture, "Last featured <date>: N wallets strongly linked on-chain, plus N
  possible", today's three, and Join the waitlist / See today's reports. It never shows wallet addresses. When the KOL
  is featured again, the link shows the new report.
- **Names:** `public_slugs()`. The first KOL to use a name keeps it, a later one with the same name gets
  `-<first 4 of address>`, and all-digit names get `kol-`.
- **Old per-report links** (`/r/12-cooker`) answer 301 to `/r/cooker`. The admin's draft preview stays at `/r/<id>`.
- **Share card:** `/r/<kol>/card.png` is the newest published card, also while out of rotation, so old posts keep
  their preview; it's cached for an hour, and the `?v=<published>` in the page's tag changes when a new report is
  published. `/r/<id>/card.png` is one report's card (the admin's Card ✓ link).
- **`/reports`:** Today's three, then "Featured before" (each KOL once, linking to their not-in-rotation page).
- Unpublishing the KOL's only report makes the link a "Report not found" page (404).

## Share cards (public reports, 2026-12-02)

> **Retired 2026-12-03** (owner): every saved report is now public at `/w/<address>` with a server-drawn card; see "Every report is public" below. Old `/r/` links redirect.
Marketing item 3: a pasted public report link shows its own preview on X, Telegram and Discord.
- **The card** (1200×630 PNG): brand, PUBLIC REPORT, the KOL's name and handle, "N wallets / strongly linked on-chain",
  "+ N possible links · N wallets traced", the date, and "On-chain evidence, not proof of ownership. Not financial
  advice.". On the right is the wallet map: strong wallets in purple with lines to the KOL, possible ones in sand,
  closer = stronger, bigger = more SOL traded, with steady per-wallet jitter so it never forms perfect rings. The KOL's
  picture (same-origin) sits in the middle.
- **Drawn by the admin's browser**, not the server. The runtime is stdlib-only, with no way to draw text or images
  server-side. Drawing happens on **Publish** (`drawCard` in `app.js`, the site's own fonts), then the PNG is
  uploaded (`POST /api/admin/public/card`, admins only, checked to be a 1200×630 PNG under 2 MB) and stored with
  the frozen report (`public_report.card`). Only an admin's browser may upload one, so nobody can plant an image.
- **Served** at `/r/<id>/card.png` (public once live, cached a day). The report page's `og:`/`twitter:` tags carry
  its own title ("Cooker: 12 wallets strongly linked on-chain"), description, URL and card. A report without a card
  keeps the site's default preview.
- **Admin:** a draft has **Preview card**, and a live report has **Card ✓**, or **Make card** for reports published
  before cards existed (or if drawing failed).
- Also fixed: a response that sets its own `Cache-Control` (static files, cards) no longer gets a second `no-store`.

## Public KOL reports: Today's three (`public.py`, 2026-12-02)

> **Retired 2026-12-03** (owner): every saved report is now public at `/w/<address>` with a server-drawn card; see "Every report is public" below. Old `/r/` links redirect.
From the marketing plan (launch-plan.md section 2, item 2): three KOL reports a day, readable without signing in.
- **Pick** (`/admin`, "Today's three"): KOLs from the KOL list that have a name, a saved report and at least one
  strong link, not published in the last 14 days. The order is never published first, then longest ago, then
  most strong links. A pick whose report is 20+ hours old is refreshed (incremental) straight away. Per draft:
  Preview (admin-only page), Swap (another pick), Refresh, **Publish**. Live ones get Open and Unpublish.
- **Publish freezes a copy** of the page data (`public_report` table in the usage DB, zlib JSON). `/r/<id>-<slug>`
  always shows what was approved, even after later refreshes, so old links keep working. Unpublish drops the link.
- **Public pages:** `/r/<id>-<slug>` (the results page plus a "Public report · published · data as of" bar and a
  waitlist call to action; lookup details are hidden), `/reports` (archive by day), and a Today's three section on
  the landing page (newest published day).
- **Never published:** any wallet found in the owner's private files: `validation/known_links.local.toml`,
  `validation/labels.local.json`, `out_fomo4.json`, `out5.json` (every address in them), `public_exclude.local.txt`
  and the file named by `UTR_PUBLIC_EXCLUDE`. They are re-read every 10 minutes and checked again at publish time.
  **On the server none of these exist**, so put the owner's own wallets in `/opt/undertherug/public_exclude.local.txt`
  (one address per line; any text with addresses works).
- **The frozen copy keeps only page fields** (`public.KEEP`): no tester data, private wallet names, lookup internals
  (API calls, timings, cache), or names from wallet-identity services.

### Network blips are retried (2026-12-02)
A refresh of West failed on the live server with `RemoteDisconnected` (Helius closed a connection without a reply,
about 4 minutes into "Wallet history"). Both data clients (`sources/helius.py`, `sources/solscan.py`) retried HTTP
429/5xx and URL errors, but a dropped or reset connection, a read timeout or a short read escaped on the first try
and failed the whole lookup. They now retry these with the same backoff, and the final error names the call
(never the key): `tests/test_network_retry.py`. Failed lookups are also printed to the server log with a trace,
and Today's three shows the reason on the row; the last saved report can still be published.

### The year scan for active (not busy) traders (2026-12-02)
Live: Cendol (2,206 txs) wasn't busy by either rule (first 100 txs spanned > 3 days, under the 3,000 cap), so its
history stopped at `window_days` (90) and the year scan was skipped: large transfers 3-12 months old were never
looked at, while busy wallets got a year. Now a target that isn't busy but whose history stopped at the window
gets the year scan alone (`year_scan_window_cut = true`), with its own allowance of `year_cut_parse_calls` (30)
Helius parse calls added to the budget. Only transfers older than the history are parsed. A history that is
complete needs none. The lookup page now shows why a step was skipped ("Not needed: the wallet's whole history
is already in", "Skipped: needs a Solscan key").

### Refreshing a very busy trader (2026-12-02)
A refresh tops up the target's cached history newest-first until it meets a cached transaction. A busy target keeps
only its newest `busy_target_max_txs` (1,000); when more than that happened since the last lookup (a busy trader,
days later), the top-up never met the cache, threw its 10 pages away and fetched the same 10 pages again. It now
keeps them: they are the newest 1,000, the same as a fresh fetch (`context._from_cache`,
`tests/test_cache.py::test_target_with_more_new_activity_than_it_keeps_is_not_fetched_twice`). A days-old busy
KOL still costs more than a warm refresh (~10 history pages plus the scans and the wallets around it), so refresh
Today's three picks the same day, or schedule refreshes (marketing item 7).

### Refresh speed on the Developer plan (2026-12-02)
Measured live: a Cooker refresh with data 37 h old took 133 s and 221 calls.
- **Balances.** The wallet-activity step makes up to ~400 standard-RPC balance calls (not in "API calls"), and
  `rpc_max_rps` was 8, a free-plan value. At 40 (`config.local.toml`; the Developer plan allows ~50) the step went
  from 30 s to 7 s. The server's `config.local.toml` needs the same line; it isn't part of a code deploy.
- **Destinations.** `find_shared_sweeps` fetched the unknown senders one destination at a time. It now picks them
  the same way (a wallet chosen for an earlier destination counts as fetched) and fetches them all in one parallel
  batch. With a simulated 0.8 s per call (offline replay of West) the step went from 25 s to 12 s, with ~6.7 calls
  in flight instead of ~3. Offline replays of Cooker (old and fresh) match exactly. West's replay keeps every
  strong and possible wallet; it adds 3 weak ones, because co-trading had 3 calls more budget left.
- **What's left.** Live, the remaining time follows Helius's reply time: ~1 s for a single call, ~3 s each with
  10 in flight during the West run (245 calls, 120 s). History pages for one wallet are fetched one after
  another, and the funding tree goes level by level. Lookup details now shows "Time by step". Scheduled refreshes
  (marketing item 7) keep the wallets around a KOL recent, so a later refresh needs few calls.

## Open sign-up (landing page, `signup.py`, 2026-12-02)
The owner chose to skip invite-only testing and go live. Anyone can make a free **Rookie** account (`plans.py`: 1 new
lookup a day, 2 watched clusters, every scanned report). No passwords are stored anywhere.
- **Continue with Telegram** (needs `TELEGRAM_BOT_TOKEN`, the alerts bot): the page asks `POST /api/signup/telegram`
  for a one-time link `t.me/<alerts bot>?start=su_<id>` plus a secret only the page holds; pressing Start in Telegram
  creates the account (name from Telegram), links that chat for alerts, and the page (`POST
  /api/signup/telegram/poll` every 2 s with the secret) gets the session cookie. One account per Telegram account: the
  same Telegram later just signs in. An invited tester who already connected the alerts bot signs in to their own
  account this way. Links last 10 minutes and work once.
- **Email me a code** (needs SMTP: `UTR_SMTP_HOST`, `UTR_SMTP_PORT` (587 STARTTLS, 465 TLS), `UTR_SMTP_USER`,
  `UTR_SMTP_PASSWORD`, `UTR_MAIL_FROM`; any provider's SMTP works, e.g. Resend, SES, Postmark): a 6-digit code, valid 10
  minutes, 5 wrong tries, only a keyed hash stored (`signup_code` table). The code signs up a new email or signs in
  to the account it already has. At most 3 codes an hour per address and 6 per client.
- **Abuse limits:** 3 new accounts per client IP per UTC day (Telegram and email together; the IP is stored only as an
  HMAC with `UTR_SECRET`), and a site-wide cap of 200 new accounts a day (`UTR_SIGNUPS_PER_DAY`; `0` closes sign-up).
  Past either cap new people see "try again tomorrow"; existing accounts always sign in. The admin bot is told once
  a day when the site-wide cap is hit. All sign-up posts share the sign-in throttle (10 tries / 10 min per client)
  and are refused cross-site.
- Either method is hidden on the landing page when it isn't configured; with neither, the page says sign-up is
  paused. **No invite-code box any more** (owner, 2026-12-02): the landing page only offers Telegram and email.
  Admins sign in with Telegram (their account is linked to the alerts bot). Codes still work behind the scenes for
  the `/#code=` one-tap links in old invite messages and for testers created on /admin.
- **The code email** (`signup.code_email`): plain text plus an HTML version in the site's dark purple look (logo from
  the site, the code in one wide-spaced box so it copies cleanly, no tracking) and a **Sign in to UnderTheRug** button:
  a one-time link `/#mail=<token>` (random, only its HMAC stored in `signup_code.link`; no email in the URL). The
  landing page POSTs the token (`/api/signup/email/link`), so a mail scanner that merely fetches the link signs
  nobody in. Same 10 minutes as the code; using the code or the link uses up both.
  Tables and inline styles only, so Gmail, Outlook and Apple Mail render it the same.
- **Logging:** each code email logs `sign-up: email code sent to ab…@domain` or `... FAILED: <error>` (journalctl);
  never the code or the full address. Mails carry Date and Message-ID headers (spam filters want them).
- **Storage:** accounts are rows in the usage DB `tester` table (`source` = `telegram` / `email`, plus `email` or
  `tg_user`, `ip`); admins edit, pause and delete them on /admin like testers made there (tags Telegram / Email).
- **Admin:** the funnel has a **Sign-ups** column (signed up -> opened a report -> ran a lookup -> watched a cluster
  -> got an alert -> came back 7+ days later), "How people sign up" (Telegram / email / new today), and the old
  waitlist column only while it has entries. The admin bot posts each sign-up ("Sign-up · name via Telegram") and
  `/stats` shows "Sign-ups: N today, M in all".
- **Copy:** "Invite-only while in beta" / "Join the waitlist" are gone: "Open beta", "Sign up free", "Free to start:
  no card". Paid plans still start after the beta (no payments built).
- **Waitlist:** closed to new entries (the landing form and the public `/api/waitlist` routes are removed). People
  already on it stay on /admin and can still be invited (Invite button, admin bot); nobody has been told to sign
  up instead yet (owner's call).
- Tests: `tests/test_signup.py` (offline: fake Telegram, fake mailer, a real HTTP server).
- **Email provider: Resend** (owner, 2026-12-02), over SMTP so the app stays stdlib-only: `smtp.resend.com`, port
  465, user `resend`, password = a Resend API key (Sending access only), From `UnderTheRug <login@undertherug.io>`.
  Free tier: 3,000 mails a month, **100 a day**, so on a busy day email codes run out before the 200/day sign-up cap
  (Telegram is unaffected; a failed send shows "We couldn't send the email ... or try Telegram"). Raise the plan or
  lower `UTR_SIGNUPS_PER_DAY` if that bites.
- **Not done / to deploy:** owner: make the Resend account, add undertherug.io as a domain and put its DNS records
  (SPF/DKIM, optional DMARC) in Cloudflare, wait for "Verified", create the API key. Then fill the `UTR_SMTP_*` /
  `UTR_MAIL_FROM` lines in `/etc/undertherug.env` (see `deploy/undertherug.env.example`) and restart the service.
  Check by signing up with a real address. Deployed 2026-12-02; Resend domain verified, SMTP login checked from the
  server. Keep `UTR_MAIL_FROM` in double quotes (the env file is also sourced by bash).

- **Back from Telegram (2026-12-03)**: the page that started the bot flow signs in by itself and then closes the t.me
  tab it opened. The bot reply just says to go back to the UnderTheRug page. An "Open UnderTheRug" button with a
  one-time sign-in link was tried and removed the same day (owner): Telegram opens links in its own browser.
  Test: `tests/test_signup.py::test_telegram_bot_reply_has_no_open_button`.
- **Telegram Login, one tab (2026-12-03, owner's pick after the bot flow still confused people)**: with
  `UTR_TG_LOGIN=1`, "Continue with Telegram" sends the same tab to Telegram's login page (`oauth.telegram.org`,
  `bot_id` from the alerts bot's token, `request_access=write`, `return_to` the site). After they approve (phone
  number the first time in a browser, then an "Accept" in the app), Telegram sends the tab back to
  `/#tgAuthResult=<base64 JSON>`; the landing page posts it to `/api/signup/telegram/login`, which checks Telegram's
  signature (`signup.tg_login_check`: HMAC-SHA256, key = SHA-256 of the bot token), refuses approvals over an hour
  old and reuse, then signs in or signs up (`_tg_account`, the same rules as the bot flow: one account per
  Telegram user, sign-up caps, paused accounts refused). write access lets the bot message them, so their private
  chat (= their user id) is linked for alerts and new accounts get a welcome there. Needs BotFather `/setdomain`
  for the alerts bot first (DEPLOY.md section 9); without `UTR_TG_LOGIN=1` the bot flow above stays.
  Test: `tests/test_signup.py::test_telegram_login_one_tab`.
## Speed: report counts memoized (beta app, 2026-12-02)
Pages that list many KOLs (/admin and its 30 s refresh, the leaderboard, home sorting, the nightly plan, today's
picks) used to open, decompress and parse every saved report on each request: ~3 s of CPU per /admin load (20 s
from a cold disk), 1-4 s per leaderboard. Under Python's GIL that stalled every other request too, which is what
made the live site hang for seconds. Now `BetaApp.report_info()` keeps each wallet's strong/possible counts and
report time in memory, keyed by a cheap version stamp (`LiveBackend.saved_version`: the cache row's created_at or
the report file's mtime, no parsing); a report is re-read only when it changes (or after an hour, for identity
updates). A background thread fills the memo after each start. Measured on the server: /admin 0.11 s, leaderboard
0.13 s, other pages stay under 0.25 s while /admin loads. From Taiwan, Cloudflare adds ~0.5 s per fresh connection
(network distance, not the server).
- **Restarts and the hourly re-read (2026-12-02)**: the memo lived only in memory, so after every restart (each
  deploy) the first page listing KOLs re-parsed all ~61 reports while holding up other requests: pages took up
  to 19 s and some navigations looked stuck for ~5 minutes; entries also expired together an hour later. Now each
  entry is saved in the usage DB (kv `rinfo:<address>`, keyed by the report's version stamp), so a restart reads
  them back without parsing; an entry over an hour old for an unchanged report is served at once and re-read in
  a background thread that pauses twice as long as each read took. Changed reports are still re-read right away.
  Deployed 2026-12-02 14:39 UTC: that restart filled all 61 saved entries in ~45 s with pages at ~0.6-1.3 s
  (19 s on the restart before). Test:
  `tests/test_app.py::test_report_counts_survive_a_restart_and_refresh_in_the_background`.

## Waitlist and referrals (landing page + `/admin`, 2026-12-02; closed to new entries by open sign-up)
From the marketing plan (`docs/marketing/launch-plan.md` section 2, item 1). Replaces the "Request an invite"
mailto links.
- **Signup** (`#join`, `POST /api/waitlist`, no sign-in): X handle (required; `@name`, `x.com/name` links accepted),
  nothing else (a Telegram handle field and a "which trader?" field were dropped 2026-12-02: a bot can't message a handle,
  and the field made people think they were connected; the API still accepts both). One entry per X handle. A
  client can add 5 signups per 10 minutes, and cross-site posts are refused.
- **After signup** the page shows your place in line and a referral link (`/?ref=code`). The code is kept in this
  browser (localStorage), so a return visit shows the status again (`GET /api/waitlist?code=`). A `?ref=` link is
  remembered for the form, and the address bar goes back to plain `/`.
- **Referral rule (anti-sybil):** a referral moves you up only once the friend has been invited, signed in and
  opened a report or run a lookup. The line is ordered by counted referrals, then join time.
- **Milestones** (`milestone` table: first signin, view, lookup per tester) record those firsts. The funnel
  (item 6) will read them too.
- **Admin:** a Waitlist section (Waiting / All) shows position, handle (links to X), Telegram, the wanted trader,
  "via @referrer", referrals counted/joined, and **Invite** / **Remove** (Restore). Invite creates a tester named
  `@handle` and shows the code once, to send on X or Telegram. A "on the waitlist" tile sits in the summary.
- Handles are only shown to admins; public responses carry only place in line and referral counts.
- **Delete** (2026-12-02, `POST /api/admin/delete`, with a confirmation): on any waitlist row, and "Delete tester" in a
  tester's edit popup (testers made on /admin; file testers are removed from `beta.local.toml`). It permanently
  removes the person's account, waitlist entry, lookup counts and history, first-time marks, last seen, private
  wallet names, clusters (with alerts and rule-outs) and Telegram link, so the same X handle can sign up again.
  Remove stays as the soft option (restorable).

## Copy and export (results page, 2026-12-02)
Two mint-coloured buttons in the list toolbar (mint so they stand apart from the purple actions), plus a copy icon on
every address. All of it runs in the browser from the page's own data: no new route, and it works in `utr view` too.
- **Copy all:** the main wallet, then the strong and then the possible side wallets (strongest first), one address per
  line under "Strong side wallets:" / "Possible side wallets:". Other KOLs' public wallets are left out.
- **Export to Excel:** a real `.xlsx` (`UnderTheRug-<name>-<addr>-<date>.xlsx`): a header block (main wallet, date, the
  "evidence, not proof of ownership" note), then one row per strong and possible side wallet: rank, address,
  strength, score, status, last active, trades and SOL traded (30 d), holdings, signals, listed-as name, and a Solscan
  link. Other KOLs linked on-chain go on a second sheet. Written by a small stdlib-free writer in `app.js`
  (`xlsx()`, stored zip); `tests/test_export.py` runs it under Node and checks the workbook (skipped without Node).
- **Copy icon** next to the main address and each wallet's short address; copying doesn't open the row. Falls back
  to a hidden textarea where the Clipboard API isn't available (a `file://` page).

## Build log queue (`buildlog.py`, admin bot, 2026-12-02)
Build-in-public posts for @UnderTheRugIO. The queue is `undertherug/buildlog/posts.md` (`## #N title`, the post as a
`>` quote, `Image: build-log-N.png` from `undertherug/buildlog/images/`, drawn by
`docs/marketing/build-log/src/make.py` with headless Chrome). The admin bot sends one a day at 15:00 UTC
(`UTR_BUILDLOG_HOUR`) as a photo with the text under it (tap to copy), with Open on X (prefilled) and Next one now.
The first goes out within a minute of a deploy when none was ever sent. `/buildlog` in the bot or "Send next now" on
/admin sends the next at once. Sent numbers are kept in the usage DB (kv `buildlog:sent`), so a new post appended
to the file simply joins the end of the queue. A test checks every shipped post: <= 280, no banned words, no full
address, image present. `Telegram.send_photo` is a stdlib multipart upload.

## Daily jabs (`jabs.py`, admin bot, 2026-12-04)
One trolly post a day for @UnderTheRugIO, posted by hand. They jab the practice (bundled launches, hidden side
wallets, fresh wallets funded from a main one, exit liquidity), never a person. No trader, token or wallet is named,
nothing is an accusation, no "same person", no buy/sell talk, no AI judge. The queue is
`undertherug/jabs/posts.md` (the build-log format with no image; 22 seed jabs approved by the owner 2026-12-04). It
uses the build log's machinery (`BetaApp._queue_*`, one thread for both queues). The admin bot sends one at
**21:00 UTC** (`UTR_JAB_HOUR`; 4 pm US Eastern, 6 h after the build log) as text with Open on X and Next one now. The
first goes out within a minute of the deploy that ships it. `/jab` in the bot or "Send next now" in the Daily jab
panel on /admin sends the next one at once. Sent ones are kept in kv `jab:sent`. `jabs.check` is the X checker plus
the jab rules: x_banned.txt, "judge"/"AI judge", no @handle but @UnderTheRugIO, no link but undertherug.io, no full
address, <= 280. `test_shipped_jabs_pass_the_x_checker` runs it on every shipped jab.
**Model later** (owner's choice: "queue now, model later"): once the queue is empty, and only with `UTR_JAB_MODEL`
and `ANTHROPIC_API_KEY` set, `jabs.model_jab` writes a new jab in the voice of the queue (one retry with the
checker's errors). If it fails, nothing is sent and the admin bot says why. Not done: current-events jokes need a
news source (`model_jab(topic=...)` is the hook). The key isn't on the server yet. Add jabs by appending
`## #N title` + `>` sections.

## X post drafts (`xdrafts.py`, admin bot + `/admin`, 2026-12-02)
Rollout step 1 of docs/marketing/x-autopilot.md: drafts only. Nothing is ever posted to X by the app.
- **When:** Publishing a Today's three report writes one draft thread for it (at most 3 a UTC day, one per report).
- **Facts (script):** `daily_facts` reads only the frozen public copy: the KOL's name and handle, strong/possible
  counts (other KOLs' wallets left out), and the two strongest side wallets, shortened, each with its strongest
  signal's plain-language sentence from the report and one Solscan transaction. Plus the report link and the
  disclaimer.
- **Wording:** the #6 template from first-10-posts.md by default (no API key, no cost). Opt in to a model with
  `UTR_X_MODEL=<model id>` and `ANTHROPIC_API_KEY` in `/etc/undertherug.env`: one urllib call with the facts packet
  only, one retry with the checker's errors, else the template (the draft says why).
- **Checker (before you see it):** each post <= 280 (URLs count 23, emoji 2); banned words from `x_banned.txt`
  (whole words; the brand and disclaimer taken out first); disclaimer in the last post; the report link; every
  number, shortened wallet, handle and URL must be in the facts; no full-length address; no wallet from your
  private files (checked on the packet too, before any model call). A template post whose reason fails is dropped.
- **Where:** the admin bot sends a header plus one message per post (tap the block to copy), the last with
  Open 1/ on X (X's compose page, prefilled), Posted and Skip; Undo after. `/admin` has the same list under
  **X drafts** with copy icons. The report link carries the share card as its preview, so no image upload.
- Stored in the usage DB (`x_draft`), posted drafts become voice examples for the model. Next (step 2, not built):
  posting through the X API, still one approval per post.

Cleared when done (2026-12-04, owner): /admin lists only drafts still waiting (`XDraftStore.open_rows`: drafted,
or failed). Posted or skipped ones drop off the list (the header counts them; Undo stays in the admin bot), and a
failed draft gets Dismiss (failed -> skipped). Posted drafts are still kept as the model's voice examples.

## Scheduled refreshes and first-seen dates (2026-12-02)
Marketing item 7. It runs inside the app (`BetaApp._nightly_loop`), so there's no systemd timer to install.
- **When:** nightly at 03:00 UTC (`UTR_NIGHTLY_HOUR`), once per UTC day; /admin also has **Run now**.
- **What** (`nightly_plan`):
  - Nightly: every main wallet of any watched cluster (KOL or not; not each side wallet, whose history is topped up
    by its main wallet's refresh), plus today's picks and the current rotation.
  - Weekly: KOLs on the list viewed (signed in or public page) in the last 30 days whose report is 7+ days old
    (`report_view` table).
  - Reports under 20 h old are skipped. No nightly cap (owner's call).
- **How** (`run_nightly`): one at a time through the normal queue, each waiting for the one before, so people's own
  lookups slot in between. It charges nobody's allowance and stays out of the lookup log and the lookups-per-day
  chart. The admin bot gets "🌙 Nightly refresh: N of M refreshed, N API calls" and any failures; /admin shows the
  last run and the progress.
- **First-seen dates** (`first_seen` table): when each strong or possible wallet was first found for a looked-up
  wallet. A wallet's first lookup (or the first report seen after this shipped) is the baseline. A wallet found by
  a later refresh is new:
  - a green **New** badge on the results page for 7 days, also on public reports;
  - a Telegram message "🆕 New side wallet" from the alerts bot to everyone watching that wallet (strong links only);
  - added to clusters with auto-add on (rule-outs respected), otherwise "Open the report to add it".
  - These dates are also what a later paid tier could filter on (not built).

## Funnel and API usage (`/admin`, `meter.py`, 2026-12-02)
Marketing item 6, plus API spend. The owner skipped the lookup caps (items 4-5) to grow faster, so usage needs to be
visible instead.
- **Funnel** (`BetaApp.funnel`):
  - Waitlist: joined -> connected Telegram -> invited -> signed in.
  - Testers (all but admins): signed in -> opened a report or ran a lookup -> watched a cluster -> got an alert ->
    came back 7+ days after first signing in (last seen vs first sign-in).
  - Each step shows its count and its share of the step before. "Where signups come from": referral links vs
    direct, and the top 5 referrers (counted / joined).
  - Firsts live in the `milestone` table: signin, view, lookup, watch (recorded when a cluster is made, and back-
    filled from current clusters) and alert (back-filled from the alert table, which keeps 14 days, so record it
    while it lasts).
- **API usage** (`meter.py`): every outbound call is counted per UTC day, provider and kind:
  - Helius: enhanced, rpc, das, webhook_api, webhook_event;
  - Solscan: api;
  - CabalSpy: leaderboard, lookup, list;
  - CMC: api.
  The beta app saves the counts to the usage DB (`api_usage`) every minute, and on every /admin load. Helius credits
  are estimated from its published rates (enhanced 100, rpc 1, das 10, webhook management 100, each delivered event
  1). /admin shows today's calls and credits, the month so far against the plan (`UTR_HELIUS_MONTHLY_CREDITS`, default
  10M), and 14 days of credits (hover for calls by kind).
- **Admin bot:** yesterday's usage once a day; a spike warning at most once a day when today's Helius credits pass
  3x the previous week's daily average and 300k; `/stats` includes today's usage. Calls made outside the server
  process (e.g. `utr refresh` from a shell) aren't counted.

### Solscan CU (2026-12-02)
Solscan Pro API v2 charges a flat 100 CU per call on every endpoint (Lite plan: 20M CU a month,
`UTR_SOLSCAN_MONTHLY_CU` overrides). The meter estimates CU from our call counts, and the app also reads Solscan's
own numbers from `GET /v2.0/monitor/usage` (itself 100 CU) at most once an hour from the meter loop, saved in kv
`solscan:usage` (the last good copy is kept when a check fails). `/admin` shows a Solscan bar under the Helius one
(real numbers when Solscan answered, else the estimate); the admin bot's daily summary and /stats include it, and
it warns once a day when less than 10% of the month's CU is left. Live 2026-12-02: 763,510 used of 20M, 285,100 CU
and 2,852 requests in 24 h (100 CU per request, as documented).

## Admin dashboard (beta app, `/admin`, 2026-12-02)
Admins (`admin = true` in `beta.local.toml`) get an **Admin** link in the nav. Everyone else gets the plain 404 for
`/admin`, `/api/admin` and `/api/admin/*`, so the page doesn't reveal itself.
- **Activity:** tiles (active testers, on the site in 24 h, lookups today / 7 days, saved clusters, alerts in 24 h,
  Telegram links, queue), lookups per day for 14 days (UTC, from the allowance counts, so refunded failures don't
  count), and the newest 60 lookups with who ran them. Wallets show public KOL names only: testers' private wallet
  names stay private. The page refreshes every 30 s (`GET /api/admin`), skipped while a popup is open.
- **Last seen:** `Usage.touch` records a tester's last request, written at most once a minute (`seen` table).
- **New tester:** name + lookups per day (0-100). It makes a code like `utr-k3m9p-x2qrt-7hzaw` (about 74 bits),
  shows it once with "Copy code" and "Copy invite message", and stores only its sha256 (`tester` table in the
  usage DB). A lost code can't be shown again: **New invite code** in the tester's edit popup replaces it (the old
  one stops working; sessions stay).
- **Edit / pause:** name, lookups per day, and **Can sign in**. Pausing signs them out on their next request and
  refuses their code; their data stays, and switching it back restores both. This works for file testers too: the
  edits are stored as an override row (`code_hash` NULL) on top of the file, while their code stays in the file.
- **Admins** aren't editable here (no self-lockout); make or remove admins in `beta.local.toml`.
- Writes keep the same checks as the rest of the app: signed-in admin, same origin, JSON body.

## Saved clusters and alerts (beta app, `watch.py`, 2026-12-01)

A cluster holds one or more KOLs (up to 10), each with every strong side wallet of its saved report (other KOLs'
wallets left out), taken from the report on the server, never from the browser. Each user's plan sets how many clusters
they keep (Rookie 2, Detective 5, Chief 20; see "Plans"); admins any number. Ways in:
- Alerts page, "+ New cluster": a popup with a free name (up to 40 characters; empty = named after its KOLs), a
  picker for up to 10 KOLs or plain wallets (KOL-name suggestions; a KOL with a saved report has an "Include their
  N strong side wallets" toggle, a wallet without one is watched on its own, with a "Look it up" link) and the alert
  settings; the footer counts the wallets that will be watched. "+ Add a KOL" on each cluster adds more later.
- Results page, a purple "Watch <KOL>" button under the headline ("Watching <KOL>" once watched; still opens the
  popup to add the KOL to another cluster): a popup listing your clusters (ones already holding this KOL are greyed out) and
  "New cluster" with its name prefilled and the auto-add option.
- Rename (popup, name pre-selected) and remove (in-app confirm dialog, never the browser's) on each cluster; each
  KOL/wallet chip's x removes it with its side wallets (confirm dialog; the last one: remove the cluster).
Alerts name KOL wallets by name; side wallets stay anonymous.
Older watch databases are migrated in place (one-KOL clusters, members labelled).

- **Trades**: one Helius enhanced webhook watches the union of every cluster's wallets (all transaction types, so
  pump.fun buys aren't missed). `POST /hooks/helius` checks the shared secret (Authorization header), queues the
  delivery and answers at once (Helius wants 2xx within 1 s); a background thread de-duplicates by signature and
  finds buys with `cotrade.trade_legs`. The address list syncs to Helius at most once a minute, only when it changed.
- **Alert rule** (per cluster, default): 2+ wallets of the cluster buy the same token within 15 minutes (editable:
  1-5 wallets, 5-60 minutes). One alert per cluster and token per 6 hours; later buyers join it ("now 3 wallets").
- **Auto-add** (checkbox when you start watching, on by default; toggle per cluster on the Alerts page): when the
  trader sends >= 0.1 SOL to a brand-new wallet (Helius history: at most 3 transactions, none older than 10 minutes
  before the funding; one lookup, retried once if the history lags), that wallet joins the cluster, the webhook
  starts watching it, and the user gets a "funded a new wallet" notice. Hubs, CabalSpy KOL wallets and members are
  skipped; at most 20 checks per cluster an hour. Re-saving a cluster from its report keeps auto-added wallets.
- **Memecoins only** (per cluster, on by default): nothing on-chain marks a token as a memecoin, so the filter uses
  two proxies. (1) Launchpads give tokens a vanity address ending; checked on 9,388 tokens traded in the saved
  lookups (2026-12-01): `pump` 60% (pump.fun), `bonk` 4% (bonk.fun), `moon` 3% (trades on PumpSwap), `BAGS` 3%
  (Bags, Meteora curve), `STNK` (Raydium LaunchLab); these pass with no lookup. `PLEX` is Metaplex assets: not
  listed. (2) Anything else passes when Solscan's token details (`/v2.0/token/meta`, on our plan) say it is under
  30 days old or under $20M market cap; unknown to Solscan = brand new = passes. Stablecoins, staked SOL and big
  established tokens drop out. The check runs only when a rule is met (one cached lookup per token), and the
  same details (symbol, name, launchpad, market cap, age) go into the alert.
- **Sell alerts** (per cluster, "Also alert on sells", off by default): the same rule for sells (a token sent away
  in the wallet's own swap; size = SOL received). Sells are always recorded; sell alerts are their own kind
  ("SELLING: ... 3 wallets sold $X ... Received: about N SOL"), red "Selling" tag on the page, never merged with a
  buy alert on the same token.
- **Live page, instant**: the Alerts page holds a Server-Sent Events stream (`GET /api/alerts/stream`). Each new or
  grown alert wakes the owners' open pages at once (`watch.Broadcast`, before Telegram is sent); a keep-alive comment
  every 15 s keeps Cloudflare from closing it, streams end after 10 minutes and the browser reconnects (then catches
  up with one `GET /api/alerts`); at most 100 open streams. A 60 s check runs only while the stream is down. New
  alerts slide in highlighted, the tab title counts them ("(2) Alerts"), and a green dot by "Live" shows the stream
  is connected. Measured locally: 18 ms from delivery to the alert on screen (was up to 10 s with polling).
- **Delays, measured** (found live: alerts arriving in chunks): Telegram sends now run on their own thread (each
  takes ~0.3 s and used to hold up the next delivery during a burst). The watcher keeps the recent delays: Helius
  (block time -> delivery here), queue wait and processing time; the admin status line shows them plus "to this
  browser" (the stream stamps each push with the server time), and the hourly log line includes them. Each alert
  card says how long after the trade it fired ("6s after the trade", from the alert's new `updated` time).
- **Toasts and sound on every page**: any signed-in page (home, results, leaderboard, alerts) opens the alert
  stream (`AlertBus` in app.js, one stream per tab, cap 300 on the server). A new or grown alert pops a toast
  (cluster badge, Buying/Selling/New wallet, token, wallets, SOL; click = the alert on the Alerts page) and plays
  `static/sounds/pop.mp3` (the owner's file, 0.86 s) unless that cluster's **Sound** box is off (per cluster, on by
  default; the page gets a `muted` list). Browsers block sound until the page is clicked once: the first blocked
  pop shows a "Turn sound on" toast. CSP gained `media-src 'self'`; only served pages carry the sound's path
  (`data-sound`), so a saved standalone report stays self-contained.
- **No Solscan lookup in front of launchpad alerts**: a `pump`/`bonk`/... token passes the filter on its address,
  so its alert goes out at once and Solscan's market cap / age (~0.5 s) are fetched right after; open pages redraw
  when they land.
- **Every alert names its token**: Solscan often has no name for a token minutes old (found live: "bought one
  token"), so the name and symbol come from the token's on-chain metadata (Helius DAS `getAsset`, ~0.2 s, cached),
  fetched before the alert goes out. A token with no metadata at all shows its short address ("name not published
  yet").
- **Alert cards**: the cluster name as its own badge, a Buying / Selling tag, the token as the title ($SYMBOL and
  name), "1 wallet" / "N wallets", launchpad · market cap · age, the wallets as chips (KOLs by name), and one link
  style for Chart ↗ · Solscan ↗ · Copy CA. Telegram: HTML, cluster name in bold first, token in bold, the contract
  address as tap-to-copy code, Chart / Solscan / Alerts buttons; every outside string escaped.
- **Trade sizes from the net balance change** (found live: sells "0 SOL", some buys doubled): pump.fun credits sell
  proceeds by adjusting balances directly (no transfer), and a swap that wraps or unwraps SOL shows the same SOL as
  a native and a wSOL transfer. A trade's size is now the wallet's net change in Helius's per-account balance data
  (native SOL + wSOL + stablecoins at the SOL price), with the network fee added back (`watch.net_sol`); summed
  transfers are only the fallback. Checked on 6 real West trades: sells 0.0/0.0/7.67 -> 0.74/2.05/3.81 SOL (their
  balance changes), a Jupiter buy 4.02 -> 2.02. A token the wallet received and passed on in the same swap (a
  route's middle token) is no longer read as a buy or a sell, and a "trade" with no SOL the right way is dropped.
  Alerts recorded before this keep their old amounts.
- **Market cap at the trade** (owner request, 2026-12-02): buy and sell alerts show the market cap the wallets
  traded at, not only Solscan's current figure (cached up to 6 h). Each trade now stores its token amount (`trade.tokens`,
  nullable; rows from before keep NULL): the wallet's net balance change for the token from Helius's balance data,
  else the summed transfers (`watch.token_amount`). When an alert fires, each wallet's market cap = (SOL / tokens)
  x SOL USD (the cached CoinMarketCap price) x total supply, SOL-weighted over its trades in the window
  (`Watcher.mcaps`); stored on the alert (`alert.mcaps`, wallet -> {sol, mcap}, merged as wallets join). The alert's
  figure is the SOL-weighted average (`entry_mcap`). Supply: 1 billion for launchpad tokens (no lookup), else Solscan
  token meta's `supply` / `decimals` (dropped if it disagrees with Solscan's price x market cap by over 2x), else one
  Helius `getTokenSupply` call, saved with the token's details without marking them fresh. No new calls per trade.
  Telegram: "🎯 Bought at ~$150k mcap (now $310k)" (the 📊 current figure moves into the brackets); page: "Bought at
  ~$150k market cap", "$310k market cap now", and each wallet chip "@ $100k"; toasts end "at ~$150k mcap". No token
  amount, no supply or no SOL price: the figure is left out, never guessed. Fees and tips inside the SOL amount make
  it approximate ("~"). Checked in a local demo (planted trades, 2026-12-02); not yet seen on live trades.
- **Stream headers**: exactly `text/event-stream` and `Cache-Control: no-cache, no-store, no-transform`, so no
  proxy buffers or compresses the alert stream (the server side measured 1-2 s from trade to alert, live).
- **Minimum trade** (per cluster, default 0.1 SOL; 0, 0.1, 0.5, 1, 5): smaller buys or sells don't count. Stablecoin-paid buys
  are converted at the cached SOL price (CoinMarketCap; $150 if none).
- **Delivery**: the Alerts page (top bar), and a Telegram bot for users who link it (one-time `/start` code,
  private chats only, `/stop` to unlink). Messages say "strongly linked on-chain" and "not financial advice".
- **Found live (2026-12-01)**: Helius rejects `transactionTypes: []` ("At least one transaction type is required";
  its docs say empty = all), so no webhook was ever created and nothing arrived, silently. Now `["ANY"]`, Helius's
  reason is kept in the error, and the server log (`journalctl -u undertherug`) says "alerts: Helius webhook
  created (...): watching N wallets", sync and Telegram errors (once, not every retry) and an hourly
  "last hour: N transactions received, N buys, N alerts". A webhook deleted on Helius's side is made again.
  Admins see the same on the Alerts page (webhook, last delivery, counts, Telegram).
- **Alerts page layout (2026-12-01 revamp)**: one card per cluster with only the essentials up front (name +
  a pencil to rename it in place: Enter or clicking away saves, Esc cancels, empty = named after its KOLs; KOL chips + Add a KOL, wallets watched, the rule in one line, a Sound switch). Everything else sits under
  a collapsed "Advanced": wallets (a − n + stepper, 1-5), window and minimum trade (pill buttons), memecoins only,
  sell alerts, auto-add (switches). Remove cluster is a red button on the card itself, next to the rule (2026-12-02), and asks first. Changes save as you tap. The New cluster popup uses the same
  controls: name, KOLs, the default rule in words, Sound, and the same Advanced section. No dropdowns or checkboxes.
- **Sound that keeps working** (found live: sound sometimes silent until the Sound toggle was flipped): browsers
  mute a page until it has had a click/tap/key press, and that resets on every page load (the Alerts page reloads
  after create/rename/remove). The old code warned once and then failed silently. Now the pop plays through Web
  Audio (one decoded buffer), sound unlocks on the first gesture anywhere on the page, a missed sound keeps a
  "Alert sound missed" notice up until the next click, and turning a cluster's Sound on plays a preview.
- **Telegram bot that always answers** (found live: "Telegram doesn't seem to be responsive"): the bot used to reply
  only to `/start <code>` and `/stop`, and an HTTP error logged just "Telegram HTTP 409" without Telegram's reason.
  Now any message gets an answer (connected or not, with the Alerts page link), a reused or expired link says so,
  Telegram's error text is kept in the log and on the admin line (with a hint when another copy of the bot is
  polling the same token), a webhook left on the bot is removed at startup (it blocks polling), and the Alerts
  page flips to "Telegram connected" by itself once you tap Start (it checks every 2 s for 15 minutes).
- **In-app and Telegram fire on the same rule** (found live: alerts popped in the app but not on Telegram): an alert
  notifies when it is new or a new wallet joins it. Telegram always did this; the page also toasted when only the
  alert's time moved (a wallet already in it buying again), picked up on any refresh. The page's toast key is now
  alert id + wallet count, like Telegram. Telegram sends and failures are counted (admin line, hourly log line), and
  a linked user has "Send a test" on the Alerts page (`POST /api/telegram/test`, once per 5 s).
- **Rule out wallets** (owner request: "a rule out option for each address"): "N wallets watched" on a cluster card
  opens its wallet list, each with why it's in (KOL / strong link to a KOL with its score / auto-added, funded by a
  KOL) and a Rule out button. A ruled-out wallet leaves the cluster (and the Helius webhook list if no other cluster
  holds it), and stays out when the KOL is refreshed or auto-add runs (`excluded` table; `WatchStore.exclude`,
  `restore`, `member_rows`; `GET /api/clusters/wallets?id=`, `POST /api/clusters/exclude|restore`). Ruled-out wallets
  are listed under the members with Restore. Removing a KOL clears its rule-outs; KOLs themselves are removed with
  the x on their chip.
- **Paging and retention**: `GET /api/alerts?page=N` returns 20 alerts a page (newest first) with `page`, `pages`,
  `total`; the page has Newer / Older buttons. Page 1 follows the live stream; on an older page, new alerts show a
  "N new alerts, back to the latest" bar instead of moving the list. `WatchStore.prune` (every 10 minutes) deletes
  alerts older than 14 days and keeps each cluster's newest 200 (`KEEP_ALERT_DAYS`, `KEEP_ALERTS_PER_CLUSTER`).
- **Setup** (`deploy/DEPLOY.md` section 8): `UTR_PUBLIC_URL`, `UTR_HELIUS_WEBHOOK_SECRET`, `TELEGRAM_BOT_TOKEN`.
  Without them clusters still save and the page works; nothing arrives.
- Tested offline (`tests/test_watch.py`: planted buys + strangers + other tokens + duplicates + window edges) and
  end to end locally with a fake delivery (two West-cluster buys -> one alert on the page).

## One row per trader (beta app, 2026-12-02)

CabalSpy lists each wallet on its own, so a trader with several public wallets showed up several times (103 traders
have 2-6 wallets, 223 wallets in all; `kols/duplicates.md`). The beta app now groups wallets by X handle,
case-insensitive (`@casino616` and `@Casino616` are one trader). Grouping is for the pages only: every wallet keeps
its own lookup, report (`/w/<address>`), scoring and cluster membership.

- **Search** (`/api/kols`, `KolDB.search`): one row per trader, e.g. "Casino · @casino616 · 2 wallets". Any name a
  handle has on the list finds the whole trader ("Jdn" and "Jaden" are both @JadenOnChain); a trader takes one of the
  8 suggestion slots. Picking it opens the **trader view** (a dialog, `traderView` in `app.js`, data from
  `GET /api/trader?handle=`): each wallet with its strong / possible counts (or "Not looked up yet") and Open report /
  Look up. Typing a name or @handle and pressing Enter does the same when it only matches one trader's wallets
  (`/api/find` returns `{"handle"}`; `BetaApp.find_trader`).
- **Different people with the same name stay apart**: they have different handles (Cupsey: @Cupseyy and @Sunnyikes;
  JB: @Jeetburner, @quantJB, @JbTheQuant). A wallet with no handle is always its own row.
- **Home cards**: a trader with several reports gets one card with a line per wallet (its counts, each opening its own
  report); the card's header opens the trader view.
- **Leaderboard**: one row per trader, ranked on their totals: profit, SOL, volume, trades and wins add up; return is
  total profit over total cost (each wallet's cost = its profit / its return, shown only when every wallet has one);
  win rate is all wins over all closed trades. Click the row (or Enter) for each wallet's own numbers and report.
  Grouping uses the handle on the board itself (CabalSpy's profile), so it works for wallets we haven't synced.
- **Alerts page**: the KOL pickers (New cluster, + Add a KOL) open the trader view with an Add button per wallet;
  each wallet is added on its own and brings its own strong side wallets. Dialogs now stack: Esc closes only the
  top one.
- Tests (offline, `tests/test_kols.py`): grouping order and case, same name different handle, no-handle rows, any of
  a handle's names, `/api/find` and `/api/trader` (each wallet's own report counts).
- Checked in a local demo (synthetic list, fixture reports): search, trader view, home cards, leaderboard totals and
  the alerts picker. Not deployed yet.

## Home page: sorted and paged KOL cards (beta app, 2026-12-02)

The KOL list will pass 1000 traders, so the home page no longer sends every card (or every saved wallet) inline.

- **Order** (owner, 2026-12-02): most strong links first (`bands.likely` desc), ties by possible links, then name.
  Sort pills above the cards: **Strong links / PnL / A-Z**. PnL is realized profit on CabalSpy's 30-day board
  (`HOME_PNL_PERIOD`), read through the leaderboard's own cache (`BetaApp._board`: same TTL and saved copy, so the
  home page adds no CabalSpy calls beyond what `/leaderboard` would make, and the Strong / A-Z sorts make none).
  KOLs without a 30-day PnL go last, by name. With the PnL sort each card shows its figure (a trader's total).
- **Traders stay whole**: wallets are grouped by X handle on the server (`kols.group_by_handle`) before sorting and
  paging, so a trader's card is never split across pages; a trader sorts on its wallets' totals.
- **Paging**: 24 cards a page (`HOME_KOLS_PER`), 20 saved wallets a page A-Z (`HOME_SAVED_PER`), Prev / Next pager.
  Page 1 (strong sort) is in the page data (`kols`, `saved`: `{groups|saved, page, pages, total}`); other pages and
  sorts come from `GET /api/home/kols?sort=strong|pnl|az&page=N` and `GET /api/home/saved?page=N` (signed in;
  out-of-range pages are clamped, unknown sorts fall back to strong). The chosen sort is remembered per browser
  (localStorage `utr.homeSort`).
- **Speed**: sorting needs every card's counts, so `card_bands(memo=True)` keeps each wallet's counts for 5 minutes
  (`BANDS_TTL_S`) and drops them when a lookup of that wallet finishes.
- **Remove a saved wallet**: each saved wallet has a Remove button. It clears the tester's private name
  (`POST /api/wallet/name` with an empty name; the wallet's report and lookups stay) and leaves an Undo in its
  place, which puts the name back.
- Recent lookups are unchanged (newest 15).
- Tests (offline, `tests/test_app.py::test_home_sorts_and_pages_kols_and_saved_wallets`): 30 KOLs + a 3-wallet
  trader over two pages, each sort's order, the trader as one card, PnL from a stubbed board (cached, no-PnL last),
  clamping, saved wallets paged A-Z and private to the tester.
- Checked in a local demo (synthetic 43-wallet list): sorting, PnL figures, both pagers, the remembered sort.
  Not deployed yet. Build log #11 queued.

## Plans: Rookie, Detective, Chief (`plans.py`, 2026-12-02)

Plans and prices: [docs/marketing/pricing.md](docs/marketing/pricing.md) (owner, 2026-12-02). The free Rookie plan
was made generous to pull users in: 1 new lookup a day (was 1 at signup), unlimited opening of scanned reports,
2 watched clusters with Telegram buy alerts, export and private wallet names. **No site-wide cap** on free cold
lookups (owner declined one, 2026-12-02).

- **What the app enforces** (`undertherug/plans.py`): new lookups per UTC day and watched clusters, per plan:
  Rookie 1 / 2, Detective 2 / 5, Chief 10 / 20. Admins: no limits. Opening a report never counts.
- **Where a user's plan comes from**: a crypto payment (see "Crypto payments" below: an end date, then back to
  Rookie), or an admin. `plan = "detective"` on a line in
  `beta.local.toml` (no plan = Rookie; an unknown plan stops the file loading), or the Plan picker in the New
  tester, Edit and Invite dialogs on `/admin` (stored in the usage DB `tester.plan`, auto-migrated). Invites
  approved from the admin bot get Rookie.
- **Own number**: `daily_lookups` (file, or the Lookups per day field on /admin) overrides the plan's lookups. On
  /admin the plan's own number is stored as "follow the plan" (NULL), so changing the plan later brings that plan's
  number; picking a plan in the dialog fills the field with its number.
- **Not enforced yet** (needs payments): sell alerts, "new wallet" notifications, daily refreshes and live Silent
  movers stay open to every user. Testers created before this keep the number stored for them (5 a day for most).
- **Landing page**: a Plans section (`#plans`, nav link) with the three plans, marked "Paid plans start after the
  beta" with the founding-tester offer. Plans image `docs/marketing/pricing.png` redrawn
  (`docs/marketing/build-log/src/pricing.py`).
- Tests (offline): `tests/test_plans.py` (plan table, file plans and overrides, admin plan edits, per-plan cluster
  limit) and the plan part of `tests/test_app.py::test_admin_dashboard_activity_and_testers`. Test users in `write_invites` are
  Detective. Checked in a local preview (landing section, /admin Plan picker).
- Not deployed yet. Build log #12 queued (plans image).

## Crypto payments (`payments.py`, `/plan`, 2026-12-02)

Owner's choices (2026-12-02): **direct on-chain** to the owner's own wallet (no processor, no fees, no account),
**USDC or SOL on Solana**, **prepay 1, 3 or 12 months** at 0 / 10 / 20% off (`plans.PREPAY_DISCOUNT`; Detective
$15 / $40.50 / $144, Chief $45 / $121.50 / $432; launch prices since 2026-12-03, see below), **founding testers as an admin flag**. Not deployed.

- **Checkout** (`/plan`, "Plan" in the signed-in nav; the landing Plans note says "Pay with USDC or SOL" when
  payments are on): pick months and coin, then Get Detective / Get Chief. That makes an *order*: price in cents, an
  exact amount (the price plus a unique tail of up to 0.0099 USDC, or up to 9,999 lamports on top of whole
  0.0001 SOL), a random Solana Pay `reference` key and a 30-minute quote (SOL priced from the live CoinMarketCap
  price). The page shows the amount and address with copy buttons, a **QR code** of the Solana Pay link (scan with
  a phone wallet: amount and reference filled in), an "Open in wallet" `solana:` link (Phantom/Solflare etc.), a
  countdown, and polls `/api/pay/order?id=` every 4 s. The QR is drawn by our own encoder in `app.js` (`QR`: byte
  mode, error correction M, versions 1-40, best mask), no library; checked 2026-12-02 by decoding with Chrome's
  BarcodeDetector at 18 lengths (versions 1-23, UTF-8 too) and on a live order (version 11 = the order's link). One open order per user; a new
  one cancels the old (a cancelled order still counts if it gets paid).
- **Wallet popup** (2026-12-02, after the owner found "Open in wallet" did nothing on desktop: browser extensions
  don't handle `solana:` links): the order shows "Pay with Phantom" (or Solflare, Backpack, MetaMask...: every
  wallet that registers through the Wallet Standard events, found without any library). Click -> connect -> the
  server builds the unsigned transaction for that payer (`POST /api/pay/order/tx`, `Payments.tx_for`,
  `build_tx`: a legacy transaction, no Solana library) -> the wallet's own popup signs and sends it. SOL: a
  system transfer. USDC: TransferChecked from the payer's fullest USDC account to the payment wallet's USDC
  account (its address derived here: `ata()` / `find_pda`, ed25519 off-curve check; checked against 13 live
  accounts), created in the same transaction when it doesn't exist yet (the first payer pays ~0.002 SOL rent,
  once: send a few cents of USDC to the payments wallet to avoid that). The reference rides along read-only, as
  Solana Pay does. Both kinds were simulated on mainnet (`simulateTransaction`, never sent): success.
- **Round prices**: the popup, the QR and the `solana:` link send exactly the price ($15.00 / 0.075 SOL), because
  the reference names the order. Only a hand-typed payment (no reference) needs the odd cents, so that amount
  sits under "Paying from an exchange, or typing it in by hand?". A reference payment counts when it covers the
  round price; a payment without one must match the odd-cents amount exactly.
- **Version 1 transactions**: mainnet now carries v1 transactions; the scan asks for `maxSupportedTransactionVersion: 1`
  (v0 made Helius refuse them, so such a payment would have been missed).
- **Verification** (no webhook: the chain itself is the source of truth): a background thread reads the payment
  wallet's newest signatures and its USDC token account's (`getSignaturesForAddress`, `getTransaction` jsonParsed,
  via the app's metered HeliusSource) every 4 s while an order is open, every 2 min for 24 h after (late
  payments), never when nothing is watched. A transaction pays the order whose reference it carries, else the one
  whose exact amount arrived. It must have succeeded (`meta.err` null), be newer than the order, and the wallet's
  own balance change in that transaction (SOL pre/post balances, USDC pre/post token balances owned by the wallet)
  must cover the amount. Nothing a client sends is trusted.
- **Idempotent**: every signature is handled once (`pay_seen`), a signature can pay one order (`payment.signature`
  UNIQUE), an order turns paid in one conditional UPDATE. Re-scans, restarts and two threads never credit twice
  (tested by wiping `pay_seen` and re-scanning).
- **Not credited automatically**: underpaid (`short`), more than 15 min after the quote ran out (`late`), and
  incoming transfers matching no order (unmatched). Each sends an admin-bot message; `/admin` -> Payments has a
  **Credit** button (gives the plan as if paid; once).
- **Receipts** (`BetaApp.send_receipt`, text from `payments.receipt_text` / `receipt_html`): for every paid or
  credited order, by **email** (text + HTML, via the sign-up mailer) when the account has an email, and on
  **Telegram** from the alerts bot when the user connected it or signed up with Telegram (their `tg_user` chat),
  with a Transaction button. Both when both exist. Says: receipt number (order id), date, plan and months,
  price (and discount / founding price), amount and coin paid (SOL price), transaction signature + Solscan link,
  the new end date, "nothing is charged again". No channel (or mail down): the admin bot says "No receipt sent";
  the payment stands. The /plan page lists past payments with their transactions.
- **The plan**: `tester.plan` + `tester.plan_until` (usage DB, auto-migrated; payments are in the new `payment`
  table there). Same plan: paying again adds to the end date. Another paid plan still on: its days left convert
  at the two monthly prices (Detective days are a third of Chief days). A "month" is 30 days.
- **Expiry falls back to Rookie** where plans are read (`Invites._live_plan`): an ended `plan_until` means Rookie
  (a tester in beta.local.toml falls back to their file plan). Limits follow at once. The alerts bot sends a
  reminder 3 days before the end and a note when it ends (once each, if the user connected Telegram). Clusters
  above the Rookie limit are kept; new ones are refused (same as an admin downgrade).
- **Admin**: a plan set by hand on /admin has no end date (it clears `plan_until`). Testers show "Until <date>" /
  "Ended <date>" and "Founding" tags. Payments section: this month / all time, each order (status, amount, Tx
  link, Credit), unmatched transfers. Admin bot: one message per payment (who, plan, months, amount, new end, Tx
  button), plus "needs a look" and "unmatched".
- **Founding testers**: Edit tester -> "Founding tester" switch (`/api/admin/testers/founding`). Turning it on
  gives Detective for 90 days once (someone on paid Chief gets the same value as Chief days; a plan set by hand is
  left alone); later payments are at the list price (the $9/month founding price was dropped 2026-12-03).
  Turning it off keeps the time given.
- **Setup**: `UTR_PAY_WALLET=<receiving address>` in the environment (`deploy/DEPLOY.md` section 10). Use a wallet
  for nothing else: the scan reads its newest 25 transactions per pass, so a busy trading wallet could push a
  payment out of view. Payments also need HELIUS_API_KEY (already set) and use CMC_API_KEY for SOL quotes (USDC
  works without). Unset: `/plan` shows the plans with "Paying for a plan opens soon", the API answers 404.
- **Local preview without money**: `.venv/bin/python scripts/pay_preview.py --port 8770` (fixtures, a fake chain
  and a simulated wallet that pays each open order after a few seconds; prints sign-in links for a Rookie tester
  and an admin). Checked 2026-12-02: 3 months of Detective in USDC -> paid -> "Detective until Mar 2, 2027",
  2 lookups a day, the admin Payments row and tester tag.
- Tests (offline, fake chain): `tests/test_payments.py`: prices and discounts, reference and exact-amount
  matching, idempotency, renewal and upgrade maths, expiry back to Rookie (and to a file plan), reminders,
  underpaid/late/failed/unmatched, admin Credit, founding, privacy of orders, same-origin and sign-in checks,
  payments off, scan pacing, receipts (email with HTML, Telegram sign-up chat, admin credit, nowhere to send).
- Not built: automatic refunds, tax invoices (receipts only), a webhook (Helius could push the wallet's transactions; polling is enough
  at this volume), paid-only features beyond lookups/clusters (sell alerts etc. stay open to all, as before).
- **Deployed 2026-12-02 14:26 UTC** (code only), switched off: the log says `payments: off (set UTR_PAY_WALLET)`
  and /plan says "Paying for a plan opens soon" until the wallet is set (DEPLOY.md section 10).
- Build log #14 queued ("Pay with crypto"); it goes out by itself one a day, so deploy before it's due or move it
  down the queue.

## Launch prices and the plan page redesign (2026-12-03)

Owner, 2026-12-03: **Detective $4.99/month, Chief $14.99/month** as a launch promo (were $15 / $45), Rookie $0,
prepay discounts unchanged. With them: Detective $4.99 / $13.47 / $47.90 and Chief $14.99 / $40.47 / $143.90 for
1 / 3 / 12 months (rounded to the cent).

- **Prices** live in `plans.py` as cents (`Plan.cents_month`; `usd_month` is now a property, a float) with the old
  list price in `Plan.was_cents` for the struck-through display (`plans.was_cents()` for a period). Orders, the
  unique-amount tail, the round price for the QR / `solana:` link / wallet popup ($4.99 = 4,990,000 USDC units;
  SOL to whole 0.0001), receipts and the day conversion when switching plan (now at 4.99 : 14.99) all follow
  `price_cents()`; tests updated (`tests/test_payments.py`, `tests/test_plans.py`).
- **Founding testers** (owner, 2026-12-03): no special price any more. The admin flag still gives Detective free
  for 90 days once; after that they pay the list price like everyone. `FOUNDING_USD` and the `founding` argument of
  `price_cents()` are gone; the "$9" copy is gone from /plan, the landing note, /admin and receipts.
- **/plan page**: the plan name in the headline is a purple gradient with a soft glow (`.pl-name`, slow shimmer,
  off under reduced motion). Labelled toggles: "Billing" (Monthly / 3 months / 12 months, each discount a green
  pill that fills solid when picked) and "Pay with" (USDC in USDC blue, SOL in a purple-to-green Solana gradient,
  each with a coloured dot). Paid cards carry a green "Launch price" tag and the old price struck through (same
  prepay discount applied to it); multi-month shows "$x a month · save N%". With SOL picked, prices show in SOL
  with an asterisk, the dollar price (struck one included) moves to the line below, and a footnote gives today's
  SOL price and says the amount follows it and is fixed for 30 minutes when you pick a plan. The SOL figure comes
  from `Payments.offer()` (`sol_usd`, the same live price an order uses; same rounding), so the card matches the
  quote (checked: Chief 12 months 0.7195 SOL on both at $200). No SOL price: dollars, with a note.
- **Landing** Plans section: same struck price + Launch price tag.
- Checked in the local pay preview (`scripts/pay_preview.py`) at desktop and phone widths, USD and SOL, 1 / 3 /
  12 months. Build log #15 queued ("Launch prices", `build-log-15.png`). Note: build log #14's image still shows
  the old $15 / $40.50 / $144 prices; redraw or skip it if it hasn't gone out yet.
- **Deployed** 2026-12-03 02:33 UTC (code-only rsync; landing prices, app.js and app.css checked live). To check: the signed-in /plan page on the live site (USD and SOL).

## Default profile picture for non-KOL wallets (front end, 2026-12-03)

Every wallet without a picture of its own now shows the owner's default avatar (the horned silhouette in grey on
`#1c1f27`, `design/brand/default-avatar-square.svg`) instead of initials or a blank circle. KOLs with a CabalSpy
avatar keep theirs; a KOL CabalSpy has no picture for, or whose picture fails to load, also gets the default.
- File: `undertherug/static/brand/default-avatar.svg`, served via `STATIC_FILES` in `view.py` (both `utr view` and
  `utr serve`). Served pages put its versioned URL on `<body data-avatar="/static/brand/default-avatar.svg?v=<hash>">`
  (`asset_v`, so a changed file gets a new URL past Cloudflare's cache).
- One place: `avatar()` in `static/app.js` falls through to `defaultAvatar()` whenever there's no valid `/avatars/`
  picture, so results header (`#r-av`, `#l-av`), home KOL/saved cards, search suggestions, the trader view, alerts
  cluster cards and wallet pickers, leaderboard rows and public report pages all get it. The wallet map's centre
  bubble draws the same shape for any centre without a picture (named or not).
- A saved standalone report (`inline=True`, no `/static`) or a file that won't load draws the same picture inline
  (`PLAIN_SVG`). Initials (`.av.init`) are no longer drawn for wallets; the signed-in tester's own badge still uses them.
- Checked locally (2026-12-03): non-KOL results header and home card show the file (256 px loaded), Cooker and all
  100 leaderboard rows keep their CabalSpy photos. Deployed 2026-12-03 02:05 UTC (code-only rsync); live page carries
  `data-avatar`, the svg serves 200 `image/svg+xml`.

## Sign-up sources and public report views (G1, 2026-12-04)
Growth plan task G1 (`docs/marketing/growth-plan.md` s5): measure before pushing. Built and **deployed 2026-12-04
11:48 UTC** (the 5 files below, restart; backups `/tmp/undertherug.before-g1-20261204-1148`,
`/tmp/beta_usage.before-g1-20261204-1148.sqlite`). Live: cookie set, a browser view counted, curl not, `tester.src`
migrated. Today's count includes one test view (4sAU…m5nU) from that check.
- **`?src=<tag>` on any page** (landing, `/w/<address>`, `/kols`, ...): a signed-out visitor gets a `utr_src` cookie
  (HttpOnly, SameSite=Lax, 30 days; `signup.SRC_COOKIE`). The **first tag wins** (a later `?src=` doesn't replace it).
  Tags are cleaned to lower-case letters, digits, `-` and `_`, 24 characters at most (`signup.clean_src`); anything
  else is ignored. Signed-in people never get the cookie. All sign-up routes read it: the Telegram bot flow (kept with
  the pending link until /start), Telegram Login, the email code and the email's sign-in link. A new account stores
  it in `tester.src` (auto-migrated column; `tester.source` is still the method, telegram/email). The admin bot's
  sign-up message adds "· src x". Suggested tags: `x`, `tg`, `dc`, `reddit`, one per DM batch or post.
- **No referral links** (owner, 2026-12-04): skipped for now, they move to G6 (affiliates).
- **Public report views**: every signed-out GET of a saved `/w/<address>` report is counted in the usage DB
  `public_view` table (day, address, visitor), at most once per visitor, report and UTC day. visitor = HMAC of the
  IP with `UTR_SECRET`, salted with the day (`signup.visitor_key`), so the IP is never stored and rows can't be
  joined across days. Left out: obvious bots by user agent (`signup.is_bot`: no UA, no "Mozilla/", crawlers, link
  preview fetchers incl. Twitterbot/TelegramBot/Discordbot, curl/python/scripts, headless browsers, monitors), HEAD
  requests, wallets nobody scanned and private wallets (they 404). Rows older than 400 days are pruned daily.
  These views **never touch `report_view`**, so they never pull a report into the weekly refresh (no API spend).
- **/admin**: a "Public report views" panel (views per day for 14 days, hover for distinct visitors; today / 7 days;
  the 10 most-viewed reports of the last 30 days, private wallets left out), a "Sign-ups by source (?src=)" panel
  (sign-ups per tag with opened / looked up / Telegram linked; untagged last as "No tag"), and a **Telegram linked**
  step in the Sign-ups funnel (accounts whose alerts chat is linked now; Telegram sign-ups link it automatically).
  Data: `admin_data.public_views` (`BetaApp.public_views_data`), `funnel.signup_src`.
- Tests: `tests/test_app.py::test_public_report_views_counted_apart_from_refreshes`,
  `tests/test_signup.py::test_src_tag_remembered_until_sign_up`.
- **To deploy** (owner's OK first): code-only rsync of `app.py`, `signup.py`, `pages.py`, `static/app.js`,
  `static/app.css` (DEPLOY.md s7), restart; tables migrate on start. Careful: `app.py` in this checkout also holds
  other sessions' unshipped edits, so diff it against the server before copying. To check after: open a `/w/`
  link signed out in a normal browser, see 1 view on /admin; sign up once with `?src=test`.

## Search basics: titles, sitemap, robots.txt (G2, 2026-12-05)
Growth plan task G2 (`docs/marketing/growth-plan.md` s5): make the public pages findable in search. Built and
**deployed 2026-12-05 02:10 UTC** (app.py, pages.py, static/app.js; restart; backup `/tmp/g2-before-20261205-0210`).
Live: robots.txt OK; sitemap 70 URLs (68 reports, all with lastmod, none of the 192 addresses in the server's
`public_exclude.local.txt`, Cooker absent); Scharo's page has "Scharo: 65 wallets strongly linked on-chain" in
`<title>` and `<h1>`. Stdlib only; no API calls.
- **Kept out of search, still public (`noindex.local.txt`)**: a wallet listed there (one address per line, or a file
  in `UTR_NOINDEX`; `public.noindex`, re-read every 10 min) still opens at `/w/` and can be watched, but it's left out
  of the sitemap and its signed-out page carries `<meta name="robots" content="noindex">`. On the server:
  `/opt/undertherug/noindex.local.txt`, with FUCK…uAgt in it (owner, 2026-12-05: wants to track it, not have it
  indexed). DEPLOYED 02:14 UTC (app.py, pages.py, public.py; backup `/tmp/noindex-before-20261205-0214`); live:
  sitemap 69 URLs without it, its page 200 with the noindex tag. Test: `test_noindex_wallet_stays_public_but_out_of_search`.
- **No 0-link reports in the sitemap** (owner, 2026-12-05): a report with 0 strong links (from the report memo,
  `report_info`) is left out of the sitemap; its page stays public at `/w/` (no noindex tag). DEPLOYED 03:11 UTC
  (app.py; backup `/tmp/app.py.before-sitemap0-20261205-0311`); live: 63 URLs, 6 dropped (Kadenox, MoneyMike, ▲lex,
  Nyhrox, Gake, GihP…yu9a); owner confirmed named KOLs with 0 links stay out too. A report that gains strong links on a refresh comes back in within 10 minutes.
  Test: `test_sitemap_leaves_out_reports_with_no_strong_links`.
- **Signed-out `/w/<address>`**: the plain HTML (before any JS) has the `<title>` "Cooker: 44 wallets strongly linked
  on-chain · UnderTheRug", the one `<h1>` ("44 wallets strongly linked to Cooker.", the same words app.js draws),
  a `<meta name="description">` (headline + possible links + "On-chain evidence, not proof of ownership") and
  `<link rel="canonical" href="https://undertherug.io/w/<address>">`. app.js no longer overwrites the title for
  guests (`D.guest`), so a crawler that runs JS sees the same title.
- **Signed-out `/kols`**: title "Solana KOL side wallets: every KOL we've scanned · UnderTheRug", its existing h1,
  a meta description and canonical `https://undertherug.io/kols`.
- The canonical is always the bare URL: `?src=`, `?sort=` and other query strings are dropped (`pages.seo_head`).
  Signed-in pages are unchanged (no description, no canonical).
- **`/sitemap.xml`**: the landing page, `/kols` and every public report `/w/<address>` with `<lastmod>` = the
  report's date (UTC day). Reports come from `saved_addresses()` (cache + KOL folder), filtered by the same rule as
  `public_report_data`: never a wallet in the owner's private files (`public.exclusions` via `_excluded()`).
  Dates come from the cheap version stamp (`saved_version`), so no report is parsed. Built at most every 10 minutes
  (`BetaApp.sitemap_xml`, `SITEMAP_TTL_S`); served with `Cache-Control: public, max-age=3600`.
- **`/robots.txt`**: `Allow: /`, `Disallow:` `/api/`, `/admin`, `/alerts`, `/plan`, `/hooks/` (`ROBOTS_DISALLOW` in
  app.py), and `Sitemap: https://undertherug.io/sitemap.xml`.
- Crawlers cost nothing: public views never feed refreshes (G1), and bots aren't counted as views.
- Tests: `tests/test_app.py::test_public_pages_have_search_basics_in_plain_html`,
  `::test_sitemap_lists_public_reports_only_and_robots_points_to_it` (a private wallet never in the sitemap).
- **To deploy** (owner's OK first): code-only rsync of `app.py`, `pages.py`, `static/app.js` (DEPLOY.md s7), restart.
  `app.py`/`pages.py` in this checkout may hold other sessions' unshipped edits: diff against the server first.
  To check after: `curl -s https://undertherug.io/w/<a KOL>` shows the name + count in `<title>` and `<h1>`;
  `/sitemap.xml` lists the reports and none of the wallets in the server's `public_exclude.local.txt` (Cooker,
  West); `/robots.txt` loads.
- **Owner, after deploy: Google Search Console.** Add the property `undertherug.io` (Domain property: a DNS TXT
  record in Cloudflare), then Sitemaps -> submit `https://undertherug.io/sitemap.xml`, and URL Inspection ->
  "Request indexing" for `/kols` and two or three KOL reports. Optional: the same in Bing Webmaster Tools (it can
  import from Search Console). Results take days to weeks.

## Every report is public, with its own share card (`sharecard.py`, 2026-12-03)
Owner's call: people should see the tool working before they sign up, so every saved report is a showcase.
- **`/w/<address>` opens for everyone.** Signed out it is the full results page (map, every link with its
  transactions, Copy all, Export) built from `public.public_view` only: no tester data, no private wallet names, no
  lookup internals (Lookup details are hidden), no names from wallet-identity services. **Every saved report**, KOL
  or not (owner chose this over KOL-only). Watch and Refresh are there but open a sign-up prompt with the free plan's
  limits; there is no search or lookup box. A sign-up banner sits at the top ("You're seeing a free public
  report.", Sign up free / Sign in) and "See it for any wallet." at the bottom. Signed in, the page is unchanged.
- **Never public:** wallets in the owner's private files (`public.exclusions`: validation files, out_fomo4/out5,
  `public_exclude.local.txt`, `UTR_PUBLIC_EXCLUDE`). Signed out they look exactly like a wallet nobody scanned
  ("not scanned yet", 404, sign-up button), get no card, and are never picked. Signed in they work as before.
- **A wallet nobody scanned** (signed out): the "not scanned yet" page with Sign up free. Nothing is looked up.
- **Signed-out views don't count as views** (`usage.viewed`), so crawlers can't pull reports into the weekly
  refresh (no extra API cost). Scored pages are kept in memory for the newest 120 wallets (`VIEWS_KEPT`, LRU).
- **Share cards, drawn on the server** with Pillow (the one non-stdlib package; `pip install pillow`, extra `cards`).
  The layout is the old browser card's (now "SIDE WALLET REPORT", **no date**, owner's call): name and X handle
  (KOL list / CabalSpy only), "N wallets / strongly linked on-chain", "+ N possible links · N wallets traced", the
  wallet map, the KOL's picture (else initials, "?" for non-KOLs), the disclaimer. Fonts: the site's woff2 files,
  read as they are (their licence forbids converting them; images made with them are fine).
- **When a card is drawn:** at the end of every lookup or refresh, on first request if missing, and a minute after
  start-up for every saved report whose card is missing or whose report changed (`_draw_cards`, one at a time).
  `card_facts` lists exactly what the card shows (counts, traced, each dot's band, distance and size rounded to the
  pixel, the name, handle, picture file); its hash is the card's key. A refresh redraws only when that key changes.
  Stored in the usage DB (`share_card`: address, key, png, drawn, ms, src).
- **Served** at `/w/<address>/card.png` (a day's cache with `?v=<key>`, an hour without). The page's og/twitter
  tags carry the report's own title ("Cooker: 44 wallets strongly linked on-chain"), description, URL and
  `card.png?v=<key>`, so X/Discord/Telegram pick up a new image when the card changes. Without Pillow (or fonts it
  can't read) `sharecard.available()` is False and pages keep the site's default preview.
- **Cost (measured 2026-12-03):** ~0.1 s per card on the Mac (expect ~0.3 s on the e2-small), ~190-210 KB each
  (~12 MB for 61 KOLs), no API calls (saved report + avatars already on disk). Most refreshes change "wallets
  traced" or a dot, so they redraw: ~0.3 s per refresh.
- **Today's three retired** (owner): no more picks/publish/frozen copies, `/reports` → 301 `/`, `/r/<kol>`,
  `/r/<id>-<slug>` and their `card.png` → 301 to `/w/<address>` (`/card.png`); the `public_report` table stays only
  for those redirects. The landing page's Today's three and the Daily Reports pill are gone (the landing stays
  anonymous: no KOL names or addresses there).
- **Today's X pick** (owner: "still randomly pick 1 for admin to make an X report on every day"): `app.xpick` picks
  one KOL a day at random (named, saved report, at least one strong link, not private, not picked in the last 14
  days while others are left). The nightly run refreshes it, then `xpick_draft` writes the thread (template, or the
  model with UTR_X_MODEL) linking `/w/<address>` and sends it to the admin bot **with the card image**. /admin "Today's
  X pick": Open, Card, Swap, Refresh, Send X draft. Admin bot /today shows it. The X checker allows the one full
  address inside the report link (`xdrafts._unlink`); any other full address still fails.
- Local preview: `.venv/bin/python scripts/public_preview.py` (Cooker + West from saved lookups, no API calls, temp
  folder; prints sign-in links). Tests: `tests/test_app.py` (`test_every_saved_report_is_public_signed_out`,
  `test_private_wallets_are_never_public`, `test_share_cards_drawn_on_the_server_and_redrawn_only_on_change`,
  `test_without_pillow_pages_keep_the_default_preview`, `test_old_public_links_redirect_to_the_report`,
  `test_daily_x_pick_drafts_to_the_admin_bot`), `tests/test_xdrafts.py`.
- **Deploy:** DEPLOY.md section 11 (install Pillow once, check `public_exclude.local.txt`), then section 7. Build log
  #16 is queued. **Deployed 2026-12-03 03:15 UTC** (Pillow 13 on the server; the start-up backfill drew cards at
  ~0.26 s each, 0.4 s max). On the server West is in `public_exclude.local.txt`, so it stays private. Cooker was too until 2026-12-07,
  when the owner made him public (his main wallet + 24 confirmed side wallets removed from the list; his
  not-linked / unsure wallets stay private).

### KOLs page and one sign-in button (2026-12-03, owner's call)
- **`/kols`**: every KOL with a report, free to browse signed out (signed in too, with the usual bar). Same cards,
  trader groups, sort pills (Strong links / PnL / A-Z) and paging as the home page (`kolBrowser` in app.js;
  `/api/kols/list?sort=&page=`, public). Wallets in the owner's private files are left out (`home_kols(public=True)`).
  Signed out, a trader card's header opens its first wallet's report (the trader view needs an account).
- **KOLs pill** top right of the landing page and of public pages (reports, "not scanned yet", /kols): a glowing pill
  with a live dot, arrow and a slow shine (off with reduced motion), `KOLS_PILL` in pages.py.
- **One button for signing in:** Sign up and Sign in led to the same place, so the landing nav ("Sign up" link + "Sign
  in" button), the public bar and the guest report banner now have one **Sign up / Sign in** button ("Sign up" on
  phones). Tests: `test_kols_page_is_public_and_keeps_private_wallets_out`. Build log #17 queued. **Deployed
  2026-12-03 03:34 UTC** (live: 57 traders on 3 pages; Cooker and West stay off it, they're in the server's private list).

## Case File: the site facelift (front end, 2026-12-03)

Deployed 2026-12-03 09:30 UTC (code-only rsync; code backup on the server at /tmp/undertherug.before-casefile-20261203-0929).

Alerts page (same day, after the deploy): saved clusters are paper case folders ("CLUSTER 01" tab), alerts are typed
dispatch slips with stamped BUYING / SELLING / NEW WALLET, the Telegram panel a pinned note, toasts paper slips, no
status dots. Inside paper blocks the colour tokens are re-pointed to ink, so every control (switches, steppers, pills,
fields) reads on paper. Fixed: the case-file "FILE 01" tag showed on any `.kol` element (it overlapped the KOL row in
a cluster's wallet list); it is now scoped to the `.kols` grid. On phones the signed-in app bar links scroll sideways
instead of widening the page. Local preview: `.venv/bin/python scripts/alerts_preview.py` (port 8772, alerts on, a
sample cluster and alerts, no API calls).
Deployed 2026-12-03 09:45 UTC (only `static/app.css` copied; backup /tmp/app.css.before-alerts-20261203-0945).

Board notes and paperclips (same day, owner): no white circles on any map. A wallet of `NOTE_MIN` (8) or more is a
square paper note (tilted, pin at the top), with pencil scribbles from `SCRIBBLE_MIN` (10) up; smaller wallets are just a
round pushpin (band colour; emptied ones greyed, no X). Same on the share cards (`sharecard.VERSION = 4`, so every card
redraws once), the default link preview (`og-card.png?v=4`), the X banner and build-log image #18. The legend's
paperclip sits at its right end, clear of the text. Share cards (`VERSION = 5`): each wallet starts just outside the photo at its
place by strength, then `_spread` pushes the marks apart so no note or pin covers another, the photo or the stamp
(before, the strongest notes piled up under the photo). The KOL case-file cards have no paperclip (owner); the
landing's "A real lookup" card has its clip at the top right. Long trader names: on the board's polaroids they shrink to fit (`fitText` in app.js, re-measured
once the web fonts load), then get cut with "…" (full name in a tooltip); share cards do the same (`VERSION = 6`). Paper pieces across the site are held by a paperclip
(`::after`, an inline SVG wire clip; steel, purple- or sand-coated): the guest banner, the coming-soon
slip, the closing panel, the board's legend, the landing's "A real lookup" card, the Telegram note on Alerts, the wallet
index card on reports, toasts and notice cards. (Tacks were tried first; the owner preferred paperclips.)

Feedback (owner agreed): the old dark-purple look was too "vibecodey", too static, with no identity of its own. Three
directions were mocked up (`docs/design/facelift/`: A Case File, B Woven, C Exposé, with screenshots); the owner picked
**A, Case File**, fully leaning into the detective theme, and asked for the wallet map as an investigation board with
known traders' photos, sticky notes and motion (`a-board.html` is the mockup).

- **Look** (`static/app.css`, the "CASE FILE" block at the end, overriding the older rules; ids and classes unchanged):
  warm black (#0e0d0c) with a faint paper grain, bone paper (#ebe5d8) for anything that is evidence (KOL cards, map
  tooltips, the legend, the wallet side panel, the closing panel, the guest banner), purple as stamp ink, sand as
  highlighter and labels, red pen for crossed-out wallets. Uppercase Cabinet Grotesk headlines, mono labels. Buttons are
  square with an offset paper shadow. The landing dust is now warm (dust in lamplight).
- **Signature**: redaction bars that lift off the key words (the landing's "RUG.", a report's "N wallets"), the
  "Strongly linked on-chain · N wallets" stamp on a report's board (`#r-stamp`, only when there is a strong link),
  KOL cards as numbered case files ("FILE 01", tilted paper), the KOLs pill as a "KOL files" tab, the face wall as polaroids.
- **The board** (`WalletMap` in `static/app.js`, same API, used by results, landing and live lookups): cork background
  (CSS on the wrapper, `.board`), pencil rings for strong / possible, the trader as a taped polaroid circled in red pen,
  each linked wallet a pin on a paper tag (size = SOL, as before) tied on with yarn (purple strong, dashed sand
  possible). The ones that matter get more than a pin, re-decided as a live lookup finds more: other known traders their
  own polaroid (`map.kav`, their CabalSpy picture; other KOLs' wallets linked on-chain are now drawn on the report's
  board too, flagged `other`, still not counted as side wallets), the first wallet of each standout signal (in sync,
  batch, same destination, back and forth) a sticky note, the four strongest an index card ("E1"... exhibits; the list
  rows are numbered E01... to match). Emptied wallets are crossed out. Distance still = strength; drag, hover, click and
  list-hover highlighting are unchanged.
- **Motion** (all off with `prefers-reduced-motion`: the board draws in place, no redaction bars, no stamp thump): pins
  drop in one by one and the yarn pulls out from the photo, yarn sways, notes and polaroids flutter, sparks run along the
  yarn from the photo to a wallet (the pin bumps when one arrives), a torch (soft light) follows the pointer and drifts
  on its own when idle, the red pen circles the subject once the board is out.
- **Landing stays anonymous**: the board's cards say "Linked wallet" (`hideAddr`), the demo points carry no `kol` or `kav`
  (`landing_demo` drops both; `test_landing_map_is_anonymous` checks no names, no `/avatars/` on the page).
- **Share cards** (`sharecard.py`, `VERSION = 2`, so every card is redrawn once after deploy): same look, a case sheet
  on the left and the board on the right (cork, polaroid, pins and yarn, red pen, the stamp). Palette-quantized PNG,
  ~150 KB, ~0.2 s a card. Example: `docs/design/facelift/share-card-west.png`.
- Not changed: admin, alerts, plan and leaderboard pages only pick up the new colours and shapes from the shared rules.
  The site's default link preview (`static/brand/og-card.png`) still shows the old look. The live-lookup board was not
  run against a real lookup in the preview (no API calls there); its code path is the same `WalletMap`.
- Build log #18 ("A new look: case files") queued with its image.
- Owner's follow-ups (same day): "Coming soon" is a rubber stamp everywhere (`.stamp-tag`; the pill `.soon-tag` is gone,
  and the landing's coming-soon block is a paper slip with a big stamp); "New" chips are stamps too. No decorative dots
  (removed from the KOLs pill, kickers, the landing map card); the few real "waiting" markers (`.live-dot`: live lookup,
  sign-in wait, payment wait) are a blinking typewriter caret. "Open beta" kicker gone ("Case files · Solana").
  Board pins are still tacks: `WalletMap.layout()` places every pin once (start at its place by strength, then push
  overlapping paper items apart by their real size, keep the photo and `keepOut` boxes clear: the stamp and legend on
  reports, the "A real lookup" card and legend on the landing page) and they stay put; no wobble, sway or flutter. A
  pin dragged by hand stays where it's dropped and the others make room. The report's wallet list (`#rows`,
  `#r-others-rows`, class `dossier`) is a stack of evidence slips: bone paper, red margin rule with the exhibit number,
  typed addresses, strength as a stamp, the opened slip's facts on a taped index card; signal glyphs take their colours
  from CSS variables (`--gl-line` etc.) so they read on paper.
- Fix (same day): the torch used to be an oversized SVG rect that shaded past the map and darkened the landing hero
  (a dark box with a hard left edge). It is now drawn on the board's own frame (`.board.torch-on::after`, position
  from `--tx`/`--ty`), and the board clips to its frame. The paper grain is part of the body background, not a fixed
  overlay, and the redaction bars animate `left` rather than a transform.

## Pools and friends are not side wallets (scoring, 2026-12-04)

Two false positives the owner reported, both fixed by general rules (no denylist):

- **DEX pool accounts** (lookup on 4M21…bDVZ: PancakeSwap). The "candidates" were PancakeSwap CLMM liquidity
  positions (Helius types OPEN_POSITION / INCREASE_LIQUIDITY): both assets go one way into the pool, so the tx is not
  swap-shaped, and the program was not in `hubs.toml`. Not a Helius identity either. Three fixes:
  - **Off-curve addresses are never scored** (`addresses.is_on_curve`, used in `score.score_report`). A keypair
    wallet's address is a point on the ed25519 curve; program-derived addresses (pool and vault authorities,
    position and program accounts) are chosen off it, so no private key exists and nobody can own one as a side
    wallet. Stdlib maths, no API calls, works on every saved report. Across all saved lookups: 0 of 114 confirmed
    links are off-curve; 4 owner non-links are (two were false positives, West 9akR… and Cooker Ej7g…); 21 of the
    28 candidates of the PancakeSwap lookup are. Caveat: a Squads-style multisig vault is also a PDA; none so far.
  - **Liquidity operations are not transfers** (`filters.LIQUIDITY_TYPES`: add/remove liquidity, open/close/
    increase/decrease position, create pool), like swaps already were.
  - PancakeSwap CLMM (`HpNfyc…jxFq`) added to `[programs.dex]`.
- **A friend who sends money** (lookup on 7zyo…y8Da: FUCK…uAgt ranked strong, 85; owner: a separate person).
  Not round-trip funding. It was funding 15 (it sent the target 20 SOL) + "transfers both ways" 25 (that same 20 SOL,
  then 1,259 USDC back four days later) + co-trading 25 (exactly 3 tokens, none in the same slot, against a
  1,080-trade target) + 20 independence bonus. Three changes:
  - **One exchange each way in different assets** (SOL in, USDC back) scores as one-way (`direct_swap_like_one_way`):
    a payment and its settlement between two people. Every confirmed 1-and-1 link (West, Cooker) moved SOL both ways.
  - **Thin co-trading** (only the 3-token minimum, none in the same slot) is capped at `co_thin_points` (15) and is
    not trading evidence. Every confirmed co-trader matched 4+ tokens.
  - **Strong needs trading evidence or an owner-specific money pattern** (`strong_needs_trading`): real co-trading,
    batch sends, or bag sends (2+ different tokens from the target, either direction overall); or funding both ways
    (69/69 linked), a confirmed-fresh wallet the target funded, or a shared destination. Otherwise the score stops at
    59.5 and the wallet carries `held_below_strong` (what it would have scored, and why). On the saved lookups it
    holds nobody today: it is the backstop (with only this rule, the friend is held at 59.5).
- Validation (`utr validate` over Cooker, FOMO, old wallet, West, 7zyo, 4M21; the friend and the 3 pools added as
  non-links): **strong 96/96 before and after**; possible 16/20 before (old four lookups), 16/20 after with the
  friend now counted in it (48, possible); the 3 pools and West's off-curve false positive are gone. What else moved:
  Cooker FHZ5 (owner: "unsure", abandoned; 2,079 USDC out, 25 SOL back the same day) possible 50 -> weak 23.
- Tests: scenario day 12 plants LPPOOL (off-curve pool, plain USDC transfers both ways: would be possible 31),
  LPV (liquidity ops) and FRIEND_C (20 SOL in, 1,500 USDC back, 3 co-traded tokens, never the same slot: would be
  likely 60 under the old rules); `tests/test_score.py`. Scenario addresses are now on-curve (`addr`), pools use `pda`.
- Cache fix found by the new controls: co-trading's `extend_until` fetched never-seen wallets only back to the
  target's first trade and cached that as stop reason "window", so the next lookup took a 1-tx stub of a
  300-counterparty hub as its whole history (hub check passed, it became a candidate). Such partial histories
  are now cached as "light" and continued by the next full fetch (`context.py`).
- Deployed 2026-12-04 (score.py, config.py, addresses.py, filters.py, context.py, data/hubs.toml + build log #20;
  backup /tmp/scoring-before-20261204-0035 on the server). Live re-score of the 66 server reports: 18 strong ->
  possible (16 held by the guard, each exactly 60 from one-way funding + repeated transfers both ways), 6 possible
  -> weak, 38 possible off-curve accounts gone.
- Owner review of the 16 wallets the guard held on live KOL reports (all exactly 60: one-way funding + repeated
  transfers both ways): 12 side wallets, 1 not (an old deposit/withdrawal address), 2 unsure. So money moving
  back and forth 4+ times in all now counts as an owner pattern (`strong_repeat_min_transfers`, 4; one exchange
  never does, so the friend stays possible). Validation over the 6 lookups + 12 server reports
  (`validation/server_reports/`): strong 96/96 -> 108/109, possible 28/33 -> 16/20. Deployed 2026-12-04.
- AI judge eval: `scripts/judge_eval.py` (possible band, West + Cooker + 7zyo, never the owner's own lookups).
  Needs the `anthropic` SDK and ANTHROPIC_API_KEY; not run yet (see CLAUDE.md).

## Known gaps / verify before going live

- **First funder of old wallets**: newest-first paging inside a 90-day window can't see a wallet's first tx.
  The edge is reported as "partial". Next: add an ascending-history call (e.g. Helius `getTransactionsForAddress`
  with oldest-first sort, if available on the plan) as an optional `DataSource` method.
- Helius base URL, rate limits and pricing; Solscan Pro not yet tried.
- CEX labels in `hubs.toml` are marked `(verify)`; check each against a current explorer label.
- Token-2022 rent amounts vary by extension; only the two classic rent-exempt amounts are filtered.
- Filter counts are summed across every wallet scanned, so one tx can count twice.
- Non-stablecoin tokens sent by *other* wallets are ignored for sweeps (can't tell from spam without prices).
- The sink and sweep-like thresholds are placeholders; tune them on real wallets.
- Busy targets (live, Cooker 2026-11-30, year scan): 9/10 known side wallets reach possible or better, but so
  do 99 of 149 candidates. A single funding transfer is worth 25 points, the possible threshold, and the 200-call
  budget leaves ~30 counterparties unprofiled (so exchanges/traders can't be told apart). Needs: more budget with
  parallel fetching, and known non-links for busy targets to tune against.
- Scoring weights are tuned on two real targets only; add more ground-truth cases before trusting the bands.
- Families are "independent" when they add at least one new signature, so funding and direct transfers that
  share most txs both count; a stricter overlap rule may be needed.
- Wallets reached only as co-senders into a shared destination are often not profiled (null profile fields).
