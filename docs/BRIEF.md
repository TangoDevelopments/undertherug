# UnderTheRug: Side Wallet Finder (v1)

Working name for the wider product: "UnderTheRug" (theme: trade the person, not the token). This file is the project brief. Start here.

## Goal

Input: one Solana wallet address. Output: a ranked list of likely related ("side") wallets, each with a confidence band and clickable evidence (transaction signatures). Do NOT build in v1: trading, entity database, graph UI, agent/fund features, CabalSpy integration.

## Design rule

Scripts establish facts. AI interprets them. The AI never invents links or fetches data from memory; it only reasons over structured evidence packets produced by code.

## Pipeline

1. Collect (script): fetch parsed transaction history for the address (bounded window, e.g. 90 days / last N txs).
2. Generate candidates (script): funding links, direct transfers, shared sweep destinations, co-trading (phase 2), fingerprints.
3. Cheap filters (script): known hubs (CEX hot wallets, Jupiter, Raydium, Pump.fun, Jito tip accounts, bridges), degree cap (hundreds of counterparties = hub/bot), dust filter (address poisoning), max 2 hops.
4. Raw score (script): deterministic, per signal family, capped per family. Keep top ~30-50 candidates.
5. Evidence packet per candidate (script): structured facts only.
6. AI judge (LLM): classifies the wallet and the link strength (see schema below).
7. Merge + validate (script): reject malformed outputs, bound AI adjustment, cache.
8. Summary (LLM): one pass over the final ranked list.

## Signal families (strongest first)

1. Funding links: who first funded the target; which fresh wallets the target funded. Strong if child is fresh, amount unusual, first trade soon after. Ignore exchange/hub funders.
2. Direct transfers: repeated SOL/token transfers, ideally bidirectional; profit sweeps into one wallet.
3. Shared destinations: several wallets sweeping to the same non-exchange address.
4. Co-trading: same-slot or within-seconds buys, repeated across 3+ tokens. Expensive; phase 2.
5. Fingerprints (supporting only): similar Jito tip / priority fee habits, matching funding amounts, similar creation times.

Independent families matter more than repeated hits in one family.

## Solana pitfalls

- Work with owner wallets, not token accounts.
- Handle wrapped SOL and account-rent transfers so they are not read as funding.
- Per-lookup hard caps on API calls, transactions fetched and hops.

## Scoring (placeholder weights, tune against test cases)

Funding 40, transfers 25 (more if bidirectional), shared sweep 20, co-trading 40, fingerprints +10 bonus. Cap each family. Buckets: likely / possible / weak.

## Evidence packet (AI input)

See `schemas/evidence_packet.schema.json`.

```json
{
  "target": "A...",
  "candidate": "B...",
  "candidate_profile": {
    "age_days": 12, "tx_count": 340, "unique_counterparties": 9,
    "top_programs": ["jupiter", "pump.fun"], "median_hold_minutes": 18,
    "sol_balance": 4.2
  },
  "links": [
    {"type": "funded_by_target", "sol": 2.0, "ts": "...", "sig": "..."},
    {"type": "same_slot_buy", "token": "X", "slot_delta": 0, "sig": "..."}
  ],
  "script_score": 72
}
```

## AI verdict (strict schema)

See `schemas/verdict.schema.json`.

```json
{
  "wallet_class": "personal_trader",
  "link_strength": "strong",
  "confidence": 0.81,
  "adjustment": 10,
  "reasons": ["..."],
  "cited_signatures": ["..."],
  "concerns": ["..."]
}
```

- wallet_class: personal_trader | exchange_custodial | bot_mev | protocol | spam_dust | burner | unknown
- link_strength: strong | plausible | coincidental | infrastructure_mediated | insufficient_evidence
- Reject any verdict citing a signature or fact not present in the packet.
- Clamp adjustment to +/-20; the deterministic score stays the anchor.
- "unknown" / "insufficient_evidence" must be valid answers.
- Cache verdicts per wallet. Log packet + verdict for later evals.
- Use a smaller model for wallet-class triage, a stronger one for link-strength on finalists.
- Later (not v1): tool-using investigator for borderline cases, with strict call limits.

## Data model (Postgres, or SQLite to start)

- wallets(address, first_seen, label, is_hub)
- edges(src, dst, type, amount, ts, signature): one row per piece of evidence
- lookups(address, result_json, created_at): cache

## Data sources (verify current limits and pricing before choosing)

- Helius enhanced/parsed transactions, or Solscan Pro. Test both on a few real wallets.
- Token/market context later: DexScreener or Birdeye.

## Validation

- Planted cases: create wallets funded from one parent with varied patterns, make small trades, check the tool finds them.
- Public cases: documented on-chain investigations of clusters.
- Negative controls: random busy wallets and exchange-adjacent wallets should return few/no results.
- Compare script-only vs script+AI on precision and recall. If AI does not remove false positives without dropping true ones, cut it.
- Optional later: CabalSpy KOL wallets and Bundle Snapshot data as extra ground truth (docs.cabalspy.xyz). Bundle detection is Solana-only and keyed by token mint, not wallet.

## Wording / risk

Say "strongly linked on-chain", never "same person". Treat all labels as probabilistic with evidence one click away. Do not tie clusters to real-world identities unless the link is already public.

## Build order

1. Fetch + parse history for an address; output the funding tree with hub filtering.
2. Add direct transfers and shared sweep destinations.
3. Add scoring and an evidence view.
4. Add the AI judge (schema-validated) and run validation cases.
5. Tune; then add co-trading.
6. Later: persistence/entities, watchlists, graph view, alerts.
