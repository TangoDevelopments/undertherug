# UnderTheRug launch plan

Drafted 2026-12-02. Starting point: product live at undertherug.io, zero testers, no network in the space,
owner stays anonymous behind @UnderTheRugIO until there is traction. Budget cap: $300/month all-in.

The strategy in one line: **public, evidence-backed KOL reports every day on X bring people to a waitlist;
invites go out in batches sized by API budget; alerts are what keep them and, later, what they pay for.**

## 1. Budget

| Item | $/month | Notes |
|---|---|---|
| GCP e2-small | ~15 | |
| Solscan API | 50 | |
| Helius Developer (10M credits) | 49 | |
| Extra Helius credits | ~185 | ~37M credits at $5/M (verify rate, see below) |
| **Total** | **~300** | **~47M Helius credits/month** |

Credit costs (from README / DEPLOY.md measurements):

| Action | Credits |
|---|---|
| New lookup, big KOL, cold | 45-60k (small wallets 14-23k); plan on ~40k average |
| Viewing an existing report | 0 |
| Refresh of an existing report | less than cold; **not measured yet** |
| One watched cluster (shared by everyone watching it) | ~30-45k/month |

Where the ~47M goes:

| Use | Credits/month |
|---|---|
| Daily public KOL reports (3/day refreshed) | 1-4M |
| Alerts, ~75 distinct clusters | ~3M |
| New lookups | ~40M = **~1,000/month, ~30/day** |

**Capacity: roughly 200-250 signed-up users** at ~25% daily active, 1 new lookup each, half served from cache.
Past that, paid plans have to fund more credits (break-even is ~15 users paying ~$20/month).

Verify before relying on these numbers:
- The $5/M extra-credit rate comes from an older Helius page; on Developer it may need prepaid credits.
  Check the Helius dashboard. If extra credits aren't available on Developer, the next step is Business ($499),
  which is over budget, so the lookup caps below get tighter.
- Measure the credit cost of a refresh (one live refresh of a cached KOL, read `api_calls_by_phase`).

## 2. Product changes needed before opening up

Ordered by priority. These are product decisions; none is built yet.

1. **Waitlist instead of the mailto link.** Fields: X handle, Telegram handle (optional), "who do you want
   to look up?". Each signup gets a referral link; a referral moves you up the list only once the referred
   person signs up *and* runs a lookup or opens a report (anti-sybil).
2. **Daily public KOL reports ("Today's three").** Each day pick 3 from the already-scanned KOL list, refresh
   them, owner approves, publish without sign-in. The homepage rotates; **yesterday's links keep working**
   (an archive page lists all past public reports). Approval check: wording, only public KOLs, never the
   owner's own lookups or validation wallets (keep `out_fomo4`, `out5` out of the KOL list for good).
3. **Share cards.** An Open Graph image per public report (cluster map + "N wallets strongly linked
   on-chain") so a pasted link looks good on X and Telegram. Highest-leverage small feature for X.
4. **Lookup limits that fit the budget.** 1 new lookup/day per tester (not 5), a **site-wide cap of ~30 new
   lookups/day**, and when it's hit a "request a scan" button with upvotes; the top requests run overnight.
   The request list doubles as demand research and content picks.
5. **Cluster cap.** 1-2 watched clusters per tester for now (cost is per distinct cluster, so popular KOLs
   are nearly free; obscure ones are what cost).
6. **Funnel numbers in the admin dashboard.** Waitlist → invited → signed in → first lookup or report view →
   watched a cluster → got an alert → came back in 7 days. Plus referral source.

## 3. Phases

### Phase 0: Foundations (weeks 1-2, nobody invited yet)
- Build items 1-4 above (5-6 can follow).
- Warm up @UnderTheRugIO: bio, pinned "what this is" thread, banner with a cluster map. Post a few
  educational pieces ("5 ways wallets give each other away") before any KOL content.
- Open a Telegram **announcement channel** (one-way; alerts bot already exists). Skip Discord for now: an empty
  server looks worse than none.
- Owner uses alerts daily as tester #1 and screenshots every "caught it" moment (alert before the KOL posted).
- Write a short public page: methodology, what "strongly linked on-chain" means, how to dispute a link
  (a contact address). This is the answer to every hostile reply.
- **Gate:** waitlist live, daily public reports working, 10 posts queued.

### Phase 1: Soft public (weeks 3-5)
- Daily: one of Today's three posted on X as a short thread (cluster map image, N strong links, one or two
  example transactions, link to the public report, waitlist link).
- 2-3x a week: a "caught it" alert story, or an educational post.
- Find the first users where they already are: reply (helpfully, with evidence) under CT memecoin threads
  about a KOL; r/solana and memecoin subreddits within their self-promotion rules; public Telegram/Discord
  alpha groups where links are allowed.
- **Founding testers:** first 30-50 from the waitlist, hand-picked for activity. Offer: free paid tier at
  launch in exchange for feedback in a small private Telegram group.
- **Gate:** 300 on the waitlist, 30 founding testers active, at least 40% of them watch a cluster,
  alerts reliable, real cost per active tester measured.

### Phase 2: Waitlist growth (weeks 6-9)
- Weekly invite batches **sized by budget** (start ~25/week; adjust from measured cost).
- Each tester gets 3 invites.
- Content keeps the daily cadence; add a weekly "most-requested scans" post from the request queue.
- Ship the **Silent movers** board here or at Phase 3 (it is a trade-stream feature, so cheap per viewer,
  and very screenshot-able).
- **Gate:** waitlist growing without owner pushes (referrals + organic), testers asking what it will cost.

### Phase 3: Open beta with paid plans (weeks 10-12)
- Free: public reports, leaderboard, request-a-scan, 1 cluster with on-site alerts.
- Paid: own lookups, more clusters, Telegram alerts, sell alerts. Pricing to be decided (separate doc).
- Launch headline: Silent movers.
- Revisit anonymity: with traction, a founder face can be added; nothing in this plan depends on it.

## 4. Content rules (anonymous brand voice)

- Voice: dry, evidence-first, never gloating. The brand is a tool, not a personality; trust comes from every
  claim being one click from Solscan.
- Always "strongly linked on-chain", never "same person", "alt", "his wallet" or any identity claim.
  Use the KOL's public name only for the main wallet that is already publicly tied to them.
- No accusations of rugging, insider trading or fraud. Show the pattern; let readers draw conclusions.
- Nothing is financial advice: no "buy when you see this", no price predictions. Short footer line on threads.
- Never feature the owner's own wallets, lookups or validation data.
- Don't argue in replies. Answer once with evidence and the dispute contact; move on.
- If a KOL asks for removal: take it off the public rotation and the archive and reply politely.
  (Decide whether that's an unconditional policy now, before the first request.)

## 5. Risks

| Risk | Mitigation |
|---|---|
| KOL backlash / legal threat | Wording rules, methodology page, dispute contact, removal policy, no identity claims |
| A thread goes viral and lookups explode | Public reports are cached (free); site-wide lookup cap; request-a-scan queue |
| Front-running degrades alerts | Cluster caps; watch whether alert quality drops as watchers grow |
| Sybil waitlist signups for referral credit | Referral counts only after the referred user is active |
| Anonymous brand reads as a scam | Methodology page, every link verifiable, no token, no wallet connect, no asks for keys |
| Content fatigue / running out of KOLs | Request queue supplies new targets; refreshes show changes ("2 new side wallets since last week") |

## 6. Open decisions

- Confirm Helius extra-credit pricing on the Developer plan; measure refresh cost.
- Removal policy for KOLs who ask.
- Pricing and plans (next doc).
- Whether to build items 1-4 in one go before posting, or start daily posts with reports shown as images
  while the waitlist is built (faster, but traffic has nowhere to land).

Sources for Helius pricing: https://www.helius.dev/docs/billing/plans, https://helius.dev/pricing,
https://www.helius.dev/docs/billing/credits
