"""AI judge (judge.py): offline, with a fake model. Possible band only, one band at most, cited signatures checked,
verdicts cached per packet hash, judged in the background, never for the owner's private wallets."""
import json
import re
import time

from undertherug.config import ScoringConfig
from undertherug.judge import (Judge, JudgeStore, apply_verdicts, check_verdict, packet_hash, packet_sigs)

from .scenario import W
from .test_app import CODE_A, Client, beta  # noqa: F401 - the app fixture

SC = ScoringConfig()


def packet(sigs=("S1", "S2"), **prof):
    return {"target": "T", "candidate": "C", "candidate_profile": {"tx_count": 10, "balance_usd": 1.0, **prof},
            "links": [{"type": "direct_transfer", "sig": s} for s in sigs], "family_scores": {}, "script_score": 40}


def verdict(adj, cited=("S1",)):
    return {"wallet_class": "personal_trader", "link_strength": "strong", "confidence": 0.8, "adjustment": adj,
            "reasons": ["Target funded it."], "cited_signatures": list(cited), "concerns": []}


def test_verdicts_must_cite_packet_signatures_and_are_clamped():
    p = packet()
    assert packet_sigs(p) == {"S1", "S2"}
    ok = check_verdict(verdict(55), p)
    assert ok["adjustment"] == 20 and not ok["rejected"]
    assert check_verdict(verdict(-90), p)["adjustment"] == -20
    bad = check_verdict(verdict(15, cited=("S1", "NOT-IN-PACKET")), p)
    assert bad["rejected"] and bad["adjustment"] == 0 and bad["cited_signatures"] == []
    assert check_verdict(verdict(15, cited=()), p)["rejected"]          # citing nothing changes nothing
    v = verdict(5)
    v["reasons"] = ["Fits the same-owner pattern.", "Looks like the Same Person or common control."]
    out = " ".join(check_verdict(v, p)["reasons"]).lower()
    assert "same" not in out and "common control" not in out


def test_hash_ignores_drifting_profile_fields_but_not_evidence():
    a = packet()
    assert packet_hash(a, "m") == packet_hash(packet(tx_count=999, balance_usd=0, days_since_last_activity=3), "m")
    assert packet_hash(a, "m") != packet_hash(packet(sigs=("S1", "S2", "S3")), "m")
    assert packet_hash(a, "m") != packet_hash(a, "other-model")


def ranked_rows():
    rows = []
    for addr, score, band, sigs in (("L", 75, "likely", ("A",)), ("P1", 45, "possible", ("B",)),
                                    ("P2", 30, "possible", ("C",)), ("P3", 50, "possible", ("D",)),
                                    ("W", 10, "weak", ("E",))):
        rows.append({"address": addr, "score": score, "band": band, "rank": 0, "packet": packet(sigs=sigs)})
    return rows


def test_possible_band_only_one_band_at_most_and_reranked():
    rows = ranked_rows()
    v = {packet_hash(r["packet"], "m"): check_verdict(verdict(a, cited=(r["packet"]["links"][0]["sig"],)), r["packet"])
         for r, a in zip(rows, (-20, 20, -20, 0, 20))}
    missing = apply_verdicts(rows, v.get, "m", SC)
    by = {r["address"]: r for r in rows}
    assert by["L"]["band"] == "likely" and by["L"]["score"] == 75 and "judge" not in by["L"]   # only possible is judged
    assert by["W"]["band"] == "weak" and "judge" not in by["W"]
    assert by["P1"]["band"] == "likely" and by["P1"]["score"] == 65 and by["P1"]["judge"]["score_before"] == 45
    assert by["P2"]["band"] == "weak" and by["P2"]["score"] == 10
    assert by["P3"]["band"] == "possible" and by["P3"]["judge"]["adjustment"] == 0
    assert [r["address"] for r in rows] == ["L", "P1", "P3", "P2", "W"]
    assert [r["rank"] for r in rows] == [1, 2, 3, 4, 5] and missing == []
    assert apply_verdicts(ranked_rows(), {}.get, "m", SC) and len(apply_verdicts(ranked_rows(), {}.get, "m", SC)) == 3


def test_judge_caches_by_hash_caps_per_day_and_keeps_failures_for_later(tmp_path):
    calls, done = [], []

    def fake(key, model, p):
        calls.append(p["links"][0]["sig"])
        if p["links"][0]["sig"] == "BOOM":
            raise OSError("network down")
        return verdict(10, cited=(p["links"][0]["sig"],)), {"input_tokens": 100, "output_tokens": 50}

    store = JudgeStore(tmp_path / "u.sqlite")
    j = Judge(store, "m", "k", per_day=2, call=fake, clock=lambda: 1_000_000, on_done=done.append)
    items = [(packet_hash(packet(sigs=(s,)), "m"), "C" + s, packet(sigs=(s,))) for s in ("A", "BOOM", "B", "C")]
    assert j.run_one("T", items) == 2 and done == ["T"]
    assert calls == ["A", "BOOM", "B", "C"][:3]          # the cap (2 stored) stops C; BOOM is not stored
    assert store.get(items[0][0])["adjustment"] == 10 and store.get(items[1][0]) is None
    assert j.run_one("T", items[:1]) == 0 and calls.count("A") == 1   # cached: never asked twice
    st = store.stats(0)
    assert st["verdicts"] == 2 and st["up"] == 2 and st["in_tokens"] == 200


def _data(html):
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html).group(1))


def test_results_page_shows_verdicts_after_the_background_judge(beta, tmp_path):  # noqa: F811
    app, _, port, _ = beta
    seen = []

    def fake(key, model, p):
        seen.append(p["candidate"])
        return verdict(20, cited=(sorted(packet_sigs(p))[0],)), {}

    judge = Judge(JudgeStore(app.usage.path), "fake-model", "k", call=fake)
    app.start_judge(judge)
    c = Client(port)
    c.login(CODE_A)
    first = _data(c.req("GET", f"/w/{W['TARGET']}")[2])          # page never waits: no verdicts yet
    possible = [s["address"] for s in first["ranked"] if s["band"] == "possible"]
    assert possible and not any(s.get("judge") for s in first["ranked"])
    for _ in range(200):                                          # the worker judges in the background
        if len(seen) >= len(possible) and not judge._pending:
            break
        time.sleep(0.02)
    assert set(seen) == set(possible)
    after = _data(c.req("GET", f"/w/{W['TARGET']}")[2])
    moved = [s for s in after["ranked"] if s.get("judge")]
    assert {s["address"] for s in moved} == set(possible)
    assert all(s["score"] == s["judge"]["score_before"] + 20 and s["band"] == ("likely" if s["score"] >= 60 else "possible")
               for s in moved)
    assert {s["address"] for s in after["ranked"]} == {s["address"] for s in first["ranked"]}   # never adds a wallet
    assert _wait(lambda: app.card_bands(W["TARGET"])["likely"] == after["summary"]["side_bands"]["likely"])  # in the background
    n = len(seen)
    c.req("GET", f"/w/{W['TARGET']}")
    assert len(seen) == n                                          # cached per packet hash


def test_owner_private_wallets_are_never_sent_to_the_model(beta, monkeypatch):  # noqa: F811
    app, _, port, _ = beta
    seen = []
    judge = Judge(JudgeStore(app.usage.path), "fake-model", "k",
                  call=lambda k, m, p: (seen.append(p), (verdict(5, cited=(sorted(packet_sigs(p))[0],)), {}))[1])
    app.start_judge(judge)
    monkeypatch.setattr(app, "_excluded", lambda: {W["TARGET"]})
    app._view(W["TARGET"], app.saved(W["TARGET"]))
    time.sleep(0.2)
    assert seen == [] and judge._q.empty()


def _items(prefix, n):
    return [(packet_hash(packet(sigs=(f"{prefix}{i}",)), "m"), f"{prefix}{i}", packet(sigs=(f"{prefix}{i}",)))
            for i in range(n)]


def _wait(cond, s=5.0):
    end = time.time() + s
    while not cond() and time.time() < end:
        time.sleep(0.01)
    return cond()


def test_new_lookups_go_ahead_of_the_backfill_and_pages_refresh_once_per_report(tmp_path):
    gate, order, done = __import__("threading").Event(), [], []

    def fake(key, model, p):
        sig = p["links"][0]["sig"]
        if sig == "old0":
            gate.wait(5)                          # hold the only worker while the queue fills up
        order.append(sig)
        return verdict(5, cited=(sig,)), {}

    j = Judge(JudgeStore(tmp_path / "u.sqlite"), "m", "k", workers=1, call=fake, on_done=done.append).start()
    old, new = _items("old", 4), _items("new", 2)
    j.want("OLD", old)                            # backfill of an older report
    assert _wait(lambda: order == [] and j._q.qsize() == 3)
    j.want("NEW", new, urgent=True)               # a lookup just finished
    j.want("OLD", old[3:], urgent=True)           # someone refreshed the old one: that wallet moves up too
    gate.set()
    assert _wait(lambda: j.queued() == 0 and len(done) == 2)
    assert order == ["old0", "new0", "new1", "old3", "old1", "old2"]
    assert sorted(done) == ["NEW", "OLD"]         # one memo refresh per report, after its last wallet


def test_four_calls_at_once(tmp_path):
    live, peak = [0], [0]
    lock = __import__("threading").Lock()

    def fake(key, model, p):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.15)
        with lock:
            live[0] -= 1
        return verdict(5, cited=(p["links"][0]["sig"],)), {}

    j = Judge(JudgeStore(tmp_path / "u.sqlite"), "m", "k", workers=4, call=fake).start()
    t0 = time.time()
    j.want("T", _items("w", 8))
    assert _wait(lambda: j.queued() == 0)
    assert peak[0] == 4 and time.time() - t0 < 0.6     # 8 wallets x 0.15 s in two rounds, not eight


def test_the_daily_cap_holds_across_workers(tmp_path):
    j = Judge(JudgeStore(tmp_path / "u.sqlite"), "m", "k", workers=4, per_day=3, clock=lambda: 1_000_000,
              call=lambda k, m, p: (time.sleep(0.05), (verdict(5, cited=(p["links"][0]["sig"],)), {}))[1]).start()
    j.want("T", _items("w", 10))
    assert _wait(lambda: j.queued() == 0)
    assert j.store.calls_since(0) == 3 and j.last_error == "daily cap reached"
