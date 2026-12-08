# UnderTheRug: brand brief

Context for a branding pass (logo, wordmark, icon set, social assets, refinements to the visual system).
The product already exists and is live in private beta at https://undertherug.io; branding should fit the
current interface rather than replace it.

Official accounts: X **@UnderTheRugIO** (https://x.com/UnderTheRugIO), email **contact@undertherug.io**,
site **undertherug.io**. Use these on social assets and the share card.

## What it is

UnderTheRug finds the wallets a trader doesn't show you. Paste any Solana wallet, usually a well-known memecoin
trader ("KOL"), and it traces funding, transfers and trades around it, then ranks every wallet **strongly
linked on-chain** to it. Every link comes with the transactions behind it (one click to Solscan).

- Tagline in use: **"Lift the rug."** Sub-line: "See the wallets a trader doesn't show you."
- Positioning line: **"Trade the person, not the token."**
- How it feels to use: you watch a lookup happen live. A wallet map builds itself as wallets are found, a feed
  lists every wallet checked, linked or ruled out, then a ranked results page explains each link in plain English.
- Signature visual: the **wallet map**: the looked-up trader in the centre, linked wallets as floating bubbles
  around it. Closer = stronger link; bigger = more SOL traded in the last 30 days; purple = strong link,
  sand = possible link. Bubbles drift, can be dragged, and show a facts card on hover.

## Audience

Crypto-native people on Solana: memecoin traders, people who follow KOLs (key opinion leaders: influential
traders), analysts. Comfortable with wallets and Solscan, but not all deep in memecoin slang, so plain
language matters. They live in dark-mode tools (trading terminals, X, Telegram).

## Voice

- Confident, sharp, a little mischievous (the rug theme), never sensational.
- Plain language over jargon: "Bought or sold the same 57 tokens within seconds of Cooker, 16 times in the very
  same block", not "co-trade score 40".
- **Evidence, not accusations.** This is a hard rule (below).

## Hard rules (non-negotiable)

1. **Wording:** links are "strongly linked on-chain" (or "possible link"), **never "same person"**, never "his alts",
   never "exposed", "caught", "unmasked", "doxxed". The product shows on-chain evidence, not proof of ownership.
2. **No identity claims about linked wallets.** Only the looked-up KOL may be named and pictured (their public
   name / X profile). Linked wallets are always shown as addresses or anonymous dots.
3. The public landing page shows "A Top KOL" with a lightly blurred real photo as a teaser; it must never print
   a real person's name or wallet address.
4. Don't imitate other brands (Solana's logo itself, CabalSpy, KOLscan, fomo, StalkChain). Using Solana's
   purple as our accent is intended; using Solana's logo as ours is not.

## Current visual system (keep, refine, or propose changes, but stay compatible)

**Theme:** dark only. Near-black backgrounds, one bright accent, a warm secondary.

| Token | Value | Use |
|---|---|---|
| Background | `#07080a` (alt `#0b0c0f`) | page |
| Surface | `#101216`, `#161920`, `#1c1f27` | cards, panels, raised |
| Lines | white at 7.5% / 12% | borders, dividers |
| Text | `#eeeff1`, secondary `#b7bbc4`, muted `#828793`, faint `#555a64` | |
| **Accent (Solana purple)** | `#9945ff` | buttons, strong links, map lines, glows |
| Accent light | `#b98bff` | small purple text (4.4:1 vs 7.8:1 contrast: use this for text under ~16px) |
| Sand | `#d8b47a` | "possible link" |
| OK green / error red | `#3ccf8e` / `#ff7a7a` | status dots / errors |

**Type:** Cabinet Grotesk (Indian Type Foundry, free licence: self-hosting allowed, no redistribution) for
display headlines, very bold and tight (weight 800, letter-spacing about -0.04em, e.g. "Lift the rug." at 96px).
Satoshi (same foundry) for everything else. System monospace for wallet addresses. Uppercase monospace
"kickers" with wide tracking for small section labels (e.g. "PRIVATE BETA · SOLANA").

**Shape and depth:** 12–18px corner radii, hairline borders, soft purple glows on primary buttons and strong
map nodes, no heavy drop shadows, no gradients on UI chrome (only radial purple glows behind the hero and map).

**Motion:** calm and purposeful: dust motes drifting upward in the hero ("what's under the rug"), floating map
bubbles, pulsing "live" dots, small looping diagrams for the five signals. Everything respects reduced motion.

**Current logo (placeholder, open to replacement):** a small flat rug glyph, a rounded rectangle with fringe
strokes on both short ends, faint weave lines, and the top-right corner lifted/folded in purple, next to a
lowercase wordmark "under**the**rug" in Cabinet Grotesk 800 with "the" in purple. Raw SVG:

```svg
<svg viewBox="0 0 30 22"><g stroke="#eeeff1" stroke-width="1.5" stroke-linecap="round"><path d="M1.5 7v9M28.5 7v9"/></g>
<rect x="4.5" y="3" width="21" height="16" rx="2.5" fill="#eeeff1"/>
<path d="M8.5 8h13M8.5 11h13M8.5 14h8" stroke="#07080a" stroke-width="1.3" stroke-linecap="round" opacity=".5"/>
<path d="M25.5 3v8l-8-8z" fill="#9945ff"/></svg>
```

## The five signals (each has a small looping diagram today; candidates for an icon set)

1. **Funding:** one wallet paid for the other (a dot travelling along a line).
2. **Back and forth:** repeated transfers both ways (a dot ping-ponging).
3. **Batch sends:** a bag split across several wallets at once (one dot fanning out to three).
4. **Same destination:** several wallets emptying into one place (three dots converging).
5. **Trading in sync:** the same tokens bought/sold within seconds (two rows of ticks blinking together).

## What we liked / references

The owner's references: **fomo.family** (dark, custom geometric type, real product shown, rich imagery),
**cabalspy.xyz** (live widgets, technical HUD details, floating chain logos, drifting grid), **stalkchain.com**
(dark, real data cards, crisp). Common thread: the product itself is the hero image, plus purposeful motion.

**Avoid the generic "AI / vibe-coded" look:** purple-to-blue gradients on everything, glassmorphism everywhere,
emoji in UI, rainbow badges, generic 3-column icon grids with stock icons, Inter-everywhere, glowing borders on
every card. (An earlier light-theme draft was rejected for looking exactly like that.)

## Where the brand appears

- Landing page (dark hero with the live wallet map; proof stats; how it works; five signals; closing line).
- App: sign-in, home (search + KOL cards with profile pictures), live lookup (feed + map), results (map + list).
- Needed but missing: favicon / app icon, social share card (Open Graph, 1200×630), X/Telegram avatar and banner,
  possibly a small motion logo.

## Asks for the branding pass

1. A logo mark + wordmark that works at 16px (favicon) and large (hero, social), in the dark theme; the rug /
   lifted-corner idea is a starting point, not a requirement.
2. Favicon / app icon set and an Open Graph social card template (title, the map motif, no real names).
3. An X profile picture + banner for the project account.
4. Optional: an icon set for the five signals in the same line style; refinements to the type scale or palette
   (keep Solana purple as the accent; keep strong = purple and possible = sand so the map stays readable).

Deliver SVGs where possible (the site is hand-coded HTML/CSS, no frameworks), with colours as hex values.
