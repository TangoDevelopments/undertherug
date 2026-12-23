# Working from two devices

Code goes through GitHub. Private files go straight from one computer to the other (scp over the home Wi-Fi, or USB), never GitHub. The live server depends on neither device.

## Every time you switch
1. Before leaving a device: update CLAUDE.md / OPEN-ITEMS, scan for private data, commit, push.
2. On the other one: `git pull` before anything else. Work on one device at a time.
3. If `private/`, `validation/` or a `*.local.*` file changed, copy it over too.

## Private files to carry over (all gitignored)
`private/` (notes, memory, past chats, build history), the fonts (`*.woff2`), `undertherug/static/sounds/pop.mp3`, `validation/`, `out*.json`, `reports/`, `kols/`, every `*.local.toml`, `*.local.txt` and
`*.local.md` (including `config.local.toml`, `red_flags.local.txt`), `design/mockup.html`,
`docs/design/facelift/{a-board,b-woven}.html`. Optional: `.utr_cache.sqlite` (375 MB, saves API calls).
Don't copy `.venv` (rebuild it).
From a USB stick, WSL sees Windows drives under `/mnt` (for example `/mnt/c/Users/<you>/Downloads`): copy the stick to Downloads
first, then `cp -r` into the project folder. The stick must be readable by both (exFAT).
The full chat transcripts (405 MB) are on the Mac in `~/.claude/projects/`. They contain
private wallets and possibly keys. `private/chats/` is the short, key-free version and is normally enough.

## Setting up Windows (done 2026-12-23, except the image scripts in step 8)
1. Install WSL2 with Ubuntu, and work inside it: the commands and scripts assume Mac/Linux.
2. Clone https://github.com/TangoDevelopments/undertherug into the WSL home folder, then copy the private files in.
3. `python3 -m venv .venv && .venv/bin/pip install -e '.[cards]' pytest` (Python 3.11+).
4. API keys go in `~/.bashrc`, typed in by the owner: HELIUS_API_KEY, SOLSCAN_API_KEY, CMC_API_KEY, and when needed
   CABALSPY_API_KEY and ANTHROPIC_API_KEY. Put them above the "If not running interactively" lines, or scripts won't see
   them. Where the docs say `zsh -ic '...'`, use `bash -ic '...'`.
   On the Windows device `~/.local/bin/set-api-key NAME` does this with a hidden prompt. ANTHROPIC_API_KEY is left out there
   on purpose: Claude Code may pick it up and bill API credits instead of the Max plan.
5. Make a new SSH key and add its public half to the server (server address: `private/memory/beta-deployment.md`).
   On the Windows device it is `ssh undertherug` (`~/.ssh/config`); after a PC or WSL restart, run it once by hand in
   Ubuntu and type the passphrase, then Claude can connect too.
   Add the same public key to GitHub (Settings > SSH keys) and use the SSH address, or pushing fails:
   `git remote set-url origin git@github.com:TangoDevelopments/undertherug.git`. The passphrase step above unlocks both.
6. Set the repo's git name and no-reply email as on the Mac (`git config user.name` / `user.email`), so commits stay unsigned
   by a real name.
7. Run the tests; the only failures should be the known ones in OPEN-ITEMS.
8. Three image scripts hard-code Chrome's Mac path and need the local one: `docs/marketing/build-log/src/make.py`,
   `design/brand/tools/x-banner-case-file.py`, `design/brand/tools/og-card-case-file.py`. `design/brand/tools/topng.sh` is Mac-only.
   The .html pages in docs/marketing/posts and design/brand/tools are generated: re-run the script beside them.
9. Claude's memory notes are in `private/memory/`; what matters in them is also in the docs, so they need no setup.
10. The owner prefers the Claude desktop app to the CLI on this device: Code tab, new session, Runs on > Other machines >
    Ubuntu, folder `/home/tango/undertherug`. Not "Local": that runs on Windows, without this setup.

Then ask a fresh Claude session what is live, what is open and how to deploy. Old chats may not appear in the app there; they
are searchable files in `private/chats/`.
