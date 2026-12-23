# UnderTheRug growth plan

Drafted 2026-12-04 with the owner. AGREED 2026-12-04: the order (P1 -> P2 -> P3 -> P4/P5) and the "tag us with a
wallet" loop. Still open: Decisions 3-6 (end of file); G5, G6 and G7 wait on them.
Builds on [launch-plan.md](launch-plan.md), [pricing.md](pricing.md), [x-autopilot.md](x-autopilot.md) and
[first-10-posts.md](first-10-posts.md); where this file differs, this file is newer.

## 1. Where we start

- Product is ahead of distribution: open sign-up (Telegram + email), every report public at `/w/<address>` with a
  share card, public `/kols`, alerts on site + Telegram, crypto payments live, plans enforced, admin funnel + API meter.
- **Under 50 sign-ups**, no paying users beyond the owner's test. The bottleneck is people finding the site.
- Owner (2026-12-04): **1-2 hours a day** for growth, **up to ~$200/month** extra on top of the ~$300 infra,
  stays anonymous. Outreach allowed: **DMs to KOLs / CT accounts, affiliate payouts, tool integrations**.
  Not chosen: pitching Telegram alpha-group owners.
- Already running: build log (15:00 UTC), daily jab (21:00 UTC), daily X pick thread draft, all posted by hand.

Gaps found while reading the code (2026-12-04):
- Report pages fill their title/h1 with JavaScript; there is no `sitemap.xml` or `robots.txt`. Search engines see
  little on `/w/` and `/kols`.
- Referrals died with the waitlist: open sign-up has no referral link, so nobody can be credited (or paid) for
  bringing someone.
- Signed-out report views are deliberately not counted (so crawlers can't trigger refreshes), so today we can't see
  how many people open public reports, or where sign-ups came from.

## 2. Goal and what we measure

**North star: weekly alert users** = accounts that watch a cluster, have Telegram linked, and got at least one
alert this week. Alerts are what bring people back and what they pay for.

Funnel (weekly, on /admin; the steps marked * need task G1):

public report views* -> sign-ups (by source*) -> opened a report / ran a lookup -> watched a cluster ->
Telegram linked* -> got an alert -> back after 7 days -> paid (Detective / Chief).

30-day targets (to 2027-01-04), to be revisited after two weeks of real numbers:

| | Now | 30 days |
|---|---|---|
| Sign-ups | <50 | 300 |
| Weekly alert users | ? | 60 |
| Paying (Detective/Chief) | 0 | 10 |
| X followers | ? | +500 |

## 3. Cost guardrails (no site-wide lookup cap, owner's call)

- A cold lookup is ~316 Helius calls, ~31k credits, **~$0.15** (KOL batch, 2026-12-02). Opening a saved report and
  share cards cost nothing.
- The extra $200/month buys ~40M credits, about **1,300 more cold lookups a month** (~40/day) on top of today's room.
- Most Rookies open reports that already exist, so the real risk is a viral moment, not steady growth.
- **Tripwires** (watch the /admin API tiles and the admin bot's daily usage):
  1. Month's credits on track to pass the plan + $200 -> first lever: refresh only viewed/watched KOLs (pricing.md s3).
  2. Still over -> propose the free-only cold-lookup cap again (declined twice; the owner decides then, not now).
  3. Spend on promos only comes out of whatever the credits leave unused.

## 4. Channels, in priority order

### P1. Make what already exists measurable and shareable (week 1, build)
Every other channel sends people to `/w/` and `/kols`; without this we can't tell what works.
- Attribution and public view counts (G1), search basics (G2), share buttons (G3). Referral links: later (owner, 2026-12-04).

### P2. X: content plus "tag us with a wallet" (daily, owner time ~45 min)
- Keep the three daily drafts (build log, X pick thread, jab). Post the X pick thread with the `/w/` link; its card
  is the image.
- **Reply work, 20-30 min a day:** when a KOL or a token is being argued about on CT, reply once with that KOL's
  `/w/` report link and one plain fact ("14 wallets strongly linked on-chain, transactions inside"). Evidence only,
  no accusations, never "same person". Don't argue; one reply per thread.
- **"Tag us with a wallet":** pinned post invites people to reply with a Solana wallet; the owner runs the lookup and
  replies with the `/w/` link. Each answer is a public demo and the card does the selling. Cost: one lookup each
  (~$0.15). A small admin-bot helper makes this fast (G4).
- Weekly: one "new side wallets this week" post from first-seen dates (no names needed: counts across all KOLs).

### P3. Paid conversion hooks (week 2, build)
With under 50 users, paid comes from making the free plan show what paid adds, not from more traffic.
- Gate what pricing.md already lists as paid and is open to all today: sell alerts and "new side wallet"
  notifications (G5). Rookie keeps buy alerts.
- On reports: "N new side wallets found since this scan: Detective" using first-seen dates (G5).
- Founding testers: every early active user (watched a cluster in the first month) gets Detective free 90 days via
  the existing admin switch, so the price is felt after they rely on it.

### P4. Affiliates (week 3, build; only once the first paying users exist)
- Every account gets a referral link (built in G6: dropped from G1 by the owner, 2026-12-04). Referrers earn **a share of each paid plan in USDC**, paid by hand
  from the payments wallet after the order is credited (G6). Proposed: 30% for the referred user's first 6 months.
- Same anti-sybil rule as the old waitlist: only counts once the referred person pays.
- Pitch it to on-chain sleuths and small CT accounts in P5's DMs.

### P5. DMs to CT accounts and KOLs (from week 2, owner time ~30 min a day)
- Targets, in order: on-chain sleuth / investigator accounts; memecoin analytics accounts; KOLs whose reports look
  clean (few or no strong links: "your report shows a clean setup, here's the link").
- Offer: free Chief for 3 months, their own report, and the affiliate link once G6 ships. Ask: try it, share if
  they like it. Never threaten or hint at what a report "exposes".
- A short DM kit (templates, target list sheet, follow-up rule: one nudge after 5 days, then stop) is task G7 (no code).
- Removal policy needed before the first DM (Decision 4).

### P6. Search (ongoing after G2, no owner time)
- `/w/<address>` pages target "<KOL name> wallet", "<KOL name> side wallets"; `/kols` targets "Solana KOL wallets".
- People paste wallet addresses into Google: a server-rendered address + name on each page lets those land on us.
- Slow (weeks to months) but free and compounding; G2 is a one-off.

### P7. Telegram (later)
- A public announcement channel (launch plan) only once there's something weekly to post; an empty channel looks
  worse than none. Revisit at ~200 sign-ups.
- Alert messages already reach users; G3 adds the `/w/` link to them so forwarded alerts carry the site.

### P8. Tool integrations (after ~200 sign-ups)
- Approach wallet trackers, token-scanner bots and dashboards to link `/w/<address>` next to a wallet ("side
  wallets"). Needs traction to be worth their time. A public, read-only `/w/<address>.json` or a badge could come
  then (G8, not before).

### Not now
- Paid shoutouts and X ads: the $200 goes to Helius credits first. Test one small paid shoutout (<= $100) only
  after G1 can attribute it.
- Discord.

## 5. The tasks (each its own session, in order)

| # | Task | Kind | Size | Done when |
|---|---|---|---|---|
| G1 | **DEPLOYED 2026-12-04** (README "Sign-up sources and public report views"). **Attribution + public view counts**: `?src=` on any page remembered to sign-up; source stored per account; public (signed-out) report views counted per day and per report (not feeding refreshes); funnel by source + "Telegram linked" step on /admin. No referral links (owner, 2026-12-04: skip for now) | build | 1 session | /admin shows sign-ups by source and public views per day; tests offline |
| G2 | **DEPLOYED 2026-12-05** (README "Search basics: titles, sitemap, robots.txt"; owner then adds Google Search Console). **Search basics**: server-rendered `<title>`, h1, meta description and canonical on `/w/` and `/kols`; `sitemap.xml` (public reports only, never private files); `robots.txt`; owner adds Google Search Console | build | 1 session | a signed-out fetch of `/w/<addr>` has the name + count in plain HTML; sitemap lists only public reports |
| G3 | **Share buttons**: "Share on X" (prefilled, report link + `?src=x`) and "Copy link" on `/w/`; the `/w/` link (+ `?src=tg`) in Telegram alert messages | build | small session | buttons on signed-in and signed-out reports; alert messages carry the link |
| G4 | **Reply helper**: admin bot `/w <name or address>` returns the report link + one checker-clean line to paste; `/scan <address>` queues a lookup and replies with the link when done | build | small session | owner answers a "tag us" reply from Telegram in under a minute |
| G5 | **Paid hooks**: sell alerts and new-wallet notifications for Detective+ only; "N new since this scan" upsell on reports from first-seen dates | build | 1 session | Rookie sees the upsell, Detective gets the notifications; existing users told in-app |
| G6 | **Affiliates**: per-account referral links (`?ref=`, anti-sybil), referral credit when a referred account pays; ledger on /admin with "Mark paid" (owner sends USDC by hand); terms on the plan page | build | 1 session | a test referral -> payment shows the payout owed |
| G7 | **DM kit**: target list (sleuths, analytics accounts, clean-report KOLs), 3 DM templates, removal policy text, tracking sheet | writing | small session | owner has 30 targets and templates |
| G8 | **Integrations pitch** + optional public JSON/badge | later | - | after ~200 sign-ups |

Week plan: G1 + G2 + G3 in week 1 (independent files mostly; G1 first if run one at a time), G4 + G7 in week 2
alongside daily X work, G5 end of week 2, G6 week 3 once anyone pays. Review numbers every Monday in the
main session; adjust the order then.

## 6. Decisions (owner)

1. **DECIDED 2026-12-04: yes**, the order above (P1 -> P2 -> P3 -> P4/P5; G1-G3 first).
2. **DECIDED 2026-12-04: yes**, "Tag us with a wallet" on X for any wallet (~$0.15 each), answered with its public
   `/w/` page; build the helper (G4).
3. OPEN (skipped 2026-12-04): gate sell alerts and new-wallet notifications to paid (G5), with founding testers on
   free Detective? Ask before starting G5.
4. OPEN (skipped 2026-12-04): KOL removal policy (remove on request, unconditionally?). Ask before G7 / the first DM.
5. OPEN (skipped 2026-12-04): affiliate terms (proposed 30% for 6 months, or 20% for 12; USDC by hand, only after the
   referred user pays). Ask before G6.
6. OPEN: the 30-day targets in section 2 (not discussed yet); revisit with two weeks of G1 numbers.
