# X autopilot: drafted by AI, approved by the owner

Spec, drafted 2026-12-02. Not built. Depends on the daily public reports ("Today's three") from
[launch-plan.md](launch-plan.md) section 2; uses the templates and rules in [first-10-posts.md](first-10-posts.md).

## Goal

Keep @UnderTheRugIO posting daily without the owner writing every post. The AI writes the wording, scripts
supply and check the facts, and **nothing is posted without the owner's explicit approval**.

Non-goals: replies, mentions, DMs, likes, follows, reading the timeline. All of those stay manual.

## Design rules (same as the product)

1. Scripts establish facts; the AI only words them. A draft may not contain a number, address, name,
   signature or link that is not in its facts packet.
2. Only public material reaches the model: approved public KOL reports and the owner's flagged alerts.
   Never the owner's own lookups (`out_fomo4`, `out5`), validation files, labels, testers' data or private
   wallet names.
3. Every post passes a deterministic checker before the owner sees it, and again right before it is sent.
4. One approval = one post (or one thread). Approvals don't carry over to edits: an edited draft is re-checked.
5. Stdlib-only runtime (urllib + hmac), like the rest of the app. Optional SDKs only if clearly needed.

## Flow

```
trigger ──> facts packet (script) ──> draft (model) ──> checker (script) ──> Telegram: Approve / Edit / Skip
                                          ^  retry once on checker failure           │
                                          └──────────────────────────────────────────┘
Approve ──> scheduled slot ──> checker again ──> X API post ──> record tweet id + URL
```

## 1. Triggers

| Kind | When | Template (first-10-posts.md) |
|---|---|---|
| `daily_report` | owner approves a public report for Today's three | #6 report thread |
| `weekly_requests` | Friday, from the request-a-scan queue | #9 follow-up ("you asked for it") |
| `caught_it` | owner taps "Make a post" on an alert in the Alerts page; the owner enters the KOL post time and URL | #10 |
| `evergreen` | one a week, from a fixed list (signals, methodology, how to check on Solscan) | #2, #3, #4, #7 |

Daily cap: 3 drafts. If the owner skips, nothing is reposted automatically.

## 2. Facts packet (script)

One JSON object per draft, built only from public data. Example for `daily_report`:

```json
{
  "kind": "daily_report",
  "kol": {"name": "...", "handle": "@...", "main_wallet": "AbC1…xYz9"},
  "counts": {"linked": 14, "strong": 6},
  "top_link": {"wallet": "DeF2…uVw3", "reason": "Funded by the KOL when brand new, then ...",
               "tx_url": "https://solscan.io/tx/..."},
  "report_url": "https://undertherug.io/r/...",
  "image": "share-card path",
  "disclaimer": "Evidence, not proof of ownership. Not financial advice."
}
```

Wallets are shortened before they reach the model. `reason` is the report's existing plain-language reason
(from `explain.py`), not a model summary.

## 3. Drafting (model)

- Input: the facts packet, the template for its kind, the style rules (first-10-posts.md "Rules"), and 3-5
  past approved posts as examples of voice.
- Output: strict JSON, `{"tweets": ["...", "..."]}` (one item = single post; several = thread).
- Model: the cheapest one whose drafts pass the checker and the owner's taste; compare two or three on a
  week of packets before choosing. Cost is cents a day at 3 drafts.
- On checker failure: one retry with the checker's error list; if it fails again, send the owner the facts
  packet and the failure instead of a draft.
- Key from an env var (`ANTHROPIC_API_KEY`), like the other keys. Never in files or chat.

## 4. Checker (script)

Rejects a draft when any of these fail:

- Each tweet ≤ 280 characters (URLs count as 23).
- Banned phrases, case-insensitive: "same person", "alt", "alts", "his wallet", "her wallet", "their wallet",
  "owns", "owner of", "exposed", "caught", "rug", "rugged", "scam", "insider", "fraud", "buy", "sell now",
  "ape", "moon", "100x", "pump", "guaranteed", "financial advice" (except inside the disclaimer).
  Whole words only ("bought" in a `caught_it` post is fine; "alt" doesn't match "although"), and the brand
  name and domain (UnderTheRug, undertherug.io, @UnderTheRugIO) are removed before matching so "rug" doesn't
  flag them. Keep the list in a config file so it can grow.
- Last tweet contains the disclaimer verbatim (threads and report posts).
- Report posts contain `report_url`.
- Every number, shortened address, handle, URL and $ amount in the draft appears in the facts packet.
- No full-length Solana address (32-44 base58 chars) anywhere.
- No address from the private list (owner wallets, validation targets) in the packet or the draft. This check
  runs on the packet too, before anything is sent to the model.

## 5. Approval (Telegram)

The existing bot (`watch.py`, `Telegram`) sends the owner's chat:

> **Draft: daily report, [KOL]** (posts at 15:00 UTC)
> 1/ ...
> 2/ ...
> [image]
> [Approve] [Edit] [Skip]

- Approve: queues for the slot; reply "Queued for 15:00 UTC" with a [Post now] [Cancel] pair.
- Edit: the owner replies with the new text (one message per tweet, or the thread separated by `---`);
  it is re-checked and re-sent for approval. Approval applies only to the exact text shown.
- Skip: dropped; logged with an optional reason (useful for tuning the prompt).
- Only the admin chat id(s) can approve. Approve buttons expire after 24 h.

Bot changes needed: today it long-polls `getUpdates` with `allowed_updates: ["message"]` and sends URL buttons
only. Add `callback_query` to allowed updates, callback buttons (`callback_data` = draft id + action + a short
HMAC so a forged callback is refused), and `answerCallbackQuery`.

Also show the queue on `/admin` (drafts, scheduled, posted, skipped) with the same actions, for desktop use.

## 6. Posting (X API)

- X API is pay-per-use (credits bought upfront in the Developer Console); about $0.01 per post. ~5 posts/day
  ≈ $1.50/month. Check the current rate card before buying credits.
- Auth: OAuth 1.0a user context for @UnderTheRugIO (HMAC-SHA1 signing in stdlib), or OAuth 2.0 with PKCE
  and a refresh token. Keys in the root-only env file (`deploy/`), never in the repo.
- Threads: post 1/, then each next tweet as a reply to the previous id. If one fails mid-thread, stop,
  alert the owner, don't retry blindly.
- Images: upload media first (share card), attach to tweet 1/.
- Slots: 15:00 UTC for reports (US morning / EU afternoon), evergreen at 19:00 UTC. Configurable.
- Kill switch: `x_autopilot.enabled = false` in config stops all posting immediately; queued drafts stay.

## 7. Storage

New table in the usage DB (`beta_usage.sqlite`):

`x_draft(id, kind, facts_json, tweets_json, status [drafted|failed|approved|scheduled|posted|skipped|error],
check_errors, created_at, approved_at, scheduled_for, posted_at, tweet_ids, skip_reason, model)`

Keep packets and drafts for prompt tuning; no tester data is ever in them.

## 8. Tests (offline)

- Checker: banned words, length with URLs, missing disclaimer, invented number, full address, private address.
- Facts packet from the planted scenario (`tests/scenario.py`) never includes a private-list address.
- Model and X API replaced by fakes: approve → post → ids recorded; edit → re-check; forged callback refused;
  kill switch; mid-thread failure.

## 9. Rollout

1. Drafts only: the job drafts and sends to Telegram, the owner copies by hand. Tune the prompt for ~1 week.
2. Turn on posting via the X API, still one approval per post.
3. Add `caught_it` and `weekly_requests` once those sources exist.

## 10. Open questions

- Which model drafts best for the cost (compare on week 1 packets).
- Whether the owner wants a daily digest (all of tomorrow's drafts at once) instead of one message per draft.
- Posting times once there's engagement data.

Sources: https://docs.x.com/x-api/getting-started/pricing,
https://techcrunch.com/2025/10/21/x-is-testing-a-pay-per-use-pricing-model-for-its-api
