-- SQLite schema (portable to Postgres with minor type changes).
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS wallets (
    address     TEXT PRIMARY KEY,
    first_seen  INTEGER,          -- unix ts of earliest tx we have seen (NULL if unknown)
    label       TEXT,             -- e.g. "Binance hot wallet", "jito_tip"; probabilistic
    is_hub      INTEGER NOT NULL DEFAULT 0,
    hub_reason  TEXT,             -- "known_label" | "degree_cap" | NULL
    updated_at  INTEGER NOT NULL
);

-- One row per piece of evidence. Every row must carry a signature so it is one click from the chain.
CREATE TABLE IF NOT EXISTS edges (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    src         TEXT NOT NULL,
    dst         TEXT NOT NULL,
    type        TEXT NOT NULL,    -- "funding" | "transfer" | "token_transfer" | "shared_sweep"; later "co_trade"
    amount      REAL,             -- SOL for funding/transfer; token units otherwise
    mint        TEXT NOT NULL DEFAULT '',  -- '' for SOL (NULL would defeat the UNIQUE constraint)
    ts          INTEGER NOT NULL,
    slot        INTEGER,
    signature   TEXT NOT NULL,
    meta_json   TEXT,             -- edge annotations (child_fresh, minutes_to_first_swap, ...)
    UNIQUE (signature, src, dst, type, mint)
);
CREATE INDEX IF NOT EXISTS edges_src ON edges(src);
CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst);

CREATE TABLE IF NOT EXISTS lookups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    address     TEXT NOT NULL,
    kind        TEXT NOT NULL,    -- "funding_tree" | "links"
    params_json TEXT NOT NULL,    -- config used, so cached results are comparable
    result_json TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS lookups_addr ON lookups(address, kind, created_at);

-- Reserved for step 4 (AI judge): packet + verdict log for evals.
CREATE TABLE IF NOT EXISTS verdicts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target      TEXT NOT NULL,
    candidate   TEXT NOT NULL,
    model       TEXT NOT NULL,
    packet_json TEXT NOT NULL,
    verdict_json TEXT,
    accepted    INTEGER NOT NULL,  -- 0 if rejected by validation
    reject_reason TEXT,
    created_at  INTEGER NOT NULL
);
