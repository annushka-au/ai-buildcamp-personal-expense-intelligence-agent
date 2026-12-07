-- Personal Expense Intelligence Agent — PostgreSQL schema
--
-- Mirrors the structure of data/expenses.json (the project's synthetic
-- dataset) as a real table: same six fields, same seven categories,
-- plus proper types (DATE, NUMERIC for money) and indexes matching how
-- agent.py's query_expenses actually filters (by date range, category,
-- merchant).
--
-- Usage:
--   createdb expense_agent
--   psql -d expense_agent -f db/schema.sql

CREATE TABLE IF NOT EXISTS expenses (
    id           TEXT PRIMARY KEY,
    date         DATE NOT NULL,
    merchant     VARCHAR(100) NOT NULL,
    category     VARCHAR(20) NOT NULL CHECK (category IN (
                     'dining', 'groceries', 'health', 'household',
                     'subscriptions', 'transport', 'utilities'
                 )),
    description  TEXT NOT NULL,
    total        NUMERIC(10, 2) NOT NULL CHECK (total >= 0),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_expenses_date     ON expenses (date);
CREATE INDEX IF NOT EXISTS idx_expenses_category ON expenses (category);
CREATE INDEX IF NOT EXISTS idx_expenses_merchant ON expenses (merchant);

-- ---------------------------------------------------------------------
-- embedding: semantic-search vector over "merchant category description",
-- the same text search_expenses indexed via minsearch before this moved
-- to pgvector. text-embedding-3-small -> 1536 dims.
-- ---------------------------------------------------------------------

CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE expenses ADD COLUMN IF NOT EXISTS embedding vector(1536);

CREATE INDEX IF NOT EXISTS idx_expenses_embedding ON expenses
    USING hnsw (embedding vector_cosine_ops);

-- ---------------------------------------------------------------------
-- source_type: what evidence backs this expense record.
--
-- A receipt gives itemized detail; a bank/card statement line (used when
-- the receipt is lost) gives only merchant + amount + date, so category
-- has to be inferred from the merchant name alone - lower confidence,
-- and a likely candidate for staged_files.result = 'needs_human_review'.
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS source_type_dictionary (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    description TEXT NOT NULL,
    sort_order  SMALLINT NOT NULL
);

INSERT INTO source_type_dictionary (code, label, description, sort_order) VALUES
    ('receipt',        'Receipt',        'Backed by an itemized receipt/bill/invoice document.', 1),
    ('bank_statement', 'Bank Statement', 'No receipt available - derived only from a bank/card statement line (merchant, amount, date); category inferred from merchant name alone, lower confidence.', 2),
    ('manual',          'Manual Entry',   'Entered by hand directly on the Dashboard, not derived from a document or bank line.', 3)
ON CONFLICT (code) DO NOTHING;

ALTER TABLE expenses
    ADD COLUMN IF NOT EXISTS source_type TEXT NOT NULL DEFAULT 'receipt'
    REFERENCES source_type_dictionary(code);

-- ---------------------------------------------------------------------
-- households: multi-tenancy. Every expenses/staged_files row belongs to
-- exactly one household - agent.py's tools take household_id as a
-- required, code-bound parameter (never something the model fills in),
-- so one household's chat session has no way to read or write another's
-- data. This is tenant *isolation*, not authentication - nothing here
-- verifies that whoever picked a household_id is actually a member of it;
-- a real deployment would pair this with real auth in front of api.py.
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS households (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

INSERT INTO households (id, name) VALUES
    ('household-1', 'The Original Household'),
    ('household-2', 'The Chen Household')
ON CONFLICT (id) DO NOTHING;

ALTER TABLE expenses
    ADD COLUMN IF NOT EXISTS household_id TEXT NOT NULL DEFAULT 'household-1'
    REFERENCES households(id);

CREATE INDEX IF NOT EXISTS idx_expenses_household ON expenses (household_id);

-- ---------------------------------------------------------------------
-- budgets: one monthly target per (household, category), for the
-- dashboard's budget-vs-actual view (pages/Dashboard.py,
-- GET /dashboard). Seeded in db/seed_expenses.py alongside the two
-- households' expense data.
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS budgets (
    household_id   TEXT NOT NULL REFERENCES households(id),
    category       VARCHAR(20) NOT NULL CHECK (category IN (
                       'dining', 'groceries', 'health', 'household',
                       'subscriptions', 'transport', 'utilities'
                   )),
    monthly_amount NUMERIC(10, 2) NOT NULL CHECK (monthly_amount >= 0),
    PRIMARY KEY (household_id, category)
);

-- ---------------------------------------------------------------------
-- real_expenses: a real household's real transactions, completely
-- separate from `expenses` (which holds the seeded synthetic/demo
-- dataset) - not a view, not a shared column, a genuinely different
-- table, so a real household's data can never be joined, searched, or
-- aggregated together with demo data by accident.
--
-- The one structural difference from `expenses`: embedding is vector(768)
-- (Ollama's nomic-embed-text), not vector(1536) (OpenAI's
-- text-embedding-3-small) - see embeddings.py. A real household's real
-- bank/receipt text must never reach a paid cloud LLM, including for
-- embedding, so it needs its own local-model-sized column, not a cast of
-- the cloud one. The two vector spaces are never compared to each other.
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS real_expenses (
    id           TEXT PRIMARY KEY,
    household_id TEXT NOT NULL REFERENCES households(id),
    date         DATE NOT NULL,
    merchant     VARCHAR(100) NOT NULL,
    category     VARCHAR(20) NOT NULL CHECK (category IN (
                     'dining', 'groceries', 'health', 'household',
                     'subscriptions', 'transport', 'utilities'
                 )),
    description  TEXT NOT NULL,
    total        NUMERIC(10, 2) NOT NULL CHECK (total >= 0),
    source_type  TEXT NOT NULL DEFAULT 'receipt' REFERENCES source_type_dictionary(code),
    embedding    vector(768),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_real_expenses_date      ON real_expenses (date);
CREATE INDEX IF NOT EXISTS idx_real_expenses_category  ON real_expenses (category);
CREATE INDEX IF NOT EXISTS idx_real_expenses_merchant  ON real_expenses (merchant);
CREATE INDEX IF NOT EXISTS idx_real_expenses_household ON real_expenses (household_id);
CREATE INDEX IF NOT EXISTS idx_real_expenses_embedding ON real_expenses
    USING hnsw (embedding vector_cosine_ops);

-- ---------------------------------------------------------------------
-- category_dictionary: categories are discovered, not a fixed closed
-- set - the 7 below are the starting point (and still what the LLM is
-- told to prefer when one genuinely fits), but write_expense_record
-- registers a new one here (ON CONFLICT DO NOTHING) *before* inserting
-- a row that uses it, the moment a real transaction doesn't fit any
-- existing category. Same reasoning as source_type_dictionary above: a
-- CHECK (category IN (...)) can only ever shrink or grow via a schema
-- migration; a dictionary table grows with a plain INSERT, from code,
-- at write time.
-- ---------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS category_dictionary (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    description TEXT NOT NULL,
    sort_order  SMALLINT NOT NULL
);

INSERT INTO category_dictionary (code, label, description, sort_order) VALUES
    ('dining',        'Dining',        'Restaurants, cafes, takeaway.', 1),
    ('groceries',     'Groceries',     'Supermarkets and grocery stores.', 2),
    ('health',        'Health',        'Medical, pharmacy, fitness.', 3),
    ('household',     'Household',     'Home goods, furniture, repairs.', 4),
    ('subscriptions', 'Subscriptions', 'Recurring digital/media services.', 5),
    ('transport',     'Transport',     'Fuel, public transport, rideshare.', 6),
    ('utilities',     'Utilities',     'Electricity, gas, water, internet, phone.', 7)
ON CONFLICT (code) DO NOTHING;

-- Replaces the CHECK (category IN (...)) on each table (set at table
-- creation above, for a fresh install) with a FK into the dictionary -
-- drop-then-add makes this safe to re-run.
ALTER TABLE expenses DROP CONSTRAINT IF EXISTS expenses_category_check;
ALTER TABLE expenses DROP CONSTRAINT IF EXISTS expenses_category_fkey;
ALTER TABLE expenses ADD CONSTRAINT expenses_category_fkey
    FOREIGN KEY (category) REFERENCES category_dictionary(code);

ALTER TABLE real_expenses DROP CONSTRAINT IF EXISTS real_expenses_category_check;
ALTER TABLE real_expenses DROP CONSTRAINT IF EXISTS real_expenses_category_fkey;
ALTER TABLE real_expenses ADD CONSTRAINT real_expenses_category_fkey
    FOREIGN KEY (category) REFERENCES category_dictionary(code);

ALTER TABLE budgets DROP CONSTRAINT IF EXISTS budgets_category_check;
ALTER TABLE budgets DROP CONSTRAINT IF EXISTS budgets_category_fkey;
ALTER TABLE budgets ADD CONSTRAINT budgets_category_fkey
    FOREIGN KEY (category) REFERENCES category_dictionary(code);

-- ---------------------------------------------------------------------
-- account: which bank account/card a transaction came from, for
-- households with more than one feeding into the same export or stage
-- folder (bank_statement.py's ACCOUNT_COLUMNS). Nullable - a receipt or
-- an export with no account column simply has no value here, not an
-- error.
-- ---------------------------------------------------------------------

ALTER TABLE expenses      ADD COLUMN IF NOT EXISTS account VARCHAR(100);
ALTER TABLE real_expenses ADD COLUMN IF NOT EXISTS account VARCHAR(100);

-- ---------------------------------------------------------------------
-- is_transfer: moving money between this household's own accounts (a
-- savings account, a term deposit, ...) - not real spending. Confirmed
-- live: a handful of such rows in one real export totalled far more than
-- a normal month's spending and inflated the reported total dramatically
-- before this was caught (see bank_statement.py's TRANSFER_PATTERN).
-- Stored, not discarded - still
-- visible in the raw transaction list - but excluded from every
-- aggregate (query_expenses' grouped/aggregate mode,
-- get_budget_comparison, find_anomalies, find_recurring_charges).
-- ---------------------------------------------------------------------

ALTER TABLE expenses      ADD COLUMN IF NOT EXISTS is_transfer BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE real_expenses ADD COLUMN IF NOT EXISTS is_transfer BOOLEAN NOT NULL DEFAULT FALSE;
