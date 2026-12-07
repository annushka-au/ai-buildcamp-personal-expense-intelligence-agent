-- Staging/ingestion tracking for the document-collection flow.
--
-- Every file that lands in a stage folder (data/stage/bank_statements/ or
-- data/stage/receipts/) gets one row in staged_files, regardless of what
-- eventually happens to it - this is the audit trail for the Collection
-- direction (see ARCHITECTURE.md), separate from the `expenses` table,
-- which only holds successfully extracted records.
--
-- Valid status/result values live in their own dictionary tables rather
-- than inline CHECK lists, so a new status can be added later with one
-- INSERT instead of an ALTER TABLE migration, and each value carries a
-- human-readable description alongside its code.
--
-- Requires db/schema.sql to have been applied first - staged_files
-- references both expenses(id) and source_type_dictionary(code), which
-- schema.sql creates.
--
-- Usage:
--   psql -d expense_agent -f db/schema.sql   (if not already applied)
--   psql -d expense_agent -f db/staging.sql

DROP TABLE IF EXISTS staged_files;
DROP TABLE IF EXISTS status_dictionary;
DROP TABLE IF EXISTS result_dictionary;

-- ---------------------------------------------------------------------
-- Dictionaries
-- ---------------------------------------------------------------------

CREATE TABLE status_dictionary (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    description TEXT NOT NULL,
    sort_order  SMALLINT NOT NULL
);

INSERT INTO status_dictionary (code, label, description, sort_order) VALUES
    ('pending',     'Pending',     'File has arrived but processing has not started yet.',          1),
    ('in_progress', 'In Progress', 'Processing has started (processing_started_at is set).',         2),
    ('processed',   'Processed',   'Processing has finished (processing_ended_at is set); see result.', 3);

CREATE TABLE result_dictionary (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    description TEXT NOT NULL,
    sort_order  SMALLINT NOT NULL
);

INSERT INTO result_dictionary (code, label, description, sort_order) VALUES
    ('success',             'Success',             'Extracted cleanly and stored in expenses.',                     1),
    ('duplicate',           'Duplicate',            'Matched an existing expense record; not stored again.',         2),
    ('needs_human_review',  'Needs Human Review',   'Extraction was ambiguous or low-confidence; a person must check it.', 3),
    ('failed',              'Failed',               'Could not be read or extracted (corrupt file, unsupported format, etc.).', 4);

-- ---------------------------------------------------------------------
-- staged_files
-- ---------------------------------------------------------------------

CREATE TABLE staged_files (
    id                     BIGSERIAL PRIMARY KEY,
    file_name              TEXT NOT NULL,
    -- Which household an ingestion run was processing files for - see
    -- households in schema.sql. A single ingest.py run is dedicated to
    -- one household at a time (see README's "Ingestion staging").
    household_id           TEXT NOT NULL REFERENCES households(id),
    -- Set directly from which stage subfolder the file was found in
    -- (data/stage/bank_statements/ vs data/stage/receipts/) - known for
    -- certain at arrival time, not inferred from the extension afterward.
    source_type            TEXT NOT NULL REFERENCES source_type_dictionary(code),
    arrival_source         VARCHAR(20) NOT NULL DEFAULT 'unknown' CHECK (arrival_source IN (
                               'manual_copy', 'network_share', 'unknown'
                           )),
    arrived_at             TIMESTAMPTZ NOT NULL DEFAULT now(),

    status                 TEXT NOT NULL DEFAULT 'pending' REFERENCES status_dictionary(code),
    processing_started_at  TIMESTAMPTZ,
    processing_ended_at    TIMESTAMPTZ,

    result                 TEXT REFERENCES result_dictionary(code),
    -- Which table this file's data was/would be written to - set
    -- directly from is_real_data, independent of outcome, since the two
    -- FK columns below are only populated when exactly one row was
    -- written (a bank statement with several transactions leaves both
    -- NULL even on success - this column is the reliable way to answer
    -- "which table" for every file, not just single-transaction ones).
    destination_table      TEXT CHECK (destination_table IN ('expenses', 'real_expenses')),
    -- Exactly one of these is set when exactly one row was written,
    -- matching destination_table above. Two nullable FKs rather than
    -- one, because a single column can't reference two different
    -- tables in Postgres.
    expense_id             TEXT REFERENCES expenses(id),
    real_expense_id        TEXT REFERENCES real_expenses(id),
    notes                  TEXT,

    CHECK (processing_ended_at IS NULL OR processing_started_at IS NOT NULL),
    CHECK (processing_ended_at IS NULL OR processing_ended_at >= processing_started_at)
);

CREATE INDEX idx_staged_files_status       ON staged_files (status);
CREATE INDEX idx_staged_files_arrived_at   ON staged_files (arrived_at);
CREATE INDEX idx_staged_files_source_type  ON staged_files (source_type);
CREATE INDEX idx_staged_files_household    ON staged_files (household_id);
