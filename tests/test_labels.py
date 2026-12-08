"""utr label: owner labels (ground truth) stored locally, merged into `utr validate`, edited on a local page."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from undertherug.label_view import load_lookups, make_label_server
from undertherug.labels import LabelStore, merge_case
from undertherug.links import build_link_report
from undertherug.score import score_report
from undertherug.validate_cmd import validate_files

from .scenario import W


@pytest.fixture
def saved(tmp_path, scenario_source, cfg, hubs, now, monkeypatch):
    monkeypatch.setenv("UTR_KOLS_DIR", str(tmp_path / "no-kols"))  # never the real KOL list
    rep = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now).to_dict()
    f = tmp_path / "links.json"
    f.write_text(json.dumps(rep))
    return f, {s["address"]: s for s in score_report(rep, cfg.scoring)}


def test_store_saves_clears_and_rejects_bad_input(tmp_path):
    st = LabelStore(tmp_path / "v" / "labels.local.json")
    assert st.load() == {}
    row = st.set(W["TARGET"], W["CHILD1"], "linked", "  same funder  ", band="likely", score=80)
    assert row["label"] == "linked" and row["note"] == "same funder" and row["band"] == "likely"
    st.set(W["TARGET"], W["SIB1"], "unsure")
    assert set(LabelStore(st.path).get(W["TARGET"])) == {W["CHILD1"], W["SIB1"]}    # persisted
    st.set(W["TARGET"], W["CHILD1"], None)
    st.set(W["TARGET"], W["SIB1"], None)
    assert st.load() == {}                                                       # empty targets disappear
    for bad in (("not-an-address", W["CHILD1"], "linked"), (W["TARGET"], W["CHILD1"], "maybe")):
        with pytest.raises(ValueError):
            st.set(*bad)


def test_labels_win_over_the_truth_file():
    case = {"target": W["TARGET"], "linked": [W["CHILD1"], W["SIB1"]], "not_linked": [W["BUSY"]]}
    got = merge_case(case, {W["SIB1"]: {"label": "not_linked"}, W["BUSY"]: {"label": "unsure"},
                            W["PARENT"]: {"label": "linked"}})
    assert got["linked"] == [W["CHILD1"], W["PARENT"]] and got["not_linked"] == [W["SIB1"]]
    assert merge_case(None, {W["CHILD2"]: {"label": "linked"}})["linked"] == [W["CHILD2"]]


def test_validate_merges_labels_and_reports_precision_by_band(tmp_path, saved):
    f, ranked = saved
    truth = tmp_path / "truth.toml"
    truth.write_text(f'[[case]]\ntarget = "{W["TARGET"]}"\nlinked = ["{W["CHILD1"]}"]\nnot_linked = []\n')
    _, before = validate_files(str(truth), [str(f)])
    assert before["by_band"]["likely"] == {"linked": 1, "not_linked": 0}
    possible = [a for a, s in ranked.items() if s["band"] == "possible"][:2]
    st = LabelStore(tmp_path / "labels.local.json")                              # found next to the truth file
    st.set(W["TARGET"], possible[0], "linked")
    st.set(W["TARGET"], possible[1], "not_linked")
    st.set(W["TARGET"], W["CHILD1"], "unsure")                                   # taken out of the count
    text, tally = validate_files(str(truth), [str(f)])
    assert tally["by_band"]["possible"] == {"linked": 1, "not_linked": 1} and tally["false_positive"] == 1
    assert tally["by_band"]["likely"] == {"linked": 0, "not_linked": 0}
    assert "possible 1/2 linked (50%)" in text and "labels: 3 from" in text


def test_label_page_saves_labels_and_only_for_this_machine(tmp_path, saved, cfg):
    f, ranked = saved
    index = tmp_path / "index.json"
    index.write_text("{}")                                                       # not a lookup: skipped
    lookups = load_lookups([str(index), str(f), str(f)], cfg.scoring, ["likely", "possible"])
    assert len(lookups) == 1 and lookups[0]["wallets"]
    assert {w["band"] for w in lookups[0]["wallets"]} <= {"likely", "possible"}
    assert all("packet" not in w and "families" not in w for w in lookups[0]["wallets"])
    st = LabelStore(tmp_path / "labels.local.json")
    srv = make_label_server(lookups, st, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(body, ctype="application/json", origin=None, host=None):
        h = {"Content-Type": ctype}
        if origin:
            h["Origin"] = origin
        if host:
            h["Host"] = host
        req = urllib.request.Request(base + "/api/label", data=json.dumps(body).encode(), headers=h, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, None

    try:
        with urllib.request.urlopen(base + "/") as r:
            page = r.read().decode()
            assert 'data-page="label"' in page and r.headers["Content-Security-Policy"]
        w = lookups[0]["wallets"][0]
        ok = {"target": W["TARGET"], "address": w["address"], "label": "not_linked", "note": "exchange?"}
        assert post(ok)[0] == 200
        row = st.get(W["TARGET"])[w["address"]]
        assert row["label"] == "not_linked" and row["band"] == w["band"] and row["note"] == "exchange?"
        assert post(ok, origin=f"http://localhost:{srv.server_address[1]}")[0] == 200
        assert post(ok, origin="https://evil.example")[0] == 403                 # another site posting here
        assert post(ok, host="evil.example")[0] == 403                           # DNS rebinding
        assert post(ok, ctype="text/plain")[0] == 415
        assert post({**ok, "address": W["BUSY"]})[0] == 400                      # not a wallet on this page
        assert post({**ok, "label": "maybe"})[0] == 400
        assert post({**ok, "label": None})[0] == 200 and st.load() == {}         # cleared
    finally:
        srv.shutdown()
        srv.server_close()


def test_known_services_are_left_out_and_people_kept(tmp_path, scenario_source, cfg, hubs, now):
    from undertherug.cache import Cache
    from undertherug.identity import fetch_identities
    scenario_source.known = {
        W["VAULT"]: {"type": "wallet", "category": "Authority", "name": "Some Perps Vault Authority", "tags": []},
        W["MAIN"]: {"type": "wallet", "category": "Individual", "name": "Someone @someone", "tags": ["Pump.fun User"]},
        W["BUSY"]: {"type": "exchange", "category": "Centralized Exchange", "name": "An Exchange Hot Wallet"},
        W["SIB2"]: {"type": "wallet", "category": "Exploiter, Hackers & Scams", "name": "Pump.fun Serial Deployer 1"},
    }
    plain = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now).to_dict()
    ranked = {s["address"]: s for s in score_report(plain, cfg.scoring)}
    assert W["VAULT"] not in ranked                                   # a protocol account is not a side wallet
    assert ranked[W["MAIN"]]["band"] in ("likely", "possible")        # a named person still ranks on the evidence
    assert ranked[W["SIB2"]]["band"] in ("likely", "possible")        # so does a flagged deployer (could be theirs)
    from undertherug.view import build_view
    v = build_view(plain, cfg.scoring)
    assert [k["name"] for k in v["known_services"]] == ["Some Perps Vault Authority"]
    assert "Someone" not in json.dumps(v) and "Deployer" not in json.dumps(v)   # people/flags: local pages only
    main = next(x for x in v["ranked"] if x["address"] == W["MAIN"])
    assert main["other_kol"] == {"name": None, "handle": None}       # a named person: kept apart, unnamed
    assert plain["identities"][W["MAIN"]]["name"] == "Someone @someone"
    assert plain["timings"]["identity"] >= 0 and plain["api_calls_by_phase"]["identity"] >= 1
    # without identities the same wallet ranks: only the identity removed it
    no_ids = dict(plain, identities={})
    assert W["VAULT"] in {s["address"] for s in score_report(no_ids, cfg.scoring)}
    # cached for 30 days, unknown wallets included: a second fetch makes no calls
    cache = Cache(tmp_path / "c.sqlite")
    addrs = [W["VAULT"], W["MAIN"], W["SIB1"]]
    first = fetch_identities(scenario_source, addrs, cache=cache, now=now)
    calls = scenario_source.calls
    assert fetch_identities(scenario_source, addrs, cache=cache, now=now + 86400) == first
    assert scenario_source.calls == calls and set(first) == {W["VAULT"], W["MAIN"]}
    fetch_identities(scenario_source, addrs, cache=cache, now=now + 31 * 86400)
    assert scenario_source.calls == calls + 1                         # expired: asked again, in one call


def test_old_reports_get_identities_when_served(tmp_path, scenario_source, cfg, hubs, now):
    """A report saved before the identity check (result cache) still drops known services when a page opens it."""
    from undertherug.app import LiveBackend
    from undertherug.cache import Cache
    from undertherug.refresh import config_key
    rep = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now).to_dict()
    rep.pop("identities")                                             # as saved before 2026-12-01
    cache = Cache(tmp_path / "c.sqlite")
    cache.save_result(W["TARGET"], config_key(cfg), rep, now=now)
    scenario_source.known = {W["VAULT"]: {"type": "wallet", "category": "Authority", "name": "Some Vault Authority"}}
    be = LiveBackend(cfg, hubs, scenario_source, cache, None, now, None)
    got = be.saved(W["TARGET"])
    assert got["identities"][W["VAULT"]]["name"] == "Some Vault Authority"
    assert W["VAULT"] not in {s["address"] for s in score_report(got, cfg.scoring)}
    assert got["cached_result"]["created_at"] == now                  # still reads as the old report it is
    calls = scenario_source.calls
    be.saved(W["TARGET"])
    assert scenario_source.calls == calls                             # identities cached: no more calls


def test_other_kols_are_shown_apart_and_own_wallets_stay(tmp_path, scenario_source, cfg, hubs, now, monkeypatch):
    """A linked wallet that the KOL list says belongs to ANOTHER trader is not this trader's side wallet; one listed
    under the trader's own handle is. Scores don't change (validation is unaffected); only the page groups them."""
    from undertherug.kols import KolDB, normalize
    from undertherug.view import build_view
    from .test_kols import row
    db = KolDB(tmp_path / "kols")
    db.save([normalize(row(W["TARGET"], "Planted", tw="https://x.com/planted")),
             normalize(row(W["CHILD1"], "Planted", tw="https://x.com/Planted")),       # their own public wallet
             normalize(row(W["SIB1"], "Rival", tw="https://x.com/rival"))])            # another trader's
    rep = build_link_report(scenario_source, W["TARGET"], cfg, hubs, now_ts=now).to_dict()
    v = build_view(rep, cfg.scoring, None, kols=db)
    by = {s["address"]: s for s in v["ranked"]}
    assert "other_kol" not in by[W["CHILD1"]] and by[W["CHILD1"]]["kol"]["name"] == "Planted"
    assert by[W["SIB1"]]["other_kol"] == {"name": "Rival", "handle": "rival"}
    assert by[W["SIB1"]]["score"] == {s["address"]: s for s in score_report(rep, cfg.scoring)}[W["SIB1"]]["score"]
