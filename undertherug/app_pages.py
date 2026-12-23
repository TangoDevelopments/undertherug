"""Beta-app pages (`app.py`): thin wrappers over the shared templates in `pages.py`."""
from __future__ import annotations

from . import pages


def bar(app, inv) -> str:
    left = app.allowance(inv)
    allowance = "Unlimited lookups" if left is None else f"{left} of {inv.daily_lookups} lookups left today"
    return pages.appbar(search=True, who=inv.name, allowance=allowance, alerts=app.watch is not None, admin=inv.admin)


def alerts(app, inv) -> str:
    return pages.alerts_page(app.alerts_data(inv), bar(app, inv))


def plan(app, inv) -> str:
    return pages.plan_page(app.plan_data(inv), bar(app, inv))


def admin(app, inv) -> str:
    return pages.admin_page(app.admin_data(inv), bar(app, inv))


def public_report(app, inv, data: dict, card: str | None = None) -> str:
    """A saved report for a signed-out visitor: the results page with sign-up prompts instead of Watch and Refresh."""
    from .plans import DEFAULT_PLAN, PLANS
    free = PLANS[DEFAULT_PLAN]
    data = dict(data, guest=True, rookie={"lookups": free.daily_lookups, "clusters": free.clusters})
    return pages.public_report_page(data, bar(app, inv) if inv is not None else "", card)


def kols(app, inv, data: dict) -> str:
    """Every KOL with a report (/kols), for anyone: cards open the public reports."""
    return pages.kols_page(dict(data, guest=inv is None), bar(app, inv) if inv is not None else "")


def public_missing(app, inv, address: str | None) -> str:
    """No public report here: a wallet nobody has scanned yet (or one kept private), or an old link that's gone."""
    return pages.public_missing_page(address, bar(app, inv) if inv is not None else "")


def runners(app, inv, full: bool = True) -> str:
    data = app.runners_data(full)
    if inv is None:   # signed out: the same leads; Telegram and Alerts need an account (sign-up prompts instead)
        data.update(guest=True, alerts=False, telegram={"configured": True, "guest": True})
        return pages.runners_page(data, "", full)
    if not full:
        data["telegram"] = app.sherlock_tg(inv.id)
        data["alerts"] = app.watch is not None   # the empty state points to /alerts (track specific KOLs)
    return pages.runners_page(data, bar(app, inv), full)


def leaderboard(app, inv, period: str) -> str:
    return pages.leaderboard_page(app.leaderboard(period), bar(app, inv))


def login(app, error: str | None) -> str:
    demo, counts, show = app.landing_demo()
    db = app.kols()
    return pages.landing_page(demo, counts, error, show, len(db.rows) if db is not None else None, app.tx_count(),
                              app.faces(), app.signup_options(), pay=app.pay is not None)


def home(app, inv) -> str:
    """First page of KOL cards (most strong links first) and saved wallets; later pages come from /api/home/*."""
    db = app.kols()
    data = {"name": inv.name, "left": app.allowance(inv), "daily": inv.daily_lookups, "kols": app.home_kols("strong", 1),
            "recent": [dict(r, **_who(app, db, r["address"], inv)) for r in app.usage.recent(inv.id)], "queue": len(app.order),
            "saved": app.home_saved(inv, 1)}
    return pages.home_page(data, bar(app, inv))


def not_yet(app, inv, address: str, job) -> str:
    data = {"address": address, "left": app.allowance(inv), "who": _who(app, app.kols(), address, inv),
            "failed": job.error if job is not None and job.status == "error" else None}
    return pages.not_yet_page(data, bar(app, inv))


def live(app, inv, address: str) -> str:
    db = app.kols()
    prof = (db.profile(address) if db is not None else None) or {}
    return pages.live_page({"target": address, "name": app.names().get(address) or prof.get("name") or app.my_name(inv, address),
                            "profile": prof,
                            "progress": f"/api/progress/{address}"}, bar=bar(app, inv))


def results(app, inv, data: dict, card: str | None = None) -> str:
    return pages.results_page(data, bar=bar(app, inv), og=pages.report_og(data, card))


def message(text: str, app=None, inv=None) -> str:
    return pages.message_page(text, bar(app, inv) if app is not None and inv is not None else "")


def _who(app, db, address: str, inv=None) -> dict:
    """Name and picture for a wallet when it's a known KOL (your list or CabalSpy), else the tester's own name for
    it (private: only on their pages), else nothing."""
    prof = (db.profile(address) if db is not None else None) or {}
    name = app.names().get(address) or prof.get("name")
    if name:
        return {"name": name, "avatar": prof.get("avatar"), "handle": prof.get("handle")}
    mine = app.my_name(inv, address)
    return {"name": mine, "mine": True} if mine else {}
