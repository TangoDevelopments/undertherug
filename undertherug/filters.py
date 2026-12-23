"""Cheap deterministic filters: turn a wallet's txs into candidate SOL funding moves.

Drops, with a counted reason:
  failed       failed transactions
  trade        DEX program, SWAP type, or swap-shaped tx (swap legs and in-swap fees are not links)
  token_acct   transfers to/from token accounts (wSOL wrap/unwrap, ATA rent, close refunds)
  rent         exact rent-exempt amounts (account creation / close refunds)
  dust         below dust threshold (address poisoning)
  self         src == dst
  tip_fee      Jito tips / protocol fee accounts
"""
from __future__ import annotations

from .config import FilterConfig
from .hubs import HubRegistry
from .models import LAMPORTS_PER_SOL, FilterStats, SolMove, TokenMove, Tx


# Liquidity-pool operations (Helius tx types): money goes into or out of a pool, not to a person. Not swap-shaped
# (both assets go one way), so without this a pool we have no program label for looked like a counterparty
# (live 2026-12-04: PancakeSwap CLMM positions ranked as "transfers both ways").
LIQUIDITY_TYPES = frozenset({"ADD_LIQUIDITY", "WITHDRAW_LIQUIDITY", "REMOVE_LIQUIDITY", "OPEN_POSITION",
                             "CLOSE_POSITION", "INCREASE_LIQUIDITY", "DECREASE_LIQUIDITY", "CREATE_POOL"})


def is_trade(tx: Tx, hubs: HubRegistry) -> bool:
    """Known DEX program, source-labelled swap or liquidity operation, or swap-shaped (asset A out, asset B in
    for one owner). Every leg of a trade tx, including app fees paid inside it, is excluded from link evidence."""
    return (bool(hubs.trade_programs_in(tx.programs)) or tx.type in {"SWAP", "BUY", "SELL"}
            or tx.type in LIQUIDITY_TYPES or tx.swap_shaped)


def extract_sol_moves(
    txs: list[Tx], wallet: str, cfg: FilterConfig, hubs: HubRegistry, stats: FilterStats | None = None
) -> list[SolMove]:
    stats = stats if stats is not None else FilterStats()
    dust = int(cfg.dust_sol * LAMPORTS_PER_SOL)
    rent = set(cfg.rent_lamports)
    out: list[SolMove] = []
    for tx in txs:
        relevant = [n for n in tx.native if wallet in (n.src, n.dst)]
        if not relevant:
            continue
        if tx.failed:
            stats.bump("failed")
            continue
        if is_trade(tx, hubs):
            stats.bump("trade")
            continue
        for n in relevant:
            if n.src == n.dst:
                stats.bump("self")
            elif n.src in tx.token_accounts or n.dst in tx.token_accounts:
                stats.bump("token_acct")
            elif hubs.is_fee_sink(n.src) or hubs.is_fee_sink(n.dst):
                stats.bump("tip_fee")
            elif n.lamports in rent:
                stats.bump("rent")
            elif n.lamports < dust:
                stats.bump("dust")
            else:
                out.append(SolMove(n.src, n.dst, n.lamports, tx.ts, tx.slot, tx.signature, tx.fee_payer))
    return out


def trades_by(tx: Tx, wallet: str, hubs: HubRegistry) -> bool:
    """A trade the wallet took part in. Judged by who moved value, not who paid the fee:
    apps that sponsor fees (relayers) would otherwise hide every trade."""
    if tx.failed or not is_trade(tx, hubs):
        return False
    return (tx.fee_payer == wallet
            or any(wallet in (t.src, t.dst) for t in tx.tokens)
            or any(n.src == wallet for n in tx.native))


def unique_counterparties(txs: list[Tx], wallet: str, hubs: HubRegistry | None = None) -> int:
    """Distinct wallets this wallet moved value with. With `hubs`, trade txs are skipped:
    every pool an active trader touches is not a 'counterparty' in the hub/bot sense."""
    seen: set[str] = set()
    for tx in txs:
        if hubs is not None and is_trade(tx, hubs):
            continue
        seen |= tx.counterparties(wallet)
    return len(seen)


def extract_token_moves(
    txs: list[Tx], wallet: str, hubs: HubRegistry, stats: FilterStats | None = None, dust_amount: float = 0.0
) -> list[TokenMove]:
    """Owner-level token transfers to/from `wallet` outside of trades."""
    stats = stats if stats is not None else FilterStats()
    out: list[TokenMove] = []
    for tx in txs:
        relevant = [t for t in tx.tokens if wallet in (t.src, t.dst)]
        if not relevant:
            continue
        if tx.failed:
            stats.bump("failed")
            continue
        if is_trade(tx, hubs):
            stats.bump("trade")
            continue
        for t in relevant:
            if not t.src or not t.dst or t.src == t.dst:
                stats.bump("self")
            elif t.amount <= 0 or t.amount < dust_amount:
                stats.bump("dust")
            else:
                out.append(TokenMove(t.src, t.dst, t.mint, t.amount, tx.ts, tx.slot, tx.signature, tx.fee_payer == wallet,
                                     tx.fee_payer))
    return out
