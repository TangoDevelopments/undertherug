# Open items

Everything unfinished as of 2026-12-23. Delete a line when it's done, add new ones with a date.
Background for most of them is in `private/HISTORY.md` and the README section named.

## Soon
- **Daily jabs end on 2026-12-25** (19 of 22 sent by 12-22). Add more to `undertherug/jabs/posts.md` and copy it to the
  server, or set `UTR_JAB_MODEL` there (the key is already on the server; but see the AI sunset below).
- **Build-log queue is empty** since 2026-12-11 (24 of 24 sent). The next notable change needs a post; the public number
  after #11 is #12.
- **Alert sound** `static/sounds/pop.mp3`: no licence on record. Check it or replace it.

## Waiting for the owner's decision
- **AI sunset** (said 2026-12-14): the judge is still on. It costs 1-4 cents a day now (~$1.60 for all ~1,800 verdicts so
  far). Keep it, or switch it off (unset `UTR_JUDGE_MODEL`)? Then: what happens to wallets it moved, and the page text.
- **Brok miss** (12-16, `private/notes/brok-miss-2026-12-16.md`): Sherlock saw a ~150x run only at ~$896k, because the
  $150k 5-minute volume bar hides small tokens, KOL reads start only after the bar, and tokens over $1M get no market
  cap points (best score 64.6). Proposed: log tokens under $1M with 5 m volume >= $40k and >= 15% of market cap that
  pass the wash checks, for 1-2 weeks, then decide on a bar relative to size.
- **Copycat leads**: 2 of the first 25 were same-name copies. Jupiter's `audit.devMints` separates them (18,227 vs 1).
  Proposed as the next Sherlock fix.
- **The -10 "bot volume" penalty** hits nearly every new token. Keep it? Wait for data (proposed).
- **Tokens with 0% organic volume and top 10 holding 50%+**: drop them, or hide tokens under 15 minutes old? Never answered.
- **Second-layer lookup** (`private/notes/second-layer-lookup-research.md`): researched, not built. Rules if it is: only at 0
  strong and <= 5 possible, at most 3 quiet seeds, 300 calls, shown in a separate section, never added to the main list.
- **$500 fallback**: not built; it would almost never trigger. The scan cache would need a fix first.
- **Store mockups** in `docs/design/store/` (merch / plans and add-ons / kits): no direction picked; most prices are made up.
- **Growth ideas from 12-07, unanswered**: public /signals page with every alert including losers; delayed free Telegram channel;
  "watch the top 3 KOLs" at sign-up; live numbers on the landing page; KOL search when signed out.
- Before G5-G7 of the growth plan: paid gate for sell and new-wallet alerts, KOL removal policy, affiliate terms, 30-day targets.
- **CabalSpy's terms** for showing names and pictures publicly were never checked; they already show on /kols and /w/.
- Server health check with a down alert; free refreshes (a refresh counts as a lookup today). Both proposed only.

## To do by the owner, by hand
- Google Search Console: add undertherug.io and submit the sitemap (README "Search basics").
- DMARC record for undertherug.io (`_dmarc` TXT, `v=DMARC1; p=none;`): recommended, never confirmed.
- Upload the X banner (`design/brand/png/x-banner-case-file.png`).
- Check that mail to contact@undertherug.io arrives (no record of which service receives it), that GCP daily snapshots
  are on, and that the domain (registered at Cloudflare) renews automatically.
- Two X drafts may still wait in the admin bot (one report pick, one Sherlock 3x).

## To build or fix
- **Not deployed (2026-12-23, harmless)**: `view.py` and `pages.py` no longer crash when a font or the alert sound is missing (comment-only
  changes in `links.py`, `accounts.py`). The server has those files, so it can go with the next deploy.
- **Growth plan next step: G3** share buttons and the /w/ link in alerts (docs/marketing/growth-plan.md). The plan doesn't
  cover Sherlock as a way in yet.
- **Shadow logs: review from about 2026-12-26.** RugCheck (since 12-12), red-flag holders (12-14), bundle % (12-15) and the
  peak-score / 2x split are all filling: 1,091 / 904 / 773 rows on 12-23. Run
  `scripts/runner_strong_export.py [--listings]` on the server and compare before changing any score weight:
  `sudo python3 scripts/runner_strong_export.py --listings runners.sqlite /tmp/listings.csv` in /opt/undertherug (reads only; the
  output may name red-flag traders, so keep it private). What result would justify a weight isn't agreed yet.
  Sherlock so far: 44 leads (12-10 to 12-22), 12 peaked at 2x+, 7 at 3x+, 31 fell under half the call price.
- **Late $JIM alert** (12-08): about 8 minutes late, at ~$300k instead of ~$138k. Never investigated.
- 80+ tokens that leave the board stop being sampled, so the 2x comparison can't see what happens afterwards.
- `docs/marketing/posts/sherlock.txt` and `sherlock.py` say "for every signed-in user"; Sherlock is open to everyone since
  12-14. Fix both before posting (not known whether it was posted).
- `docs/marketing/pricing.md` still works out break-even at $15 / $45; `first-10-posts.md` #8 promises a dropped founding price;
  `launch-plan.md` and `x-autopilot.md` describe replaced plans (growth-plan.md wins).
- No /admin panel for the AI judge's spend (`JudgeStore.stats`); index.json counts and share cards use script bands only.
- Cloudflare Web Analytics is blocked by our CSP (one harmless console error): switch it off or allow it.
- Six Cendol possibles that score exactly 30 from one-way funding alone: noise?
- Three image scripts use Chrome's Mac path, and `topng.sh` is Mac-only (docs/SECOND-DEVICE.md).
- Known test failures: `test_shipped_build_log_posts_pass_the_x_checker` (#22 says "owns"), and
  `test_prices::test_failure_falls_back` when CMC_API_KEY is set in the shell.

## Never seen working in a signed-in browser
Minimum market cap field, "not a wallet" notice, AI judge notes on a results page, /admin overload-guard line and public-views
panel, a real Telegram lead alert to a user.
