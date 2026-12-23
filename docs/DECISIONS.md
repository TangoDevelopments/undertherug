# Decisions and preferences

What the owner decided and how they like things done, collected on 2026-12-23 from the past chats, so nobody proposes a
rejected idea again. This repo is public: decisions about money, identity or people are in `private/CONTEXT.md`.
"Proposed" = suggested by Claude, never answered. Add new entries with a date and a reason.

## Decided, or turned down
**Product**
- The name is settled: UnderTheRug / undertherug.io (KOLmode was dropped, too close to KOLscan). 2026-11-30
- Hosting is GCP (over Hetzner, and over running fully on Cloudflare), Iowa for price; resize the VM if needed. 2026-11-30
- No cheap first pass for lookups: slow is fine as long as people can watch the search happen. 2026-11-30
- Never bulk-scan CabalSpy's 4,000+ wallets: too costly. Searching their names without a lookup is fine. 2026-11-30
- No on-chain index of our own for now: periodic scans instead. StalkChain was looked at and not used (paid, and its
  links carry no signatures). 2026-11-30
- Silent movers (profit including side wallets) is postponed for cost; CabalSpy's leaderboard stands in on purpose. 2026-12-01
- The landing teaser is meant to be recognisable to insiders. Don't anonymise it further. 2026-12-01
- Copytrading was part of the owner's early vision. Claude advised against it (custody, keys, legal). Not decided. 2026-12-01
- Sign-in is Telegram and email. Claude advised against wallet sign-in (it ties a wallet to a person); X sign-in maybe
  later. Proposed. 2026-12-02
- Payments are crypto only, straight to the owner's wallet. No founding-tester price any more. 2026-12-03
- Hand-check numbers (strong 96/96 and so on) may be used in public posts. 2026-12-02

**Runner board and Sherlock**
- CabalSpy's live feed: dropped as too expensive (~60k credits/month for hot tokens only, 13-25k/day for all KOL trades). 2026-12-11
- Bigger server: deferred. The overload guard came first; one Python process uses about one core anyway. 2026-12-10
- A "confirmed" second stage 15 minutes after a token hits 80+: on hold until there is more data. 2026-12-11
- Leads close on volume loss, not after a fixed 6 hours. A lead that hits 2x stays open until its normal close. 2026-12-14
- Users never see scores, grades or "80+", and stamps only appear on closed leads. Rejected stamp sets: Open lead /
  Going cold / Cold case / Case closed, and Live / Bleeding / Faded. 2026-12-14
- Tokens over $1M get a handicap, not a ban. 2026-12-14
- AI features are to be sunset for cost, "for now at least". 2026-12-14. Not carried out: see OPEN-ITEMS.

**Marketing**
- In win posts the KOL stays anonymous, even when their report is public. 2026-12-07
- The jab posts mock the practice, never a person. 2026-12-04

## How the owner likes to work
- Short answers in plain words. Options and a recommendation before a big or costly change.
- Claude runs the commands. When the owner must run one: the exact command, and whether it goes in the Mac/WSL terminal
  or the server's SSH session. Files and configs ready to paste whole.
- A yes to a change is not a yes to deploy. Ask "deploy?" separately, every time.
- No full live lookup just to verify something small. Put a hard spending cap on any test of a paid API.
- No labelling sessions. Bring only the doubtful wallets, as a short list with full Solscan links, for a yes or no.
  They want to see affected wallets before a scoring rule changes.
- The owner checks side wallets by filtering Solscan transfers to $1k+ and then looking for matching memecoin buys at
  the same time, so labels can miss links made only of small transfers.
- Admin work should be doable from a phone (approve in the Telegram admin bot).

## Site design
- Show the few things that matter and put the rest under Advanced. "Clutter" is the most repeated correction.
- Not "vibecodey": no pill tags, no decorative dots, stamps for status. Images and motion give the site its life.
- Unless Case File says otherwise: one purple main action per page, never hidden or small; other actions in another colour.
- No browser dialogs; use in-app popups. Switches rather than checkboxes, edit in place with a pencil, open number
  fields rather than fixed presets.
- A button does exactly what it says, or it goes.
- An empty page still needs something worth looking at.
- Names before addresses: "Cooker (8deJ…XhU6)".
- Alerts are instant: never swap the push stream for polling ("10 seconds is way too slow for trading").
- Emojis are welcome in Telegram messages, not in the site UI.
- After a feature ships, check that the landing page and other copy are still true.
- Board: pins static, no overlaps, paperclips never over text and not on the KOL cards, no white circles.
- The look is Case File (README "Case File"). `design/brand-brief.md` and the README "Frontend" section describe the old
  dark purple look: use them for file structure only. `design/brand/README.md` is the old palette too.
- Horns: on the mark and the default avatar (owner's choice), and on the board's subject in marketing images.
- Logo: the owner chose the folded rug with the devil profile; bump, lift, lookup dots, monogram u and four other devils
  were turned down.

## X posts and images
- Build log: after every notable user-facing change, append a post and an image to the queue (`undertherug/buildlog/posts.md`,
  `docs/marketing/build-log/src/make.py`, `page_cf` layout). At most 280 characters, passes the X checker, placeholder
  traders only, no internal-only changes. The image never shows "Build log #N"; the public number differs from the
  queue number (see the header of posts.md).
- A bigger release gets its own marketing post with an animation instead of a build log.
- Win posts (made when asked, `docs/marketing/posts/`): ticker name and the token's real image, wallets anonymised, entry
  and peak taken from the alert row and price candles, "peaked" if it has since fallen, `?src=x` on links, no contract
  address. The message is conviction over noise.
- One post, not a thread, unless asked. Teasing beats explaining. Boards in images stay sparse (about 10 notes).
