"""Plans (plans.py): lookups a day and watched clusters per plan, from the invites file, /admin rows and edits."""
import pytest

from undertherug.app import Invites, Usage
from undertherug.plans import PLANS, clean_plan, plan_of
from undertherug.watch import LimitError, WatchStore

from .scenario import W

CODE_R, CODE_D, CODE_X, CODE_ADMIN = "rookie-code-123456", "detective-code-1234", "custom-code-123456", "admin-code-12345678"


def test_plan_table_matches_pricing():
    assert [(p.name, p.usd_month, p.daily_lookups, p.clusters) for p in PLANS.values()] == [
        ("Rookie", 0, 1, 2), ("Detective", 4.99, 2, 5), ("Chief", 14.99, 10, 20)]
    assert plan_of(None).key == plan_of("nope").key == "rookie" and plan_of(" Chief ").key == "chief"
    assert clean_plan("Detective") == "detective"
    with pytest.raises(ValueError):
        clean_plan("gold")


def _invites(tmp_path, extra=""):
    f = tmp_path / "beta.local.toml"
    f.write_text(f"""[invites]
"{CODE_R}" = {{ name = "R" }}
"{CODE_D}" = {{ name = "D", plan = "detective" }}
"{CODE_X}" = {{ name = "X", plan = "chief", daily_lookups = 3 }}
"{CODE_ADMIN}" = {{ name = "Owner", admin = true }}
{extra}""")
    inv = Invites(f)
    inv.attach(Usage(tmp_path / "usage.sqlite"))
    return inv


def test_file_users_get_their_plans_limits(tmp_path):
    inv = _invites(tmp_path)
    r, d, x, a = (inv.check(c) for c in (CODE_R, CODE_D, CODE_X, CODE_ADMIN))
    assert (r.plan, r.daily_lookups, r.clusters) == ("rookie", 1, 2)           # no plan: Rookie
    assert (d.plan, d.daily_lookups, d.clusters) == ("detective", 2, 5)
    assert (x.plan, x.daily_lookups, x.clusters) == ("chief", 3, 20)            # own number overrides the plan's
    assert a.admin and a.clusters is None
    # the admin moves R to Chief: Chief's lookups and clusters; X (own number in the file) keeps its 3
    inv.store.edit_tester(r.id, plan="chief")
    inv.store.edit_tester(x.id, plan="detective")
    assert (inv.by_id(r.id).daily_lookups, inv.by_id(r.id).clusters) == (10, 20)
    assert (inv.by_id(x.id).plan, inv.by_id(x.id).daily_lookups) == ("detective", 2)


def test_bad_plan_in_file_is_refused(tmp_path):
    with pytest.raises(ValueError):
        _invites(tmp_path, f'"bad-plan-code-1234" = {{ name = "B", plan = "gold" }}\n')


def test_admin_testers_follow_their_plan(tmp_path):
    u = Usage(tmp_path / "usage.sqlite")
    f = tmp_path / "beta.local.toml"
    f.write_text("[invites]\n")
    inv = Invites(f)
    inv.attach(u)
    iid, code = u.add_tester("Sam", None, 0)
    assert (inv.check(code).plan, inv.check(code).daily_lookups) == ("rookie", 1)
    u.edit_tester(iid, plan="detective")
    assert inv.by_id(iid).daily_lookups == 2
    u.edit_tester(iid, daily_lookups=7)
    u.edit_tester(iid, plan="detective")                 # same plan again: own number kept
    assert inv.by_id(iid).daily_lookups == 7
    u.edit_tester(iid, follow_plan=True)
    assert inv.by_id(iid).daily_lookups == 2
    # lookups are charged against the plan's number
    sam = inv.by_id(iid)
    assert u.charge(sam, 0) and u.charge(sam, 0) and not u.charge(sam, 0)


def test_cluster_limit_comes_from_the_plan(tmp_path):
    st = WatchStore(tmp_path / "w.sqlite")
    for _ in range(PLANS["rookie"].clusters):
        st.create_cluster("rookie", limit=PLANS["rookie"].clusters, now=0, first=W["TARGET"])
    with pytest.raises(LimitError, match="up to 2 clusters"):
        st.create_cluster("rookie", limit=PLANS["rookie"].clusters, now=0, first=W["TARGET"])
    with pytest.raises(LimitError):
        st.save_cluster("rookie", W["STRANGER"], "S", [(W["STRANGER"], "target")], limit=2, now=0)
    for _ in range(25):                                   # admins: no limit
        st.create_cluster("owner", admin=True, limit=2, now=0, first=W["TARGET"])
