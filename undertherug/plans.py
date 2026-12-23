"""The three plans (docs/marketing/pricing.md section 1): what each user may do, by plan.

Only the limits the app enforces live here: new lookups per UTC day and watched clusters. Opening a report that
already exists is never limited on any plan. A user's plan comes from a crypto payment (payments.py: prepaid for 1, 3
or 12 months, back to Rookie when it runs out) or from an admin (/admin, or `plan = "..."` in beta.local.toml, no
end date); everyone else is on Rookie.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    cents_month: int     # price per month in US cents (0: free)
    daily_lookups: int   # new lookups (or refreshes) per UTC day
    clusters: int        # watched clusters at once
    was_cents: int = 0   # the list price before the launch promo, shown struck through (0: no promo)

    @property
    def usd_month(self) -> float:
        return self.cents_month / 100


PLANS: dict[str, Plan] = {p.key: p for p in (
    Plan("rookie", "Rookie", 0, 1, 2),
    # Launch prices (owner, 2026-12-03): $4.99 and $14.99, the old $15 / $45 shown struck through
    Plan("detective", "Detective", 499, 2, 5, was_cents=1500),
    Plan("chief", "Chief", 1499, 10, 20, was_cents=4500),
)}
DEFAULT_PLAN = "rookie"


def plan_of(key: str | None) -> Plan:
    """The plan for a stored key; unknown or empty keys are Rookie."""
    return PLANS.get((key or "").strip().lower(), PLANS[DEFAULT_PLAN])


def clean_plan(key) -> str:
    """A plan key from a request or a file; ValueError if it isn't one."""
    k = str(key or "").strip().lower()
    if k not in PLANS:
        raise ValueError("Plan must be one of: " + ", ".join(p.name for p in PLANS.values()) + ".")
    return k


# Prepaying (owner, 2026-12-02): 1, 3 or 12 months at once, percent off the monthly price.
PREPAY_DISCOUNT: dict[int, int] = {1: 0, 3: 10, 12: 20}
MONTH_S = 30 * 86400            # one paid "month"
FOUNDING_DAYS = 90              # founding testers: Detective free for 3 months, then the list price (owner, 2026-12-03)


def price_cents(plan: str, months: int) -> int:
    """What `months` of `plan` cost, in US cents, after the prepay discount. ValueError for a free plan or an
    unoffered number of months."""
    p = plan_of(plan)
    if p.cents_month <= 0 or p.key != clean_plan(plan):
        raise ValueError("Pick Detective or Chief.")
    if months not in PREPAY_DISCOUNT:
        raise ValueError("Pay for 1, 3 or 12 months.")
    return round(p.cents_month * months * (100 - PREPAY_DISCOUNT[months]) / 100)


def was_cents(plan: str, months: int) -> int:
    """The struck-through pre-launch price for `months` of `plan`, same prepay discount; 0 when there is none."""
    p = plan_of(plan)
    return round(p.was_cents * months * (100 - PREPAY_DISCOUNT.get(months, 0)) / 100) if p.was_cents else 0
