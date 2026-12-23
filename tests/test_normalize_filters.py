from undertherug.addresses import is_valid_address
from undertherug.filters import extract_sol_moves
from undertherug.models import FilterStats
from undertherug.sources.helius_normalize import normalize_helius_tx

from .scenario import JUPITER, WSOL, Builder, W, build


def test_normalize_swap_keeps_owner_wallets_and_programs():
    b = Builder()
    raw = b.swap(1, W["TARGET"], JUPITER, 1, W["TOKEN_X"])
    tx = normalize_helius_tx(raw)
    assert JUPITER in tx.programs
    assert tx.tokens[0].dst == W["TARGET"]  # owner, not token account
    assert W["TARGET"] not in tx.token_accounts
    assert tx.counterparties(W["TARGET"]) == {W["POOL"]}


def test_wsol_wrap_marks_token_account():
    b = Builder()
    tx = normalize_helius_tx(b.wrap_sol(1, W["TARGET"], W["WSOL_ACCT"], 0.3))
    assert W["WSOL_ACCT"] in tx.token_accounts
    assert W["TARGET"] not in tx.token_accounts


def test_filters_drop_noise_and_keep_real_funding(cfg, hubs):
    txs, _ = build()
    norm = [normalize_helius_tx(r) for r in txs]
    stats = FilterStats()
    moves = extract_sol_moves(norm, W["TARGET"], cfg.filters, hubs, stats)
    pairs = {(m.src, m.dst) for m in moves}
    assert (W["PARENT"], W["TARGET"]) in pairs
    assert (W["TARGET"], W["CHILD1"]) in pairs
    assert (W["POISONER"], W["TARGET"]) not in pairs
    assert not any(m.dst == W["WSOL_ACCT"] or m.src == W["TOKEN_ACCT"] for m in moves)
    assert not any(m.dst == W["POOL"] for m in moves)
    # failed 0.2 SOL transfer to CHILD1 dropped
    assert all(not (m.dst == W["CHILD1"] and m.lamports == 200_000_000) for m in moves)
    # trades: the Jupiter swap + the three day-12 FT buys (FRIEND_C co-trading control)
    assert stats.counts == {"trade": 4, "token_acct": 1, "rent": 1, "dust": 1, "failed": 1, "tip_fee": 1}


def test_address_validation():
    assert is_valid_address(W["TARGET"])
    assert is_valid_address(WSOL)
    assert not is_valid_address("not-an-address")
    assert not is_valid_address("0OIl" * 10)
