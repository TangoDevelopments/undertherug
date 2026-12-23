"""Synthetic planted cluster in raw Helius format. Deterministic; also emits examples/demo_fixture.json.

  Binance ──10──▶ PARENT ──5──▶ TARGET ──2──▶ CHILD1 (fresh, buys on pump.fun 3 min later)
                     │                  └─1.5─▶ CHILD2 (fresh, trades via Jupiter 2h later)
                     ├──3──▶ SIB1 (fresh)       └─4──▶ Binance (deposit; hub, not expanded)
                     └──3──▶ SIB2 (fresh)
  OLDFRIEND (has prior funding) ──0.5──▶ ... receives 1 SOL from TARGET (not fresh)
  BUSY (300 counterparties) ──1──▶ TARGET   (degree cap -> hub)
  POISONER ──0.000001──▶ TARGET            (dust)
  noise on TARGET: Jupiter swap, Jito tip, wSOL wrap, token-account close refund, failed transfer

Step 2 additions (direct transfers, shared sweeps):
  TARGET ⇄ FRIEND_B         0.5 SOL ×2 out, 1.2 SOL back       (bidirectional, repeated; B not fresh, not a sink)
  TARGET ──TOKEN_X──▶ CHILD1                                    (owner-level token transfer)
  SPAMMER ──TOKEN_SPAM──▶ TARGET                                (unsolicited airdrop: dropped)
  CHILD1, SIB1, TARGET(×2), STRANGER ──▶ COLD                   (shared sweep; STRANGER only found via COLD)
  TARGET, OTHERGUY ──▶ DEP ──▶ Binance                          (shared CEX deposit address)
  OLDFUNDER ──▶ OLDFRIEND ◀── TARGET (once each)                 (common recipient, NOT a sweep)

Relay (pass-through) patterns on TARGET, day 6:
  Binance 0.8 ─▶ TARGET ─▶ VAULT 0.7995 (+2m)                    one in -> one out
  Binance 0.3 + OTHERGUY 0.2 ─▶ TARGET ─▶ VAULT 0.4994           aggregation
  Binance 2.0 ─▶ TARGET ─▶ VAULT 1.5 + CHILD2 0.4995             split
  Binance 0.5 ─▶ TARGET ─▶ FRIEND_B 0.3                          amount mismatch: NOT a relay
  Binance 0.25 ─▶ TARGET ... 3h later ─▶ VAULT 0.2495            too slow: NOT a relay
  Binance 1.0 ─▶ RELAYER ─▶ TARGET 0.999 (+1m)                   counterparty relays INTO target

From the first live tests (FOMO wallet), day 7:
  TARGET wSOL ─▶ UPOOL, UPOOL TOKEN_Y ─▶ TARGET, TARGET USDC fee ─▶ FEECOLL   swap via an UNLABELED router
                                                                (×3; neither UPOOL nor FEECOLL is a link)
  TARGET, FEEPAYER1..4 ─▶ APPFEE 0.00148844 SOL each            identical tiny app fee: NOT a sweep
  TARGET ⇄ MAIN  300 USDC out, 100 USDC back                    real token link (owner's main wallet)

Service accounts (deposit addresses), day 8:
  TARGET ─500 USDC ×3─▶ CASINO_DEP ─▶ CASINO_HOT (unlabeled, 220 depositors)   casino deposit address
  SIDE ─200 USDC ×2─▶ CASINO_DEP                                another wallet paying into the SAME account
  SPAMMER ─TOKEN_SPAM─▶ CASINO_DEP                              spam: ignored
  TARGET ─1000 USDC─▶ PERP_DEP ─▶ Binance                       perp/broker deposit, target only

From real deposit addresses (inspect output), day 9:
  TARGET ─2 SOL ×2─▶ GEM_DEP; much later GEM_HOT pays the fee to pull 0.5 SOL   exchange: collector pays sweep fee
  TARGET ─100 USDC ×2─▶ C2_DEP ─▶ C2_COLL ◀── 30 other deposit addresses       collector under degree cap (fan-in)
  PAYOUT_HOT (pays out to 210 wallets) ─50 USDC─▶ COLD                         payout wallet: not a co-sweeper
  TARGET ─80 USDC─▶ TRADER (swaps ×3) ─80 USDC─▶ C2_COLL                      trades: a side wallet, NOT a deposit

Precision for busy targets, day 10:
  EXCH_LIKE (pays 70 different wallets, under the degree cap) ─1 SOL─▶ TARGET   exchange/payout-like: dropped
  TARGET ─MEME1, MEME2, MEME3─▶ BAGGY (one way)                                bag transfers: scored as such
  TARGET ⇄ PAYSVC 300 USDC ×2 / 200 back, and 12 other wallets pay PAYSVC        service wallet: not a candidate
Batch sends, day 10:
  TARGET ─MEME4─▶ BATCH1, BATCH2, BATCH3 in ONE tx                          splitting a position: batch send
  TARGET ─GIFT─▶ 20 wallets                                                  giveaway: not scored
Activity labels, day 10:
  TARGET ─50 SOL─▶ PASSTHRU ─49.99 SOL─▶ elsewhere (1 h later, never trades)    pass-through
  TARGET ─0.5 SOL─▶ SMALLBAL, SMALLBAL ─0.04─▶ elsewhere (keeps ~0.46 SOL ~$69)  empty (below the $100 bar)
  TARGET ──0.1──▶ MERCHANT ◀── 250 payers                       (degree cap: not a shared destination)
Token dust, day 11 (live: West, 118 wallets):
  TARGET ─0.000001 MEME5─▶ DUSTPING1..3 in ONE tx, each sends it straight back   dust pings: not candidates
Negative controls from live false positives, day 12 (2026-12-04):
  TARGET ⇄ LPPOOL  USDC ×2 in, ×2 out, plain transfers       a pool account (PDA, off-curve): never a candidate
  TARGET ─wSOL+USDC─▶ LPV (OPEN_POSITION), LPV ─▶ TARGET (DECREASE_LIQUIDITY)   liquidity ops: not transfers
  FRIEND_C (own funder, trades on its own) ─20 SOL─▶ TARGET, 4 days later TARGET ─1,500 USDC─▶ FRIEND_C,
    and both buy FT1..FT3 within ~15 s (never the same slot)   a friend who sends money: weak/possible, never likely
Exchange hot-wallet rotation, day 13 (live 2026-12-10, a Coinbase deposit address):
  TARGET ─100 USDC ×3─▶ ROT_DEP ◀─50 USDC ×2─ ROTPAYER; ROT_DEP ─▶ ROT_HOT1 150, ROT_HOT2 140, Binance 110
    (both hot wallets past the degree cap, none gets 80%)       deposit address; ROTPAYER pays the same account
  TARGET ─300 USDC─▶ SPLITTER ─▶ PAL1 100, PAL2 100, Binance 100 (never trades)   NOT a deposit address
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from undertherug.addresses import b58encode, is_on_curve
from undertherug.hubs import SYSTEM_PROGRAM

LAMPORTS = 1_000_000_000
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
JUPITER = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
PUMPFUN = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
JITO_TIP = "96gYZGLnJYVFmbjzopPSU6QiEV5fGqZNyN9nmNhvrZU5"
BINANCE = "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9"
WSOL = "So11111111111111111111111111111111111111112"
BASE_TS = 1_790_000_000  # 2026-09-21


def addr(name: str) -> str:
    """A keypair-like address (on the ed25519 curve), deterministic per name."""
    i = 0
    while True:
        a = b58encode(hashlib.sha256(f"{name}#{i}".encode() if i else name.encode()).digest())
        if is_on_curve(a):
            return a
        i += 1


def pda(name: str) -> str:
    """A program-derived address (OFF the curve, no private key): pool / vault / position accounts."""
    i = 0
    while True:
        a = b58encode(hashlib.sha256(f"pda:{name}#{i}".encode()).digest())
        if not is_on_curve(a):
            return a
        i += 1


W = {n: addr(n) for n in ["PARENT", "TARGET", "CHILD1", "CHILD2", "SIB1", "SIB2", "OLDFRIEND", "OLDFUNDER",
                          "BUSY", "POISONER", "POOL", "TOKEN_X", "WSOL_ACCT", "TOKEN_ACCT",
                          "FRIEND_B", "OLDFUNDER2", "SPAMMER", "TOKEN_SPAM", "COLD", "STRANGER",
                          "DEP", "OTHERGUY", "MERCHANT", "VAULT", "RELAYER",
                          "UPOOL", "FEECOLL", "APPFEE", "MAIN", "TOKEN_Y", "USDC", "UNKNOWN_ROUTER",
                          "CASINO_DEP", "CASINO_HOT", "SIDE", "PERP_DEP",
                          "GEM_DEP", "GEM_HOT", "C2_DEP", "C2_COLL", "PAYOUT_HOT", "TRADER",
                          "KOL", "SIDE_K1", "SIDE_K2", "SMALLGUY", "BAGS", "OLDFUNDER_K",
                          "SIDE_K3", "SIDE_K4", "SMALL2",
                          "EXCH_LIKE", "BAGGY", "MEME1", "MEME2", "MEME3", "PAYSVC",
                          "PASSTHRU", "SMALLBAL",
                          "SIDE_CO", "COPYCAT", "RANDOMBUY", "T1", "T2", "T3", "T4", "T5",
                          "BATCH1", "BATCH2", "BATCH3", "MEME4", "GIFT",
                          "DUSTPING1", "DUSTPING2", "DUSTPING3", "MEME5",
                          "FRIEND_C", "FRIENDFUNDER", "FT1", "FT2", "FT3", "LPV",
                          "ROT_DEP", "ROT_HOT1", "ROT_HOT2", "ROTPAYER", "SPLITTER", "PAL1", "PAL2",
                          "OLDSIDE", "OLDSPAM", "KDEP"]}
W["LPPOOL"] = pda("LPPOOL")  # a pool account: program-derived, off the ed25519 curve
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"  # real mint: exercises the value-mint path


class Builder:
    def __init__(self) -> None:
        self.txs: list[dict] = []
        self.slot = 300_000_000

    def _tx(self, ts: int, fee_payer: str, *, type_="TRANSFER", source="SYSTEM_PROGRAM", native=(), tokens=(),
            programs=(SYSTEM_PROGRAM,), account_data=(), error=None) -> dict:
        self.slot += 1
        sig = b58encode(hashlib.sha256(f"sig{len(self.txs)}".encode()).digest() * 2)
        tx = {
            "signature": sig, "slot": self.slot, "timestamp": ts, "type": type_, "source": source,
            "fee": 5000, "feePayer": fee_payer, "transactionError": error,
            "nativeTransfers": [{"fromUserAccount": a, "toUserAccount": b, "amount": int(l)} for a, b, l in native],
            "tokenTransfers": list(tokens),
            "accountData": list(account_data),
            "instructions": [{"programId": p, "accounts": [], "data": "", "innerInstructions": []} for p in programs],
        }
        self.txs.append(tx)
        return tx

    def transfer(self, ts, src, dst, sol, fee_payer=None, **kw):
        return self._tx(ts, fee_payer or src, native=[(src, dst, sol * LAMPORTS)], **kw)

    def swap(self, ts, wallet, program, sol_in, mint):
        return self._tx(
            ts, wallet, type_="SWAP", source="JUPITER" if program == JUPITER else "PUMP_FUN",
            native=[(wallet, W["POOL"], sol_in * LAMPORTS)],
            tokens=[{"fromUserAccount": W["POOL"], "toUserAccount": wallet, "fromTokenAccount": addr("pool_ta"),
                     "toTokenAccount": addr(wallet + "_ta"), "tokenAmount": 1000.0, "mint": mint}],
            programs=(program, TOKEN_PROGRAM, SYSTEM_PROGRAM),
        )

    def token_send(self, ts, src, dst, mint, amount, fee_payer=None):
        return self._tx(ts, fee_payer or src, type_="TRANSFER", source="SOLANA_PROGRAM_LIBRARY",
                        tokens=[{"fromUserAccount": src, "toUserAccount": dst, "fromTokenAccount": addr(src + mint),
                                 "toTokenAccount": addr(dst + mint), "tokenAmount": float(amount), "mint": mint}],
                        programs=(TOKEN_PROGRAM,))

    def router_swap(self, ts, wallet, pool, sol_in, mint_out, fee_to, fee_usdc):
        """Swap through a program we don't know, paying an app fee in USDC inside the same tx."""
        leg = lambda a, b, mint, amt: {"fromUserAccount": a, "toUserAccount": b, "fromTokenAccount": addr(a + mint),
                                       "toTokenAccount": addr(b + mint), "tokenAmount": float(amt), "mint": mint}
        return self._tx(ts, wallet, type_="UNKNOWN", source="UNKNOWN",
                        tokens=[leg(wallet, pool, WSOL, sol_in), leg(pool, wallet, mint_out, 1000),
                                leg(wallet, fee_to, W["USDC"], fee_usdc)],
                        programs=(W["UNKNOWN_ROUTER"], TOKEN_PROGRAM))

    def wrap_sol(self, ts, wallet, wsol_acct, sol):
        return self._tx(ts, wallet, type_="UNKNOWN", native=[(wallet, wsol_acct, sol * LAMPORTS)],
                        programs=(SYSTEM_PROGRAM, TOKEN_PROGRAM),
                        account_data=[{"account": wsol_acct, "nativeBalanceChange": int(sol * LAMPORTS),
                                       "tokenBalanceChanges": [{"userAccount": wallet, "tokenAccount": wsol_acct,
                                                                "mint": WSOL, "rawTokenAmount": {}}]}])

    def close_refund(self, ts, wallet, token_acct):
        # Close of an empty token account: rent comes back, no token balance change is reported.
        return self._tx(ts, wallet, type_="CLOSE_ACCOUNT", native=[(token_acct, wallet, 2_039_280)],
                        programs=(TOKEN_PROGRAM,))


def build() -> tuple[list[dict], dict[str, str]]:
    b, t = Builder(), BASE_TS
    m = 60
    b.transfer(t, BINANCE, W["PARENT"], 10)
    b.transfer(t + 10 * m, W["PARENT"], W["TARGET"], 5)          # target's first tx
    b.transfer(t + 12 * m, W["PARENT"], W["SIB1"], 3)
    b.transfer(t + 13 * m, W["PARENT"], W["SIB2"], 3)
    b.swap(t + 15 * m, W["SIB1"], PUMPFUN, 0.5, W["TOKEN_X"])
    b.transfer(t + 20 * m, W["TARGET"], W["CHILD1"], 2)
    b.swap(t + 23 * m, W["CHILD1"], PUMPFUN, 1, W["TOKEN_X"])
    b.transfer(t + 30 * m, W["TARGET"], W["CHILD2"], 1.5)
    b.swap(t + 150 * m, W["CHILD2"], JUPITER, 0.7, W["TOKEN_X"])
    b.transfer(t - 86_400, W["OLDFUNDER"], W["OLDFRIEND"], 0.5)   # OLDFRIEND funded before
    b.transfer(t + 40 * m, W["TARGET"], W["OLDFRIEND"], 1)
    # noise on the target
    b.swap(t + 45 * m, W["TARGET"], JUPITER, 0.8, W["TOKEN_X"])
    b.transfer(t + 46 * m, W["TARGET"], JITO_TIP, 0.01)
    b.wrap_sol(t + 47 * m, W["TARGET"], W["WSOL_ACCT"], 0.3)
    b.close_refund(t + 48 * m, W["TARGET"], W["TOKEN_ACCT"])
    b.transfer(t + 49 * m, W["POISONER"], W["TARGET"], 0.000001)
    b.transfer(t + 50 * m, W["TARGET"], W["CHILD1"], 0.2, error={"InstructionError": [0, "Custom"]})
    # busy wallet: many counterparties, one of which is the target
    for i in range(300):
        b.transfer(t + 100 + i, W["BUSY"], addr(f"rand{i}"), 0.02)
    b.transfer(t + 55 * m, W["BUSY"], W["TARGET"], 1)
    b.transfer(t + 60 * m, W["TARGET"], BINANCE, 4)
    # --- step 2: direct transfers
    d = 86_400
    b.transfer(t - 2 * d, W["OLDFUNDER2"], W["FRIEND_B"], 2)
    b.transfer(t + 70 * m, W["TARGET"], W["FRIEND_B"], 0.5)
    b.transfer(t + 90 * m, W["TARGET"], W["FRIEND_B"], 0.5)
    b.transfer(t + 100 * m, W["FRIEND_B"], W["TARGET"], 1.2)
    b.token_send(t + 110 * m, W["TARGET"], W["CHILD1"], W["TOKEN_X"], 500)
    b.token_send(t + 115 * m, W["SPAMMER"], W["TARGET"], W["TOKEN_SPAM"], 1_000_000)
    # --- step 2: shared sweep to a cold wallet
    b.transfer(t + d, W["CHILD1"], W["COLD"], 2.5)
    b.transfer(t + d + 3600, W["SIB1"], W["COLD"], 2)
    b.transfer(t + 2 * d, W["TARGET"], W["COLD"], 1)
    b.transfer(t + 2 * d + 300, W["STRANGER"], W["COLD"], 0.8)
    b.transfer(t + 3 * d, W["TARGET"], W["COLD"], 1)
    # --- step 2: shared CEX deposit address
    b.transfer(t + 4 * d, W["TARGET"], W["DEP"], 1.2)
    b.transfer(t + 4 * d + 3600, W["OTHERGUY"], W["DEP"], 3)
    b.transfer(t + 4 * d + 7200, W["DEP"], BINANCE, 4.2)
    # --- step 2: negative control, a busy merchant
    for i in range(250):
        b.transfer(t + 2 * d + i, addr(f"payer{i}"), W["MERCHANT"], 0.05)
    b.transfer(t + 5 * d, W["TARGET"], W["MERCHANT"], 0.1)
    # --- relay patterns
    r = t + 6 * d
    b.transfer(r, BINANCE, W["TARGET"], 0.8)
    b.transfer(r + 120, W["TARGET"], W["VAULT"], 0.7995)
    b.transfer(r + 3600, BINANCE, W["TARGET"], 0.3)
    b.transfer(r + 3840, W["OTHERGUY"], W["TARGET"], 0.2)
    b.transfer(r + 4000, W["TARGET"], W["VAULT"], 0.4994)
    b.transfer(r + 7200, BINANCE, W["TARGET"], 2.0)
    b.transfer(r + 7260, W["TARGET"], W["VAULT"], 1.5)
    b.transfer(r + 7290, W["TARGET"], W["CHILD2"], 0.4995)
    b.transfer(r + 10800, BINANCE, W["TARGET"], 0.5)
    b.transfer(r + 11100, W["TARGET"], W["FRIEND_B"], 0.3)
    b.transfer(r + 14400, BINANCE, W["TARGET"], 0.25)
    b.transfer(r + 25200, W["TARGET"], W["VAULT"], 0.2495)
    b.transfer(r + 20000, BINANCE, W["RELAYER"], 1.0)
    b.transfer(r + 20060, W["RELAYER"], W["TARGET"], 0.999)
    # --- lessons from the live FOMO wallet
    f = t + 7 * d
    for i in range(3):
        b.router_swap(f + i * 600, W["TARGET"], W["UPOOL"], 0.5, W["TOKEN_Y"], W["FEECOLL"], 0.3)
    for i in range(3):
        b.transfer(f + 3000 + i * 60, W["TARGET"], W["APPFEE"], 0.00148844)
    for i in range(4):
        b.transfer(f + 4000 + i * 60, addr(f"FEEPAYER{i}"), W["APPFEE"], 0.00148844)
    b.token_send(f + 5000, W["TARGET"], W["MAIN"], W["USDC"], 300)
    b.token_send(f + 9000, W["MAIN"], W["TARGET"], W["USDC"], 100)
    # --- service accounts
    s = t + 8 * d
    for i in range(220):
        b.token_send(s - 3600 + i, addr(f"cdep{i}"), W["CASINO_HOT"], USDC_MINT, 50)
    for i in range(3):
        b.token_send(s + i * 3600, W["TARGET"], W["CASINO_DEP"], USDC_MINT, 500)
        b.token_send(s + i * 3600 + 240, W["CASINO_DEP"], W["CASINO_HOT"], USDC_MINT, 500)
    b.token_send(s + 20000, W["SIDE"], W["CASINO_DEP"], USDC_MINT, 200)
    b.token_send(s + 20300, W["CASINO_DEP"], W["CASINO_HOT"], USDC_MINT, 200)
    b.token_send(s + 25000, W["SIDE"], W["CASINO_DEP"], USDC_MINT, 150)
    b.token_send(s + 25300, W["CASINO_DEP"], W["CASINO_HOT"], USDC_MINT, 150)
    b.token_send(s + 21000, W["SPAMMER"], W["CASINO_DEP"], W["TOKEN_SPAM"], 1_000_000)
    b.token_send(s + 30000, W["TARGET"], W["PERP_DEP"], USDC_MINT, 1000)
    b.token_send(s + 30120, W["PERP_DEP"], BINANCE, USDC_MINT, 1000)
    # --- deposit patterns seen on real wallets
    g = t + 9 * d
    b.transfer(g, W["TARGET"], W["GEM_DEP"], 2)
    b.transfer(g + 3 * 3600, W["TARGET"], W["GEM_DEP"], 2)
    b.transfer(g + 6 * 3600, W["GEM_DEP"], W["GEM_HOT"], 0.5, fee_payer=W["GEM_HOT"])
    for i in range(30):
        b.token_send(g - 7200 + i, addr(f"c2dep{i}"), W["C2_COLL"], USDC_MINT, 20)
    for i in range(2):
        b.token_send(g + 1000 + i * 3600, W["TARGET"], W["C2_DEP"], USDC_MINT, 100)
        b.token_send(g + 1300 + i * 3600, W["C2_DEP"], W["C2_COLL"], USDC_MINT, 100)
    for i in range(210):
        b.token_send(g - 5000 + i, W["PAYOUT_HOT"], addr(f"payee{i}"), USDC_MINT, 5)
    b.token_send(g + 9000, W["PAYOUT_HOT"], W["COLD"], USDC_MINT, 50)
    # A personal trading wallet that forwards all its USDC to a fan-in collector (live false positive).
    b.token_send(g + 12000, W["TARGET"], W["TRADER"], USDC_MINT, 80)
    for i in range(3):
        b.swap(g + 12100 + i * 60, W["TRADER"], JUPITER, 0.05, W["TOKEN_X"])
    b.token_send(g + 13000, W["TRADER"], W["C2_COLL"], USDC_MINT, 80)
    # --- precision for busy targets
    e = t + 10 * d
    for i in range(70):
        b.transfer(e - 7200 + i, W["EXCH_LIKE"], addr(f"exl{i}"), 0.05)
    b.transfer(e, W["EXCH_LIKE"], W["TARGET"], 1)
    for i, m in enumerate(("MEME1", "MEME2", "MEME3")):
        b.token_send(e + 600 + i * 60, W["TARGET"], W["BAGGY"], W[m], 5_000_000)
    for i in range(2):
        b.token_send(e + 1200 + i * 600, W["TARGET"], W["PAYSVC"], USDC_MINT, 300)
    b.token_send(e + 3000, W["PAYSVC"], W["TARGET"], USDC_MINT, 200)
    for i in range(12):
        b.token_send(e + 4000 + i, addr(f"payer{i}"), W["PAYSVC"], USDC_MINT, 100)
    leg = lambda a, c, mint, amt: {"fromUserAccount": a, "toUserAccount": c, "fromTokenAccount": addr(a + mint),
                                   "toTokenAccount": addr(c + mint), "tokenAmount": float(amt), "mint": mint}
    b._tx(e + 4500, W["TARGET"], type_="TRANSFER", source="SOLANA_PROGRAM_LIBRARY",
          tokens=[leg(W["TARGET"], W[w], W["MEME4"], 1_000_000) for w in ("BATCH1", "BATCH2", "BATCH3")],
          programs=(TOKEN_PROGRAM,))
    for i in range(20):
        b.token_send(e + 4600 + i, W["TARGET"], addr(f"gift{i}"), W["GIFT"], 1000)
    b.transfer(e + 5000, W["TARGET"], W["PASSTHRU"], 50)
    b.transfer(e + 8600, W["PASSTHRU"], addr("ptdest"), 49.99)
    b.transfer(e + 5100, W["TARGET"], W["SMALLBAL"], 0.5)
    b.transfer(e + 9000, W["SMALLBAL"], addr("sbdest"), 0.04)
    pings = ("DUSTPING1", "DUSTPING2", "DUSTPING3")
    b._tx(e + 9500, W["TARGET"], type_="TRANSFER", source="SOLANA_PROGRAM_LIBRARY",
          tokens=[leg(W["TARGET"], W[w], W["MEME5"], 0.000001) for w in pings], programs=(TOKEN_PROGRAM,))
    for i, w in enumerate(pings):
        b.token_send(e + 9585 + i, W[w], W["TARGET"], W["MEME5"], 0.000001)
    # --- negative controls from live false positives (2026-12-04)
    x = t + 12 * d
    for i in range(2):
        b.token_send(x + i * 600, W["TARGET"], W["LPPOOL"], USDC_MINT, 400)
        b.token_send(x + 300 + i * 600, W["LPPOOL"], W["TARGET"], USDC_MINT, 390)
    lp = lambda ts, a, c, kind: b._tx(ts, W["TARGET"], type_=kind, source="PANCAKESWAP",
                                       tokens=[leg(a, c, WSOL, 6.5), leg(a, c, USDC_MINT, 200)],
                                       programs=(addr("SOME_CLMM_PROGRAM"), TOKEN_PROGRAM))
    lp(x + 2000, W["TARGET"], W["LPV"], "OPEN_POSITION")
    lp(x + 9000, W["LPV"], W["TARGET"], "DECREASE_LIQUIDITY")
    b.transfer(x - 30 * d, W["FRIENDFUNDER"], W["FRIEND_C"], 40)       # the friend has a life of its own
    for i in range(8):
        b.swap(x - 20 * d + i * 3600, W["FRIEND_C"], PUMPFUN, 0.5, addr(f"friendtok{i}"))
    b.transfer(x + 3000, W["FRIEND_C"], W["TARGET"], 20)
    b.token_send(x + 4 * d, W["TARGET"], W["FRIEND_C"], USDC_MINT, 1500)
    for i, tok in enumerate(("FT1", "FT2", "FT3")):
        ts = x + 5000 + i * 900
        b.swap(ts, W["TARGET"], JUPITER, 0.3, W[tok])
        b.swap(ts + (-15 if i < 2 else 12), W["FRIEND_C"], PUMPFUN, 0.3, W[tok])
    # --- exchange that rotates its hot wallets (live 2026-12-10: a Coinbase deposit address swept to 11 hot wallets)
    y = t + 13 * d
    for k in (1, 2):
        for i in range(210):
            b.token_send(y - 7200 + i, addr(f"rothot{k}dep{i}"), W[f"ROT_HOT{k}"], USDC_MINT, 10)
    for i in range(3):
        b.token_send(y + i * 3600, W["TARGET"], W["ROT_DEP"], USDC_MINT, 100)
    for i in range(2):
        b.token_send(y + 900 + i * 3600, W["ROTPAYER"], W["ROT_DEP"], USDC_MINT, 50)
    b.token_send(y + 4 * 3600, W["ROT_DEP"], W["ROT_HOT1"], USDC_MINT, 150)
    b.token_send(y + 5 * 3600, W["ROT_DEP"], W["ROT_HOT2"], USDC_MINT, 140)
    b.token_send(y + 6 * 3600, W["ROT_DEP"], BINANCE, USDC_MINT, 110)
    # negative control: a wallet that never trades and splits its money between people and one hub
    b.token_send(y + 7 * 3600, W["TARGET"], W["SPLITTER"], USDC_MINT, 300)
    b.token_send(y + 8 * 3600, W["SPLITTER"], W["PAL1"], USDC_MINT, 100)
    b.token_send(y + 8 * 3600 + 60, W["SPLITTER"], W["PAL2"], USDC_MINT, 100)
    b.token_send(y + 8 * 3600 + 120, W["SPLITTER"], BINANCE, USDC_MINT, 100)
    labels = {v: k for k, v in W.items()}
    return b.txs, labels


def build_busy() -> tuple[list[dict], dict[str, str]]:
    """A busy KOL-style target (separate fixture). Recent history is all swaps, so a capped fetch
    (tests use target_max_txs=60) never reaches the older transfers. With sol_usd=150 the $1k cut is 6.67 SOL.

      day -200 KOL ─20 SOL─▶ SIDE_K3                             year scan only (tests limit the deep scan to 30 days)
      day -150 KOL swaps 10 SOL ×5 on Jupiter                     big trade legs: Solscan lists them, year scan drops them
      day -100 SIDE_K4 ─3000 USDC─▶ KOL                          year scan only
      day -90  KOL ─2 SOL─▶ SMALL2                                below the year scan's 5 SOL: never listed
      day -40  OLDFUNDER_K ─80 SOL─▶ KOL                         old big funding: found only by the deep scan
      day -20  KOL ─30 SOL─▶ SIDE_K1 (fresh)                     side wallet: found only by the deep scan
      day -15  SIDE_K2 ─2000 USDC─▶ KOL, KOL ─1500 USDC─▶ SIDE_K2  bidirectional, deep scan only
      day -12  KOL ─0.5 SOL─▶ SMALLGUY                            < $1k: dropped by the cut
      day -10  KOL ─TOKEN_X ×3─▶ BAGS                             memecoin bags: value unknown, kept
      day -5   SPAMMER ─TOKEN_SPAM─▶ KOL                          airdrop push from a stranger: spam
      day -9 .. now  120 swaps, plus swaps between the old transfers
    Counterparty histories (live 2026-12-10, DNfu… -> AXFZ…z24a): transfers older than every scan, seen only in
    the other wallet's history, which the lookup fetches anyway (a co-sender to the same deposit address):
      day -500 KOL ─40 SOL─▶ OLDSIDE (fresh)     day -2 KOL 10 SOL, OLDSIDE 5 SOL ─▶ KDEP ─▶ Binance   strong
      day -450 OLDSPAM ─TOKEN_SPAM─▶ KOL         day -2 OLDSPAM 3 SOL ─▶ KDEP     the old push stays spam
    Co-trading, last 3 hours (KOL buys T1..T5, 10 min apart):
      SIDE_CO buys T1..T4 in the SAME slot as KOL (and got 2 SOL from KOL)      side wallet: co-trading
      COPYCAT buys T1..T5 3 s AFTER KOL, every time (tipped KOL 0.3 SOL)        copy-trader-like: discounted
      RANDOMBUY buys T1 once, 10 s after (sent KOL 0.2 SOL)                     1 token: not a signal
    """
    b = Builder()
    now = BASE_TS + 60 * 86_400
    day = 86_400
    b.transfer(now - 500 * day, W["KOL"], W["OLDSIDE"], 40)
    b.token_send(now - 450 * day, W["OLDSPAM"], W["KOL"], W["TOKEN_SPAM"], 1_000_000)
    b.transfer(now - 200 * day, W["KOL"], W["SIDE_K3"], 20)
    for i in range(5):
        b.swap(now - 150 * day + i * 600, W["KOL"], JUPITER, 10, W["TOKEN_X"])
    b.token_send(now - 100 * day, W["SIDE_K4"], W["KOL"], USDC_MINT, 3000)
    b.transfer(now - 90 * day, W["KOL"], W["SMALL2"], 2)
    b.transfer(now - 40 * day, W["OLDFUNDER_K"], W["KOL"], 80)
    for i in range(30):
        b.swap(now - 35 * day + i * 600, W["KOL"], JUPITER, 0.2, W["TOKEN_X"])
    b.transfer(now - 20 * day, W["KOL"], W["SIDE_K1"], 30)
    b.swap(now - 20 * day + 120, W["SIDE_K1"], PUMPFUN, 1, W["TOKEN_X"])
    b.token_send(now - 15 * day, W["SIDE_K2"], W["KOL"], USDC_MINT, 2000)
    b.token_send(now - 15 * day + 3600, W["KOL"], W["SIDE_K2"], USDC_MINT, 1500)
    b.transfer(now - 12 * day, W["KOL"], W["SMALLGUY"], 0.5)
    for i in range(3):
        b.token_send(now - 10 * day + i * 3600, W["KOL"], W["BAGS"], W["TOKEN_X"], 1_000_000)
    b.token_send(now - 5 * day, W["SPAMMER"], W["KOL"], W["TOKEN_SPAM"], 1_000_000)
    for i in range(120):
        b.swap(now - 9 * day + i * 6000, W["KOL"], JUPITER, 0.1, W["TOKEN_X"])
    b.transfer(now - day, W["KOL"], W["SIDE_CO"], 2)
    b.transfer(now - 2 * day, W["KOL"], W["KDEP"], 10)
    b.transfer(now - 2 * day + 600, W["OLDSIDE"], W["KDEP"], 5)
    b.transfer(now - 2 * day + 1200, W["OLDSPAM"], W["KDEP"], 3)
    b.transfer(now - 2 * day + 1800, W["KDEP"], BINANCE, 18)
    b.transfer(now - 2 * day, W["COPYCAT"], W["KOL"], 0.3)
    b.transfer(now - 2 * day + 60, W["RANDOMBUY"], W["KOL"], 0.2)
    for i, tok in enumerate(("T1", "T2", "T3", "T4", "T5")):
        ts = now - 3 * 3600 + i * 600
        b.swap(ts, W["KOL"], JUPITER, 1, W[tok])
        if i < 4:
            b.slot -= 1  # next tx lands in the same slot as the KOL's buy
            b.swap(ts, W["SIDE_CO"], PUMPFUN, 0.5, W[tok])
        b.swap(ts + 3, W["COPYCAT"], JUPITER, 0.2, W[tok])
        if i == 0:
            b.swap(ts + 10, W["RANDOMBUY"], JUPITER, 0.1, W[tok])
    labels = {v: k for k, v in W.items()}
    return b.txs, labels


# --- runner board (runners.py): market rows as GeckoTerminal / DexScreener would give them, planted runners and
# negative controls. Wallets: three KOL traders (KOL_B has a side wallet), one KOL who dumps.
R = {n: addr("runner_" + n) for n in ["RUN", "VOLONLY", "SOLO", "DUMP", "MAJOR", "RUG", "BOTS", "QUIET", "DUD",
                                       "KOL_A", "KOL_B", "KOL_B_SIDE", "KOL_C", "KOL_D", "NOBODY"]}
R.update({n: addr("runner_" + n) for n in ["KOL_A_SIDE1", "KOL_A_SIDE2", "KOL_D_SIDE", "STRANGER_HOLDER"]})
RUNNER_WALLETS = {R["KOL_A"]: {"trader": "kol_a", "name": "Alpha", "role": "kol"},
                  R["KOL_A_SIDE1"]: {"trader": "kol_a", "name": "Alpha", "role": "side"},
                  R["KOL_A_SIDE2"]: {"trader": "kol_a", "name": "Alpha", "role": "side"},
                  R["KOL_B"]: {"trader": "kol_b", "name": "Bravo", "role": "kol"},
                  R["KOL_B_SIDE"]: {"trader": "kol_b", "name": "Bravo", "role": "side"},
                  R["KOL_C"]: {"trader": "kol_c", "name": "Charlie", "role": "kol"},
                  R["KOL_D"]: {"trader": "kol_d", "name": "Delta", "role": "kol"},
                  R["KOL_D_SIDE"]: {"trader": "kol_d", "name": "Delta", "role": "side"}}


def runner_row(mint, *, vol_m5, vol_h1, fdv, liq=80_000, buys=300, sells=120, buyers=200, traders=260, chg_h1=40.0,
               age_s=3 * 3600, now=0, price=0.001, trending=True, symbol=None):
    return {"mint": mint, "symbol": symbol, "name": None, "pool": None, "price": price, "fdv": fdv, "liq": liq,
            "vol_m5": vol_m5, "vol_h1": vol_h1, "vol_h24": vol_h1 * 6, "buys_m5": buys, "sells_m5": sells,
            "buyers_m5": buyers, "traders_m5": traders, "chg_m5": 10.0, "chg_h1": chg_h1,
            "created": now - age_s, "src": "geckoterminal" if trending else "dexscreener", "trending": trending,
            "image": f"https://coin-images.coingecko.com/coins/images/1/large/{symbol or 'x'}.png"}


def runner_market(now):
    """The trending list at `now`: a planted runner (spike + KOLs), a volume-only token, and controls."""
    return [
        runner_row(R["RUN"], vol_m5=180_000, vol_h1=250_000, fdv=400_000, now=now, symbol="RUN"),      # spike, KOLs below
        runner_row(R["VOLONLY"], vol_m5=150_000, vol_h1=300_000, fdv=300_000, now=now, symbol="VOL"),  # no KOLs
        runner_row(R["SOLO"], vol_m5=160_000, vol_h1=1_600_000, fdv=900_000, now=now, symbol="SOLO"),     # one KOL, 2 wallets
        runner_row(R["DUMP"], vol_m5=200_000, vol_h1=700_000, fdv=2_000_000, now=now, symbol="DUMP"),   # KOL sells it
        runner_row(R["MAJOR"], vol_m5=900_000, vol_h1=9_000_000, fdv=400_000_000, age_s=400 * 86400, now=now, symbol="BIG"),
        runner_row(R["RUG"], vol_m5=117_000, vol_h1=172_000, fdv=20, liq=500, chg_h1=-99.8, now=now, symbol="RUG"),
        runner_row(R["BOTS"], vol_m5=170_000, vol_h1=250_000, fdv=800_000, buys=1300, sells=700, buyers=150, traders=170,
                   now=now, symbol="BOTS"),
        runner_row(USDC_MINT, vol_m5=500_000, vol_h1=5_000_000, fdv=9e9, age_s=900 * 86400, now=now, symbol="USDC"),
    ]


def main(out: str = "examples/demo_fixture.json") -> None:
    txs, labels = build()
    Path(out).write_text(json.dumps({"labels": labels, "transactions": txs}, indent=1))
    print(f"wrote {out}: {len(txs)} txs; target = {W['TARGET']}", file=sys.stderr)


if __name__ == "__main__":
    main(*sys.argv[1:])
