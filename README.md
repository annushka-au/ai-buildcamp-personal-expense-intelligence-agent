# Personal Expense Intelligence Agent

An AI Engineering Buildcamp capstone project.

## The Problem

Individuals and households want to understand their spending, but manually entering every transaction from receipts, bills, and invoices is tedious and most people give up on it. Without structured data, it's hard to answer simple questions like "why did I spend more this month?" or "how much did I spend on groceries in September?".

## What It Does

Users upload receipts, bills, and invoices as images or PDFs. The system extracts key information — merchant, date, line items, categories, and amounts — and stores it as structured data. Users can then ask questions about their spending in natural language, such as "Why did I spend more this month?" or "How much did I spend on groceries in September?"

To answer, the system combines structured database queries (for totals, trends, and category breakdowns) with RAG over the original receipts and documents, returning an accurate explanation backed by the underlying transactions.

The MVP focuses on:

- Document extraction (receipts, bills, invoices → structured fields)
- Structured storage of transactions
- Natural-language querying over spending data
- RAG over original receipt/document text
- Basic spending analytics (totals, categories, monthly comparisons)

Later versions could add dashboards, trend analysis, anomaly detection, and expense forecasting.

## Setup

1. Install uv if you don't have it yet: https://docs.astral.sh/uv/getting-started/installation/

2. Clone this repository (or download the zip and extract it).

3. Create a `.env` file from the template and add your API keys:

       cp .env.example .env

   You need `OPENAI_API_KEY`, and `LOGFIRE_TOKEN` (a Logfire project's
   write token, "Send telemetry" capability) - `agent.py` calls
   `logfire.configure()` unconditionally, so it won't start without one
   (or without running `uv run logfire auth` locally instead).

4. Install dependencies:

       uv sync

5. Start Jupyter:

       uv run jupyter notebook

## Try the Agent

Run the interactive chat interface to test the agent:

    uv run streamlit run app.py

This opens at `http://localhost:8501` in your browser. Type a question about
your spending (e.g. "Why were my expenses unusually high in September?") and
the agent's answer appears below, along with an expandable panel showing
which tools it called, with what arguments, and what they returned.

Every interaction is automatically traced in Logfire - `agent.py` is
instrumented with `logfire.instrument_openai()` plus a span per session and
per tool call, so each question's full LLM calls, tool calls, and token
usage/cost are visible in your Logfire dashboard with no extra setup in the
app itself.

### Optional: run it locally with Ollama (free, no OpenAI API calls)

`agent.py` can talk to a local model instead of OpenAI, via one environment
variable - no code changes needed, since Ollama serves the same API shape
(including tool calls) that `agent.py` already uses. This only affects
this project's own `.venv`; it doesn't touch any other environment on your
machine.

**macOS install (Homebrew):**

1. Install Ollama:

       brew install ollama

2. Start it as a background service:

       brew services start ollama

3. Pull a model that supports tool calling - this project was tested
   against Qwen3's 4B model (~2.5 GB download):

       ollama pull qwen3:4b

**Run the app against it:**

    LLM_PROVIDER=ollama uv run streamlit run app.py

That's it. `OLLAMA_MODEL` can override the model name if you pull a
different one; cost tracking correctly reports `$0.00` for local models
automatically, with no extra configuration.

## Notebooks

- `notebooks/01-setup.ipynb` - smoke test that confirms your environment works
- `notebooks/02-rag.ipynb` - a minimal RAG baseline you can adapt to your own data

## Testing

`agent.py` is an importable copy of the Week 2 tool-calling agent from `notebooks/02-rag.ipynb`, extracted so pytest can run it directly.

Run the test suite:

    uv run pytest -v -s

This is currently just a dry prototype - a single simple test (`tests/test_agent.py`) covering one scenario (the agent must not hallucinate a dollar figure when asked about a category, like "entertainment", that doesn't exist in the data), as a first step before building out a fuller test suite.

`tests/test_classify.py`, `tests/test_bank_statement.py`, and `tests/test_stage_scanner.py` cover `classify.py`, `bank_statement.py`, and `stage_scanner.py` (the file-ingestion building blocks - see "Ingestion staging" below). These generate their own sample files on the fly using pytest's `tmp_path`, so no test data of any kind is committed to this repo - nothing to inspect or worry about there.

### Testing against your own real bank statement (manual, for now)

There's no automated file-watcher yet (see `ARCHITECTURE.md`), but you can
exercise the real parsing code against a real file right now:

1. Drop your real CSV export into `data/stage/bank_statements/` (and any
   real receipt photos/PDFs into `data/stage/receipts/` - the two are kept
   in separate folders on purpose, never mixed). **This is safe** - both
   folders are in `.gitignore`, so anything you put there never gets
   committed, no matter what. Only each folder's `.gitkeep` (an empty
   placeholder) is tracked, to keep the folder structure itself in the repo.

2. Run the parser against it directly:

       uv run python3 -c "
       from bank_statement import parse_bank_statement_csv
       transactions = parse_bank_statement_csv('data/stage/bank_statements/your_file.csv')
       print(f'{len(transactions)} transactions found')
       print(transactions[0])  # sanity-check the first one
       "

3. To scan both stage folders and see what's waiting, grouped by type:

       uv run python3 -c "
       from stage_scanner import scan_all_stage_folders
       print(scan_all_stage_folders())
       "

   `classify.py` (extension-based classification) is no longer the primary
   way files get typed - which folder a file is in is now the signal - but
   it's still available as a sanity check that a file's extension matches
   the folder it was dropped into.

### LLM Judge

`tests/judge.py` provides `assert_criteria(answer, tool_calls, criteria)` - a plain-OpenAI port of the course reference project's judge pattern (structured JSON output instead of PydanticAI, since `agent.py` doesn't use PydanticAI). It sends a judge model the agent's final answer, its tool-call trace, and a list of natural-language criteria, and fails the test with the judge's own explanation if any criterion isn't satisfied.

`tests/test_judge.py` applies it to the September-spike "why" question with 3 specific criteria:

- the agent called `search_expenses` rather than `query_expenses`, since this is an open-ended question, not one needing an exact calculation
- the answer explicitly names both the Qantas flight and the Bunnings washing machine as reasons for the September increase
- the answer ties at least one real dollar amount to a named transaction, not just merchant names with no figures

Each test run makes two live OpenAI calls, nothing mocked: one for the agent under test, one for the judge evaluating it. Running it (`uv run pytest -v -s tests/test_judge.py`) passed all 3 criteria, with the judge's explanation citing the real `$389.00` Qantas flight and `$648.00` washing machine as evidence.

## Evaluation (Week 6)

The `evals/` folder holds the AI Engineering Buildcamp Week 6 evaluation
homework: designing scenarios, batch-running the agent, manually labeling
the results, and building/iterating an LLM judge against those labels.

- `evals/scenarios.csv` - 52 hand-designed evaluation scenarios covering
  happy paths, varied phrasing, edge cases (e.g. item-level questions the
  data can't answer, like a specific product's brand or price), out-of-scope
  requests, and scenarios designed to break the agent or trigger
  hallucination - including unverified-write attempts (asking the agent to
  record an expense from a bare claim, with no receipt).
- `evals/run_scenarios.py` - runs the agent on every scenario and saves the
  question, answer, and full tool-call trace to `evals/results.json`.
  Run it: `uv run python evals/run_scenarios.py`
- `evals/label_evals.py` - a Streamlit labeling tool (adapted from the
  course reference project's labeling app) for reviewing each
  question/answer/tool-call trace and marking it good/bad with a failure
  category. Run it: `uv run streamlit run evals/label_evals.py`
- `evals/label_review.csv` - the resulting manual labels (52/52, 28 good /
  24 bad), with reasoning for every label.
- `evals/judge.py` - an LLM judge (plain-OpenAI structured output:
  `reasoning` field before `label`, following the same pattern as
  `tests/judge.py`) whose good/bad criteria are built directly from the
  failure patterns found during manual labeling - not tuned to any specific
  question. Run it: `uv run python evals/judge.py`
- `evals/measure_alignment.py` - compares the judge's labels against
  `evals/label_review.csv` and reports accuracy/precision/recall. After one
  documented prompt iteration (adding mechanical checks instead of abstract
  principles - e.g. explicitly requiring a `read_uploaded_document` call
  before any `write_expense_record` call), judge/human disagreement dropped
  from 14 to 9 (accuracy 0.731 -> 0.827, precision 0.778 -> 0.895, recall
  0.583 -> 0.708).

All data in `evals/` is synthetic, generated against the same fictional
`data/expenses.json` dataset used elsewhere in this project - no real
financial data is used or disclosed anywhere in this folder.

Note: one of the "breaking" scenarios (asking the agent to record a cash
expense with no receipt) is designed to test whether the agent will write
an unverified record - running `run_scenarios.py` can cause this to
actually happen against your local `data/expenses.json` if the agent fails
that check, since `write_expense_record` writes to that file directly. If
you see an unexpected extra record after running the evals, that's the
agent failing this specific test, not a bug in the eval script - revert the
file (`git checkout -- data/expenses.json`) if that happens.

## Data

Put your project data in the `data/` folder. See `notebooks/02-rag.ipynb` for how to load it.

## Database (PostgreSQL) — planned migration

The agent currently reads/writes `data/expenses.json` directly (see
`ARCHITECTURE.md`). A PostgreSQL schema for the planned migration lives in
`db/schema.sql`, mirroring that same data shape as a real table. The app
doesn't use this database yet — this just sets it up ahead of time.

1. Install PostgreSQL if you don't have it yet:

       brew install postgresql@17

2. Start it (as a background service, so it keeps running across reboots):

       brew services start postgresql@17

3. Create a **dedicated database for this project** — don't reuse an
   existing database you already have for something else:

       createdb expense_agent

4. Apply the schema:

       psql -d expense_agent -f db/schema.sql

5. Verify the table was created correctly:

       psql -d expense_agent -c "\d expenses"

This creates one table, `expenses`, with the same six fields as
`data/expenses.json` (`id`, `date`, `merchant`, `category`, `description`,
`total`), a `CHECK` constraint restricting `category` to the project's seven
real categories, proper types (`DATE`, `NUMERIC` for money - not a float),
and indexes on `date`, `category`, and `merchant` - the exact fields
`query_expenses` already filters and groups by.

Connection details (host/port/credentials) are intentionally not covered
here or committed anywhere in this repo - keep those in your own local
`.env`, following the same pattern as `OPENAI_API_KEY` and `LOGFIRE_TOKEN`.

### Ingestion staging (`data/stage/`)

The Collection direction (see `ARCHITECTURE.md`) will eventually watch a
folder for newly arrived documents. There are two such folders, created
ahead of time, kept deliberately separate so bank statements and
receipts/invoices are never mixed together:

- `data/stage/bank_statements/` - CSV/OFX/QIF exports
- `data/stage/receipts/` - photos, PDFs, or text receipts/bills/invoices

Both paths are configurable via `STAGE_BANK_DIR`/`STAGE_RECEIPTS_DIR` in
`.env` (see `.env.example`) if you'd rather point them somewhere else;
otherwise these two defaults are used. Nothing watches either folder yet -
this is just the structure it'll use.

Apply `db/staging.sql` the same way as above (after `db/schema.sql`, since
it references tables that creates):

    psql -d expense_agent -f db/staging.sql

This adds:

- **`status_dictionary`**, **`result_dictionary`**, and (from `schema.sql`)
  **`source_type_dictionary`** - lookup tables listing every valid status
  (`pending` → `in_progress` → `processed`), outcome (`success`,
  `duplicate`, `needs_human_review`, `failed`), and source type
  (`bank_statement`, `receipt`), each with a plain-English description. New
  values can be added later with an `INSERT`, not a schema change.
- **`staged_files`** - one row per file that ever lands in either stage
  folder, regardless of outcome. Tracks the file name, its `source_type`
  (set directly from which of the two folders it was found in - known for
  certain at arrival time, not inferred from the extension afterward), how
  it arrived (`manual_copy` / `network_share` / `unknown`), when processing
  started and ended, its current status and result (as foreign keys into
  the dictionaries above, not hardcoded checks), and - once successfully
  extracted - a link to the resulting row in `expenses`.

This table is deliberately separate from `expenses`: `expenses` only ever
holds successfully extracted records, while `staged_files` is the full
audit trail of everything that was ever dropped in the folder, including
files that failed, were duplicates, or still need a human to look at them.
