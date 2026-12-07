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
    ('bank_statement', 'Bank Statement', 'No receipt available - derived only from a bank/card statement line (merchant, amount, date); category inferred from merchant name alone, lower confidence.', 2)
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
