# UnderTheRug — notes for Claude

Read [docs/BRIEF.md](docs/BRIEF.md) first, then the README (it records every design decision and live result).

## Where things stand (2026-11-30)
- Done: steps 1-3 (funding tree, direct transfers, shared destinations, deterministic scoring + evidence packets)
  and step 5's co-trading. Also: busy-target scans (`deep.py`, `recentscan.py`, `yearscan.py`: Solscan lists,
  Helius parses), local cache (`cache.py`), activity labels (`activity.py`), batch sends and bag transfers
  (`score.py`), live SOL price (`prices.py`, CoinMarketCap).
  Internal web view: `utr view --from FILE` (`view.py`, local page on 127.0.0.1:8765).
  Batch lookups: `utr refresh LIST` (`refresh.py`) saves reports + index.json; `utr view --dir reports` browses them.
  Private beta app: `utr serve` (`app.py`, `app_pages.py`): invite codes (`beta.local.toml`), daily lookups,
  queue, live pages; deploy kit in `deploy/` (systemd + Cloudflare Tunnel for undertherug.io).
  Frontend: dark Solana-purple design shared by `utr view` and `utr serve` (`pages.py`, `static/app.css`,
  `static/app.js`, `explain.py`); live per-wallet events via `progress.py` and `/api/progress?since=N`.
  KOL names and avatars: `utr kols sync` (CabalSpy list endpoint, CABALSPY_API_KEY) -> kols/ (gitignored); lookups read
  kols/ only and never call CabalSpy.
- Deployed 2026-11-30: https://undertherug.io (GCP e2-small, us-central1, Cloudflare Tunnel; see deploy/DEPLOY.md).
  Next: invite testers, add KOLs to reports/kols.txt on the server, collect feedback.
- KOL batch on the server (2026-12-02): CabalSpy 7d leaderboard, top 50 by realized PnL, plus the 4 other known wallets
  of Kadenox/Nyhrox/Idontpaytaxes (owner's choice) = 54. 12 already had reports (skipped), 42 looked up: 42 ok, 0 failed,
  13,255 Helius calls (~1.3M credits, ~316/lookup), 0 CabalSpy calls. Server reports/index.json + kols.txt now 61
  wallets (home page reads them per request). Ran with a one-off `/opt/undertherug/batch_kols.py LIST` (lookup +
  `refresh.add_to_list`, keeps index.json, skips listed wallets, writes API counts to the usage DB); backup of the
  old index at /tmp/index.json.before-batch. Don't use `utr refresh` on a partial list into reports/: it rewrites
  index.json with only that list. Not done: no first-seen/public-report changes needed; local reports/ not synced.
  Later (owner, 2026-12-01): add the AI judge (step 4) over every strong + possible wallet of a lookup, after the
  scan; it may only adjust within bounds and must cite signatures from the packet (schemas/verdict.schema.json). Step 4 (AI judge) is optional:
  evidence packets and `schemas/verdict.schema.json` are ready for it.
- Cost per lookup: compare settings offline with `scripts/replay_grid.py TRUTH FILES... --grid JSON` (replays from
  the cache, no API calls); confirm a winner with one live `--no-cache` run. Reports carry `api_calls_by_phase`.
- Validation: `validation/known_links.local.toml` (gitignored, owner ground truth). Cooker
  (8deJ9xeUvXSJwicYptA9mHsU2rN2pDx37KWzkDkEXhU6) has 24 confirmed side wallets; all found, likely band 20/20.
  Saved lookups: `out_cooker20.json`, `out_fomo4.json`, `out5.json`, `out_west1.json` (West, JDd3…CJPN: owner
  confirmed ranks 1-5, no non-links yet). After a scoring change run
  `.venv/bin/utr validate validation/known_links.local.toml out_cooker20.json out_fomo4.json out5.json out_west1.json` (offline).
  Owner labels: `utr label FILES` (local page, 127.0.0.1:8766) -> `validation/labels.local.json` (gitignored), merged
  by `utr validate`, which ends with precision by band: the baseline the AI judge must beat.
  Known identities (Helius batch-identity, `identity.py`): every lookup checks candidates; companies/protocol
  accounts are left out of scoring; people and flagged deployers stay (names on local pages only).
  `utr identify FILES` backfills saved lookups. Solscan account labels need a higher Solscan plan (401 today).
  Labels so far (2026-12-01): 95 (West 58, Cooker 37). They drove two scoring changes (README "Scoring from owner
  labels"): funding both ways +30 (69/69 linked), no shared-destination bonus inside the cluster. Now: strong
  96/96, possible 16/20.
- Admin bot (2026-12-02): `admin_bot.py`, TELEGRAM_ADMIN_BOT_TOKEN (separate bot); signups, first sign-ins, failed
  lookups, picks ready; /stats /waitlist /today. Invite/Remove buttons on signups; invites go out via the alerts bot
  to signups who connected it (`start=wl_<ref>`, one-tap `/#code=` sign-in). README "Invites approved in the admin bot".
- Marketing build (2026-12-02), from docs/marketing/ (hand-over: launch-plan.md s2, pricing.md s2, x-autopilot.md),
  built in order with an owner check-in after each: 1 waitlist+referrals DONE (README "Waitlist and referrals");
  2 public KOL reports + 3 share cards: both RETIRED 2026-12-03, replaced by "Every report is public" (below); 4 site-wide lookup cap + request-a-scan SKIPPED
  (owner, 2026-12-02: will pay more API costs for more users), 5 cluster cap SKIPPED (keep current); 6 admin funnel DONE + API usage
  (`meter.py`, README "Funnel and API usage"); 7 scheduled refreshes + first-seen dates DONE (in-app
  nightly 03:00 UTC, README "Scheduled refreshes");
  8 X drafts to Telegram DONE (`xdrafts.py`, README "X post drafts"; template by default, model opt-in via
  UTR_X_MODEL; nothing posted to X by the app). Payments: see "Crypto payments" below.
- Build log (2026-12-02): `buildlog.py` sends one post a day (15:00 UTC) from `undertherug/buildlog/posts.md` with its
  image to the admin bot, to post on X by hand; /buildlog or /admin "Send next now". **After any notable
  user-facing change, append a new post + image to the queue** (images: `docs/marketing/build-log/src/make.py`).
- Daily jabs (2026-12-04, `jabs.py`, `undertherug/jabs/posts.md`; README "Daily jabs"): one trolly X draft a day to
  the admin bot at 21:00 UTC (`UTR_JAB_HOUR`), posted by hand; jabs the practice (bundles, side wallets, exit
  liquidity), never a person. 22 seed jabs (owner approved). Same machinery as the build log (`_queue_*` in app.py),
  /jab in the bot, "Daily jab" panel on /admin. Model later: once the queue is empty, UTR_JAB_MODEL +
  ANTHROPIC_API_KEY write one (checker-gated); no news source yet for current-events jokes. DEPLOYED 07:32 UTC
  (app.py, admin_bot.py, pages.py, xdrafts.py, static/app.js, jabs.py, jabs/posts.md; restart; backup
  /tmp/jabs-before-20261204-0732). Same deploy: /admin X drafts list only shows open drafts (posted/skipped cleared,
  failed ones get Dismiss; `XDraftStore.open_rows`). To check: jab #1 arrived in the admin bot right after the restart.
- Results copy/export (2026-12-02): Copy all, Export to Excel (in-browser `xlsx()` writer in `app.js`), copy icon per
  address; README "Copy and export".
- Admin dashboard (2026-12-02): `/admin` (admins only, 404 for others): activity tiles, lookups per day, lookup
  feed, testers list; create testers (code shown once, sha256 stored in the usage DB `tester` table), edit name and
  daily limit, pause, new code. File testers get override rows; admins are file-only. README "Admin dashboard".
- Private wallet names (2026-12-01): testers name non-KOL wallets on results pages (`POST /api/wallet/name`,
  `Usage.wallet_name`); shown only to them (results, home, search, their clusters).
- Leaderboard (2026-12-01): `/leaderboard` in the beta app, CabalSpy leaderboard API, cached per period (README).
- Saved clusters + alerts (2026-12-01): `watch.py` (WatchStore sqlite, Helius webhook -> `/hooks/helius`, Telegram
  bot), "Watch cluster" on results, `/alerts` page (create clusters, add/remove KOLs: a cluster can hold up to 10
  KOLs), auto-add of new wallets any of its KOLs funds (per-cluster checkbox), memecoins-only filter (launchpad
  address endings, else Solscan age/market cap), a minimum trade size, and opt-in sell alerts per cluster;
  alerts are pushed instantly (Server-Sent Events, /api/alerts/stream) to every signed-in page: toasts + a pop
  sound (per-cluster Sound toggle).
  Alerts page (revamped 2026-12-01): cluster cards with essentials + a collapsed Advanced (switches, stepper, pills);
  alerts paged 20 at a time (`/api/alerts?page=N`), kept 14 days / newest 200 per cluster (`WatchStore.prune`).
  Server setup: deploy/DEPLOY.md section 8. Next: the Silent movers board from the trade stream.
- AI judge: TABLED by the owner (2026-12-01), shown on the site as "Coming soon" (landing + results note).
  Agreed shape if resumed: possible band only (strong is already 96/96), verdicts cached per evidence-packet hash
  (refreshes re-judge only changed wallets), runs in the background after the scan (results page never waits),
  one band up/down max, must cite packet signatures (schemas/verdict.schema.json). First an offline eval on West +
  Cooker vs owner labels comparing Haiku 5.5 / Sonnet 5.5 / Opus 5.5 (~$2-3); ship only if it beats the scoring,
  on the cheapest model that matches. Needs: ~27 more possible-band labels, the optional `anthropic` SDK,
  ANTHROPIC_API_KEY. Never send the owner's own lookups (out_fomo4, out5) to the model API.

- One row per trader (2026-12-02): wallets with the same X handle (case-insensitive) are grouped in search (trader view
  dialog, `/api/trader`), home cards, leaderboard (totals) and the alerts pickers; UI only, each wallet keeps its own
  report. README "One row per trader". Build log #9 queued. Deployed 2026-12-02.
- Entry market cap on alerts (2026-12-02): buy/sell alerts show the market cap the wallets traded at (SOL-weighted,
  from each trade's SOL / token amounts x SOL USD x supply) next to the current one; per-wallet on the Alerts page.
  `trade.tokens` + `alert.mcaps` columns (auto-migrated), README "Market cap at the trade". Build log #10 queued.
  Deployed 2026-12-02; to check: the first live alert's figures against DexScreener.
- Home page sort + paging (2026-12-02): KOL cards most strong links first, pills Strong links / PnL (CabalSpy 30d,
  via the leaderboard cache) / A-Z; 24 cards and 20 saved wallets a page from `/api/home/kols` and `/api/home/saved`;
  traders grouped server-side, never split; Remove (with Undo) on each saved wallet. README "Home page: sorted and paged KOL cards". Build log #11 queued.
  Deployed 2026-12-02.
- Plans (owner, 2026-12-02; docs/marketing/pricing.md): Rookie (free), Detective $15/month, Chief $45/month;
  founding testers Detective free 3 months, then $9 locked. Payments built 2026-12-02 (below), not deployed.
  Rookie made generous (2026-12-02): 1 lookup/day, unlimited opening of scanned reports, 2 clusters + Telegram buy
  alerts, export, private names; NO site-wide cap on free cold lookups (owner declined it twice). `plans.py`
  enforces lookups/day + clusters per plan (Rookie 1/2, Detective 2/5, Chief 10/20); plan set on /admin or
  `plan =` in beta.local.toml, default Rookie. Landing has a Plans section ("after the beta"). Cost per user and
  break-even redone in pricing.md s3 (~35 Detective at 100 free users). README "Plans". Build log #12 queued.
  Deployed 2026-12-02. Owner went straight to live (open sign-up below).
- Open sign-up (2026-12-02, `signup.py`; README "Open sign-up"): owner chose Telegram AND email codes, waitlist
  removed from the landing page (existing entries stay invitable on /admin), 3 new accounts per IP per UTC day +
  200/day site-wide (`UTR_SIGNUPS_PER_DAY`). Telegram = one-time `start=su_<id>` link on the alerts bot, page polls
  for the cookie; email = 6-digit code over SMTP (`UTR_SMTP_*`, `UTR_MAIL_FROM`). New accounts are Rookie rows in the
  `tester` table (`source` telegram/email). Invite-code box removed from the landing page (owner); admins sign in
  with Telegram; `/#code=` links still work. Funnel "Sign-ups" column + admin bot message per
  sign-up. Tests: `tests/test_signup.py`. DEPLOYED 2026-12-02 (log: "sign-up: Telegram, email codes"). Email via
  Resend SMTP (owner's pick; free tier 100 mails/day): undertherug.io verified in Resend (DKIM, SPF; DMARC p=none
  recommended), key in /etc/undertherug.env (UTR_MAIL_FROM must stay double-quoted: bash sources that file).
  To check: one real email + one Telegram sign-up on the live site.
  Bot flow: the page closes its t.me tab once signed in; the bot says "go back to your UnderTheRug page" (the
  "Open UnderTheRug" button was removed 2026-12-03, owner: it opened the site inside Telegram; deployed 01:54 UTC). Telegram Login (one tab, oauth.telegram.org, signature checked in signup.py) was built
  2026-12-03, LIVE: owner ran BotFather /setdomain, UTR_TG_LOGIN=1 set on the server (Telegram accepts the domain).
  Owner confirmed it works (2026-12-03).
  Build log #13 queued. Not done: telling people still on the waitlist they can sign up (owner's call).
- Speed fix (2026-12-02, deployed): report counts memoized per wallet by version stamp (`report_info`,
  `saved_version`); /admin 3-6 s -> 0.11 s, leaderboard -> 0.13 s, no more site-wide stalls (README "Speed").
  Restart fix (deployed 2026-12-02 14:39 UTC): the memo is saved in the usage DB (kv `rinfo:<address>`), so
  deploys no longer stall pages for ~5 min (19 s loads before); old entries re-read in a background thread.
  Live: 61/61 saved ~45 s after that restart, pages ~0.6 s throughout. Upgrade nav button (was "Plan") deployed 14:32.
- Crypto payments (2026-12-02, LIVE since 14:53 UTC: UTR_PAY_WALLET set to the owner's payments-only wallet 27wq…9po1; env backup /etc/undertherug.env.before-payments; to check: the owner's first real $15 test payment; `payments.py`, `/plan`; README "Crypto payments"): owner chose direct
  on-chain Solana Pay to their own wallet (UTR_PAY_WALLET), USDC + SOL, prepay 1/3/12 months at 0/10/20% off,
  founding testers as an admin switch (Detective 90 days once; the $9/month founding price was dropped 2026-12-03). Orders get a unique amount + a
  reference key; a background scan of the wallet (Helius RPC) credits by reference or exact amount, once per
  signature; `tester.plan_until` ends a paid plan (back to Rookie / file plan). Short/late/unmatched go to the
  admin bot and a Credit button on /admin. QR code on each order (own encoder in app.js, checked with Chrome's
  BarcodeDetector); receipts by email (sign-up mailer) and Telegram (alerts bot) for every paid/credited order. Wallet popup (Wallet
  Standard, server-built unsigned tx, POST /api/pay/order/tx) + round prices for popup/QR (odd cents only by hand);
  scan reads v1 transactions. Popup DEPLOYED 2026-12-02 15:05 UTC; first real payment OK (owner, Phantom, 15 USDC,
  Detective 1 month). Apple-touch icon redrawn (was art in one corner on transparent: white box in Phantom), 15:13. Tests: `tests/test_payments.py` (fake chain); local demo
  `scripts/pay_preview.py` (simulated wallet). Deployed by code-only rsync (usage DB backup on the server at
  /tmp/beta_usage.before-payments.sqlite; tester gained plan_until + founding). To switch on: DEPLOY.md s10 (owner
  makes a payments-only wallet, UTR_PAY_WALLET in /etc/undertherug.env, restart, one real $15 test payment).
  Build log #14 ("Pay with crypto") is queued: hold it until payments are on. Pre-existing:
  `tests/test_prices.py::test_failure_falls_back` fails when CMC_API_KEY is in the shell env.
- Default avatar (2026-12-03): every wallet without a picture (non-KOLs, KOLs CabalSpy has none for) shows the owner's
  default avatar, `static/brand/default-avatar.svg` (in `STATIC_FILES`; URL on `body[data-avatar]` with `asset_v`),
  from the one `avatar()` helper in app.js; CabalSpy pictures unchanged. README "Default profile picture". DEPLOYED
  2026-12-03 02:05 UTC (code-only rsync; live page, svg and app.js checked). Build log post not queued.
- Launch prices + /plan redesign (2026-12-03, DEPLOYED 02:33 UTC, code-only rsync, code backup /tmp/undertherug.before-launch-prices; README "Launch prices and the plan page redesign"): Detective
  $4.99, Chief $14.99 (struck $15 / $45, "Launch price" tag, prepay -10/-20% kept); prices in cents in `plans.py`
  (`cents_month`, `was_cents`). Plan page: purple gradient plan name, labelled Billing toggle with green discount
  pills, USDC blue / SOL gradient coin toggle, SOL prices with asterisk + footnote (`sol_usd` in the offer). Founding
  testers: no special price any more (owner): 90 free Detective days, then list price. Build log #15 queued; #14's
  image still shows old prices.
- Every report is public (2026-12-03, DEPLOYED 03:15 UTC: Pillow 13 installed in the server venv, code-only rsync, backups
  /tmp/undertherug.before-public-20261203-0314 + /tmp/beta_usage.before-public-20261203-0314.sqlite; live checked: Scharo
  page + card, redirects, 43 cards drawn at ~0.26 s each. Cooker MADE PUBLIC 2026-12-07 (owner): his main + 24 confirmed
  side wallets taken out of the server's public_exclude.local.txt (192 -> 167; backup
  /tmp/public_exclude.before-cooker-20261207-0059.txt; his not_linked/unsure stay private). West still excluded.
  README "Every report is public"; owner approved approach + cost):
  `/w/<address>` opens for everyone, signed out too (every saved report, KOL or not, owner's call); signed out it's the
  public_view page with sign-up prompts on Watch/Refresh, no lookup details; wallets in the owner's private files look
  "not scanned yet". Share cards drawn on the server with **Pillow** (`sharecard.py`; the one non-stdlib package, extra
  `cards`; ~0.1 s/card on the Mac, ~200 KB, no API calls, no date on the card), at the end of each lookup/refresh and
  a minute after start-up; redrawn only when what the card shows changes (`card_key`). Today's three RETIRED (`/r/...`
  and `/reports` redirect); one random daily **X pick** stays for the admin (nightly refresh, then draft + card to the
  admin bot; /admin "Today's X pick"). Build log #16 queued. Preview: `scripts/public_preview.py`.
  Signed-out reports also have a sign-up banner on top. Then (DEPLOYED 03:34 UTC, code backup
  /tmp/undertherug.before-kols-20261203-0333; live: 57 traders, 3 pages): public `/kols` page (every KOL with
  a report, private wallets left out), a glowing KOLs pill top right on the landing + public pages, and one
  "Sign up / Sign in" button instead of two (README "KOLs page and one sign-in button"); build log #17 queued. To check: one /w/ link pasted in X/Telegram/Discord shows its card.
  (`.claude/launch.json` has no entry for the preview: adding one was refused by the permission check here.)
- Case File facelift (2026-12-03, DEPLOYED 09:30 UTC: code-only rsync, code backup /tmp/undertherug.before-casefile-20261203-0929; live checked: /kols, a /w/ board, new share card; README "Case File: the site facelift"): owner picked direction A (detective
  case files) from three mockups in docs/design/facelift/. Warm black + bone paper + stamp purple + sand + red pen; the
  wallet map is an investigation board (`WalletMap` in app.js: cork, polaroid, pins, yarn, sticky notes, index cards,
  other known traders' polaroids via `map.kav`, sparks, torch; reduced motion = static). Share cards redrawn
  (`sharecard.VERSION = 2`, redrawn live). 
  Owner's rules for this look (memory too): no pill tags, no decorative dots, stamps for status labels, board pins
  static (laid out once, no overlap), no white circles on any map (square notes), paperclips not tacks. Wallet list on
  reports = paper evidence slips (`.dossier`).
  Build log #18 (rebrand) and #19 (every KOL report free + public) queued; images use `page_cf` in make.py, no number.
  Alerts page restyle (paper case folders, dispatch slips, no dots; FILE-tag glitch fixed; phone app bar scrolls)
  DEPLOYED 09:45 UTC as app.css ONLY (backup /tmp/app.css.before-alerts-20261203-0945): the checkout also holds the
  CabalSpy session's unapproved app.py/kols.py/cli.py edits, so no full rsync was done. Preview: scripts/alerts_preview.py.
  Stamps for "Launch price" and prepay discounts on /plan + landing: DEPLOYED 09:50 UTC (app.css only, backup
  /tmp/app.css.before-stamps-20261203-0950). New X header: design/brand/png/x-banner-case-file.png (tools/x-banner-case-file.py). Sparse banner board (2026-12-04, owner: old one cluttered): 10 hand-placed wallet notes, E1 card,
  sticky, stamp (`board_svg(spots=, extras=, pad=, centre=)`; defaults unchanged, og card + build-log #18 byte-identical). Not uploaded to X yet.
  New default og card (Case File look): tools/og-card-case-file.py -> static/brand/og-card.png, URL now ?v=2. DEPLOYED 11:11 UTC
  (pages.py + png, restart; backup /tmp/og-before-20261203-1111).
  Board square notes + round pushpins, paperclips (not tacks), sharecard v4, og-card ?v=4, build-log-18 image: DEPLOYED
  11:45 UTC (app.js, app.css, pages.py, sharecard.py, og-card.png, build-log-18.png; restart; backup /tmp/notes-before-20261203-1145).
  Share cards without overlaps (sharecard VERSION 5, `_spread`), no clips on KOL cards, landing card clip top right:
  DEPLOYED 11:57 UTC (app.css + sharecard.py; restart; backup /tmp/cards-before-20261203-1157).
  Marketing images now share `design/brand/tools/board_svg.py` (matches the live map): X banner, og card (?v=5) and
  build-log #18 image DEPLOYED 12:04 UTC (backup /tmp/og5-before-20261203-1204). Build-log public numbers: queue #18 =
  #5, #19 = #6 on X; next new post is public #7 (the `>` text carries the public number; posts.md header explains).
  Fix: board polaroid shows the trader's name + short address again (a comment had swallowed the map's name/addr
  options): DEPLOYED 12:18 UTC (app.js; backup /tmp/app.js.before-name-20261203-1218).
  Long names shrink then "…" on board polaroids (`fitText`) and share cards (VERSION 6): DEPLOYED 12:25 UTC
  (app.js + sharecard.py; restart; backup /tmp/names-before-20261203-1225).
  No ring labels on the board; unnamed wallets captioned with their short address + "SUBJECT": DEPLOYED 12:53 UTC
  (app.js + app.css; backup /tmp/caption-before-20261203-1253).
  No paperclip on the live lookup's legend: DEPLOYED (app.css only; backup /tmp/app.css.before-liveclip-*).
- CabalSpy off the lookup path (2026-12-03, DEPLOYED 09:45 UTC: only kols.py copied, backup
  /tmp/undertherug.before-nocabal-20261203-0945; app.py/cli.py changes are comments only, not shipped): `kols.match_wallet` (runs before every queued scan:
  lookups, Refresh, nightly) called CabalSpy `/v1/wallets/lookup` for every wallet not on kols/; now it reads kols/
  only, never the API. Owner kept the leaderboard + home PnL sort fetches (cached 3-12 h) and `utr kols sync`.
  Test: `test_lookups_and_refreshes_make_no_cabalspy_calls`. README "CabalSpy credits". Server usage DB per-kind counts not read
  (that ssh read was refused by the permission check). To check: /admin "API usage" CabalSpy column should drop to
  leaderboard fetches only (a few a day).
- Pools and friends (2026-12-04, scoring; DEPLOYED 2026-12-04, 8 files copied, backup /tmp/scoring-before-20261204-0035; README "Pools and friends are not side wallets"): owner
  reported PancakeSwap accounts as candidates (4M21…bDVZ) and a friend ranked STRONG (7zyo…y8Da: FUCK…uAgt, 85).
  Fixes: off-curve (program-derived) addresses never scored (`addresses.is_on_curve`; 0/114 confirmed links
  off-curve); liquidity tx types are not transfers (`filters.LIQUIDITY_TYPES`); PancakeSwap CLMM in hubs.toml; one
  exchange each way in different assets = one-way; thin co-trading (3 tokens, no same slot) capped at 15; strong
  needs trading evidence or an owner-specific money pattern (`strong_needs_trading`, `held_below_strong`).
  Validate: strong 96/96 before and after, possible 16/20 (friend now possible 48), pools + West 9akR gone. Saved
  lookups out_4m21.json, out_7zyo.json; both cases in known_links.local.toml. Deploy: code-only rsync of score.py,
  config.py, addresses.py, filters.py, context.py (cache fix: co-trading's partial histories were
  cached as whole ones), data/hubs.toml (DEPLOY.md s7, /tmp backup), owner's OK first; server reports
  re-score on read, so no re-lookups needed. AI judge eval: `scripts/judge_eval.py build|run` (19 possible-band
  wallets: 15 linked, 4 not; est. ~$1.10 for Haiku+Sonnet+Opus 5.5); NOT run: no `anthropic` SDK in .venv and no
  ANTHROPIC_API_KEY in the shell. Only 4 negatives: too few to prove the judge beats the scoring.
  Live re-score of the 66 server reports: strong -> possible 18 (16 held by the guard, all exactly 60 = one-way
  funding + repeated transfers both ways, mostly emptied, no trading; 2 swap-like), possible -> weak 6, 38 possible
  off-curve accounts gone. Open question for the owner: count 3+ transfers each way as owner-like money (would
  free most of those 16). Build log queue #20 = public #7 "fewer false links" queued (image build-log-20.png);
  owner: no public mention of the AI judge until the API key is ready.
  Slow site after the Scharo lookup (01:11-01:15 UTC): the 3.7 MB report (570 candidates) saved, then pages and
  share cards re-scored it while the webhook kept posting; requests timed out (BrokenPipe in the log). Lookup itself
  finished fine. is_on_curve was ~0.3 ms/address on every re-score: now lru_cached and one exponentiation
  (DEPLOYED 01:17 UTC, backup /tmp/addresses.py.before-cache-20261204); pages 0.02-0.1 s after.
  Owner reviewed the 16 held wallets (validation/held16.local.md; 15 verdicts in labels.local.json, reports copied
  to validation/server_reports/): 12 linked, 1 not (Letterbomb HcoM, old deposit/withdrawal address), 2 unsure;
  #7 (Scharo 89Hb) is a Helius-named person ("alxcooks"), so the page lists it apart. Owner turned ON
  `strong_repeat_min_transfers` = 4 (money back and forth 4+ times in all counts as an owner pattern; one exchange
  never does). Validate over all 18 files: strong 108/109 (the miss: Letterbomb HcoM), possible 16/20; off it was
  96/96 and 28/33. DEPLOYED 01:40 UTC (config.py + score.py, backup /tmp/repeat-rule-before-20261204-0140); live:
  0 of the 16 still held. Validate command now: add `validation/server_reports/*.json` to the file list.
- Growth plan (2026-12-04, `docs/marketing/growth-plan.md`): <50 sign-ups; owner gives 1-2 h/day, up to ~$200/month
  extra (Helius credits first), stays anonymous; outreach = DMs to CT/KOLs, affiliates, integrations (not TG group
  owners). AGREED: order G1 sign-up source (`?src=`) + public report view counts (referral links skipped for now, owner;
  they move to G6), G2 search basics
  (server-rendered title/h1, sitemap, robots), G3 share buttons + /w/ link in alerts, G4 admin-bot reply helper for
  "tag us with a wallet" on X (owner said yes to lookups for any wallet), then G5 paid hooks, G6 affiliates, G7 DM kit.
  OPEN before G5/G6/G7: paid gate for sell + new-wallet alerts, KOL removal policy, affiliate terms, 30-day targets.
  Each G task is its own session. G1 DEPLOYED 2026-12-04 11:48 UTC (5 files copied, restart; backups
  /tmp/undertherug.before-g1-20261204-1148 + /tmp/beta_usage.before-g1-20261204-1148.sqlite; live: utr_src cookie set,
  1 test view counted for a browser UA (4sAU…m5nU, my check), curl UA not counted, tester.src migrated). (README "Sign-up sources and public report
  views"): `?src=` -> `utr_src` cookie (first tag wins) -> `tester.src` on sign-up (all 3 flows); signed-out /w/ views in
  `public_view` (day-salted IP HMAC, bots/HEAD left out, never report_view); /admin public views panel, sign-ups by
  source, "Telegram linked" funnel step. To check: the /admin panels render (not seen in a browser yet).
- G2 search basics (2026-12-05, DEPLOYED 02:10 UTC, backup /tmp/g2-before-20261205-0210; live checked; README "Search basics: titles, sitemap, robots.txt"): signed-out
  /w/ and /kols get title, one h1, meta description and a canonical (no ?src=) in the plain HTML (`pages.seo_head`;
  app.js keeps the server title for guests); `/sitemap.xml` (landing, /kols, every public /w/ with lastmod; never a
  `_excluded()` wallet; `BetaApp.sitemap_xml`, 10 min memo) and `/robots.txt` (disallows /api/ /admin /alerts /plan
  /hooks/). Signed-in pages unchanged. `noindex.local.txt` (server: /opt/undertherug/, holds FUCK…uAgt): public +
  trackable but no sitemap entry + robots noindex (deployed 02:14 UTC). Reports with 0 strong links are left out of the
  sitemap too (still public; deployed 03:11 UTC). NEXT (owner): Google Search Console, submit the sitemap (README steps). G3 next.
- Roadmap, Sherlock (Chief only, coming soon; pricing.md "Sherlock"): AI alerts for unusual activity by watched
  traders. Scripts flag breaks from each KOL's baseline; the model only ranks and explains them, citing transactions.
  Never "insider" or "calls". Replay-test on past trades before shipping. After Silent movers.
- Deploy 2026-12-02 (13:10 UTC, code-only rsync, DEPLOY.md s7) shipped everything above that was waiting: share cards,
  per-KOL links, funnel/API usage, nightly refreshes, X drafts, year scan, build-log queue, one row per trader, entry
  market cap, home paging, plans, open sign-up. Open items: crypto payments live (first real test payment to check). To check: six Cendol possibles that score exactly 30
  from one-way funding alone (ERxL, CSxd, 5STk, HRjf, 51VV, ATyU); if noise, tighten old one-way funding scoring.

## How to run
- Tests: `.venv/bin/pytest -q` (offline; ~100 tests).
- Live lookups: `.venv/bin/utr links <ADDRESS> --config config.local.toml [--json] [--refresh]`;
  `utr score --from FILE` re-scores a saved lookup with no API calls. Keys come only from env vars
  (HELIUS_API_KEY, SOLSCAN_API_KEY, CMC_API_KEY), never files or chat. A shell that started before a key was
  added won't see it: use `zsh -ic '...'`.
- Never run fixture/test data against the real `.utr_cache.sqlite` (it pollutes it): pass no cache, or a temp one.

## Rules
- Scripts establish facts; AI only interprets evidence packets (`schemas/`). Never let model output create a link.
- Every edge must carry a signature. Wording: "strongly linked on-chain", never "same person".
- Tests must run offline: use `FixtureSource` + `tests/scenario.py`; extend the scenario for new signals
  (plant true links AND negative controls).
- Keep runtime stdlib-only unless there is a clear reason. (Exception: Pillow, optional, only for share cards in
  `sharecard.py`; everything works without it.)
- Treat the owner's wallets and validation data as private; never send them anywhere but the data APIs.

## Sessions (owner's rules, 2026-12-02)
One session per task, so each stays short and nothing important lives only in a chat.
- **New task, new session.** A new feature, an unrelated bug, or a new area (marketing, deploy, scoring research) gets
  its own session. When the owner asks for one mid-session, offer it as a new session at once (the "New session /
  Do it here" card) with a ready brief. Quick follow-ups on work just done (a bug in today's feature, a copy tweak)
  stay in the current session.
- **Hand off before the context limit.** Once a session has been summarized once ("continued from a previous
  conversation"), or has finished about three features, finish the current step, then hand off: write what's
  left into this file (or the shared notes folder), and move the remaining work to a fresh session
  (hand off, or a proposed session card). Don't start a new feature in a summarized session.
- **Every session ends written down.** Before wrapping up a feature, update "Where things stand" here and the
  README section for it, including anything not done yet (deploy steps, items to check). A new session must
  be able to start from this file plus a one-line brief.
- **Where new sessions start:** from the main session, "UnderTheRug Side Wallet Finder". The app nests every
  session started from a nested one under that main session anyway, but it reports back to whoever started it,
  so a nested session that is done hands off to the main one (open items in this file), not to a new
  side session of its own.
- **Briefs are short and specific:** the task, the files or area, what "done" looks like, and anything the owner
  decided that isn't in this file yet.
