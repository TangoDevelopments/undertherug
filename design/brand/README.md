# UnderTheRug brand kit

Mark: **the devil profile rug** (option A2 + horns). A rug whose top-right corner is folded back to show a
purple underside, with a horned default profile picture cut out of it. The cut-out is a real hole (SVG mask),
so whatever is behind the mark shows through the silhouette.

All type in these files is outlined (Cabinet Grotesk 800 / Satoshi 500–700), so nothing depends on a font
loading. Source of truth for geometry: the generator script used to build them (32-unit grid for the mark).

## Files

| File | Use |
|---|---|
| `mark.svg` | Mark, 32 px and up (dark backgrounds) |
| `mark-small.svg` | Mark, 24 px and below: bigger head and horns so they survive at 16 px |
| `mark-on-light.svg` / `mark-white.svg` | Light backgrounds / one-colour white |
| `favicon.svg` | `<link rel="icon" href="/favicon.svg" type="image/svg+xml">`; switches the rug to near-black on light browser chrome |
| `png/favicon-32.png` | Fallback `<link rel="icon" sizes="32x32" href="/favicon-32.png">` |
| `apple-touch-icon.svg`, `png/apple-touch-icon.png` | `<link rel="apple-touch-icon" href="/apple-touch-icon.png">` (180×180, opaque) |
| `app-icon-512.svg`, `png/app-icon-512.png`, `png/app-icon-192.png` | Web app manifest; full-bleed, mark inside the maskable safe zone |
| `lockup.svg` | Primary horizontal lockup (mark + wordmark) on dark |
| `lockup-stacked.svg` | Square-ish placements |
| `lockup-on-light.svg` / `lockup-white.svg` | Light backgrounds / one-colour |
| `wordmark.svg` | under**the**rug alone |
| `png/og-card.png` (from `tools/og-card-case-file.py`, which also copies it to `undertherug/static/brand/`) | Open Graph / X card, 1200×630, Case File look (2026-12-03). `og-card.svg` is the old purple one |
| `x-avatar.svg`, `png/x-avatar.png` | X / Telegram profile picture, 400×400, purple field (cropped to a circle) |
| `x-avatar-dark.svg` | Alternate avatar on near-black |
| `x-banner.svg`, `png/x-banner.png` | X header, 1500×500; text sits left of centre, clear of the avatar overlap at bottom-left |
| `tools/board_svg.py` | The investigation board as SVG for marketing images, drawn like the live map (round pushpins, tilted square notes, index cards, sticky note, second trader's polaroid, horned subject, stamp; nothing overlaps). Used by the X banner, the og card and build-log images |
| `png/x-banner-case-file.png` (from `tools/x-banner-case-file.py`) | X header in the Case File look (2026-12-03): headline top-left, the investigation board on the right, no real traders. Replaces the purple `x-banner` on X |
| `default-avatar.svg` (round), `default-avatar-square.svg`, `png/default-avatar.png` (256×256) | Default profile picture for any wallet that isn't a known KOL: the horned silhouette in grey on `#1c1f27`. The site draws the same shape inline (`DEVIL_FIG` in `static/app.js`): small avatars, the results/live page header, and the wallet map's centre bubble (dark on white there) |
| `signals/*.svg` | Five signal icons, 24 px grid, `stroke="currentColor"`, purple marks the "subject" wallet |

## Using the mark

- Minimum size: 16 px (use `mark-small.svg` at 24 px and below).
- Clear space: half the mark's height on every side.
- Lockup: rug body sits between the wordmark's baseline and cap height; gap ≈ 0.26 em.
- Don't recolour the flap anything but purple (or white / near-black in one-colour versions), don't add the
  weave lines back, don't put the horns on anything but the mark.

## Colours (unchanged from the product)

| Token | Hex | Notes |
|---|---|---|
| Background | `#07080a` (alt `#0b0c0f`) | |
| Surface | `#101216`, `#161920`, `#1c1f27` | |
| Text | `#eeeff1` / `#b7bbc4` / `#828793` | `#555a64` is for hairlines and disabled only (fails 4.5:1 as text) |
| Accent | `#9945ff` | Fills, strokes, large text |
| Accent text | `#b98bff` | Purple text under ~16 px |
| Sand | `#d8b47a` | "Possible link" only |
| OK / error | `#3ccf8e` / `#ff7a7a` | Status only |

## Type scale (proposed)

| Role | Font | Size / line-height | Tracking |
|---|---|---|---|
| Display | Cabinet Grotesk 800 | 96 / 0.92 | -0.045em |
| H1 | Cabinet Grotesk 800 | 60 / 0.98 | -0.04em |
| H2 | Cabinet Grotesk 800 | 40 / 1.05 | -0.035em |
| H3 | Cabinet Grotesk 700 | 24 / 1.2 | -0.02em |
| Body L | Satoshi 400 | 18 / 1.55 | 0 |
| Body | Satoshi 400 | 16 / 1.5 | 0 |
| Small | Satoshi 500 | 14 / 1.45 | 0 |
| Kicker | system mono 600, uppercase | 12–13 / 1 | 0.22em |
| Address | system mono 400 | 13–14 | 0 |

## Wording reminder

The horned silhouette appears on the mark and, by the owner's choice (2026-12-03), as the default picture for
wallets that aren't known KOLs. It stays a generic anonymous figure, never a real person's photo. Named KOLs
keep their own picture (or initials). Marketing assets (OG card, X banner) keep the plain, hornless centre node.
Links are "strongly linked on-chain", never "same person".

## Regenerating

`tools/gen_brand.py` rebuilds every SVG from the mark geometry and the fonts in `undertherug/static/fonts/`
(needs `fonttools`, `brotli`, `uharfbuzz` in a throwaway venv, not the app's runtime):
`python gen_brand.py /path/to/UnderTheRug`. `tools/topng.sh SRC.svg OUT.png W H` exports PNGs on macOS
(Quick Look + sips).
