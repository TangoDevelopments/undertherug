"""X post drafts (xdrafts.py): the checker, the facts packet and the template. Offline; no model call."""
from undertherug.xdrafts import (DISCLAIMER, check, check_packet, daily_facts, intent_url, template_daily, tweet_len,
                                 write_draft)

T = "AbC1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaxYz9"
C1 = "DeF2bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbuVw3"
C2 = "GhJ3cccccccccccccccccccccccccccccccccccccxYz"
OTHER = "Mno4dddddddddddddddddddddddddddddddddddddd99"
SIG = "5" * 87


def _data():
    sig = lambda title, sentence, pts: {"key": "funding", "title": title, "sentence": sentence, "points": pts, "sigs": [SIG]}
    return {"target": T, "name": "Planted KOL", "profile": {"name": "Planted KOL", "handle": "planted"},
            "ranked": [
                {"address": C1, "band": "likely", "plain": {"signals": [
                    sig("Trading in sync", "Traded the same 9 tokens within seconds of Planted KOL.", 20),
                    sig("Funding", "Funded by Planted KOL with 2.5 SOL when brand new.", 40)]}},
                {"address": C2, "band": "likely", "plain": {"signals": [sig("Funding", "Funded by Planted KOL, a scam we think.", 40)]}},
                {"address": OTHER, "band": "likely", "other_kol": {"name": "Someone"}, "plain": {"signals": []}},
                {"address": "Pqr5" + "e" * 36 + "zz11", "band": "possible", "plain": {"signals": []}}]}


def test_facts_packet_is_public_and_short():
    p = daily_facts(_data(), "https://undertherug.io/r/planted-kol")
    assert p["kol"] == {"name": "Planted KOL", "handle": "@planted", "main_wallet": "AbC1…xYz9"}
    assert p["counts"] == {"strong": 2, "possible": 1}                    # another KOL's wallet isn't counted
    assert p["top_links"][0]["reason"].startswith("Funded by Planted KOL with 2.5 SOL")   # the strongest signal
    assert p["top_links"][0]["tx_url"] == f"https://solscan.io/tx/{SIG}"
    assert not check_packet(p, set())
    assert check_packet(p, {T}) and check_packet(dict(p, extra=C1), set())   # private wallet; a full address


def test_template_passes_the_checker_and_drops_bad_reasons():
    p = daily_facts(_data(), "https://undertherug.io/r/planted-kol")
    tw = template_daily(p, set())
    assert check(tw, p, set()) == []
    assert tw[0].startswith("Today's report: Planted KOL (@planted).") and "2 wallets strongly linked on-chain, plus 1 possible" in tw[0]
    assert len(tw) == 3 and "scam" not in " ".join(tw)                    # C2's reason has a banned word: left out
    assert tw[-1].endswith(DISCLAIMER) and p["report_url"] in tw[-1]
    assert all(tweet_len(t) <= 280 for t in tw)


def test_checker_rejects():
    p = daily_facts(_data(), "https://undertherug.io/r/planted-kol")
    ok = template_daily(p, set())
    errs = lambda tw: " | ".join(check(tw, p, {OTHER}))
    assert "banned word: \"same person\"" in errs(["Probably the same person.", ok[-1]])
    assert "banned word: \"alt\"" in errs(["An alt, although…", ok[-1]])
    assert "banned" not in errs(["Although UnderTheRug and undertherug.io and @UnderTheRugIO are fine.", ok[-1]])
    assert "number that isn't in the facts: 14" in errs(["14 wallets.", ok[-1]])
    assert "handle that isn't in the facts: @someoneelse" in errs(["cc @someoneelse", ok[-1]])
    assert "url that isn't in the facts" in errs(["see https://evil.example", ok[-1]])
    assert "address that isn't in the facts: Zzz9…Qq11" in errs(["Zzz9…Qq11", ok[-1]])
    assert "full-length address" in errs([C1, ok[-1]])
    assert "private files" in errs([OTHER, ok[-1]])
    assert "disclaimer" in errs([ok[0]])
    assert "link the report" in errs([ok[0], DISCLAIMER])
    assert "characters" in errs(["a" * 281, ok[-1]])
    assert tweet_len("https://" + "x" * 200) == 23 and tweet_len("🧵") == 2


def test_model_draft_is_checked_retried_then_falls_back():
    p = daily_facts(_data(), "https://undertherug.io/r/planted-kol")
    good = template_daily(p, set())
    calls = []

    def bad_then_good(packet, key, model, examples, errors):
        calls.append(list(errors))
        return ["They rugged everyone.", good[-1]] if len(calls) == 1 else good
    d = write_draft(p, set(), "k", "m", call=bad_then_good)
    assert d["model"] == "m" and d["tweets"] == good and calls[0] == [] and any("rugged" in e for e in calls[1])
    d = write_draft(p, set(), "k", "m", call=lambda *a: ["the same person", "x"])
    assert d["model"] is None and "failed the checker twice" in d["note"] and d["errors"] == []   # the template
    def boom(*a):
        raise OSError("no network")
    assert "model call failed" in write_draft(p, set(), "k", "m", call=boom)["note"]
    # a packet with a private wallet never reaches the model
    d = write_draft(p, {T}, "k", "m", call=lambda *a: calls.append("called") or good)
    assert d["errors"] and "called" not in calls and d["tweets"] == []


def test_intent_url_prefills_x():
    assert intent_url("a b&c") == "https://x.com/intent/post?text=a%20b%26c"


def test_the_report_link_may_hold_the_main_wallet_but_nothing_else_may():
    """Reports live at /w/<main wallet> (2026-12-03): that one link is allowed; a full address anywhere else isn't."""
    p = daily_facts(_data(), f"https://undertherug.io/w/{T}")
    tw = template_daily(p, set())
    assert check(tw, p, set()) == [] and tw[-1].count(T) == 1
    assert "full-length address" in " ".join(check([f"Main wallet: {T}", tw[-1]], p, set()))
    assert "full-length address" in " ".join(check(tw[:-1] + [tw[-1] + f" {C1}"], p, set()))
    assert check_packet(dict(p, extra=C1), set())
    assert check_packet(p, {T})                                            # a private main wallet: never drafted


def test_open_rows_leave_out_posted_and_skipped_and_failed_can_be_dismissed(tmp_path):
    from undertherug.xdrafts import XDraftStore
    s = XDraftStore(tmp_path / "x.sqlite")
    ok = s.add("daily", "a", {}, {"tweets": ["t"], "errors": []}, 1)
    bad = s.add("daily", "b", {}, {"tweets": ["t"], "errors": ["e"]}, 2)
    assert [r["id"] for r in s.open_rows()] == [bad, ok] and s.done_count() == 0
    assert s.set_status(ok, "posted", 3) and not s.set_status(bad, "posted", 3) and not s.set_status(bad, "drafted", 3)
    assert s.set_status(bad, "skipped", 4)
    assert s.open_rows() == [] and s.done_count() == 2
