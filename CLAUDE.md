# UnderTheRug — notes for Claude

A Solana side-wallet finder: one address in, a ranked list of linked wallets with on-chain evidence out. Live at
https://undertherug.io. Status below is as of 2026-12-23.

## Read first
1. This file: status, rules, how to run.
2. [docs/OPEN-ITEMS.md](docs/OPEN-ITEMS.md): everything unfinished or waiting for the owner.
3. [docs/DECISIONS.md](docs/DECISIONS.md): what was decided or rejected and why, and how the owner likes things done.
4. `private/CONTEXT.md` (never in Git; if it's missing, ask the owner to copy `private/` over, see docs/SECOND-DEVICE.md).

Look up when needed: README.md (every feature, one section each; grep its headings), `private/HISTORY.md` (build and
deploy log to 2026-12-23), docs/BRIEF.md (the original brief), `private/notes/` (research), `private/chats/` (past chats).
If something isn't in the docs, grep `private/chats/` before saying it's unknown.

## Where things stand
Everything built is live; the only undeployed code is a harmless missing-file fix (OPEN-ITEMS).
- **Lookups**: funding tree, transfers, co-trading, deposit addresses, busy-wallet scans, scoring in bands (strong / possible / weak).
  Hand-checked labels: strong 108/109 right, possible 34/42.
- **AI judge** (`judge.py`): second opinion on possible links only, +/-20 points, Haiku 5.5. On; planned to be sunset.
- **Site** (`utr serve`: `app.py`, `app_pages.py`, `pages.py`, `static/`): open sign-up (Telegram, email), public reports at `/w/<address>`,
  `/kols`, leaderboard, saved clusters with instant and Telegram alerts (`watch.py`), plans Rookie free / Detective $4.99 /
  Chief $14.99 (`plans.py`), crypto payments (`payments.py`), `/admin`. Look: Case File. `utr view` is the local version.
- **Sherlock** (`runners.py`, `/runners`): finds tokens about to run from volume and KOL wallets; open to everyone, who see leads only;
  admins see the full board. RugCheck, red-flag and bundle data are logged, not scored.
- **Marketing**: admin bot (`admin_bot.py`) sends build-log posts, daily jabs and X drafts; the owner posts by hand. Plan:
  docs/marketing/growth-plan.md, G1 and G2 done, G3 next.
- **Next up**: see the "Soon" part of OPEN-ITEMS.

## Server and deploys
- GCP e2-small behind a Cloudflare Tunnel. App in /opt/undertherug, systemd unit `undertherug`, settings in
  /etc/undertherug.env (bash reads it: quote values with spaces). Address and setup: `private/memory/beta-deployment.md`.
- **Deploy only after the owner says yes to deploying.** Copy only the files you changed: diff each against the server's copy first,
  back up the old files (and any database you touch) to ~/backups on the server, copy, restart, then check for a 200, page
  times and the log. Exact commands and rollback: [deploy/DEPLOY.md](deploy/DEPLOY.md) section 7. No full rsync: it ships everybody's unfinished work.
- **Never put many KOL wallets on the Helius webhook**: ~30 events/s takes the site down.
- Don't change `_config_key` fields or the count-memo key shape lightly: both hide or re-read every saved report.
- Don't run `utr refresh` on a partial list into reports/ (it rewrites index.json), or a local `utr serve` with the bot tokens set
  (two copies polling one bot stop it answering).

## GitHub (public repo)
https://github.com/TangoDevelopments/undertherug, branch main, pushed by hand. Before each push: scan for private wallets
(validation files, public_exclude), red-flag names and keys, and show the owner the file list. Never write private context in
README, CLAUDE.md or docs/: it goes in `private/`. In public files, write other people's wallets as the first 4 characters only.
The two fonts and the alert sound are gitignored (licences); they travel with the private files. Two devices: docs/SECOND-DEVICE.md.

## How to run
- Tests: `.venv/bin/pytest -q` (offline; known failures are listed in docs/OPEN-ITEMS.md).
- Live lookups: `.venv/bin/utr links <ADDRESS> --config config.local.toml [--json] [--refresh]`;
  `utr score --from FILE` re-scores a saved lookup with no API calls. Keys come only from env vars
  (HELIUS_API_KEY, SOLSCAN_API_KEY, CMC_API_KEY), never files or chat. A shell that started before a key was
  added won't see it: use `zsh -ic '...'` (Mac) or `bash -ic '...'` (WSL).
- Never run fixture/test data against the real `.utr_cache.sqlite` (it pollutes it): pass no cache, or a temp one.

- Validate after a scoring change (offline): `.venv/bin/utr validate validation/known_links.local.toml out_cooker20.json
  out_fomo4.json out5.json out_west1.json validation/server_reports/*.json`.
- Previews: `scripts/*_preview.py`.

## Rules
- Scripts establish facts; AI only interprets evidence packets (`schemas/`). Never let model output create a link.
- Every edge must carry a signature. Wording: "strongly linked on-chain", never "same person".
- Tests must run offline: use `FixtureSource` + `tests/scenario.py`; extend the scenario for new signals
  (plant true links AND negative controls).
- Keep runtime stdlib-only unless there is a clear reason. (Exception: Pillow, optional, only for share cards in
  `sharecard.py`; everything works without it.)
- Treat the owner's wallets and validation data as private; never send them anywhere but the data APIs.
  The owner's own lookups (`out_fomo4.json`, `out5.json`) never go to a model API.

## Sessions (owner's rules, 2026-12-02)
One session per task, so each stays short and nothing important lives only in a chat.
- **New task, new session.** A new feature, an unrelated bug, or a new area (marketing, deploy, scoring research) gets
  its own session. When the owner asks for one mid-session, offer it as a new session at once (the "New session /
  Do it here" card) with a ready brief. Quick follow-ups on work just done (a bug in today's feature, a copy tweak)
  stay in the current session.
- **Hand off before the context limit.** Once a session has been summarized once ("continued from a previous
  conversation"), or has finished about three features, finish the current step, then hand off: write what's
  left into docs/OPEN-ITEMS.md (private details in `private/notes/`), and move the remaining work to a fresh session
  (hand off, or a proposed session card). Don't start a new feature in a summarized session.
- **Every session ends written down.** Before wrapping up a feature, update the README section for it, docs/OPEN-ITEMS.md
  (add what is left, delete what is done), docs/DECISIONS.md for anything the owner decided or turned down, and "Where things
  stand" here if the status changed. Keep this file short. A new session must be able to start from these plus a one-line brief.
  Hand-over notes go in `private/notes/`, not in the app's own notes folder, which stays on one device.
- **Where new sessions start:** from the main session, "UnderTheRug Side Wallet Finder". The app nests every
  session started from a nested one under that main session anyway, but it reports back to whoever started it,
  so a nested session that is done hands off to the main one (open items in docs/OPEN-ITEMS.md), not to a new
  side session of its own.
- **Briefs are short and specific:** the task, the files or area, what "done" looks like, and anything the owner
  decided that isn't in the docs yet.
