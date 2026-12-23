"""Page skeletons for the views (`utr view`) and the beta app (`utr serve`). Each page is static markup with
element ids; `static/app.js` fills it from the JSON embedded in <script id="data">. Styles and script are
served from /static (or inlined for a standalone file with `inline=True`)."""
from __future__ import annotations

import base64
import json
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"
# Scripts and styles come only from this site; data is embedded as JSON (not executable). No third parties.
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; media-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")

# The devil profile rug (design/brand/mark.svg): corner folded back to a purple underside, a horned default
# profile picture cut through the rug (a mask, so the page shows through).
LOGO = ('<svg viewBox="0 0 32 32" aria-hidden="true"><mask id="utr-logo-cut" maskUnits="userSpaceOnUse" x="0" y="0" '
        'width="32" height="32"><rect width="32" height="32" fill="#fff"/><g fill="#000"><circle cx="12" cy="14" r="3.2"/>'
        '<path d="M9.3 12.2C8.3 10.6 8.4 9 9.2 8C9.8 9.6 10.6 10.6 11.4 11.2Z"/>'
        '<path d="M14.7 12.2C15.7 10.6 15.6 9 14.8 8C14.2 9.6 13.4 10.6 12.6 11.2Z"/>'
        '<path d="M6 23C6 20 8.7 19 12 19S18 20 18 23Z"/></g></mask>'
        '<path d="M5 7H21L30 16V22A3 3 0 0 1 27 25H5A3 3 0 0 1 2 22V10A3 3 0 0 1 5 7Z" fill="#eeeff1" '
        'mask="url(#utr-logo-cut)"/><path d="M21 7L30 16H21Z" fill="#9945ff"/></svg>')
SITE_URL = "https://undertherug.io"
# Icons, manifest and share card (files in static/brand, built from design/brand). Absolute URLs for crawlers.
def head_brand(og: dict | None = None) -> str:
    """Icons, manifest and the link preview (Open Graph / X card). `og` overrides the site's default preview, e.g. a
    public report's own title and share card. Absolute URLs for crawlers."""
    o = {"title": "UnderTheRug: Trade the person, not the token.",
         "description": "See the wallets a trader doesn't show you. Every link comes with the transactions behind it.",
         "url": f"{SITE_URL}/", "image": f"{SITE_URL}/static/brand/og-card.png?v=5",  # ?v: X/Telegram cache by URL (v5: the board as on the live map)
         "alt": "UnderTheRug: Lift the rug. A wallet map around an anonymous trader."}
    o.update({k: v for k, v in (og or {}).items() if v})
    e = {k: _esc(v) for k, v in o.items()}
    return ('<link rel="icon" href="/static/brand/favicon.svg" type="image/svg+xml">\n'
            '<link rel="icon" href="/static/brand/favicon-32.png" sizes="32x32" type="image/png">\n'
            '<link rel="icon" href="/static/brand/app-icon-192.png?v=2" sizes="192x192" type="image/png">\n'
            '<link rel="apple-touch-icon" href="/static/brand/apple-touch-icon.png?v=2" sizes="180x180">\n'
            '<link rel="manifest" href="/static/brand/site.webmanifest">\n'
            '<meta name="theme-color" content="#0e0d0c">\n'
            '<meta property="og:type" content="website">\n<meta property="og:site_name" content="UnderTheRug">\n'
            f'<meta property="og:title" content="{e["title"]}">\n'
            f'<meta property="og:description" content="{e["description"]}">\n'
            f'<meta property="og:url" content="{e["url"]}">\n'
            f'<meta property="og:image" content="{e["image"]}">\n'
            '<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">\n'
            f'<meta property="og:image:alt" content="{e["alt"]}">\n'
            '<meta name="twitter:card" content="summary_large_image">\n'
            f'<meta name="twitter:title" content="{e["title"]}">\n'
            f'<meta name="twitter:image" content="{e["image"]}">\n')

BRAND = f'<a class="logo" href="/" aria-label="UnderTheRug home">{LOGO}<span class="wordmark">under<span>the</span>rug</span></a>'
SEARCH_ICON = ('<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="7" cy="7" r="5" '
               'stroke="currentColor" stroke-width="1.5"/><path d="M11 11l3 3" stroke="currentColor" stroke-width="1.5" '
               'stroke-linecap="round"/></svg>')
X_HANDLE = "UnderTheRugIO"
EMAIL = "contact@undertherug.io"
X_ICON = ('<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M18.9 2H22l-6.8 7.8L23.2 22h-6.3'
          'l-4.9-6.4L6.4 22H3.3l7.3-8.3L1 2h6.4l4.4 5.9L18.9 2zm-1.1 18h1.7L6.3 3.9H4.5L17.8 20z"/></svg>')
FOOTER = ('<footer class="footer"><div class="container"><span>&copy; 2026 UnderTheRug</span>'
          '<span>On-chain evidence, not proof of ownership</span>'
          f'<span class="foot-links"><a href="https://x.com/{X_HANDLE}" target="_blank" rel="noopener noreferrer">{X_ICON} @{X_HANDLE}</a>'
          f'<a href="mailto:{EMAIL}">{EMAIL}</a></span></div></footer>')


def embed(data) -> str:
    return (json.dumps(data, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


HEAD_BRAND = head_brand()


def _inline_css() -> str:
    css = (STATIC / "app.css").read_text()
    for f in ("Satoshi-Variable.woff2", "CabinetGrotesk-Variable.woff2"):
        if not (STATIC / "fonts" / f).exists():  # not in the public repo (licence): system fonts instead
            continue
        b64 = base64.b64encode((STATIC / "fonts" / f).read_bytes()).decode()
        css = css.replace(f'url("/static/fonts/{f}")', f'url("data:font/woff2;base64,{b64}")')
    return css


_VERSIONS: dict = {}


def asset_v(name: str) -> str:
    """A short hash of a static file, put in its URL (/static/app.js?v=...): browsers may cache the file for an hour,
    so a new version needs a new URL or they keep running the old one against new pages after a deploy."""
    f = STATIC / name
    try:
        mt = f.stat().st_mtime_ns
    except OSError:
        return "0"
    hit = _VERSIONS.get(name)
    if hit is None or hit[0] != mt:
        import hashlib
        hit = (mt, hashlib.sha256(f.read_bytes()).hexdigest()[:10])
        _VERSIONS[name] = hit
    return hit[1]


def seo_head(seo: dict | None) -> str:
    """Meta description + canonical link (G2). The canonical is the bare page URL: never a query string like ?src=."""
    if not seo:
        return ""
    out = ""
    if seo.get("noindex"):
        out += '<meta name="robots" content="noindex">\n'
    if seo.get("description"):
        out += f'<meta name="description" content="{_esc(seo["description"])}">\n'
    if seo.get("canonical"):
        out += f'<link rel="canonical" href="{_esc(seo["canonical"].split("?")[0].split("#")[0])}">\n'
    return out


def shell(title: str, page: str, body: str, data, *, inline: bool = False, og: dict | None = None,
          seo: dict | None = None) -> str:
    """`seo` (signed-out public pages only, G2): {"description", "canonical"} in the plain HTML for search engines."""
    sound = "" if inline else ' data-sound="/static/sounds/pop.mp3"'  # alert sound (served pages only)
    if not inline:  # default profile picture for wallets without one (a standalone file draws it inline instead)
        sound += f' data-avatar="/static/brand/default-avatar.svg?v={asset_v("brand/default-avatar.svg")}"'
    if inline:
        head_assets = f"<style>{_inline_css()}</style>"
        js = (STATIC / "app.js").read_text().replace("</script", "<\\/script")
        tail = f"<script>{js}</script>"
    else:  # a served page: brand icons and share card (a standalone file has no /static to point at)
        head_assets = (head_brand(og) if og else HEAD_BRAND) + f'<link rel="stylesheet" href="/static/app.css?v={asset_v("app.css")}">'
        tail = f'<script src="/static/app.js?v={asset_v("app.js")}"></script>'
    return (f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{_esc(title)}</title>\n'
            f'{seo_head(seo)}<meta name="color-scheme" content="dark">\n<meta name="twitter:site" content="@{X_HANDLE}">\n{head_assets}\n</head>\n'
            f'<body data-page="{page}"{sound}>\n{body}\n'
            f'<script id="data" type="application/json">{embed(data)}</script>\n{tail}\n</body>\n</html>\n')


def appbar(*, search: bool = False, who: str | None = None, allowance: str | None = None, local: bool = False,
           alerts: bool = False, admin: bool = False) -> str:
    s = (f'<form class="search" data-search role="search">{SEARCH_ICON}<input class="field" name="q" '
         f'placeholder="Wallet or KOL name" aria-label="Wallet address or KOL name" autocomplete="off" spellcheck="false"></form>'
         if search else "")
    right = (['<a class="navlink" href="/">Lookup</a>', '<a class="navlink" href="/leaderboard">Leaderboard</a>'] + (['<a class="navlink" href="/alerts">Alerts</a>'] if alerts else [])
             + ['<a class="navlink" href="/runners">Sherlock</a>', '<a class="navlink upgrade" href="/plan">Upgrade</a>'] + (['<a class="navlink" href="/admin">Admin</a>'] if admin else [])
             if who else [])
    if allowance:
        right.append(f'<span class="allow">{_esc(allowance)}</span>')
    if who:
        initials = "".join(p[0] for p in who.split()[:2]).upper() or "?"
        right.append(f'<span class="avatar" title="{_esc(who)}">{_esc(initials)}</span>'
                     '<form class="signout" method="post" action="/logout"><button type="submit">Sign out</button></form>')
    if local:
        right.append('<span class="allow">Local view</span>')
    return (f'<header class="appbar"><div class="container nav">{BRAND}{s}<div class="links">{"".join(right)}</div>'
            f'</div></header>')


# ---------------------------------------------------------------- results
RESULTS = """<div class="container">
  <a class="back" id="back" hidden>&larr; All wallets</a>
  <div class="pub-bar" id="r-pub" hidden></div>
  <div class="rhead">
    <div>
      <div class="addr"><span id="r-av"></span><span class="kname" id="r-name" hidden></span><span class="mono" id="r-addr"></span>
        <a class="txs" id="r-x" target="_blank" rel="noopener noreferrer" hidden></a>
        <a class="txs" id="r-solscan" target="_blank" rel="noopener noreferrer">Solscan &#8599;</a></div>
      <h1 id="r-h1"></h1>
      <p id="r-sub"></p>
      <div class="r-cta" id="r-cta" hidden>
        <button class="btn primary" id="r-watch" type="button"><span class="r-watch-i" aria-hidden="true">&#9673;</span> <span id="r-watch-t">Watch</span></button></div>
      <div class="r-age" id="r-age" hidden><b id="r-age-t"></b>
        <button class="btn ghost sm" id="r-refresh" type="button"><span aria-hidden="true">&#8635;</span> Refresh</button>
        <span class="r-age-n muted" id="r-age-n"></span></div>

      <div class="kpis">
        <div class="kpi"><b id="k-s"></b><span>Strong links</span></div>
        <div class="kpi"><b id="k-p"></b><span>Possible</span></div>
        <div class="kpi"><b id="k-a"></b><span>Still active</span></div>
      </div>
    </div>
    <div class="graph-card">
      <svg id="resmap" viewBox="-300 -270 600 540" aria-label="Map of linked wallets"></svg>
      <div class="stamp" id="r-stamp" aria-hidden="true" hidden></div>
      <div class="legend"><span><i style="background:var(--accent)"></i>Strong link</span><span><i style="background:var(--sand)"></i>Possible</span>
        <span>Closer = stronger &middot; bigger tag = more SOL traded (30 days) &middot; click a pin</span></div>
    </div>
  </div>
  <div class="toolbar">
    <div class="seg" id="r-seg" role="group" aria-label="Show">
      <button type="button" data-show="likely">Strong</button><button type="button" data-show="possible">Strong + possible</button><button type="button" data-show="weak">All</button></div>
    <div class="seg" id="r-sort" role="group" aria-label="Sort">
      <button type="button" data-sort="score">Strongest link</button><button type="button" data-sort="activity">Most active</button></div>
    <input type="search" id="r-q" placeholder="Find address" aria-label="Find a wallet by address">
    <span class="count" id="r-count"></span>
    <span class="r-exp"><button class="btn alt sm" id="r-copy" type="button" title="Copy the main wallet and every strong and possible side wallet">Copy all</button>
      <button class="btn alt sm" id="r-export" type="button" title="Download the strong and possible side wallets as an Excel sheet">Export to Excel</button></span>
  </div>
  <div class="list dossier" id="rows"></div>
  <section class="others" id="r-others" hidden>
    <div class="section-h"><h2>Other KOLs linked on-chain</h2><span id="r-others-sub"></span></div>
    <p class="muted others-note">These wallets are publicly listed as another trader's, so they are not counted as
      side wallets here. The on-chain evidence between them is below.</p>
    <div class="list dossier" id="r-others-rows"></div>
  </section>
  <div class="note"><span><b style="color:var(--accent-2)">Strong link</b> &middot; several independent signals agree.</span>
    <span><b style="color:var(--sand)">Possible</b> &middot; some evidence, worth a look.</span><span>On-chain evidence, not proof of ownership.</span>
    <span><b>AI: up / AI: down</b> &middot; an AI second opinion moved a possible link one step, citing its transactions.</span></div>
  <details class="more-card"><summary>Deposit addresses (<span id="m-svc-n"></span>)</summary>
    <div class="note2">Per-user addresses at an exchange or service. The service holds the key, so they are not candidates; another wallet paying into the same one counts as a shared destination.</div>
    <div id="m-svc"></div></details>
  <details class="more-card"><summary>Service-like wallets (<span id="m-sl-n"></span>)</summary>
    <div class="note2">Destinations with many unrelated senders, and wallets Helius names as a company or protocol account; not used as evidence.</div><div id="m-sl"></div></details>
  <details class="more-card" id="m-details"><summary>Lookup details</summary><div class="kv" id="m-kv"></div></details>
  <section class="pub-cta" id="r-pub-cta" hidden><div><h2>See it for any wallet.</h2>
    <p>Paste a trader's wallet and get every wallet strongly linked to it on-chain, then an alert when they move together.
      Free to start: no card.</p></div>
    <div class="closing-cta"><a class="btn primary" href="/#signin">Sign up free</a></div></section>
</div>"""


# the one link on public pages that opens another page: every KOL with a report, free to browse (it stands apart)
KOLS_PILL = ('<a class="nav-kols" href="/kols" title="Every KOL we have a report for, free to browse">'
             '<span>KOLs</span><span class="nav-arr" aria-hidden="true">&rarr;</span></a>')
SIGN_BTN = ('<a class="btn primary sm nav-sign" href="/#signin"><span>Sign up</span><span class="hide-xs">/</span>'
            '<span class="hide-xs">Sign in</span></a>')
# Sherlock (owner, 2026-12-14): the leads board, open to everyone, next to KOLs
SHERLOCK_PILL = ('<a class="nav-kols nav-sherlock" href="/runners" title="Sherlock: hot tokens with KOL wallets in, live and free">'
                 '<span>Sherlock</span><span class="nav-arr" aria-hidden="true">&rarr;</span></a>')
PUBLIC_BAR = ('<header class="appbar"><div class="container nav">' + BRAND + '<div class="links">' + SHERLOCK_PILL + KOLS_PILL + SIGN_BTN +
              '</div></div></header>')

def report_og(data: dict, card: str | None) -> dict:
    """A report's own link preview: its headline, and its share card when one is drawn (the ?v= changes with it)."""
    sb = (data.get("summary") or {}).get("side_bands") or {}
    n, poss = sb.get("likely", 0), sb.get("possible", 0)
    t = data["target"]
    who = data.get("name") or (t[:4] + "\u2026" + t[-4:])
    return {"title": f"{who}: {n} wallet{'' if n == 1 else 's'} strongly linked on-chain",
            "description": f"Plus {poss} possible link{'' if poss == 1 else 's'}. Every link comes with the transactions "
                           "behind it. On-chain evidence, not proof of ownership.",
            "url": f"{SITE_URL}/w/{t}",
            "image": f"{SITE_URL}/w/{t}/card.png?v={card}" if card else None,
            "alt": f"Wallet map: {n} wallets strongly linked on-chain to {who}"}


def public_report_page(data: dict, bar: str, card: str | None = None) -> str:
    og = report_og(data, card)
    if bar:  # signed in: the page as before
        return shell(og["title"] + " \u00b7 UnderTheRug", "results", bar + RESULTS + FOOTER, data, og=og)
    # signed out (G2): the headline is in the plain HTML for search engines (app.js redraws the same words), plus a
    # meta description and the canonical /w/<address> (no ?src=)
    sb = (data.get("summary") or {}).get("side_bands") or {}
    n, t = sb.get("likely", 0), data["target"]
    who = data.get("name") or (t[:4] + "\u2026" + t[-4:])
    h1 = f'<h1 id="r-h1"><em>{n} wallet{"" if n == 1 else "s"}</em> strongly linked to {_esc(who)}.</h1>'
    body = RESULTS.replace('<h1 id="r-h1"></h1>', h1, 1)
    seo = {"description": f"{og['title']}. {og['description']}", "canonical": og["url"],
           "noindex": data.get("noindex")}
    return shell(og["title"] + " \u00b7 UnderTheRug", "results", PUBLIC_BAR + body + FOOTER, data, og=og, seo=seo)


KOLS = """<div class="container">
  <div class="home-hero kl-hero"><span class="kicker">Free to browse &middot; no sign-in</span>
    <h1>Every KOL we've scanned.</h1>
    <p class="muted kl-sub" id="kl-sub">Open any trader to see the wallets strongly linked to them on-chain, with the transactions behind every link.</p></div>
  <div class="toolbar h-tools"><div class="seg" id="h-sort" role="group" aria-label="Sort KOLs">
    <button type="button" data-s="strong">Strong links</button><button type="button" data-s="pnl" title="Realized profit over 30 days, from CabalSpy">PnL</button><button type="button" data-s="az">A&ndash;Z</button></div>
    <span class="count" id="h-count"></span></div>
  <div class="kols" id="h-kols" aria-live="polite"></div>
  <div class="al-pager" id="h-kols-pager" hidden></div>
  <section class="pub-cta" id="kl-cta" hidden><div><h2>See it for any wallet.</h2>
    <p>Paste any trader's wallet and get every wallet strongly linked to it on-chain, then an alert when they move together.
      Free to start: no card.</p></div>
    <div class="closing-cta"><a class="btn primary" href="/#signin">Sign up free</a></div></section>
  <div class="note"><span>On-chain evidence, not proof of ownership. Not financial advice.</span></div>
</div>"""


def kols_page(data: dict, bar: str) -> str:
    og = {"title": "Every KOL we've scanned \u00b7 UnderTheRug",
          "description": "Side wallet reports for Solana KOLs, free to browse. Every link comes with the transactions behind it.",
          "url": f"{SITE_URL}/kols"}
    if bar:  # signed in: the page as before
        return shell("KOLs \u00b7 UnderTheRug", "kols", bar + KOLS + FOOTER, data, og=og)
    seo = {"description": "Side wallet reports for Solana KOLs and traders, free to browse: the wallets strongly linked "
                          "on-chain to each one, with the transactions behind every link.", "canonical": og["url"]}
    return shell("Solana KOL side wallets: every KOL we've scanned \u00b7 UnderTheRug", "kols", PUBLIC_BAR + KOLS + FOOTER,
                 data, og=og, seo=seo)


MISSING = """<div class="container">
  <div class="panel note-card pub-missing" id="pm-card"></div>
  <div class="note"><span>On-chain evidence, not proof of ownership. Not financial advice.</span></div>
</div>"""


def public_missing_page(address: str | None, bar: str) -> str:
    """No public report: a wallet nobody has scanned yet (sign up to look it up), or a link that's gone."""
    return shell("Report not found \u00b7 UnderTheRug", "missing", (bar or PUBLIC_BAR) + MISSING + FOOTER,
                 {"address": address, "signed_in": bool(bar)})


def results_page(data: dict, *, inline: bool = False, bar: str | None = None, og: dict | None = None) -> str:
    name = data.get("name") or (data["target"][:4] + "\u2026" + data["target"][-4:])
    return shell(f"{name} \u00b7 UnderTheRug", "results", (bar or appbar(local=True)) + RESULTS + FOOTER, data,
                 inline=inline, og=og)


# ---------------------------------------------------------------- live lookup
LIVE = """<div class="container live-page">
  <div>
    <span class="kicker"><span class="live-dot" id="l-dot"></span><span id="l-status">Lookup running</span></span>
    <div class="who-h" style="margin-top:12px"><span id="l-av"></span><h1 style="margin:0"><span id="l-name"></span> <span class="mono" id="l-addr"></span></h1></div>
    <div class="muted" id="l-clock">Starting&hellip;</div>
    <div class="prog"><i id="l-prog"></i></div>
    <div class="queue" id="l-queue" hidden></div>
    <div class="failed" id="l-failed" role="alert" hidden></div>
    <ol class="tl" id="l-steps"></ol>
    <div class="feed-card">
      <div class="feed-h"><b>Live activity</b><span>Every wallet as it's checked. Hover a line to find it on the map.</span>
        <label><input type="checkbox" id="f-checks" checked> every wallet read</label></div>
      <div class="feed" id="feed"></div>
    </div>
  </div>
  <div>
    <div class="ctrs">
      <div><b id="c-checked">0</b><span>Wallets checked</span></div>
      <div><b id="c-s" class="cs">0</b><span>Strong</span></div>
      <div><b id="c-p" class="cp">0</b><span>Possible</span></div>
      <div><b id="c-drop" class="cd">0</b><span>Ruled out</span></div>
    </div>
    <div class="graph-card" style="min-height:520px">
      <svg id="livemap" viewBox="-300 -270 600 540" aria-label="Wallets found so far"></svg>
      <div class="legend"><span><i style="background:var(--accent)"></i>Strong</span><span><i style="background:var(--sand)"></i>Possible</span>
        <span>Wallets move inward as evidence builds</span></div>
      <div class="livedone" id="l-done" hidden><b>Lookup complete</b><button class="btn primary sm" id="l-see" type="button">See results</button></div>
    </div>
  </div>
</div>"""


def live_page(data: dict, *, bar: str | None = None) -> str:
    return shell("Looking up \u00b7 UnderTheRug", "live", (bar or appbar(local=True)) + LIVE, data)


# ---------------------------------------------------------------- lists (utr view --dir)
LIST = """<div class="container"><div class="home-hero"><span class="kicker">Saved lookups</span>
  <h1>KOL wallets</h1><div class="muted" id="ls-sub"></div></div><div class="kols" id="ls-kols"></div></div>"""


def list_page(index: dict) -> str:
    return shell("Saved lookups \u00b7 UnderTheRug", "list", appbar(local=True) + LIST + FOOTER, index)


# ---------------------------------------------------------------- alerts (beta app, watch.py)
ALERTS = """<div class="container al">
  <div class="home-hero"><span class="kicker">Alerts &middot; saved clusters</span>
    <h1>When the sides load up.</h1>
    <p class="muted al-sub">A cluster is one or more traders plus the wallets strongly linked to them on-chain. When
      several of those wallets buy (or sell) the same token within minutes, you get an alert here and on Telegram,
      usually a second or two after the trade. Open a cluster's wallet list to rule out any wallet you don't want counted.</p></div>
  <section class="panel al-tg" id="al-tg"></section>
  <div class="section-h"><h2>Your clusters</h2><span class="al-h-r"><span id="al-count"></span>
    <button class="btn primary sm" id="al-new-btn" type="button">+ New cluster</button></span></div>
  <div class="al-cards" id="al-clusters"></div>
  <div class="section-h" id="al-alerts-h"><h2>Recent alerts</h2><span id="al-live"></span></div>
  <div class="al-admin" id="al-admin" hidden></div>
  <button class="al-newbar" id="al-newbar" type="button" hidden></button>
  <div class="list" id="al-alerts"></div>
  <div class="al-pager" id="al-pager"></div>
  <div class="note"><span>Alerts show on-chain activity of wallets strongly linked to a trader. Not proof of ownership, not financial advice.</span></div>
</div>"""


ADMIN = """<div class="container adm">
  <div class="home-hero"><span class="kicker">Admin &middot; only you see this</span>
    <h1>The beta at a glance.</h1>
    <p class="muted">Who's using it, what they look up, and invite codes for new testers. Updates every 30 seconds.</p></div>
  <section class="panel adm-bot" id="adm-bot"></section>
  <div class="adm-kpis" id="adm-kpis"></div>
  <p class="muted" id="adm-guard" hidden></p>
  <section class="panel adm-chart"><div class="adm-chart-h"><b>Lookups per day</b><span class="muted">last 14 days, UTC</span></div>
    <div class="adm-bars" id="adm-bars"></div></section>
  <div class="section-h"><h2>Today's X pick</h2><span class="al-h-r"><span id="adm-pinfo"></span></span></div>
  <div class="list adm-pub" id="adm-pub"></div>
  <p class="muted adm-foot">One KOL a day, at random, for you to post about on X by hand. Picks come from looked-up KOLs
    with at least one strong link, not picked in the last 14 days and never a wallet in your private files. The nightly
    run refreshes the pick, then its X draft and share card go to the admin bot. Every saved report is public at
    /w/&lt;address&gt; with its own share card.</p>
  <section class="panel adm-night" id="adm-night"></section>
  <div class="section-h"><h2>X drafts</h2><span id="adm-xsub"></span></div>
  <div class="list adm-x" id="adm-x"></div>
  <section class="panel adm-night" id="adm-bl"></section>
  <section class="panel adm-night" id="adm-jab"></section>
  <div class="section-h"><h2>Funnel</h2><span id="adm-fsub"></span></div>
  <div class="adm-funnels" id="adm-funnel"></div>
  <div class="section-h"><h2>Public report views</h2><span id="adm-pvsub"></span></div>
  <section class="panel adm-chart" id="adm-pv"></section>
  <p class="muted adm-foot">Signed-out visits to /w/ reports: bots left out (by user agent), at most one per visitor,
    report and day (the IP is kept only as a keyed hash that changes daily). These never trigger refreshes.</p>
  <div class="section-h"><h2>Payments</h2><span id="adm-paysub"></span></div>
  <div class="list adm-pay" id="adm-pay"></div>
  <div class="section-h"><h2>Testers</h2><span class="al-h-r"><span id="adm-tcount"></span>
    <button class="btn primary sm" id="adm-new" type="button">+ New tester</button></span></div>
  <div class="list adm-testers" id="adm-testers"></div>
  <p class="muted adm-foot">Admins and the testers in beta.local.toml keep their codes in that file. Testers you create
    here get a code shown once; pause one to sign them out on their next click.</p>
  <div class="section-h"><h2>Waitlist</h2><span class="al-h-r"><span id="adm-wcount"></span>
    <span class="seg" id="adm-wseg" role="group" aria-label="Show"><button type="button" data-w="waiting" aria-pressed="true">Waiting</button><button type="button" data-w="all" aria-pressed="false">All</button></span></span></div>
  <div class="list adm-wl" id="adm-wl"></div>
  <p class="muted adm-foot">Ordered by referrals that count (the friend was invited and tried it), then by who joined first.
    Invite makes a tester and shows their code once: send it to them on X or Telegram.</p>
  <div class="section-h"><h2>API usage</h2><span id="adm-apisub"></span></div>
  <section class="panel adm-api" id="adm-api"></section>
  <div class="section-h"><h2>Activity</h2><span id="adm-queue"></span></div>
  <div class="list adm-log" id="adm-log"></div>
</div>"""


PLAN = """<div class="container pl">
  <div class="home-hero"><span class="kicker">Your plan</span>
    <h1 id="pl-h1">Plans</h1>
    <p class="muted pl-sub" id="pl-sub"></p></div>
  <section class="panel pl-order" id="pl-order" hidden></section>
  <div class="pl-tools" id="pl-tools" hidden>
    <div class="pl-tool"><span class="pl-lbl" id="pl-months-l">Billing</span>
      <div class="seg pl-seg" id="pl-months" role="group" aria-labelledby="pl-months-l"></div></div>
    <div class="pl-tool"><span class="pl-lbl" id="pl-coin-l">Pay with</span>
      <div class="seg pl-seg" id="pl-coin" role="group" aria-labelledby="pl-coin-l"></div></div></div>
  <div class="steps3 plans pl-cards" id="pl-cards"></div>
  <p class="muted pl-foot" id="pl-foot" hidden></p>
  <div class="err" id="pl-err" role="alert"></div>
  <div class="list pl-hist" id="pl-hist"></div>
  <div class="note"><span>Payments go straight to UnderTheRug's Solana wallet and are checked on-chain. No card, no
    subscription: a plan ends on its date unless you top it up, then you're back on Rookie (free). Paying again adds
    to the date; switching plan converts the days you have left at the two prices.</span></div>
</div>"""


def plan_page(data: dict, bar: str) -> str:
    return shell("Plan \u00b7 UnderTheRug", "plan", bar + PLAN + FOOTER, data)


def admin_page(data: dict, bar: str) -> str:
    return shell("Admin \u00b7 UnderTheRug", "admin", bar + ADMIN + FOOTER, data)


def alerts_page(data: dict, bar: str) -> str:
    return shell("Alerts \u00b7 UnderTheRug", "alerts", bar + ALERTS + FOOTER, data)


# ---------------------------------------------------------------- leaderboard (beta app, CabalSpy data)
LEADERBOARD = """<div class="container lbd">
  <div class="home-hero"><span class="kicker">Leaderboard &middot; Solana KOLs</span>
    <h1>Who's making money.</h1>
    <p class="muted lbd-sub" id="lbd-sub"></p></div>
  <div class="toolbar">
    <div class="seg" id="lbd-period" role="group" aria-label="Period">
      <a href="/leaderboard?period=1d" data-p="1d">24 hours</a><a href="/leaderboard?period=7d" data-p="7d">7 days</a><a href="/leaderboard?period=30d" data-p="30d">30 days</a></div>
    <div class="seg" id="lbd-sort" role="group" aria-label="Sort">
      <button type="button" data-s="pnl">Profit</button><button type="button" data-s="volume">Volume</button><button type="button" data-s="win">Win rate</button></div>
    <span class="count" id="lbd-count"></span>
  </div>
  <div class="err" id="lbd-err" role="alert"></div>
  <div class="list lbd-table" id="lbd-rows" role="table" aria-label="KOL leaderboard"></div>
  <div class="note"><span>Realized profit on each KOL's listed wallets, from CabalSpy; a trader with several listed wallets shows their total. Side wallets aren't counted yet.</span>
    <span class="soon-inline"><span class="stamp-tag">Coming soon</span> Silent movers: profit including side wallets</span></div>
</div>"""


def leaderboard_page(data: dict, bar: str) -> str:
    return shell("Leaderboard \u00b7 UnderTheRug", "leaderboard", bar + LEADERBOARD + FOOTER, data)


# daily runner board (runners.py): admin-only while it's tested; the page polls /api/runners every minute
RUNNERS = """<div class="container rn">
  <div class="rn-top"><div><span class="kicker">Sherlock &middot; admin board</span><h1>Runners board.</h1></div>
    <div class="rn-live"><span class="stamp-tag" id="rn-state">Connecting</span><span class="muted" id="rn-ago"></span></div></div>
  <div class="err" id="rn-err" role="alert"></div>
  <div class="section-h"><h2>KOL wallets in</h2><span>Hot on 5-minute volume, held by KOLs' hidden side wallets or bought by their public wallets</span></div>
  <div class="rn-list" id="rn-hot" aria-live="polite"></div>
  <div class="section-h"><h2>Hot, no KOLs yet</h2><span>Top 5-minute volume on Solana</span></div>
  <div class="rn-list" id="rn-vol"></div>
  <details class="rn-more"><summary>Track record</summary>
    <p class="muted rn-sub" id="rn-sub"></p>
    <h3>Listed in the last 48 hours</h3><div id="rn-done"></div>
    <h3>KOL record</h3><div id="rn-rec"></div></details>
  <div class="note"><span>Where KOL money and volume are moving right now, from on-chain trades and public market data. Not financial advice.</span></div>
</div>"""


# Sherlock (owner, 2026-12-14): what signed-in users see. Only the leads (tokens that scored 80+; users never see a
# score), their outcomes as case stamps, and the track record. "Crime" is memecoin slang for a coin that runs: the
# tagline only, never next to a trader's name.
RUNNERS_USER = """<div class="container rn rn-user">
  <div class="rn-top"><div><span class="kicker">Sherlock &middot; beta</span><h1>Finding the crime<br>before it happens.</h1></div>
    <div class="rn-live"><span class="stamp-tag" id="rn-state">Connecting</span><span class="muted" id="rn-ago"></span></div></div>
  <div class="err" id="rn-err" role="alert"></div>
  <div class="rn-tg" id="rn-tg" hidden></div>
  <div class="section-h"><h2>Open leads</h2><span>Hot on volume, with KOL wallets in. A lead stays open while it's moving, up to a day</span></div>
  <div class="rn-list" id="rn-calls" aria-live="polite"></div>
  <details class="rn-more"><summary>Closed this week</summary>
    <p class="muted rn-key">Solved: it hit 2x. Lost: the buying stopped while it was under its lead price, or it fell under half.
      Hot, on an open lead: it is still heating up.</p><div class="rn-list" id="rn-past"></div></details>
  <div class="note"><span>Leads come from on-chain trades and public market data: where KOL money and volume are moving
    right now. A lead describes what is happening, not what will happen. Not financial advice.</span></div>
</div>"""


def runners_page(data: dict, bar: str, full: bool = True) -> str:
    if bar:
        return shell("Sherlock \u00b7 UnderTheRug", "runners", bar + (RUNNERS if full else RUNNERS_USER) + FOOTER, data)
    og = {"title": "Sherlock: finding the crime before it happens \u00b7 UnderTheRug",
          "description": "Hot Solana tokens with KOL wallets moving in early, followed for a day and closed as Solved or "
                         "Lost. Free, live, no sign-in needed. Not financial advice.", "url": f"{SITE_URL}/runners"}
    seo = {"description": og["description"], "canonical": og["url"]}
    return shell("Sherlock: hot Solana tokens with KOL wallets in \u00b7 UnderTheRug", "runners",
                 PUBLIC_BAR + RUNNERS_USER + FOOTER, data, og=og, seo=seo)


# ---------------------------------------------------------------- labelling (utr label, local only)
LABEL = """<div class="container lb-page">
  <div class="home-hero"><span class="kicker">Ground truth &middot; local only</span>
    <h1>Label linked wallets</h1>
    <p class="muted lb-help">For each wallet, say whether it really belongs with the looked-up trader. Your labels go to a
      private file on this machine and become what <code>utr validate</code> (and later the AI judge) is measured against.
      Keys: <kbd>J</kbd>/<kbd>K</kbd> move, <kbd>Y</kbd> linked, <kbd>N</kbd> not linked, <kbd>U</kbd> unsure,
      <kbd>O</kbd> open on Solscan.</p></div>
  <div class="lb-bar">
    <div class="seg" id="lb-tabs" role="tablist" aria-label="Lookup"></div>
    <div class="lb-tools"><label class="lb-check"><input type="checkbox" id="lb-todo"> Unlabelled only</label>
      <div class="seg" id="lb-band" aria-label="Band"></div><span class="muted" id="lb-count"></span></div>
  </div>
  <div class="lb-progress" aria-hidden="true"><i id="lb-prog"></i></div>
  <div id="lb-list"></div>
</div>"""


def label_page(data: dict) -> str:
    return shell("Label wallets \u00b7 UnderTheRug", "label", appbar(local=True) + LABEL + FOOTER, data)


# ---------------------------------------------------------------- beta app
HOME = """<div class="container">
  <div class="home-hero">
    <span class="kicker">Signed in as <span id="h-name"></span></span>
    <h1>Whose wallets do you<br>want to see?</h1>
    <form class="bigsearch" id="h-search" role="search"><input class="field" id="h-addr" placeholder="Paste a wallet or type a KOL name" aria-label="Wallet address or KOL name" autocomplete="off" spellcheck="false">
      <button class="btn primary" type="submit">Look up</button></form>
    <div class="err" id="h-err" role="alert"></div>
    <div class="muted" id="h-left" style="font-size:14px"></div>
  </div>
  <div class="section-h"><h2>KOL wallets</h2><span>Saved reports, free to view</span></div>
  <div class="toolbar h-tools"><div class="seg" id="h-sort" role="group" aria-label="Sort KOLs">
    <button type="button" data-s="strong">Strong links</button><button type="button" data-s="pnl" title="Realized profit over 30 days, from CabalSpy">PnL</button><button type="button" data-s="az">A&ndash;Z</button></div>
    <span class="count" id="h-count"></span></div>
  <div class="kols" id="h-kols" aria-live="polite"></div>
  <div class="al-pager" id="h-kols-pager" hidden></div>
  <div class="section-h" id="h-saved-h" hidden><h2>Your saved wallets</h2><span>Named by you, only you see them</span></div>
  <div class="recent" id="h-saved" hidden></div>
  <div class="al-pager" id="h-saved-pager" hidden></div>
  <div class="section-h"><h2>Your recent lookups</h2></div>
  <div class="recent" id="h-recent"></div>
</div>"""

NOT_YET = """<div class="container"><div class="panel note-card">
  <span class="kicker">No report yet</span>
  <div class="n-who" id="n-who" hidden></div>
  <h1 id="n-h1">Look up this wallet?</h1>
  <div class="mono addr" id="n-addr"></div>
  <p id="n-msg"></p>
  <div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn primary" id="n-go" type="button">Look up this wallet</button>
    <a class="btn ghost" id="n-solscan" target="_blank" rel="noopener noreferrer">Open on Solscan &#8599;</a></div>
  <div class="err" id="n-err" role="alert"></div>
</div></div>"""

LANDING = """<div class="hero">
  <canvas id="dust" aria-hidden="true"></canvas>
  <div class="container">
    <nav class="nav">""" + BRAND + """<div class="links"><a class="hide-sm" href="#how">How it works</a><a class="hide-sm" href="#signals">Signals</a><a class="hide-sm" href="#alerts">Alerts</a><a class="hide-sm" href="#plans">Plans</a>
      <a class="hide-sm" href="#sherlock">Sherlock</a>
      <span class="nav-div hide-sm" aria-hidden="true"></span>""" + SHERLOCK_PILL + KOLS_PILL + SIGN_BTN.replace("/#signin", "#signin") + """</div></nav>
    <div class="hero-grid">
      <div>
        <span class="kicker">Case files &middot; Solana</span>
        <h1>Lift the<span>rug.</span></h1>
        <p class="sub">See the wallets a trader doesn't show you.</p>
        <p class="lead">Paste any Solana wallet. We trace its funding, transfers and trades, and rank every wallet strongly linked
          to it on-chain, each with the transactions that prove it. Then watch them: get an alert the moment several move together.</p>
        <div class="auth" id="signin">
          <button class="btn primary tg-btn" type="button" id="su-tg" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M21.9 4.3 18.7 19.4c-.2 1.1-.9 1.3-1.8.8l-4.9-3.6-2.4 2.3c-.3.3-.5.5-1 .5l.4-5 9.1-8.2c.4-.4-.1-.6-.6-.2L6.3 13 1.5 11.5c-1-.3-1-1 .2-1.5L20.6 2.8c.9-.3 1.6.2 1.3 1.5z"/></svg>Continue with Telegram</button>
          <div class="auth-or" id="su-or" hidden><span>or</span></div>
          <form class="signin" id="su-email" novalidate hidden>
            <input class="field" type="email" id="su-mail" placeholder="you@email.com" aria-label="Email address" autocomplete="email" autocapitalize="off" spellcheck="false" maxlength="254" required>
            <button class="btn ghost" type="submit" id="su-send">Email me a code</button></form>
          <form class="signin" id="su-code" novalidate hidden>
            <input class="field mono" id="su-otp" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]*" maxlength="6" placeholder="6-digit code" aria-label="6-digit code from the email" required>
            <button class="btn primary" type="submit" id="su-verify">Sign in</button></form>
          <div class="auth-wait" id="su-wait" hidden></div>
          <div class="err" id="su-err" role="alert"></div>
          <div class="fine" id="su-fine">Free to start: every scanned report, 1 new lookup a day and 2 watched clusters. No card, no password.</div>
          <form id="lg-form" method="post" action="/login" hidden><input type="hidden" id="lg-code" name="code"></form>
        </div>
      </div>
      <div class="map-wrap" id="heromapwrap">
        <div class="map-legend"><span>Closer = stronger link</span><span>Bigger = more SOL traded (30 days)</span></div>
        <svg id="heromap" viewBox="-300 -280 600 560" role="img" aria-label="Wallets linked to a top KOL"></svg>
        <div class="map-card"><b id="hm-title">A real lookup</b>
          <div class="row"><span>Strong links</span><span id="hm-s"></span></div>
          <div class="row"><span>Possible links</span><span id="hm-p"></span></div>
          <div class="row"><span>Wallets traced</span><span id="hm-n"></span></div></div>
      </div>
    </div>
  </div>
</div>


<section class="kolwall" id="kolwall" hidden>
  <div class="container kw-head">
    <span class="kicker">Recognition</span>
    <h2><span id="kw-count">1,000+</span> KOLs.<br>Recognised on sight.</h2>
    <p class="sub">Paste a wallet or type a name. Every scan starts by matching the wallet to the trader's public profile,
      so you know whose wallet you're looking at before the first transaction is read.</p>
  </div>
  <div class="kw-stage" aria-hidden="true"><div class="kw-rug" id="kw-rug"></div><div class="kw-tag" id="kw-tag" hidden></div></div>
</section>
<div class="proof two"><div class="container">
  <div class="p" id="txstat"><b><span id="txcount">200,000+</span><em> txs</em></b><span>transactions analysed so far, every one a click away on Solscan</span></div>
  <div class="p"><b>1&ndash;4<em> min</em></b><span>for a first lookup, watching every wallet as it's checked; a refresh only reads what's new</span></div>
</div></div>
<div class="container">
  <section class="block" id="how"><span class="kicker">How it works</span><h2>Paste a wallet.<br>Watch it unravel.</h2>
    <p class="sub">A lookup reads a year of history, follows the money out and back, and compares trades second by second. You see every wallet as it's checked.</p>
    <div class="steps3">
      <div class="s"><div class="n">01</div><h4>Paste a wallet</h4><p>Any Solana address: a trader you follow, a token's dev, a wallet you're curious about.</p></div>
      <div class="s"><div class="n">02</div><h4>Watch it trace</h4><p>Funding, transfers and trades are followed live; every wallet found, linked or ruled out shows up as it happens.</p></div>
      <div class="s"><div class="n">03</div><h4>Review, then watch</h4><p>Links ranked strongest first, each with a plain-language reason and the transactions to check it. Save the wallet or watch the whole cluster for alerts.</p></div>
    </div></section>
  <section class="block" id="signals"><span class="kicker">Signals</span><h2>Five ways wallets<br>give each other away.</h2>
    <p class="sub">One signal can be a coincidence. A strong link is several independent ones pointing at the same wallet.</p>
    <div class="signals">
      <div class="sig"><svg viewBox="0 0 120 64"><use href="#g-funding"/></svg><h4>Funding</h4><p>One wallet paid for the other, especially when it was brand new.</p></div>
      <div class="sig"><svg viewBox="0 0 120 64"><use href="#g-direct_transfer"/></svg><h4>Back and forth</h4><p>Repeated transfers in both directions, not one-off payments.</p></div>
      <div class="sig"><svg viewBox="0 0 120 64"><use href="#g-distribution"/></svg><h4>Batch sends</h4><p>A bag split across several wallets in the same minute.</p></div>
      <div class="sig"><svg viewBox="0 0 120 64"><use href="#g-shared_sweep"/></svg><h4>Same destination</h4><p>Different wallets emptying into one place.</p></div>
      <div class="sig"><svg viewBox="0 0 120 64"><use href="#g-co_trading"/></svg><h4>Trading in sync</h4><p>The same tokens bought and sold within seconds, again and again.</p></div>
    </div>
    <div class="soon"><span class="stamp-tag big" aria-label="New">New</span>
      <div><h4>A second opinion on possible links</h4>
        <p>An AI review of each possible link in plain English: amounts, direction and timing weighed together, citing the
          transactions it relied on. It can move a wallet one step up or down, never add one.</p></div></div></section>
  <section class="block" id="alerts"><span class="kicker">Alerts</span><h2>When the side wallets move,<br>you hear first.</h2>
    <p class="sub">Save a trader and their strong links as a cluster. When several of those wallets trade the same token within
      minutes, you get pinged, usually a second or two after the trade lands on-chain.</p>
    <div class="steps3">
      <div class="s"><div class="n">Clusters</div><h4>Watch the wallets, not the feed</h4><p>One trader or up to ten in a cluster, with every strong side wallet. New wallets they fund can join automatically; rule out any you don't trust.</p></div>
      <div class="s"><div class="n">Your rule</div><h4>Only the moves that matter</h4><p>Pick how many wallets, how fast, and the smallest trade that counts. Memecoins only by default; sells too if you want them.</p></div>
      <div class="s"><div class="n">Instant</div><h4>On the site and on Telegram</h4><p>A toast and a sound on any page you have open, and a message from the bot with the chart and the contract address.</p></div>
    </div></section>
  <section class="block" id="sherlock"><span class="kicker">Sherlock &middot; free, no sign-in</span><h2>Finding the crime<br>before it happens.</h2>
    <p class="sub">Sherlock watches every hot Solana token for one thing: KOL wallets moving in while it's still early.
      Most of the feed is noise. Sherlock skips it and opens a lead only when the money lines up.</p>
    <div class="steps3">
      <div class="s"><div class="n">The lead</div><h4>Hot, with KOL wallets in</h4><p>A token trading hard on 5-minute volume, bought by tracked
        KOL wallets or held by their side wallets. You see the market cap at the lead and the traders in.</p></div>
      <div class="s"><div class="n">The case</div><h4>Followed for a day</h4><p>Every lead stays open while it's moving, up to 24 hours,
        then closes with a stamp: <span class="stamp-tag xs">Solved</span> if it hit 2x, <span class="stamp-tag xs warn">Lost</span> if
        the buying stopped under water. The losses stay on the board too.</p></div>
      <div class="s"><div class="n">The ping</div><h4>On the page, or on Telegram</h4><p>Leave the page open for a toast and a sound
        on each new lead. Sign in to get every lead from our Telegram bot as well.</p></div>
    </div>
    <div class="closing-cta"><a class="btn primary" href="/runners">Open Sherlock</a>
      <span class="muted">Live now. Not financial advice.</span></div></section>
  <section class="block" id="plans"><span class="kicker">Plans</span><h2>Free to start.<br>Pay for fresh data.</h2>
    <p class="sub">Every scanned report is free to open, as often as you like. Paid plans keep the side wallets up to date
      every day and add more lookups and clusters.</p>
    <div class="steps3 plans">
      <div class="s"><div class="n">Rookie &middot; free</div><h4>$0</h4><ul>
        <li>Every scanned KOL report, refreshed weekly</li><li>1 new lookup a day</li>
        <li>2 watched clusters, buy alerts on the site and Telegram</li><li>Export and private wallet names</li></ul></div>
      <div class="s pick"><div class="n">Detective <span class="pl-launch">Launch price</span></div><h4 class="pl-price"><s class="pl-was">$15</s>$4.99<small>/month</small></h4><ul>
        <li>Reports refreshed daily, new side wallets as they're funded</li><li>2 new lookups a day</li>
        <li>5 watched clusters, sell alerts too</li></ul></div>
      <div class="s"><div class="n">Chief <span class="pl-launch">Launch price</span></div><h4 class="pl-price"><s class="pl-was">$45</s>$14.99<small>/month</small></h4><ul>
        <li>Everything in Detective</li><li>10 new lookups a day, front of the queue</li><li>20 watched clusters</li></ul></div>
    </div>
    <p class="muted plans-note">{PLANS_NOTE}</p></section>
  <div class="closing"><h2>Trade the person, not the token.</h2>
    <p>Evidence, not accusations: a strong link means on-chain activity ties wallets together. It never proves who owns them, and we never say it does.</p>
    <div class="closing-cta" id="join"><a class="btn primary" href="#signin">Sign up free</a>
      <a class="btn ghost" href="https://x.com/{XH}" target="_blank" rel="noopener noreferrer">Follow @{XH}</a></div></div>
</div>"""


LANDING = LANDING.replace("{XH}", X_HANDLE)


PLANS_SOON = "Paid plans start after the beta. Founding testers get Detective free for 3 months."
PLANS_PAY = ("Pay with USDC or SOL on Solana, from any wallet: 1 month, or 3 or 12 months at 10% or 20% off. No card, no "
             "subscription: a plan simply ends unless you top it up. Founding testers get Detective free for 3 months.")


def landing_page(demo: list | None, counts: dict | None, error: str | None = None, showcase: dict | None = None,
                 kol_count: int | None = None, tx_count: int | None = None, faces: list | None = None,
                 signup: dict | None = None, pay: bool = False) -> str:
    body = LANDING.replace("{PLANS_NOTE}", PLANS_PAY if pay else PLANS_SOON)
    return shell("UnderTheRug: see the wallets a trader doesn't show you", "landing", body + FOOTER,
                 {"demo": demo or [], "demo_counts": counts or {}, "error": error, "showcase": showcase,
                  "kol_count": kol_count, "tx_count": tx_count, "faces": faces or [],
                  "signup": signup or {}})


def home_page(data: dict, bar: str) -> str:
    return shell("UnderTheRug", "home", bar + HOME + FOOTER, data)


def not_yet_page(data: dict, bar: str) -> str:
    return shell("Look up \u00b7 UnderTheRug", "notyet", bar + NOT_YET, data)


def message_page(text: str, bar: str = "") -> str:
    body = (bar or f'<header class="appbar"><div class="container nav">{BRAND}</div></header>') + \
        f'<div class="container"><div class="panel note-card"><h1>{_esc(text)}</h1><p><a class="txs" href="/">Back home</a></p></div></div>'
    return shell("UnderTheRug", "message", body, {})
