"""Lookups of addresses that are not wallets (token accounts, mints, programs, pool accounts): offline."""
from undertherug.accounts import SYSTEM_PROGRAM, not_a_wallet
from undertherug.addresses import b58encode, is_on_curve

from .scenario import W
from .test_app import CODE_A, Client, beta  # noqa: F401 (fixture)

TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
OFF = b58encode(bytes([2] * 32))  # off the ed25519 curve, like a PDA (a token account, a pool)
assert not is_on_curve(OFF) and is_on_curve(W["TARGET"])


def token_account(owner, mint=W["TOKEN_X"]):
    return {"owner": TOKEN, "executable": False, "data": {"program": "spl-token", "parsed": {
        "type": "account", "info": {"mint": mint, "owner": owner, "tokenAmount": {"uiAmount": 15010014.75}}}}}


def test_token_account_names_its_owner_wallet():
    out = not_a_wallet(OFF, token_account(W["TARGET"]), symbol="JIM")
    assert out["kind"] == "token_account" and out["owner"] == W["TARGET"]
    assert "Look that up instead?" in out["error"] and "$JIM" in out["error"]
    # owned by a pool (off-curve): nothing to look up instead
    pool = not_a_wallet(OFF, token_account(OFF))
    assert pool["kind"] == "token_account" and "owner" not in pool and "no wallet behind it" in pool["error"]


def test_wallets_and_unknowns_go_ahead():
    assert not_a_wallet(W["TARGET"], None) is None                         # no account: an empty wallet
    assert not_a_wallet(W["TARGET"], {"owner": SYSTEM_PROGRAM, "data": ["", "base64"]}) is None
    assert not_a_wallet(W["TARGET"], {"owner": "Stake11111111111111111111111111111111111111"}) is None  # on-curve: allowed
    assert not_a_wallet(W["TARGET"], "garbage") is None
    mint = {"owner": TOKEN, "data": {"parsed": {"type": "mint", "info": {}}}}
    assert not_a_wallet(W["TOKEN_X"], mint)["kind"] == "token_mint"
    assert not_a_wallet(OFF, {"owner": "BPFLoaderUpgradeab1e11111111111111111111111", "executable": True})["kind"] == "program"
    assert not_a_wallet(OFF, {"owner": "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA", "data": ["", "base64"]})["kind"] == "program_account"


def test_lookup_of_a_token_account_is_refused_free_and_offers_the_owner(beta):
    app, backend, port, _ = beta
    accounts = {OFF: token_account(W["TARGET"])}
    calls = []

    def account_info(a):
        calls.append(a)
        return accounts.get(a)
    backend.source.account_info = account_info
    c = Client(port)
    c.login(CODE_A)
    s, body = c.lookup(OFF)
    assert s == 422 and body["status"] == "not_wallet" and body["owner"] == W["TARGET"]
    assert "Look that up instead?" in body["error"]
    assert backend.calls == []                                              # nothing queued
    s, again = c.lookup(OFF)                                                # still refused; the answer is remembered
    assert s == 422 and calls.count(OFF) == 1
    assert sum(app.usage.used(i, app.clock()) for i in app.usage._db.execute("SELECT DISTINCT invite FROM usage").fetchall()
               for i in i) == 0                                         # the refused lookups cost nothing
    s, ok = c.lookup(W["TARGET"])                                           # the owner: an ordinary lookup
    assert s in (200, 202) and ok["status"] in ("ready", "queued")
    assert backend.calls in ([], [W["TARGET"]]) and OFF not in backend.calls


def test_a_failing_check_never_blocks_a_lookup(beta):
    app, backend, port, _ = beta

    def broken(a):
        raise RuntimeError("rpc down")
    backend.source.account_info = broken
    c = Client(port)
    c.login(CODE_A)
    s, body = c.lookup(W["CHILD1"])
    assert s == 202 and body["status"] == "queued"
