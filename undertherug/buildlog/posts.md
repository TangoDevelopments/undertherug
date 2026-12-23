# Build log: posts about what we've built

The queue the admin bot sends from (`undertherug/buildlog.py`): one post a day at 15:00 UTC (`UTR_BUILDLOG_HOUR`),
the image with the text under it, to copy to X by hand. Nothing is posted to X by the app. `/buildlog` in the
admin bot, or "Send next now" on /admin, sends the next one at once. Sent posts are kept in the usage DB.

**Adding a post** (after any notable change): append a `## #N title` section below with the post as a `>` quote
(<= 280 characters, X-checker clean) and an `Image: build-log-N.png` line; add its image to
`docs/marketing/build-log/src/make.py` and run `python3 docs/marketing/build-log/src/make.py`. Deploy: it goes out
after the ones before it.

**Numbering on X** (owner, 2026-12-03): the number in a post's text is the public one, and it is not the queue's
`## #N`. Queue #18 (rebrand) goes out as Build log #5 and queue #19 (free reports) as #6; the next new post is public
**#7**, then #8 and so on. Keep the queue's `## #N` sequential (the bot sends in that order) and write the public
number in the `>` text.

**Rules** (from docs/marketing/first-10-posts.md): "strongly linked on-chain", no ownership claims, no accusations,
no buy/sell talk. No trader is named and no real wallet appears: every name and address in the images is a
placeholder. Numbers come from the owner's hand-checks and live test runs (README), never with wallets or names.
Space them from the first-10-posts.md posts.

---

## #1 What it does

> Build log #1: what UnderTheRug does today.
>
> Paste a Solana wallet. We pull its history, test every wallet around it against five on-chain signals, and rank the ones that hold up: strongest first, each with the transactions behind it.
>
> More over the next few days.

Image: build-log-1.png

## #2 Checked by hand

> Build log #2: does it work?
>
> We checked our test traders' linked wallets by hand, one by one.
>
> Ranked strongly linked: 96 of 96 held up.
> Ranked possible: 16 of 20.
>
> The possible band is where the doubt lives, and we label it that way.

Image: build-log-2.png

## #3 Both ways

> Build log #3: the most useful thing the hand-checks taught us.
>
> One-way funding is everywhere. Hundreds of wallets got SOL from a trader once.
>
> Money going both ways is different: 69 of 69 such wallets we checked were linked.
>
> So the score now weighs the pattern, not the count.

Image: build-log-3.png

## #4 A year back

> Build log #4: reaching further back.
>
> An active trader's history fills up fast, so older transfers get buried. Now a year of large transfers gets its own scan, trades dropped.
>
> On one active trader this week: 3 strongly linked wallets became 5, and 7 possible became 20.

Image: build-log-4.png

## #5 No black box

> Build log #5: no black box.
>
> A lookup takes a minute or two, and you watch every step: history, the year scan, funding tree, transfers, shared destinations, matching trades.
>
> Every wallet it checks shows up live, linked or ruled out, with the reason.

Image: build-log-5.png. Better still: a real screenshot of a lookup page on undertherug.io, with the trader's
name and address cropped or blurred.

## #6 Watch a cluster

> Build log #6: watch a cluster, not a wallet.
>
> Save a trader and their linked wallets as one cluster. When several of them trade the same token within minutes, you get pinged on the site and on Telegram, seconds after it lands on-chain.
>
> New linked wallets join on their own.

Image: build-log-6.png (a mock alert: placeholder cluster, token and wallets).

## #7 Links we refuse

> Build log #7: the links we refuse to make.
>
> Exchanges, bridges, routers, bots and protocol accounts are filtered out first. A wallet publicly tied to another trader is shown apart, never counted as a side wallet.
>
> Fewer links. Ones you can check.

Image: build-log-7.png

## #8 Today's three

> Build log #8: a public report every day.
>
> Today's three: three traders, every link with its transactions, free to open. Refreshed nightly; new linked wallets get a New badge.
>
> Private beta. Waitlist: undertherug.io
>
> Evidence, not proof of ownership. Not financial advice.

Image: build-log-8.png, or a real share card from a published report (admin page → Today's three → Preview card).

## #9 One trader, one row

> Build log #9: one trader, one row.
>
> Some traders have several public wallets listed under one X account. Search now shows them as one result, like "Trader A · 3 wallets".
>
> Open it and pick a wallet: each keeps its own lookup and report. Same name, different account? Kept apart.

Image: build-log-9.png

## #10 Bought at what market cap

> Build log #10: bought at what market cap?
>
> Cluster alerts now show the market cap the linked wallets traded at: "Bought at ~$150k mcap (now $310k)". On the site, per wallet too.
>
> Worked out from each trade's own SOL and token amounts. No data, no figure.

Image: build-log-10.png

## #11 Most links first

> Build log #11: most links first.
>
> The KOL list on the home page now opens on the traders with the most wallets strongly linked on-chain. Sort by PnL or A-Z instead, a page at a time.
>
> Built for a list of 1,000+ traders.

Image: build-log-11.png

## #12 Free to start

> Build log #12: free to start.
>
> The free plan now gets 1 new lookup a day, every scanned KOL report to open anytime, and 2 watched clusters with alerts on Telegram.
>
> Paid plans add daily refreshes, sell alerts and more lookups. They start after the beta.

Image: build-log-12.png

## #13 Open to everyone

> Build log #13: open to everyone.
>
> No invite needed any more. Sign up with Telegram in one tap, or with a 6-digit code by email. No card, no password.
>
> New accounts start on the free plan: every scanned KOL report, 1 new lookup a day, 2 watched clusters.

Image: build-log-13.png

## #14 Pay with crypto

> Build log #14: pay with crypto.
>
> Detective and Chief can now be paid in USDC or SOL on Solana, from any wallet. Prepay 3 months for 10% off, 12 for 20% off.
>
> Checked on-chain, plan on in seconds. No card, no subscription: top it up when you want more.

Image: build-log-14.png

## #15 Launch prices

> Build log #15: launch prices.
>
> Detective is now $4.99 a month (was $15), Chief $14.99 (was $45). Prepay 3 months for 10% off, 12 for 20% off.
>
> Pay in USDC or SOL on Solana. The plan page now shows prices in SOL too, at today's SOL price.

Image: build-log-15.png

## #16 Every report is public

> Build log #16: every report is public.
>
> Open any scanned wallet's report without signing in: every strongly linked wallet and the transactions behind it.
>
> Each report link now shows its own card on X, Telegram and Discord. Sign up free to watch a trader or look up a wallet.

Image: build-log-16.png

## #17 Every KOL, free to browse

> Build log #17: every KOL, free to browse.
>
> One page with every trader we've scanned: tap the KOLs button at the top of the site. Sort by strong links, PnL or name.
>
> Every report opens without signing in, with the transactions behind each link.

Image: build-log-17.png

## #18 A new look: case files

> Build log #5: a new look.
>
> Every report is now an investigation board: the trader's polaroid in the middle, each linked wallet pinned on with yarn.
>
> Purple yarn is a strong link, sand thread a possible one. Every link still comes with its transactions.

Image: build-log-18.png

## #19 Every KOL report, free and public

> Build log #6: every KOL report is free and public.
>
> Every trader we've scanned, open to anyone at undertherug.io/kols: the wallets strongly linked to them on-chain and the transactions behind each link.
>
> No sign-in needed. Sign up free to look up any wallet yourself.

Image: build-log-19.png

## #20 Fewer false links: friends and pools

> Build log #7: fewer false links.
>
> A friend who pays you back isn't your side wallet. A swap pool isn't a wallet at all.
>
> Strong links now need trading evidence (same tokens, same moments) or money moves only one owner makes. Pools are filtered out: no private key, no owner.

Image: build-log-20.png

## #21 Quieter alerts: a minimum market cap

> Build log #8: quieter alerts.
>
> Clusters now have a minimum market cap. Type any amount, like 250k, and tokens the wallets trade below it stay quiet.
>
> It's judged on the market cap at the wallets' own trades, so brand-new tokens still get through.

Image: build-log-21.png

## #22 Smarter lookups: token accounts and exchange deposits

> Build log #9: smarter lookups.
>
> Pasted a token account by mistake? We now spot it and offer the wallet that owns it, in one click.
>
> Exchange deposit addresses no longer show up as side wallets, even when the exchange sweeps them to many hot wallets.

Image: build-log-22.png

## #23 Older links: found in the other wallet's history

> Build log #10: older links.
>
> Busy traders make thousands of moves, so their oldest transfers fall out of view.
>
> Now when we check a wallet near one, we also read its history for transfers with the trader. An old "fund a fresh wallet" move shows up again, with its transaction.

Image: build-log-23.png

## #24 A second opinion on possible links

> Build log #11: a second opinion.
>
> Possible links now get an AI review of their evidence. It can move a wallet one step up or down, never add one, and it cites the transactions it relied on.
>
> In our hand-checks, 23 of its 24 moves were right.

Image: build-log-24.png
