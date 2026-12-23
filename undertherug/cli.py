"""CLI: `utr funding <ADDRESS> [--fixture FILE] [--json] [--db FILE]`."""
from __future__ import annotations

import argparse
import json
import sys

from .addresses import is_valid_address
from .config import load_config
from .funding import build_funding_graph
from .hubs import HubRegistry
from .links import build_link_report
from .render import render_links, render_tree
from .sources import FixtureSource, HeliusSource, SourceError


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="utr", description="UnderTheRug side-wallet finder")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("funding", help="funding tree around a wallet (build-order step 1)")
    lk = sub.add_parser("links", help="funding + direct transfers + shared sweep destinations (step 2)")
    sc = sub.add_parser("score", help="ranked candidates with scores and evidence (step 3)")
    vw = sub.add_parser("view", help="local web page of a lookup's ranked candidates and evidence")
    for f in (f, lk, sc, vw):
        _common(f)
    vw.add_argument("--from", dest="from_file", help="a saved `utr links --json` file (no API calls)")
    vw.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1: this machine only)")
    vw.add_argument("--port", type=int, default=8765, help="port (default 8765; 0 = any free port)")
    vw.add_argument("--open", action="store_true", help="open the page in the default browser")
    vw.add_argument("--out", help="write the page to this HTML file instead of serving it")
    vw.add_argument("--dir", help="browse a `utr refresh` output folder (its index.json and reports)")
    vw.add_argument("--name", help="how to call the looked-up wallet on the page, e.g. its KOL name")
    rf = sub.add_parser("refresh", help="look up every wallet in a list and save each report")
    rf.add_argument("list", help="text file: one address per line, optional name; # comments")
    rf.add_argument("--out", default="reports", help="folder for <address>.json reports + index.json (default reports/)")
    rf.add_argument("--config")
    rf.add_argument("--fixture", help="offline JSON fixture instead of live Helius")
    rf.add_argument("--hubs", help="alternate hubs TOML")
    rf.add_argument("--sol-price", type=float, help="SOL price in USD for the deep scan's $ cut")
    rf.add_argument("--cache", help="history cache file (default for live lookups: .utr_cache.sqlite)")
    rf.add_argument("--no-cache", action="store_true", help="don't read or write the history cache")
    rf.add_argument("--refresh", action="store_true", help="look up again even when a cached report is fresh")
    rf.add_argument("--max-calls", type=int, help="stop starting new lookups once the run has used this many API calls")
    rf.add_argument("--json", action="store_true", help="print the index as JSON")
    ks = sub.add_parser("kols", help="KOL names and avatars from CabalSpy (CABALSPY_API_KEY)")
    ks.add_argument("action", choices=["sync", "show"], help="sync: fetch the list and avatars; show: what's stored")
    ks.add_argument("--types", default="kol", help="comma list of kol,smart,whale (default kol)")
    ks.add_argument("--dir", default="kols", help="where the list and avatars are kept (default kols/)")
    ks.add_argument("--no-avatars", action="store_true", help="don't download avatars")
    ks.add_argument("--demo", action="store_true", help="CabalSpy's keyless demo server (5 sample rows)")
    sv = sub.add_parser("serve", help="private beta web app: invite codes, daily lookups, live progress")
    sv.add_argument("--invites", default="beta.local.toml", help="invite codes TOML (see beta.example.toml)")
    sv.add_argument("--reports", default="reports", help="`utr refresh` folder shown as the KOL list")
    sv.add_argument("--usage", default="beta_usage.sqlite", help="per-invite daily counts and lookup log")
    sv.add_argument("--watch", default="watch.sqlite", help="saved clusters, alerts and Telegram links")
    sv.add_argument("--config")
    sv.add_argument("--fixture", help="offline JSON fixture instead of live Helius (local testing)")
    sv.add_argument("--hubs", help="alternate hubs TOML")
    sv.add_argument("--cache", help="history cache file (default for live lookups: .utr_cache.sqlite)")
    sv.add_argument("--no-cache", action="store_true")
    sv.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1; put an HTTPS proxy in front)")
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--behind-proxy", action="store_true",
                    help="trust X-Forwarded-Proto / CF-Connecting-IP from the proxy (secure cookies, per-client limits)")
    sc.add_argument("--from", dest="from_file", help="re-score a saved `utr links --json` file (no API calls)")
    sc.add_argument("--top", type=int, default=30, help="candidates to show (default 30)")
    va = sub.add_parser("validate", help="score saved lookups against a ground-truth TOML")
    va.add_argument("truth", help="e.g. validation/known_links.local.toml")
    va.add_argument("files", nargs="+", help="`utr links --json` outputs")
    va.add_argument("--labels", help="labels from `utr label` (default: labels.local.json next to TRUTH, if present)")
    va.add_argument("--config")
    idn = sub.add_parser("identify", help="add known identities (Helius: exchanges, protocols, people) to saved lookups")
    idn.add_argument("files", nargs="+", help="saved lookups to update in place")
    idn.add_argument("--cache", help="history cache (default .utr_cache.sqlite)")
    idn.add_argument("--no-cache", action="store_true")
    idn.add_argument("--config")
    lb = sub.add_parser("label", help="local page to label ranked wallets as linked / not linked (ground truth)")
    lb.add_argument("files", nargs="+", help="saved lookups (`utr links --json` outputs or reports/*.json)")
    lb.add_argument("--labels", default="validation/labels.local.json", help="where labels are saved")
    lb.add_argument("--truth", default="validation/known_links.local.toml", help="show what the truth file already says")
    lb.add_argument("--bands", default="likely,possible", help="bands to label (default likely,possible)")
    lb.add_argument("--port", type=int, default=8766)
    lb.add_argument("--open", action="store_true", help="open the page in your browser")
    lb.add_argument("--config")
    ins = sub.add_parser("inspect", help="debug: show one wallet's recent txs as the tool sees them")
    ins.add_argument("address")
    ins.add_argument("--limit", type=int, default=100, help="txs to show (100 per API call)")
    ins.add_argument("--fixture")
    ins.add_argument("--config")
    args = p.parse_args(argv)
    if args.cmd == "inspect":
        return _inspect(args)
    if args.cmd == "refresh":
        return _refresh(args)
    if args.cmd == "serve":
        return _serve_beta(args)
    if args.cmd == "kols":
        return _kols(args)
    if args.cmd == "view" and args.dir:
        from .view import serve_dir
        return serve_dir(args.dir, load_config(args.config).scoring, args.host, args.port, open_browser=args.open)
    if args.cmd == "validate":
        from .validate_cmd import validate_files
        text, _ = validate_files(args.truth, args.files, load_config(args.config).scoring, args.labels)
        print(text)
        return 0
    if args.cmd == "identify":
        return _identify(args)
    if args.cmd == "label":
        from .label_view import serve_labels
        return serve_labels(args.files, args.labels, args.truth, load_config(args.config).scoring,
                            [b.strip() for b in args.bands.split(",") if b.strip()], port=args.port, open_browser=args.open)
    return _run(args)


def _inspect(args) -> int:
    from .inspect_cmd import inspect_wallet
    cfg = load_config(args.config)
    hubs = HubRegistry.load()
    try:
        if args.fixture:
            src = FixtureSource.from_file(args.fixture)
            print(inspect_wallet(src, args.address, cfg, hubs, limit=args.limit, now_ts=src.latest_ts + 60))
        else:
            print(inspect_wallet(HeliusSource(cfg.helius), args.address, cfg, hubs, limit=args.limit))
    except SourceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _open_sources(args, cfg):
    """(source, cache, solscan, now_ts, labels) for a lookup: a fixture (frozen in time, no cache unless
    --cache) or live Helius (+ Solscan when its key is set) with the history cache. Raises SourceError."""
    if args.fixture:
        source = FixtureSource.from_file(args.fixture)
        cache = None
        if args.cache and not args.no_cache:
            from .cache import Cache
            cache = Cache(args.cache)
        return source, cache, None, source.latest_ts + 60, source.labels
    source = HeliusSource(cfg.helius)
    cache = None
    if not args.no_cache:
        from .cache import Cache
        cache = Cache(args.cache or ".utr_cache.sqlite")
    solscan = None
    if cfg.solscan.api_key:
        from .sources import SolscanSource
        solscan = SolscanSource(cfg.solscan)
    return source, cache, solscan, None, {}


def _view_live(args, cfg) -> int:
    """`utr view ADDRESS`: serve a progress page at once, run the lookup behind it, then show the results."""
    from .refresh import lookup
    from .view import LiveLookup, serve_live
    if not args.fixture and not is_valid_address(args.address):
        print(f"error: not a valid Solana address: {args.address}", file=sys.stderr)
        return 2
    if args.max_hops is not None:
        cfg = cfg.with_overrides(graph={"max_hops": args.max_hops})
    if args.sol_price is not None:
        cfg = cfg.with_overrides(collect={"sol_usd": args.sol_price})
    try:
        source, cache, solscan, now_ts, labels = _open_sources(args, cfg)
    except SourceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    hubs = HubRegistry.load(args.hubs)

    def run(progress):
        if not args.fixture:  # name and picture from the saved KOL list (no API call) before the scan
            from .kols import match_wallet
            progress.matched(*match_wallet(args.address))
        rep, cached = lookup(args.address, cfg, hubs, source=source, cache=cache, solscan=solscan, now_ts=now_ts,
                             refresh=args.refresh, progress=progress)
        return rep, labels, cached

    from .kols import default_db
    db = default_db()
    name = args.name or labels.get(args.address) or ((db.profile(args.address) or {}).get("name") if db else None)
    if name:
        labels = {**labels, args.address: name}
    live = LiveLookup(args.address, run, cfg.scoring, cfg, name=name)
    live.profile = (db.profile(args.address) if db else None) or {}
    return serve_live(live, args.host, args.port, open_browser=args.open)


def _identify(args) -> int:
    """Add `identities` to saved lookups (one Helius call per 100 candidates, cached 30 days). Scoring then leaves
    out the ones Helius names as exchanges / protocols; `utr validate` and `utr label` see the change offline."""
    import os
    from .identity import fetch_identities, is_service
    cfg = load_config(args.config)
    try:
        source = HeliusSource(cfg.helius)
    except SourceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    cache = None
    if not args.no_cache:
        from .cache import Cache
        cache = Cache(args.cache or ".utr_cache.sqlite")
    for path in args.files:
        try:
            rep = json.load(open(path))
        except (OSError, ValueError):
            print(f"{path}: skipped (not readable JSON)", file=sys.stderr)
            continue
        if not isinstance(rep, dict) or "candidates" not in rep:
            print(f"{path}: skipped (not a lookup)", file=sys.stderr)
            continue
        try:
            ids = fetch_identities(source, [c["address"] for c in rep["candidates"]], cache=cache)
        except SourceError as e:
            print(f"{path}: {e}", file=sys.stderr)
            return 1
        rep["identities"] = ids
        st = os.stat(path)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(rep, f)
        os.replace(tmp, path)
        os.utime(path, (st.st_atime, st.st_mtime))  # keep the lookup's date: pages show a report's age from it
        svc = [v for v in ids.values() if is_service(v)]
        print(f"{path}: {len(rep['candidates'])} wallets checked, {len(ids)} known, {len(svc)} services left out"
              + "".join(f"\n  service: {v.get('name')} ({v.get('category')})" for v in svc))
    return 0


def _kols(args) -> int:
    import os
    from .kols import KolDB, KolError, fetch_list
    db = KolDB(args.dir)
    if args.action == "show":
        with_av = sum(1 for r in db.rows.values() if r.get("avatar"))
        print(f"{len(db.rows)} wallets, {with_av} with avatars" + (f", fetched {db.fetched_at}" if db.fetched_at else ""))
        for r in list(db.rows.values())[:20]:
            print(f"  {r['address']}  {r.get('name') or '?'}" + (f"  @{r['handle']}" if r.get("handle") else ""))
        return 0
    types = tuple(t.strip() for t in args.types.split(",") if t.strip())
    try:
        rows = fetch_list(os.environ.get("CABALSPY_API_KEY", "") or None, types=types, demo=args.demo)
    except KolError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    db.save(rows)
    print(f"{len(rows)} wallets saved to {db.path}", file=sys.stderr)
    if not args.no_avatars:
        st = db.download_avatars(log=lambda s: print("  avatar " + s, file=sys.stderr))
        print(f"avatars: {st['downloaded']} downloaded, {st['already']} already had, {st['rejected']} rejected, "
              f"{st['failed']} failed", file=sys.stderr)
    return 0


def _serve_beta(args) -> int:
    import os
    import secrets as _secrets
    from .app import BetaApp, Invites, LiveBackend, Usage, make_server
    cfg = load_config(args.config)
    try:
        invites = Invites(args.invites)
    except (OSError, ValueError) as e:
        print(f"error: invites: {e} (copy beta.example.toml to {args.invites})", file=sys.stderr)
        return 2
    secret = os.environ.get("UTR_SECRET", "")
    local = args.host in ("127.0.0.1", "localhost", "::1")
    if len(secret) < 32:
        if not local and not args.behind_proxy:
            print("error: set UTR_SECRET (32+ random characters) before serving beyond this machine:\n"
                  "  python3 -c 'import secrets; print(secrets.token_urlsafe(48))'", file=sys.stderr)
            return 2
        if args.behind_proxy:
            print("error: set UTR_SECRET (32+ random characters); sessions must survive restarts on a server",
                  file=sys.stderr)
            return 2
        secret = _secrets.token_urlsafe(48)
        print("note: UTR_SECRET not set; using a temporary secret (sign-ins reset when this stops)", file=sys.stderr)
    try:
        source, cache, solscan, now_ts, _ = _open_sources(args, cfg)
    except SourceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    hubs = HubRegistry.load(args.hubs)
    backend = LiveBackend(cfg, hubs, source, cache, solscan, now_ts, args.reports)
    from .watch import WatchStore, from_env
    from .kols import default_db

    def kol_rows():
        db = default_db()
        return db.rows if db is not None else {}
    from .prices import sol_usd
    watcher = from_env(WatchStore(args.watch), hubs, cfg.helius.api_key, cfg.helius.base_url, source=source,
                       kols=kol_rows, token_info=solscan.token_meta if solscan is not None else None,
                       sol_price=lambda: sol_usd(cfg, cache)[0]).start()
    print("alerts: " + ("live trades via Helius webhook" if watcher.hook_secret and watcher.public_url and watcher.webhooks
                        else "saved clusters only (set UTR_PUBLIC_URL and UTR_HELIUS_WEBHOOK_SECRET for live trades)")
          + ("; Telegram bot on" if watcher.telegram else "; Telegram off (set TELEGRAM_BOT_TOKEN)"), file=sys.stderr)
    app = BetaApp(backend, invites, Usage(args.usage), secret.encode(), trust_proxy=args.behind_proxy, watch=watcher).start()
    from .signup import daily_cap, mailer_from_env
    app.mailer = mailer_from_env()
    print("sign-up: " + ("Telegram" if watcher.telegram else "no Telegram (needs TELEGRAM_BOT_TOKEN)") + ", "
          + ("email codes" if app.mailer else "no email (set UTR_SMTP_HOST and UTR_MAIL_FROM)")
          + f"; up to {daily_cap()} new accounts a day", file=sys.stderr)
    if os.environ.get("UTR_RUNNERS", "on").strip().lower() not in ("off", "0", "no"):
        from pathlib import Path
        from .runners import HttpMarket, RunnerStore, Runners   # daily runner board (admin-only /runners)
        swaps = first_swaps = None
        if cfg.solscan.api_key:   # hot tokens' swaps (runners.SWAP_*); its own client: one retry, the scan never waits long
            import functools
            from .sources import SolscanSource
            swaps = SolscanSource(cfg.solscan, max_retries=1).token_swaps
            # the bundle log's oldest swaps (runners.BUNDLE_*): a client of its own, never sharing the hot-swap thread's
            first_swaps = functools.partial(SolscanSource(cfg.solscan, max_retries=1).token_swaps, oldest_first=True)
        app.start_runners(Runners(RunnerStore(Path(args.watch).with_name("runners.sqlite")), HttpMarket(),
                                  wallets=app.runner_wallets, holders=getattr(source, "token_holders", None),
                                  swaps=swaps, first_swaps=first_swaps,
                                  balances=getattr(source, "token_balances", None)))
        print("runners: board on (admin-only /runners; UTR_RUNNERS=off turns it off)", file=sys.stderr)
    from .judge import Judge, JudgeStore
    judge = Judge.from_env(JudgeStore(app.usage.path))
    if judge is not None:
        app.start_judge(judge)
    print("AI judge: " + (f"on ({judge.model}, {judge.workers} at once, up to {judge.per_day} wallets a day)" if judge
                          else "off (set UTR_JUDGE_MODEL and ANTHROPIC_API_KEY)"), file=sys.stderr)
    from .payments import from_env as payments_from_env
    try:
        pay = payments_from_env(app.usage, source, sol_price=lambda: sol_usd(cfg, cache)[0], notify=app.tell_admins,
                                tell_user=app.tell_user, receipt=app.send_receipt, site_url=watcher.site_url)
    except ValueError as e:
        print(f"error: payments off: {e}", file=sys.stderr)
        pay = None
    if pay is not None:
        app.start_payments(pay)
    print("payments: " + (f"USDC/SOL to {pay.wallet[:4]}…{pay.wallet[-4:]}, checked with Helius" if pay
                          else "off (set UTR_PAY_WALLET)"), file=sys.stderr)
    admin_token = os.environ.get("TELEGRAM_ADMIN_BOT_TOKEN", "").strip()
    if admin_token and admin_token == os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
        print("error: TELEGRAM_ADMIN_BOT_TOKEN is the alerts bot's token; make a second bot with @BotFather "
              "(admin bot off)", file=sys.stderr)
    elif admin_token:
        from .admin_bot import AdminBot
        from .watch import Telegram
        app.admin_bot = AdminBot(Telegram(admin_token), app.usage.path, site_url=watcher.site_url,
                                 log=lambda m: print(m, file=sys.stderr, flush=True)).attach(app).start()
        print("admin bot: on", file=sys.stderr)
        app.start_buildlog()  # one build-log post a day to the admin bot (buildlog/posts.md)
    try:
        srv = make_server(app, args.host, args.port)
    except OSError as e:
        print(f"error: cannot serve on {args.host}:{args.port}: {e}", file=sys.stderr)
        return 1
    print(f"UnderTheRug beta: http://{'localhost' if local else args.host}:{srv.server_address[1]}/  (Ctrl+C to stop)",
          file=sys.stderr)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


def _refresh(args) -> int:
    from .refresh import load_list, refresh_list, totals_line
    cfg = load_config(args.config)
    if args.sol_price is not None:
        cfg = cfg.with_overrides(collect={"sol_usd": args.sol_price})
    try:
        entries, problems = load_list(args.list)
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    for p in problems:
        print(f"warning: {args.list} {p}", file=sys.stderr)
    if not entries:
        print("error: no valid addresses in the list", file=sys.stderr)
        return 2
    hubs = HubRegistry.load(args.hubs)
    try:
        source, cache, solscan, now_ts, _ = _open_sources(args, cfg)
    except SourceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"refreshing {len(entries)} wallets into {args.out}/", file=sys.stderr)
    try:
        index = refresh_list(entries, cfg, hubs, args.out, source=source, cache=cache, solscan=solscan,
                             now_ts=now_ts, refresh=args.refresh, max_calls=args.max_calls, list_name=args.list)
    except KeyboardInterrupt:
        print(f"interrupted; finished wallets are in {args.out}/index.json", file=sys.stderr)
        return 130
    print(json.dumps(index, indent=2) if args.json else totals_line(index), flush=True)
    print(f"browse: utr view --dir {args.out}", file=sys.stderr)
    return 1 if index["totals"]["error"] else 0


def _common(f: argparse.ArgumentParser) -> None:
    f.add_argument("address", nargs="?" if f.prog.endswith((" score", " view")) else None)
    f.add_argument("--config", help="TOML config overrides (see config.example.toml)")
    f.add_argument("--fixture", help="offline JSON fixture instead of live Helius")
    f.add_argument("--hubs", help="alternate hubs TOML")
    f.add_argument("--max-hops", type=int)
    f.add_argument("--sol-price", type=float, help="SOL price in USD for the deep scan's $ cut (config: collect.sol_usd)")
    f.add_argument("--json", action="store_true", help="print machine-readable JSON")
    f.add_argument("--no-links", action="store_true", help="omit explorer URLs from text output")
    f.add_argument("--db", help="persist wallets/edges/lookup to this SQLite file")
    f.add_argument("--cache", help="history cache file (default for live lookups: .utr_cache.sqlite)")
    f.add_argument("--no-cache", action="store_true", help="don't read or write the history cache")
    f.add_argument("--refresh", action="store_true", help="ignore a cached finished report and look up again")


def _run(args) -> int:

    cfg = load_config(args.config)
    if args.cmd in ("score", "view") and args.from_file:
        with open(args.from_file) as fh:
            rep = json.load(fh)
        return (_view if args.cmd == "view" else _score)(rep, cfg, args, {})
    if args.address is None:
        print(f"error: address is required (or --from FILE for {args.cmd})", file=sys.stderr)
        return 2
    if args.cmd == "view" and not args.out:
        return _view_live(args, cfg)
    if args.max_hops is not None:
        cfg = cfg.with_overrides(graph={"max_hops": args.max_hops})
    if args.sol_price is not None:
        cfg = cfg.with_overrides(collect={"sol_usd": args.sol_price})
    hubs = HubRegistry.load(args.hubs)

    labels: dict[str, str] = {}
    now_ts = None
    solscan = None
    cache = None
    if args.fixture:
        source = FixtureSource.from_file(args.fixture)
        if args.cache and not args.no_cache:
            from .cache import Cache
            cache = Cache(args.cache)
        labels = source.labels
        now_ts = source.latest_ts + 60  # fixtures are frozen in time
    else:
        if not is_valid_address(args.address):
            print(f"error: not a valid Solana address: {args.address}", file=sys.stderr)
            return 2
        try:
            source = HeliusSource(cfg.helius)
        except SourceError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        if not args.no_cache:  # live only by default: fixtures are frozen in time
            from .cache import Cache
            cache = Cache(args.cache or ".utr_cache.sqlite")
        if cfg.solscan.api_key and args.cmd in ("links", "score", "view"):
            from .sources import SolscanSource
            solscan = SolscanSource(cfg.solscan)

    if cache is not None and args.cmd in ("links", "score", "view") and not args.refresh:
        import time as _t
        key = _config_key(cfg)
        saved = cache.result(args.address, key, max_age_s=cfg.collect.result_max_age_hours * 3600,
                             now=int(now_ts if now_ts is not None else _t.time()))
        if saved is not None:
            from .identity import ensure_identities
            saved = ensure_identities(saved, source, cache=cache)
            print(f"(cached report from {saved['cached_result']['age_hours']} h ago; --refresh to look up again)",
                  file=sys.stderr)
            if args.cmd in ("score", "view"):
                return (_view if args.cmd == "view" else _score)(saved, cfg, args, labels)
            if args.json:
                print(json.dumps(saved, indent=2))
            else:
                print(f"cached report: {len(saved['candidates'])} candidates; use --json or `utr score` to view",
                      file=sys.stderr)
            return 0

    try:
        if args.cmd in ("links", "score", "view"):
            result = build_link_report(source, args.address, cfg, hubs, now_ts=now_ts, solscan=solscan, cache=cache)
            if cache is not None:
                import time as _t
                cache.save_result(args.address, _config_key(cfg), result.to_dict(),
                                  now=int(now_ts if now_ts is not None else _t.time()))
        else:
            result = build_funding_graph(source, args.address, cfg, hubs, now_ts=now_ts)
    except SourceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if args.db:
        from .db import connect, save_funding_graph, save_link_report
        (save_link_report if args.cmd in ("links", "score", "view") else save_funding_graph)(connect(args.db), result)

    if args.cmd in ("score", "view"):
        return (_view if args.cmd == "view" else _score)(result.to_dict(), cfg, args, labels)

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    elif args.cmd == "links":
        print(render_links(result, labels, links=not args.no_links))
    else:
        print(render_tree(result, labels, links=not args.no_links))
    return 0


def _config_key(cfg) -> str:
    """Results depend on the config (windows, caps, thresholds): cache them per config, minus secrets."""
    import hashlib
    from dataclasses import asdict
    d = asdict(cfg)
    d["helius"].pop("api_key", None)
    d["solscan"].pop("api_key", None)
    return hashlib.sha256(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _view(rep: dict, cfg, args, labels: dict[str, str]) -> int:
    from .view import build_view, render_page, serve
    if getattr(args, "name", None):
        labels = {**labels, rep["target"]: args.name}
    from .kols import default_db
    data = build_view(rep, cfg.scoring, labels, kols=default_db())
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(render_page(data, inline=True))
        print(f"wrote {args.out} ({len(data['ranked'])} candidates)", file=sys.stderr)
        return 0
    return serve(data, args.host, args.port, open_browser=args.open)


def _score(rep: dict, cfg, args, labels: dict[str, str]) -> int:
    from .render import render_scored
    from .score import score_report
    ranked = score_report(rep, cfg.scoring, top=args.top)
    if args.json:
        print(json.dumps({"target": rep["target"], "api_calls": rep.get("api_calls"), "ranked": ranked,
                          "service_accounts": rep.get("service_accounts", [])}, indent=2))
    else:
        print(render_scored(rep["target"], ranked, labels, links=not args.no_links,
                            deep_scan=rep.get("deep_scan"), year_scan=rep.get("year_scan"),
                            recent_scan=rep.get("recent_scan")), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
