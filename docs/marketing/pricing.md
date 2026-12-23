# UnderTheRug pricing and plans

Drafted 2026-12-02. Companion to [launch-plan.md](launch-plan.md). Paid plans start at Phase 3 (weeks 10-12);
until then everyone is on beta access, but the free/paid line below should shape the beta too.

Principle: **price on what alerts are worth to a trader, not on API cost** (per-user cost is cents to a few
dollars). The free tier is generous on purpose (owner, 2026-12-02: considered going fully free, kept the plans and
made Rookie pull people in): every scanned report is free to open, and paid buys freshness, speed and volume.

## 1. Plans

![Plans](pricing.png)

Image: `pricing.png`, drawn by `python3 docs/marketing/build-log/src/pricing.py` (build-log style, 1600x900);
re-run it after a plan or price change.

Launch prices (owner, 2026-12-03): Detective $4.99/month, Chief $14.99/month, shown on the site with the old $15 / $45
struck through and a "Launch price" tag; prepay discounts unchanged (3 months -10%, 12 months -20%). Founding
testers no longer get a special price (owner, 2026-12-03): Detective free for 3 months, then the list price.

Plan names (owner, 2026-12-02): **Rookie** (free), **Detective**, **Chief**: a detective ladder whose order
reads at a glance (the old Pro / Trader names didn't say which was higher).


| | Rookie (free) | Detective: $4.99/month (launch price, list $15) | Chief: $14.99/month (launch price, list $45) |
|---|---|---|---|
| Public KOL reports, leaderboard, archive | ✓ | ✓ | ✓ |
| Opening any already-scanned KOL report | **Unlimited** | Unlimited | Unlimited |
| Side-wallet data freshness | **Weekly scan** | **Daily refresh + new wallets as they're funded** | Same as Detective |
| New lookups (wallets not scanned yet, or a refresh) | **1 a day** | 2 a day | 10 a day, front of the queue |
| Watched clusters | **2** | 5 | 20 |
| Alerts | **Buys, on the site + Telegram** | + sell alerts, "new wallet" notifications | Same as Detective |
| Silent movers | 24 h delay | Live | Live |
| Export, private wallet names | **✓** | ✓ | ✓ |
| Sherlock: AI alerts for unusual activity (coming soon) | No | No | ✓ |

Rookie changes (owner, 2026-12-02): 1 lookup a day instead of 1 at signup, unlimited opening of scanned reports,
2 clusters instead of 1, Telegram buy alerts, export and private wallet names. **No site-wide cap** on free cold
lookups (owner, 2026-12-02, asked twice: a free-only cap of 10/day that queued the rest for the nightly run was
offered and declined). If free lookups ever outrun the budget, that cap is the first lever (section 3).

Enforced in the app today (`undertherug/plans.py`): lookups a day and watched clusters per plan; each user has a
plan (Rookie by default; set on /admin or `plan = "..."` in beta.local.toml). Not enforced yet (no payments): sell
alerts, "new wallet" notifications, daily refreshes and Silent movers are open to every user during the beta.

- Founding testers (first 30-50): Detective free for 3 months, then the list price (the old "$9/month locked" was dropped 2026-12-03).
- Billing (owner, 2026-12-02): crypto only, USDC or SOL on Solana straight to the owner's wallet (`payments.py`),
  prepaid for 1 month, or 3 / 12 months at 10% / 20% off. No subscription: a plan ends unless topped up.
  Founding testers are an admin flag (Detective free 90 days once, then the list price).
- Break-even: ~35 Detective or ~13 Chief at 100 active free users; ~50 Detective or ~18 Chief at 200 (section 3).
  The old "~20 Detective or ~7 Chief" counted only the $300 budget, not what the users themselves cost.

## Sherlock (Chief only, coming soon; owner, 2026-12-02)

AI alerts for **unusual activity** by the traders a Chief user watches. Example: a KOL who rarely trades suddenly
has several strongly linked wallets buying the same token at many times their usual size.

- **Wording:** "unusual" or "out-of-pattern" activity. Never "insider" (a banned word, and an accusation), never
  "calls" or buy/sell signals (not financial advice). Wallets are "strongly linked on-chain", per the usual rule.
- **How it works:** scripts set each KOL's baseline (trade frequency, usual size, which wallets usually trade) and
  flag breaks from it: a quiet KOL turning active, several side wallets on one token, sizes far above normal,
  long-dormant wallets waking up. The model only ranks the flagged events and writes the plain "why", citing the
  transactions; it never creates an event or a link (CLAUDE.md rules). Only flagged events reach the model, so
  the cost is small (Haiku first).
- **Before it ships:** replay the detector on past cluster trades and ship only if the flagged moments hold up.
- **Order:** after Silent movers (same trade stream). Name: "Sherlock" is also a crypto auditing company
  (sherlock.xyz); fine as a feature name inside the app, not as a brand or X handle.

## 2. Fresh vs weekly data (the main paid hook)

Side wallets change: KOLs fund new wallets and retire old ones. A weekly snapshot is useful for research;
daily data is what makes alerts catch new wallets. That is a clean, honest reason to pay.

**Free:** every KOL report in the list is refreshed once a week (a batch run, e.g. Monday). The report shows
"Scanned 4 days ago". Rookie users open any scanned report as often as they like (it costs nothing), and their
1 lookup a day covers a wallet nobody has scanned yet.

**Paid:**
- Every KOL in a paid user's clusters is refreshed daily (nightly batch).
- Auto-add (already built in `watch.py`) puts wallets a watched KOL funds into the cluster within minutes of
  the funding transaction. This is the strongest "up to date" feature and costs nothing extra: it runs on
  webhook events that are already paid for.

**Upsell on free reports:** show that newer data exists without showing it, e.g. "2 new side wallets found
since this scan: Detective". This needs one report kept per user tier, or a first-seen date per linked wallet so
newer ones can be hidden from free users (one report, filtered). The filter is simpler to run.

**Feasibility and cost.** A refresh is incremental: cached histories are only topped up with what's new.
Measured on Cooker right after a full lookup: ~34 calls (~3.4k credits, under $0.02). After a week there is
more new activity, so plan on 5-15k credits per weekly refresh until measured.

| Job | Volume | Credits/month | $/month |
|---|---|---|---|
| Weekly refresh, whole KOL list | 300 KOLs x ~4.3 runs x ~10k | ~13M | ~$65 |
| Daily refresh, KOLs in paid clusters | 50 distinct KOLs x 30 x ~3.4k | ~5M | ~$25 |
| Auto-add | webhook events already counted under alerts | 0 extra | 0 |

The weekly whole-list refresh is the bigger line. Start with only the KOLs that people actually view or
watch (plus Today's three), and grow the list as budget allows. Refresh cost per KOL shared by every user.

Needs building: a scheduled batch job (systemd timer running `utr refresh`) for the weekly and nightly runs, a
first-seen date per linked wallet, and the tier filter on report pages.

## 3. Unit costs and cost per user (redone 2026-12-02 for the new Rookie)

| Action | Credits | $ at $5/M |
|---|---|---|
| New lookup, big KOL, cold | ~40k | ~$0.20 |
| Refresh, warm (next day) | ~3.4k | ~$0.02 |
| One watched cluster, per month | 30-45k | ~$0.15-0.23 |
| Viewing an existing report | 0 | $0 |

**Cost per user per month** (Helius credits; a "cold" lookup is a wallet nobody has scanned, a "warm" one a
refresh of one that was):

| User | Assumed use | Credits | $/month |
|---|---|---|---|
| Rookie, light | 1 cold + 3 warm lookups, 1 cluster | ~0.09M | ~$0.45 |
| Rookie, typical | 3 cold + 7 warm, 1-2 clusters | ~0.2M | ~$1 |
| Rookie, active | the daily lookup every day, half cold, 2 clusters | ~0.73M | ~$3.60 |
| Rookie, maxed out | 30 cold lookups, 2 clusters | ~1.3M | ~$6.40 |
| Detective, active | 2 a day, half cold, 5 clusters | ~1.5M | ~$7.50 |
| Chief, heavy | 10 a day, mostly cached, 20 clusters | ~5M | ~$20-30 |

Most Rookie lookups hit KOLs that are already scanned, so typical is the planning number; maxed out is the risk.
Old Rookie (1 lookup at signup, 1 cluster, site-only alerts): ~$0.25 once, then ~$0.20/month.

**Budget and break-even.** $300/month buys ~47M Helius credits (extra credits ~$5/M). Fixed jobs take ~18M
(weekly whole-list refresh ~13M + daily refresh of paid clusters ~5M, section 2), leaving ~29M for users: about
145 typical Rookies, or ~40 active ones, before spend goes past $300. Break-even counts each paid user's own cost:

| Typical Rookies | Credits before paid users | Spend | Break-even: Detective only | or Chief only |
|---|---|---|---|---|
| 100 | ~38M | $300 | ~35 | ~13 |
| 200 | ~58M | ~$355 | ~50 | ~18 |
| 500 | ~118M | ~$655 | ~90 | ~33 |
| 1,000 | ~218M | ~$1,155 | ~155 | ~58 |

So roughly one Detective per 5-7 free users at scale, or one Chief per ~15-17 (all paid users counted as active).
Levers if free use outruns this, in order: refresh only
the KOLs people view or watch (saves most of the 13M), the free-only cold-lookup cap (declined for now), then
Rookie back to fewer lookups (e.g. 3 a week).

At $15 and $45 margins still hold, thinner on a heavy Chief (prices halved from $29 / $79 by the owner,
2026-12-02; Chief kept at $45, not $39, because a heavy user costs $20-30).

## 4. Market anchors

- Cielo (wallet tracking + alerts): Pro ~$59/month, Whale ~$199/month (annual billing). Closest comparable.
- Bubblemaps: core product made free; earns from business integrations.
- CabalSpy: freemium; tier prices not published.
- Trading terminals (GMGN, Axiom, Photon): free, earn on trading fees.

Takeaway: basics are expected free; traders pay $50+ for alerts that make them money. $15 undercuts Cielo
for a narrower, sharper product.

## 5. Open decisions

1. **Payment method.** Recommendation: crypto (USDC/SOL) first; it suits the audience and keeps the owner
   anonymous. Cards (Stripe) later; Stripe requires identity verification (private to Stripe).
2. **Terminal referral links in alerts** (Axiom/Photon/GMGN pay commission). Possibly larger revenue than
   subscriptions, but nudges trading and sits awkwardly with "not financial advice". If adopted: clearly
   disclosed, after launch, never the default.
3. **Free lookups.** DECIDED (owner, 2026-12-02): 1 a day, no site-wide cap. Typical cost ~$1/user/month
   (section 3); watch the API usage tiles on /admin.
4. **Weekly refresh scope.** Whole KOL list (~$65/month) or only viewed/watched KOLs (cheaper).

Sources: https://cielo.finance, https://docs.cielo.finance/wallet-tracking/subscribe,
https://madeonsol.com/tools/cabalspy, https://wiki.bubblemaps.io/bubblemaps-v2/premium
