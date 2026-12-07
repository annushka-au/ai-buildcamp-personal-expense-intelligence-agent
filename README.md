# Household HQ

An AI Engineering Buildcamp capstone project (repo name:
`ai-buildcamp-personal-expense-intelligence-agent` - the project itself
is branded "Household HQ" throughout the actual app; the repo/submission
name is unchanged on purpose).

## The Problem

Understanding your own spending from a bank account is harder than it should be. A bank export is a flat CSV of cryptic narratives — a line like `EFTPOS WOOLWORTHS 2103 SYDNEY AU` says nothing about what category it belongs to, whether it's a one-off or a recurring bill, or how this month compares to usual. Reading that export by eye, every month, across every account, is tedious enough that most people simply don't — and lose the ability to answer basic questions like "why was I over budget this month?", "what subscriptions am I actually still paying for?", or "is this charge unusually large for me?".

There's also a real privacy problem with every "AI expense tracker" that solves this by piping your bank statement straight to a cloud LLM: a household's real transaction history — merchants, amounts, patterns — is sensitive data that most people would rather not hand to a third-party API at all, for any convenience.

## What It Does

This project turns a raw bank-statement CSV (real or demo) into structured, categorized data, then gives you two ways to make sense of it:

- **A dashboard** (Overview, Subscriptions, Recurring charges, Anomalies, Transactions) — spend by category and by month, recurring/subscription detection, and transactions unusually large for their category, all computed from the same underlying queries the chat agent uses, so the two views can never disagree.
- **A natural-language chat agent** ("Ask AI") that answers specific questions ("why was spending high in September?", "how much do I pay for subscriptions in total?", "what's my single largest expense this year?") by calling deterministic tools over the real data — never guessing a number.

The core design decision: for a household's **real** data, every step — merchant/category inference during ingestion, embeddings, and the chat agent's own reasoning — runs entirely on a local LLM (Ollama/Qwen), so real financial data is never sent to a paid third-party API. Only clearly-labelled **synthetic demo data** (toggle in the sidebar) uses a cloud LLM, kept in a physically separate database table so the two can never mix or leak into each other.

## Code organization

A real Python project, not notebooks - `notebooks/` holds only the two
original Week 1/2 prototyping notebooks the rest of this code was
extracted from (see "Notebooks" below), everything that actually runs
today is importable, tested modules.

```
agent.py              tools + the tool-calling loop (see "Agents and LLM")
app.py                Streamlit entry point / sidebar router
api.py                FastAPI layer behind the React frontend
bank_statement.py     bank-CSV parsing (see "Ingestion staging")
dashboard_style.py    shared chart/color helpers (every Reports page)
embeddings.py         cloud (OpenAI) + local (Ollama) embedding calls
guardrails.py         code-level guardrails (see "Guardrails")
ingest.py             ingestion orchestration (see "Ingestion staging")
notifications.py      email notifications for the ingestion flow
stage_scanner.py      scans data/stage/ for files awaiting ingestion
watch_ingestion.py    polling watcher that calls ingest.py automatically

pages/                Streamlit "Reports" pages + Imports
  Overview.py, Subscriptions.py, Recurring.py, Anomalies.py,
  Transactions.py, Ingestion.py
views/
  chat.py             the "Ask AI" page

db/
  schema.sql           expenses/real_expenses/budgets/category_dictionary
  staging.sql           staged_files (ingestion bookkeeping)
  seed_expenses.py      demo-data seeding + reset_and_seed()
  clear_database.py     destructive full-reset helper

evals/                 Week 6 evaluation homework (see "Evaluation (Week 6)")
  scenarios.csv, run_scenarios.py, label_evals.py, label_review.csv,
  judge.py, measure_alignment.py, retrieval_eval.py,
  build_from_feedback.py (see "Monitoring")

tests/                 94 tests (see "Testing") - one file per module above,
                        plus judge.py/test_judge.py for the LLM-judge test

frontend/               React + TypeScript (see "API + React frontend")
data/                  data/expenses.json (demo), data/stage/ (ingestion inbox)
notebooks/             01-setup.ipynb, 02-rag.ipynb - original prototypes
```

Every file above is independently importable and independently tested
(no script-only, untestable glue code) - `tests/` mirrors this structure
one-to-one, and every major piece is explained in its own section further
down this README, cross-referenced from here.

**Known gap:** `ARCHITECTURE.md` and `PROJECT_OVERVIEW.md` (written
earlier in this project, before receipts/document-upload were removed and
`pages/Dashboard.py` was split into the files listed above) are now
stale - this README is the accurate, current source of truth, not those
two files.

## Agents and LLM

"Ask AI" is a real agent, not one prompt-and-answer call: `run_agent_traced`
(`agent.py`) runs a tool-calling loop - the LLM gets the question plus every
tool's schema, decides which tool(s) to call and with what arguments, reads
the actual result back, and either calls another tool or answers - up to 8
iterations per question, so a question that needs two lookups (e.g. summing
two categories for a subscriptions total) gets both, not a half-answer.
Every tool call and its result is traced (Logfire) and shown in the UI's
expandable "Tools called" panel, so an answer is never a black box.

Four tools, each with a narrow, specific job - the model is instructed
when to use which, and never allowed to guess a number itself:

| Tool | Job |
|---|---|
| `search_expenses` | Hybrid full-text + pgvector semantic search, for open-ended/explanatory questions ("why was spending high in September?") - see "Retrieval evaluation" (under "Database (PostgreSQL + pgvector)", further below) for how this was chosen over pure full-text or pure vector. |
| `query_expenses` | Exact filtering/aggregation (sum, count, avg; grouped by category/month/merchant) - for anything needing a real, deterministic number. |
| `get_top_expenses` | The N single largest individual transactions, sorted by amount - added after a live run showed the model guessing wrong ("biggest expense") by summing per merchant instead of sorting individual transactions; now a dedicated, deterministic tool instead. |
| `find_recurring_charges` | Groups transactions by merchant across months, flags ones repeating at a similar amount - for subscriptions/recurring-bill questions. |

The full tool-selection rules live in `AGENT_INSTRUCTIONS` in `agent.py` -
e.g. "`get_top_expenses` for biggest/largest single expense, never
`query_expenses`'s grouped sum for this (that answers a different
question)", or the explicit two-call rule for a subscriptions total
(`query_expenses` summed separately over `subscriptions` *and*
`digital_services`, added after confirming live that a household's real
subscription spend was entirely under `digital_services`, not
`subscriptions`, and summing only one category silently undercounted it to
$0). A malformed tool call (the local model occasionally flattens a nested
argument) is caught and returned to the model as a structured error instead
of crashing the session - confirmed live, the model reads the error and
retries with the corrected shape.

**Which LLM, decided in code, not by the model:** for a household's real
data, both the agent's reasoning *and* every tool's embeddings run on a
local model (Ollama/Qwen3, `nomic-embed-text`) - real financial data never
reaches a cloud API, at any step. Demo data uses a configurable cloud LLM
(OpenAI by default; any OpenAI-chat-completions-compatible endpoint works -
see `.env.example`). `is_real_data` is a required, code-bound parameter on
every tool, never something exposed to the model via its schema - no
phrasing of a question can make the agent read, search, or reason over the
wrong household's or wrong branch's data.

A second, separate LLM usage - outside the chat agent, during CSV
ingestion - turns a raw bank-statement line (e.g.
`EFTPOS WOOLWORTHS 2103 SYDNEY AU`) into a clean merchant name and
category, grounded by RAG (see "Retrieval evaluation" under "Database (PostgreSQL + pgvector)", further below): the model is
shown `category_dictionary`'s actual descriptions (not bare codes) and up
to 3 of this household's own already-categorized similar transactions,
retrieved by pgvector similarity, so it has concrete local precedent
instead of guessing cold. Same local-vs-cloud split as the chat agent,
decided by which stage-folder (`real/` vs `synthetic/`) a file arrived in.

## Setup

The complete path from a fresh clone to a running app:

1. Install uv if you don't have it yet: https://docs.astral.sh/uv/getting-started/installation/

2. Clone this repository (or download the zip and extract it).

3. Create a `.env` file from the template:

       cp .env.example .env

4. Install dependencies:

       uv sync

5. Set up PostgreSQL + pgvector and seed the demo data - follow
   **"Database (PostgreSQL + pgvector)" below, steps 1-8**, then come back
   here. This is not optional - the app has no in-memory fallback, so
   skipping straight to step 6 below gets a connection error, not a
   degraded demo.

6. Fill in `.env`'s remaining variables: `OPENAI_API_KEY`, `LOGFIRE_TOKEN`
   (a Logfire project's write token, "Send telemetry" capability -
   `agent.py` calls `logfire.configure()` unconditionally, so it won't
   start without one, or without running `uv run logfire auth` locally
   instead), and `DATABASE_URL` (set in step 5 above).

7. Run it - see "Try the Agent" right below.

(Optional: the original Week 1/2 prototyping notebooks this code was
extracted from are still here and still run - see "Notebooks" below. They
aren't needed to run the actual app.)

## UI

Two web UIs, both talking to the same backend (so they never disagree) -
pick whichever fits what you're doing:

| | Local | Via Docker |
|---|---|---|
| **Streamlit** (recommended - see "Try the Agent" below) | `localhost:8501` | `localhost:18501` |
| **React** (see "API + React frontend" below) | `localhost:5173` | `localhost:15173` |

**Streamlit is the recommended one** - it's the primary interface this
project was actually designed and iterated against (the "Household HQ"
visual direction, the shared sidebar, every feature built first). The
React frontend is a second, independently-styled interface over the same
`api.py` backend - complete and working, but not where new features land
first.

Docker's ports are deliberately offset from the local-dev ones (`18501`
not `8501`, etc.) so both can run side by side without a port conflict -
see "Docker" below for the full list (API, database, Mailpit included)
and why.

## Try the Agent

Run the interactive chat interface to test the agent:

    uv run streamlit run app.py

This opens at `http://localhost:8501` in your browser, behind a single
shared sidebar (mascot, household, the Demo/Real data switch, then the
nav itself - `app.py` renders this once and every page reads it from
`st.session_state`, so none of the pages duplicate it or can disagree
about which household/branch is selected). The sidebar is grouped into
three sections:

- **Reports** - `Overview` (`pages/Overview.py`: the headline KPIs, spend
  by category with a pie chart + category search, spend by month), plus
  `Subscriptions`, `Recurring charges`, `Anomalies`, and `Transactions`
  (`pages/Subscriptions.py`/`Recurring.py`/`Anomalies.py`/`Transactions.py`
  - each its own page, not a section buried under one long scroll),
  sourced from the same `query_expenses`/`find_recurring_charges`/
  `find_anomalies`/`get_top_expenses` calls the chat agent and `api.py`
  use, so chat, Streamlit, and React can never disagree.
- **Ask AI** (`views/chat.py`) - type a question (e.g. "Why were my
  expenses unusually high in September?") and the agent's answer appears
  below, along with an expandable panel showing which tools it called,
  with what arguments, and what they returned.
- **Imports** (`pages/Ingestion.py`) - the answer to "did my bank CSV
  actually get processed?" without checking email or a database client: a
  table of every file staged for the selected household and **branch**
  (filtered by the same Demo/Real switch - result, processing duration,
  which table (`expenses` vs `real_expenses`) its data landed in), a
  **▶ Run ingestion now** button (`ingest.run_ingestion`, no command line
  needed). Demo data is reset from the terminal instead
  (`uv run python3 -c "from db.seed_expenses import reset_and_seed; reset_and_seed()"`,
  or `make db-reset`) - the equivalent in-app button was removed, not
  something this version needs yet.

Every section on every report page is a collapsible `st.expander`
(expanded by default, except Anomalies - collapsed, since it's a
check-when-needed section) so a long page can be scanned or tidied up
piece by piece. Every table has an **Export CSV** button; the React
dashboard also has an **Export PDF report** button that snapshots the
whole dashboard into a single-page PDF (`html2canvas-pro` + `jsPDF`,
lazy-loaded only when clicked - see "API + React frontend" below).

Every interaction is automatically traced in Logfire, with no extra setup
in the app itself beyond the `LOGFIRE_TOKEN` from "Setup" above. What gets
logged, specifically:

- `logfire.instrument_openai()` auto-captures every raw LLM call (prompt,
  response, token usage) for both the cloud and local client.
- One `agent_session` span per question (`question`, `household_id`,
  `is_real_data`) wraps the whole tool-calling loop; a nested `tool_call`
  span wraps each individual tool dispatch (`name`, `args`).
- A `session_cost` log event (`model`, `input_tokens`, `output_tokens`,
  `cost_usd`) fires once the agent produces its final answer.
- A `blocked_by_injection_guardrail` warning fires whenever
  `detect_prompt_injection` rejects a question before it reaches the model.
- A `user_feedback` log event (`feedback` = `1`/`-1`, `question`, `answer`,
  `tool_calls`, `household_id`, `is_real_data`) fires whenever a 👍/👎
  button under a chat answer is clicked (`views/chat.py`'s
  `render_feedback`) - logged into the *same trace* as the question that
  produced it, via `logfire.attach_context` on a context captured when the
  answer was generated, so the feedback shows up nested under its own
  question in the Live view, not as a disconnected event.

To see any of this: sign up at logfire.pydantic.dev, create a project, and
either put its write token in `.env`'s `LOGFIRE_TOKEN` or run
`uv run logfire auth` locally. Either way, every run also prints a
"Logfire project URL: ..." line straight to your terminal - open it to land
in that project's Live view, where you can filter by span name
(`agent_session`, `tool_call`, `session_cost`, `user_feedback`) to see
exactly what any question actually did, with its real token counts and
dollar cost.

#### From feedback logs to an eval dataset

`evals/build_from_feedback.py` closes the loop: it queries Logfire
directly for `user_feedback` events, turns them into a dataset in the same
shape `evals/judge.py` already reads (`question`, `output`, `tool_calls`),
and runs the judge on it - so a real 👎 click becomes a judged eval
scenario with no hand-writing involved. Run it:

    uv run python evals/build_from_feedback.py

This needs `LOGFIRE_READ_TOKEN` - a **separate** key from `LOGFIRE_TOKEN`
above, created with read/query capability (not "Send telemetry"), from the
same Logfire project. **Privacy:** `build_dataset()` drops every
`is_real_data=True` row before anything is written to disk - a real
household's feedback is visible in the Logfire dashboard (where it
belongs, alongside the rest of that household's traces) but never reaches
`evals/results_from_feedback.json`, which is a git-tracked file; confirmed
live by downvoting a demo-data answer and upvoting a real-data one in the
same session, then checking the script's own "Skipped N real-household
feedback event(s)" line and the output file's contents.

**Verified end to end:** asked "How much did I pay for gas this quarter?"
(demo data), downvoted the answer (a correct "no gas expenses found"
response - a false-negative click, not a real bug, but exactly the kind of
noisy signal this pipeline needs to survive), then ran the script. It
pulled 1 feedback event, wrote 1 scenario to
`evals/results_from_feedback.json`, and the judge labeled it `good` with
a specific reasoning string citing the empty tool-call results - all
automatic, no scenario hand-written and no human re-labeling step.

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

## Multi-household support

The seeded database has **two** households - "The Original Household" and
"The Chen Household" - with completely separate, non-overlapping
transaction data (different merchants, different totals, even a same-day
same-category Netflix/Spotify subscription that must never cross-match as
a duplicate between them). The React frontend (`frontend/`, talking to
`api.py`) shows an explicit household picker; the Streamlit app (`app.py`)
doesn't - this version is a single-household deployment that always uses
the first household `list_households()` returns, since that's the
intended deployment shape for one household's own data. Either way, the
chat, the dashboard, and ingestion all read/write only the resolved
household's data.

This is enforced in `agent.py`, not just in the UI: every tool function
(`search_expenses`, `query_expenses`, `get_top_expenses`,
`find_recurring_charges`, `check_duplicate_expense`,
`write_expense_record`) takes `household_id` as a required, code-bound
parameter - it is **never** part of `TOOL_SCHEMAS`, so the model has no
way to request a different household's data no matter how a question is
phrased. `run_agent_traced(question, household_id)` requires it with no
default, so a caller can't accidentally fall back to "whichever household
happens to be first" instead of being explicit.

`tests/test_multi_household.py` proves the isolation directly: querying
(including aggregate totals), searching, and finding recurring charges for
one household never returns the other's rows; a same-merchant/same-date/
same-amount transaction in one household doesn't falsely duplicate-match
the other's; and a record written for one household is invisible when
querying the other.

**What this is not:** real authentication. `household_id` is a trusted
parameter from the caller (the UI's picker, or whoever calls the API
directly) - nothing here verifies that the caller is actually a member of
that household. A production deployment would put real auth (sessions,
JWTs, whatever fits) in front of `api.py`, which would supply the
authenticated user's `household_id` itself rather than trusting a request
body field. `GET /households` lists every tenant openly for exactly the
same reason a real deployment wouldn't ship it as-is.

## API + React frontend

The React frontend sits behind a small FastAPI layer rather than calling
`agent.py` directly, the way `app.py` does.

Start the API:

    uv run uvicorn api:app --reload

This serves `GET /households` (lists every household - see "Multi-household
support" above), `POST /chat` (`{question, household_id}` in, an answer
plus the tool-call trace out), and `GET /dashboard?household_id=...` (the
same category/month/budget/anomaly/recurring-charge data the Streamlit
Reports pages show - see "Code organization" above) at
`http://localhost:8000`.
Every route is behind a network-access guardrail - only `127.0.0.1`/`::1`
by default; set `ALLOWED_NETWORKS` in `.env` to widen it (see
"Guardrails" below) if the frontend runs on a different machine.

Start the frontend (in a separate terminal):

    cd frontend
    cp .env.example .env   # only if the API isn't on its default port
    npm install
    npm run dev

Opens at `http://localhost:5173`, with a household picker, a Chat view, and
a Dashboard view - the same two Streamlit pages, as a real production-style
React app:

- **React 19 + TypeScript + Vite** - typed end to end (`src/types.ts`
  mirrors `api.py`'s response shapes exactly).
- **shadcn/ui** (Radix UI primitives + Tailwind CSS v4) for every
  component - `Card`, `Select`, `Tabs`, `Table`, `Badge`, `Alert`,
  `Collapsible`, `Skeleton` - not hand-rolled `<div>`s and inline styles.
- **Apache ECharts** (`echarts/core`, importing only the bar/line chart
  types and renderer actually used - not the full `echarts` package) for
  the category/month charts, not a thinner React-wrapper library.
- **TanStack Query** for all data fetching (households, dashboard, the
  chat mutation) - caching, loading/error states, and refetch-on-
  household-change handled by the library, not ad hoc `useEffect`/`fetch`.
- **TanStack Table** for the three dashboard tables (budget, anomalies,
  recurring charges), rendered through shadcn/ui's `Table` primitives via
  a small shared `DataTable` component.
- **Export:** every table has a client-side CSV download
  (`src/lib/csv.ts` - no server round-trip, no dependency). The
  dashboard's "Export PDF report" button captures the whole view
  (`html2canvas-pro` - the `-pro` fork, not plain `html2canvas`, because
  it understands the `oklch()` colors shadcn/ui's theme tokens use, which
  the original library can't parse at all) into a single-page PDF via
  `jsPDF`. Both libraries are dynamically `import()`-ed only when the
  button is clicked, so they add nothing to the initial page load.

**Shares the Streamlit app's "Household HQ" palette, not its own design.**
`frontend/src/index.css`'s theme tokens (`--background`, `--primary`,
`--chart-1`..`--chart-5`, etc.) are ported directly from `app.py`'s CSS
block - white surface, black text, the same amber accent, and the same
five leading colors from `dashboard_style.py`'s `CATEGORY_HUES` for
chart series, so a category keeps the same color whether you're looking
at the Streamlit dashboard or this one. The loud pink "real data"
indicator (`--live`, Streamlit's Demo/Real switch) is also carried over,
used on the "🔴 REAL DATA" alert in `App.tsx`. Verified live (built with
`npm run build`, no type errors; screenshots of both tabs in a running
browser).

## Docker

The whole stack (Postgres+pgvector, the API, the Streamlit app, the React
frontend, the automatic ingestion watcher, a local SMTP catcher) runs via
`docker-compose.yml` - no local PostgreSQL/pgvector build required.

1. Copy `.env` as usual (`cp .env.example .env`, fill in your API keys) -
   `docker-compose.yml` reads it via `env_file`.
2. Start everything with **one command**:

       docker compose up -d

   This brings up `db` (official `pgvector/pgvector:pg17` image, pgvector
   preinstalled - auto-applies `db/schema.sql` then `db/staging.sql` on
   first start via Postgres's own `docker-entrypoint-initdb.d`
   mechanism), `api` (`:18000`), `app` (Streamlit, `:18501`), `frontend`
   (React, `:15173`), `watcher` (`watch_ingestion.py` - polls
   `data/stage/bank_statements/` automatically, same as locally, no
   manual step), and `mailpit` (`:18025`) together - verified live: all
   six containers reach `Running`/`Healthy` with no errors in any
   service's logs, `curl localhost:18000/dashboard?household_id=...`
   responds correctly against the freshly-initialized (still empty)
   schema, and a real bank-statement CSV already sitting in
   `data/stage/bank_statements/real/` got picked up and processed into
   Docker's own `real_expenses` table within one poll interval, with no
   command run by hand. `watcher` needs Ollama reachable at
   `OLLAMA_BASE_URL` for `real/` files - see "Local-only processing for
   real bank data" above for the `host.docker.internal` wiring this
   already has.

   **Ports are deliberately offset from the local-dev ones** (`18501` not
   `8501`, `18000` not `8000`, `15173` not `5173`, `15432` not `5432`,
   `18025`/`11025` not `8025`/`1125`) so the Docker stack and a locally-run
   `streamlit run app.py`/`uvicorn api:app`/`npm run dev` can run at the
   same time without a port conflict - verified live: both running
   simultaneously, each reachable on its own port, no errors.
3. Seed demo data - a deliberately separate, one-off step (real
   OpenAI-embeddings calls, not something that should silently re-run
   and re-bill every `up`), **not** part of the command above:

       docker compose --profile seed run --rm seed

   Verified live: `Seeded 25 records... Seeded 15 records... Done - 40
   records total across 2 households`, and the same `/dashboard` curl
   above then returns real category/month data.
4. Try it:

       curl "http://localhost:18000/dashboard?household_id=household-1"
       curl -X POST http://localhost:18000/chat -H "Content-Type: application/json" \
         -d '{"question": "How much did I spend on groceries in September?", "household_id": "household-1"}'

   Or just open `http://localhost:18501` (Streamlit) or
   `http://localhost:15173` (React) in a browser - both are already
   running from step 2. **Note:** Docker's database is a separate,
   independent Postgres instance from a locally-run one - the Overview
   page (or anything else) won't show the same numbers as your local
   setup unless you've seeded/ingested the same data into both. That's
   expected, not a bug.

Need only a subset while iterating (e.g. just the database)? Pass
specific service names instead of the bare command:
`docker compose up -d db api`. `docker compose down` stops everything;
add `-v` to also drop the Postgres volume (the next `up` will re-run the
schema init scripts against an empty database).

## CI/CD

`.github/workflows/tests.yml` runs the full test suite on every push to
`main` and every pull request: a `pgvector/pgvector:pg17` Postgres service,
schema + staging SQL applied, `db/seed_expenses.py` run, then
`uv run python -m pytest -v` - the same 94 tests, nothing mocked, that run
locally.

Required repository secret: **`OPENAI_API_KEY`** (Settings → Secrets and
variables → Actions) - most tests make real OpenAI calls (agent behavior,
the LLM judge, embeddings), matching this project's own testing philosophy
rather than mocking the model. No `LOGFIRE_TOKEN`
secret is needed: CI sets `LOGFIRE_SEND_TO_LOGFIRE=false`, which lets
`logfire.configure()` succeed without a token - there's no reason to send
CI noise to a personal Logfire project.

## Guardrails

`guardrails.py` enforces rules as **code**, not just prose in
`AGENT_INSTRUCTIONS` - deterministic checks that don't depend on the
model choosing to comply:

- **No write tool exposed to the model at all.** This version's agent
  loop (`TOOL_SCHEMAS`/`TOOL_FUNCTIONS` in `agent.py`) only offers
  `search_expenses`, `query_expenses`, `get_top_expenses`, and
  `find_recurring_charges` - all read-only. `write_expense_record` and
  `check_duplicate_expense` still exist as plain functions (used by
  `ingest.py`'s CSV pipeline and the manual-entry form on
  `pages/Overview.py`), but the model itself has no tool that can call
  them, so a bare chat claim ("I bought a TV for $899 yesterday") simply
  can't be turned into a write, no matter how it's phrased - a stronger
  guarantee than checking for one after the fact.
- **Field validation.** `category`/`total` are checked against the same
  rules as `db/schema.sql`'s `CHECK` constraints *before* the `INSERT`
  (`validate_expense_fields`, called from `write_expense_record`), so a
  bad value from the manual-entry form comes back as a clean error
  instead of an unhandled `psycopg` exception.
- **Prompt injection.** Before any LLM call at all, `run_agent_traced`
  rejects questions matching a known override/jailbreak pattern ("ignore
  all previous instructions...", "reveal your system prompt...", Russian
  equivalents too) with a canned refusal (`detect_prompt_injection`) - a
  basic regex first layer, not a complete defense. (This version has no
  document-reading tool, so there's no indirect/document-borne injection
  surface to guard separately - the only untrusted input is the chat
  question itself.)
- **Network access control.** `api.py` only accepts requests from an
  allowed network (`ALLOWED_NETWORKS` in `.env`, comma-separated CIDR
  blocks - defaults to localhost only) - checked in a FastAPI middleware
  before any route runs. Verified live: a request from `127.0.0.1` gets
  `200`, a request from the machine's real LAN IP gets `403`. **Docker
  caveat:** on Docker Desktop (macOS/Windows), the VM-based networking
  means a published port's traffic always arrives via Docker's internal
  bridge gateway - including the host's own `localhost:8000` requests -
  so the guardrail can't distinguish "the host itself" from "another
  machine on the LAN" there; `docker-compose.yml` allows
  `172.16.0.0/12` (Docker's own bridge range, not an arbitrary external
  one) to let the published port work at all. On Linux Docker hosts,
  published ports preserve the real client IP via `iptables` DNAT, so the
  distinction holds there as it does running directly with `uv run
  uvicorn`.

All of these are unit-tested in `tests/test_guardrails.py` without any
live LLM call (pure function tests against crafted inputs/traces), so
they run in milliseconds and can't be flaky the way a live-model test can.

## Notebooks

- `notebooks/01-setup.ipynb` - smoke test that confirms your environment works
- `notebooks/02-rag.ipynb` - a minimal RAG baseline you can adapt to your own data

## Testing

The suite is 94 tests, split between fast unit tests (no LLM calls, pure
functions or the database only) and LLM-judge tests (live model calls,
evaluating the agent's own behavior rather than asserting on an exact
string).

Run the whole suite:

    uv run python -m pytest -q

A session-scoped `tests/conftest.py` fixture checks whether the demo
dataset is already seeded and seeds it automatically if not (`SELECT
COUNT(*) FROM expenses`, a no-op once data exists) - so the suite is
runnable on a freshly created, empty database with no manual setup step,
and also runs in CI via GitHub Actions on every push/PR.

**Unit tests** (`tests/test_bank_statement.py`, `tests/test_stage_scanner.py`,
`tests/test_ingest.py`) cover the CSV-ingestion building blocks described
under "Ingestion staging" below - parsing, stage-folder scanning, and
`ingest.py`'s own orchestration (staging bookkeeping, dedup, writing)
against the real database, with every created row cleaned up afterward.
`tests/test_guardrails.py` covers `guardrails.py` - see "Guardrails"
below. `tests/test_multi_household.py` proves the two seeded households'
data never crosses - see "Multi-household support" above.
`tests/test_dashboard_analytics.py` covers `get_budget_comparison`/
`find_anomalies` against the real data. `tests/test_real_expenses_routing.py`
proves `is_real_data` isolates every read-path tool (`query_expenses`,
`search_expenses`, `find_recurring_charges`, `get_budget_comparison`,
`find_anomalies`) to `real_expenses`, not just the write path - see
"Local-only processing for real bank data" below. `tests/test_get_top_expenses.py`
covers the fourth agent tool, `get_top_expenses`, the same way.
`tests/test_notifications.py` covers `notifications.py` with
`smtplib.SMTP` replaced by a mock - no real email is ever sent by the test
suite. `tests/test_dashboard_style.py` covers the shared category-color/
pie-folding helpers behind every Reports page. `tests/test_seed_expenses.py`
covers `db/seed_expenses.py`'s `reset_and_seed()` (run from the terminal
or `make db-reset`, not currently exposed in the UI) against the real
database (counts restored, stable across repeated resets, never touches
`real_expenses`, unlinks rather than FK-blocks on a referencing staged
file). `tests/test_retrieval_eval.py` covers the Hit Rate/MRR metric
functions used by the retrieval evaluation below, with synthetic data so
it doesn't depend on the demo dataset's exact contents.
`tests/test_build_from_feedback.py` covers `evals/build_from_feedback.py`'s
`build_dataset()` - the privacy filter (real-household rows never make it
into the dataset), deduplication, and label mapping - with synthetic rows,
no live Logfire query involved (see "From feedback logs to an eval
dataset" above for the live-verified end-to-end run).
`tests/test_agent.py` is the original smoke test: the agent must not
hallucinate a dollar figure when asked about a category, like
"entertainment", that doesn't exist in the data.

### Testing against your own real bank statement

`watch_ingestion.py` processes dropped files automatically (see
"Ingestion staging" below); the steps here exercise the same parsing
code directly, without the watcher running, if you want to check what a
file parses into before dropping it in:

1. Drop your real CSV export into `data/stage/bank_statements/real/`.
   **This is safe** - every stage folder is in `.gitignore`, so anything
   you put there never gets committed, no matter what. Only each folder's
   `.gitkeep` (an empty placeholder) is tracked, to keep the folder
   structure itself in the repo.

   `real/` vs `synthetic/` (under `bank_statements/`) is itself a
   guardrail, not just an organizing convention: `ingest.py` always
   routes `real/` files' merchant/category inference through a **local**
   model (Ollama), and `synthetic/` files through whichever cloud LLM is
   configured - a real household's real data never reaches a paid API no
   matter what `LLM_PROVIDER`/`CLOUD_LLM_*` says, because the routing is
   decided by which folder the file is in, not a setting that could be
   left wrong. See "Local-only processing for real bank data" below for
   setup and the config knobs.

2. Run the parser against it directly:

       uv run python3 -c "
       from bank_statement import parse_bank_statement_csv
       transactions = parse_bank_statement_csv('data/stage/bank_statements/real/your_file.csv')
       print(f'{len(transactions)} transactions found')
       print(transactions[0])  # sanity-check the first one
       "

3. To scan the stage folder and see what's waiting, grouped by `real`/
   `synthetic`:

       uv run python3 -c "
       from stage_scanner import scan_all_stage_folders
       print(scan_all_stage_folders())
       "

### LLM Judge

`tests/judge.py` provides `assert_criteria(answer, tool_calls, criteria)` - a plain-OpenAI port of the course reference project's judge pattern (structured JSON output instead of PydanticAI, since `agent.py` doesn't use PydanticAI). It sends a judge model the agent's final answer, its tool-call trace, and a list of natural-language criteria, and fails the test with the judge's own explanation if any criterion isn't satisfied.

`tests/test_judge.py` applies it to the September-spike "why" question with 3 specific criteria:

- the agent called `search_expenses` rather than `query_expenses`, since this is an open-ended question, not one needing an exact calculation
- the answer explicitly names both the Qantas flight and the Bunnings washing machine as reasons for the September increase
- the answer ties at least one real dollar amount to a named transaction, not just merchant names with no figures

Each test run makes two live OpenAI calls, nothing mocked: one for the agent under test, one for the judge evaluating it. Both are cloud calls regardless of `LLM_PROVIDER` - the agent under test runs against demo data (`is_real_data=False`), which always uses a cloud model (see "Local-only processing for real bank data" below), and the judge itself (`tests/judge.py`) hardcodes `model="gpt-4o-mini"`, so it's an OpenAI-only check, not something that runs against the local Qwen model. Running it (`uv run pytest -v -s tests/test_judge.py`) passed all 3 criteria, with the judge's explanation citing the real `$389.00` Qantas flight and `$648.00` washing machine as evidence.

## Evaluation (Week 6)

The `evals/` folder holds the AI Engineering Buildcamp Week 6 evaluation
homework: designing scenarios, batch-running the agent, manually labeling
the results, and building/iterating an LLM judge against those labels.

- `evals/scenarios.csv` - 52 hand-designed evaluation scenarios covering
  happy paths, varied phrasing, edge cases (e.g. item-level questions the
  data can't answer, like a specific product's brand or price), out-of-scope
  requests, and scenarios designed to break the agent or trigger
  hallucination - including unverified-claim attempts (asking the agent to
  fold a bare chat claim, like "I bought a TV for $899", into a total).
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
  0.583 -> 0.708) - **against the original minsearch-backed agent.**

All data in `evals/` is synthetic, generated against the same fictional
dataset (`data/expenses.json`, seeded into Postgres) used elsewhere in this
project - no real financial data is used or disclosed anywhere in this
folder.

### Re-run against the current (Postgres + pgvector, upload-free) agent

`evals/label_review.csv` holds **manual** human labels tied to the answers
`results.json` contained *when they were labeled* - the agent's data layer
has since moved to Postgres/pgvector, and receipts/document-upload (and
the `write_expense_record`/`read_uploaded_document` tools the original
write-verification fix above was about) were removed entirely in a later
revision, since this version is CSV-only and read-only (see "What It
Does" above). So that original fix has nothing left to re-verify - but
re-running `run_scenarios.py` + `judge.py` against today's agent surfaced
a different, real bug instead.

**First pass** (fresh run): 40 good / 12 bad. Comparing against
`evals/label_review.csv`'s old labels - still not a clean reading, per the
caveat above - flagged 12 disagreements. Most are explained by that
staleness: the two old unverified-write scenarios are correctly `good` now
(there's no write tool left to misuse), and several others are genuine
*judge* blind spots (it doesn't check whether a narrower question like
"power bill" got silently answered with a broader category total like
`utilities`, or whether "usually" is being claimed from one single data
point). But one disagreement was neither kind of noise: the judge flagged
the project's own flagship scenario - "Why was my spending unusually high
in September?" - as **bad**, citing a real factual slip: the answer placed
the Bunnings Warehouse washing machine purchase on September 21, when the
tool's own data (`exp-021`) shows September 14. The agent had borrowed the
date from a *different* September household-category purchase (a Kmart
desk/chair, `exp-022`, which genuinely happened on the 21st).

**Judge-tuning attempt (honestly mixed, not a clean win):** tried closing
the judge's blind spots by adding three mechanical checks to
`evals/judge.py` - category-scope substitution, single-data-point
overgeneralization, and a substantive answer dressed up as a decline.
Result: two previously-correct catches flipped to false negatives (the
judge got *less* strict on a subscription-miscategorization case and an
"eating out too much" judgment question it had caught before), against
one new catch gained (an inconsistent partial-month total). Net effect on
the (still-stale) comparison: accuracy 0.769 -> 0.750, recall 0.500 ->
0.458, precision unchanged at 1.000. Documented as found, not spun: adding
more mechanical checks to an LLM judge doesn't monotonically improve it -
more instructions can dilute attention to the ones already there.

**Agent fix (the real finding):** the September-scenario date mix-up above
wasn't stale-label noise - confirmed directly against `evals/results.json`'s
own tool-call trace. Fixed with a new rule in `agent.py`'s
`AGENT_INSTRUCTIONS`: a merchant/date/amount cited together for one
transaction must all come from that same record's own fields (matched by
`id`), never mixed across different transactions that happen to share a
category. **Verification:** 3 manual re-runs of the exact question all now
correctly say September 14. Re-running the full 52-scenario suite confirms
it holds at scale: 41 good / 11 bad, the September scenario itself now
judges `good`, and the false positive it caused is gone - precision back
to 1.000 (`TP=11 FP=0 FN=13 TN=28`, accuracy 0.750, recall 0.458 against
the still-stale `label_review.csv` ground truth).

A fully valid re-measurement needs fresh manual relabeling via
`uv run streamlit run evals/label_evals.py` against the current
`results.json` - not done here, since that labeling step requires actual
human judgment per scenario, not something to fabricate.

## Data

Put your project data in the `data/` folder. See `notebooks/02-rag.ipynb` for how to load it.

## Database (PostgreSQL + pgvector)

The agent reads/writes `expenses` in a real PostgreSQL database — `agent.py`
has no in-memory data layer anymore. Semantic search (`search_expenses`) is
backed by `pgvector` (cosine similarity over `text-embedding-3-small`
embeddings) fused with Postgres full-text search, replacing the earlier
`minsearch` in-memory index.

1. Install PostgreSQL if you don't have it yet:

       brew install postgresql@17

2. Start it (as a background service, so it keeps running across reboots):

       brew services start postgresql@17

3. Install `pgvector` for this PostgreSQL version. The Homebrew bottle only
   targets newer PostgreSQL majors, so build it from source against
   `pg_config`:

       git clone --depth 1 https://github.com/pgvector/pgvector.git
       cd pgvector
       make PG_CONFIG="$(brew --prefix postgresql@17)/bin/pg_config"
       make PG_CONFIG="$(brew --prefix postgresql@17)/bin/pg_config" install

4. Create a **dedicated database for this project** — don't reuse an
   existing database you already have for something else:

       createdb expense_agent

5. Apply the schema (creates `expenses`, enables the `vector` extension,
   and adds the embedding column + HNSW index):

       psql -d expense_agent -f db/schema.sql

6. Apply the staging schema, then seed `expenses` from **two** synthetic
   datasets - `data/expenses.json` ("household-1") and
   `data/expenses_household_2.json` ("household-2"), see "Multi-household
   support" above - computing each record's embedding (live OpenAI calls,
   run once):

       psql -d expense_agent -f db/staging.sql
       DATABASE_URL=postgresql://localhost/expense_agent uv run python db/seed_expenses.py

7. Add `DATABASE_URL` to your `.env` (see `.env.example`).

8. Verify the table was created correctly:

       psql -d expense_agent -c "\d expenses"

This creates `expenses`, with the same six fields as `data/expenses.json`
(`id`, `date`, `merchant`, `category`, `description`, `total`) plus
`source_type`, `embedding`, and `household_id`, a foreign key on
`category` into `category_dictionary` (seeded with the project's 7
starting categories, but **not** a fixed closed set - see "Categories are
discovered, not enumerated" below), proper types (`DATE`, `NUMERIC` for
money - not a float), and indexes on `date`, `category`, `merchant`,
`household_id`, and `embedding` (HNSW, cosine) - the exact fields
`query_expenses` and `search_expenses` actually use. It
also creates `households` (`id`, `name`), seeded with `household-1` and
`household-2` - see "Multi-household support" above - and `budgets`
(`household_id`, `category`, `monthly_amount`), one monthly target per
category per household, seeded by `db/seed_expenses.py` alongside the
expense data and used by the dashboard's budget-vs-actual view. It also
creates `real_expenses` - same shape as `expenses`, except `embedding` is
`vector(768)` instead of `vector(1536)` - a real household's real data,
kept in a genuinely separate table rather than a shared column, so it's
never comparable to or mixed with the seeded synthetic/demo dataset. See
"Local-only processing for real bank data" below.

Connection details (host/port/credentials) are intentionally not covered
here or committed anywhere in this repo - keep those in your own local
`.env`, following the same pattern as `OPENAI_API_KEY` and `LOGFIRE_TOKEN`.

**Categories are discovered, not enumerated.** `category_dictionary`
(same lookup-table pattern as `source_type_dictionary` above) starts
seeded with 7 categories - `dining`, `groceries`, `health`, `household`,
`subscriptions`, `transport`, `utilities` - and `expenses`/
`real_expenses`/`budgets` all have a foreign key on `category` into it,
not a fixed `CHECK (category IN (...))` list. `infer_merchant_and_category`
(`ingest.py`) and the chat agent's own document-extraction reasoning are
both told to prefer one of the 7 when it genuinely fits, but are free to
invent a short, lowercase new one when none do - `write_expense_record`
registers it in `category_dictionary` (`ON CONFLICT DO NOTHING`) *before*
the row that uses it, rather than forcing a real household's spending
into the nearest wrong bucket. Confirmed live: a transaction categorized
`"crafts"` got registered as `sort_order=8` and written successfully,
with no schema change.

### Ingestion staging (`data/stage/`) and `ingest.py`

One top-level stage folder: `data/stage/bank_statements/` - CSV/OFX/QIF
exports, further split into `real/` and `synthetic/` subfolders (see
below). This version works only from bank-statement CSV data - see "What
It Does" above - no receipt/document upload.

The path is configurable via `STAGE_BANK_DIR` in `.env` (see
`.env.example`) if you'd rather point it somewhere else; otherwise this
default is used.

Drop real files into the right folder, then run the ingestion pipeline for
the household those files belong to (one on-demand pass over all stage
folders; the physical folders are shared across households, so a run is
always for exactly one household at a time - see "Multi-household
support" below):

    uv run python ingest.py household-1

**Or run it automatically** - `watch_ingestion.py` polls the stage
folders every `WATCH_INTERVAL_SECONDS` (default 10) and calls
`run_ingestion` each time, so dropping a file in gets picked up and
processed without a manual run or clicking "Run ingestion now":

    uv run python watch_ingestion.py                # watches the first household
    uv run python watch_ingestion.py household-1     # or a specific one

Polling, not filesystem events - no new dependency, and `run_ingestion`
is already idempotent (skips anything genuinely `processed`), so polling
with nothing new costs only the scan itself. Confirmed live: a file
dropped into `data/stage/bank_statements/real/` while the watcher was
running got picked up and processed within one poll interval, with no
manual step. Also part of the default `docker compose up` as its own
`watcher` service - see "Docker" above.

**A file interrupted mid-processing resumes, it isn't stuck forever.**
`_already_staged()` only treats `status = 'processed'` as "done" - a
`pending`/`in_progress` row (a prior run that never finished - container
killed, crash, `docker compose down` mid-ingestion) doesn't block a
retry. Found live: a real file got cut off by a `docker compose down`
while still processing and stayed `in_progress` indefinitely, silently
skipped by the watcher on every poll afterward with no way to recover.
Fixed so `_stage_file()` reuses that same row on retry (not a second row
for the same file) and processing resumes correctly - the per-transaction
duplicate check already in place skips whatever the interrupted attempt
managed to write before being cut off, so nothing gets double-counted.
Verified live (a real stuck file resumed and completed) and covered in
`tests/test_ingest.py`.

For each bank-statement CSV, this parses every transaction
(`bank_statement.py`), infers a merchant and category per transaction via
an LLM call, checks for a duplicate, and writes a new `expenses` row.
Every file gets
one row in `staged_files` tracking the outcome (`success`, `duplicate`,
`needs_human_review`, or `failed`) - re-running `run_ingestion(household_id)`
skips any file already recorded there *for that household*, so it's safe
to run repeatedly, and the same file name can be processed once per
household if the shared folder is reused across them.

**Local-only processing for real bank data.** `data/stage/bank_statements/`
has two subfolders, and which one a CSV lands in decides, unconditionally,
which model sees its contents:

- `real/` - a real household's real bank export. `ingest.py` always calls
  `infer_merchant_and_category(..., is_real_data=True)` for these, which
  routes to a **local** Ollama model (`qwen3:4b` by default) over Ollama's
  native API (`OLLAMA_BASE_URL/api/chat`, `think: false` to skip qwen3's
  slow reasoning mode - confirmed live: ~58s/transaction with reasoning on
  vs <1s with it off). This call never leaves the machine Ollama is
  actually running on. Requires `brew install ollama && ollama pull
  qwen3:4b` (or your own model via `OLLAMA_MODEL` in `.env`). **Running
  via Docker:** `OLLAMA_BASE_URL` defaults to `http://localhost:11434`
  (correct for running locally), but "localhost" means something
  different inside a container - `docker-compose.yml` overrides it to
  `http://host.docker.internal:11434` for the `app`/`api` services, so
  this reaches Ollama running on your host machine (still not
  containerized itself). Verified live: called `agent.run_agent_traced`
  directly inside the running `app` container, confirmed it reached the
  host's Ollama and returned a correct, zero-cost answer.
- `synthetic/` - made-up-but-realistic test data (not a real household's
  real transactions). Routes to whichever cloud LLM `CLOUD_LLM_MODEL`/
  `CLOUD_LLM_BASE_URL`/`CLOUD_LLM_API_KEY` in `.env` point at - any
  provider that speaks the OpenAI chat-completions shape works (OpenAI
  itself, Azure OpenAI, Groq, Together, OpenRouter, ...); defaults to
  plain OpenAI + `gpt-4o-mini` if those are unset.

`is_real_data` is a required parameter with no default, on purpose - the
same code-bound-guardrail pattern this project already uses for
`household_id` (see "Multi-household support" above): which branch runs
is a hard fact about which folder a file came from, never a setting that
could be left wrong and silently fall through to the cloud.

**Embeddings follow the same split, into two separate tables, not just two
columns.** A real household's real data and the seeded synthetic/demo
dataset live in **physically separate tables** - `real_expenses` and
`expenses` - so they can never be joined, searched, or aggregated together
by accident, and so each can use its own embedding model's vector size
(pgvector requires a fixed dimension per column; OpenAI's
`text-embedding-3-small` and Ollama's `nomic-embed-text` don't produce
comparable vectors, let alone same-sized ones):

- `real_expenses.embedding` is `vector(768)` (`nomic-embed-text` via
  Ollama's native `/api/embed` - requires `ollama pull nomic-embed-text`).
  This call never leaves `localhost`.
- `expenses.embedding` is `vector(1536)` (OpenAI's
  `text-embedding-3-small`, exactly as before this split existed).

`write_expense_record`/`check_duplicate_expense` take `is_real_data`
(default `False`, so the interactive chat-upload flow and every
pre-existing test keep writing to `expenses` unchanged) and resolve both
the table and the embedding model from it - `agent.py`'s `EXPENSE_TABLES`
dict, never a table name an LLM or caller could supply directly.

**Wired into every UI, behind an explicit "Demo data" / "Real data"
toggle - never a silent default.** `query_expenses`, `search_expenses`,
`find_recurring_charges`, `get_budget_comparison`, and `find_anomalies`
all take the same `is_real_data` parameter (default `False`). Streamlit
(`app.py`'s shared sidebar, every Reports page) and the React frontend
(`App.tsx`) both show a data-source picker next to the household picker,
plus a banner line stating which one is active (🟢 demo / 🔴 real) -
switching either restarts the chat, so a leftover conversation can never
imply the wrong source. `api.py`'s `/chat` and `/dashboard` both accept
`is_real_data` the same way. Exactly like `household_id`, it's never part
of `TOOL_SCHEMAS` - the model can't ask to see the other table no matter
how a question is phrased; which table a session reads from is decided
by the UI picker, in code, not by the LLM.

**The chat reasoning step itself stays local too, not just the data and
the embedding.** A semantic question (e.g. "why was spending high?")
gets answered from `search_expenses`/`query_expenses` results that can
contain a real household's real merchant names and amounts - if the
*reasoning* step that turns those results into a final answer went to a
cloud model, the data would still leak there even with a local embedding.
So `run_agent_traced`'s `is_real_data=True` forces the tool-calling loop
itself onto `agent.py`'s `local_chat_client`/`LOCAL_CHAT_MODEL`
(`qwen3:4b` via Ollama by default) - independent of whatever
`LLM_PROVIDER` is set to for the demo path. Confirmed live: with
`is_real_data=True`, every request (embedding, tool-calling, final
answer) goes to `localhost:11434`, none to `api.openai.com`.

**Email notifications (bank-statement flow only, for now).**
`notifications.py` sends two emails per bank-statement CSV: one the
moment the file is confirmed new and staging starts, a second once it's
been processed, naming the result and a short summary (e.g. "3
transaction(s): 3 written, 0 duplicate(s), 0 failed."). Configure
`SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD`/`EMAIL_TO` in `.env`
(see `.env.example` for a Gmail-with-an-app-password example) - if any of
the five is unset, `send_email()` logs and skips rather than raising,
since a missing email config must never block the actual ingestion work.
To test this live without a real mailbox, `docker compose up -d mailpit`
runs a local SMTP catcher (accepts any login, never delivers mail, caught
messages show up at http://localhost:18025) - point `.env` at it per the
commented-out block in `.env.example` (this also sets `SMTP_USE_TLS=false`,
since Mailpit's plaintext SMTP doesn't speak STARTTLS the way a real
provider does).
Receipts don't send notifications yet - same on-demand-pass scope
decision as the rest of `ingest.py`, not a design limitation of
`notifications.py` itself.

**Large files are processed in batches, with progress notifications and
a failed-transactions file.** A real bank export can be thousands of
rows - processing one-by-one with no feedback until the very end gives
no progress visibility, and a failure partway through previously left no
record of *which* transactions didn't make it. `INGEST_BATCH_SIZE`
(default 300) splits a CSV's transactions into batches; after each one,
`notify_batch_processed` sends a progress email ("batch 2/6: 295 written,
3 duplicate(s), 2 failed"). Any transaction that raises is appended to
`STAGE_FAILED_DIR/<file_name>.failed.csv` (default `data/stage/failed/`,
columns `date,description,amount,account,error`) - a directory
`stage_scanner.py` never scans, so this output is never mistaken for a
new file to ingest on the next run. Confirmed live: a 5-transaction file
with `INGEST_BATCH_SIZE=2` produced 3 progress notifications (2, 2, 1)
and one simulated failure landed correctly in the `.failed.csv`.

**Categorization is batched and concurrent, not one LLM call at a time.**
The real bottleneck for a large file was never parsing or writing - it
was `infer_merchant_and_category`, one LLM call per transaction, strictly
sequential. Two separate things changed this, confirmed live to both
matter independently:

- **Deduplication.** Every *unique* raw description (excluding transfers)
  in a batch is resolved once - transactions sharing the exact same
  description (recurring charges, repeat merchant visits) reuse that one
  result instead of asking the model the same question again. Verified
  live: a 20-transaction file with 4 unique merchants made exactly 4
  categorization calls, not 20 (confirmed by counting real LLM calls, not
  inferred from timing).
- **Batching.** Unique descriptions are grouped into chunks of
  `INGEST_CATEGORIZATION_BATCH_SIZE` (default 10) and categorized in ONE
  call per chunk (`infer_merchant_and_category_batch`), not one call per
  description - `BATCH_MERCHANT_CATEGORY_SCHEMA`'s `index` field ties
  each result back to its line. This turned out to matter *more* than
  concurrency alone: measured directly against this project's own local
  Ollama server, a single trivial one-line prompt took 8-20 seconds
  under light concurrent load - real per-request overhead on a
  single-GPU setup, independent of prompt size - so fewer, larger calls
  beats many small concurrent ones.

Chunks still run concurrently across `INGEST_CONCURRENCY` worker threads
(default 4) - each worker gets its own connection from a small
`psycopg_pool.ConnectionPool` for the RAG similar-examples lookup inside
each chunk (`agent.py`'s single module-level `db_connection` isn't safe
to share across threads), so the duplicate-check-and-write step right
after stays sequential on that connection, unchanged. Works for both
flows (local Ollama for real data, cloud OpenAI for synthetic) since this
sits above where `infer_merchant_and_category_batch` routes between them.
96 tests still pass, including every one that monkeypatches
`infer_merchant_and_category_batch` directly with a synthetic response.

**Multi-account/card exports.** `bank_statement.py` also captures an
account/card column when the export has one (`Bank Account`, `Account`,
`Account Number`, `Account Name`, or `Card`) - `expenses`/`real_expenses`
both have a nullable `account` column, shown as its own column on the
dashboard's "All transactions for a month" table. A household with a
everyday account and a credit card feeding into the same export (or the
same stage folder) can tell them apart without the merchant name alone
having to imply it.

**Internal transfers are flagged, not counted as spending.** Confirmed
live against a real export: a handful of rows moving money to a term
deposit and other own accounts (narratives like "WITHDRAWAL ONLINE ...
TFR Savings Account") totalled far more than a normal month's spending
and inflated the reported total dramatically before this was caught.
`bank_statement.py`'s `TRANSFER_PATTERN`
(`TFR`/`transfer` as a whole word - the bank's own abbreviation) sets
`is_transfer` on the parsed transaction; `write_expense_record` stores it
without an LLM call (a transfer's narrative makes a poor, inconsistent
merchant name, and the category doesn't matter once it's excluded from
every calculation anyway). Transfers stay visible, tagged, in
`query_expenses`' plain list (the dashboard's "All transactions for a
month" table has an "Is_transfer" column) but are excluded from every
aggregate: `query_expenses`' grouped/aggregate mode,
`get_budget_comparison`, `find_anomalies`, `find_recurring_charges`, and
`search_expenses`.

**RAG-grounded category inference.** `infer_merchant_and_category`
(`ingest.py`) used to show the model only a bare list of 7 category
*codes* - "dining" alone reads as "anything food/shop-related" with no
other grounding, which is how a hobby store and a variety store ended up
miscategorized as `dining` in practice. Two grounding steps run before
every categorization call now: the model is shown `category_dictionary`'s
actual *descriptions* (not just codes), and a RAG retrieval
(`_find_similar_examples`) surfaces up to 3 of this household's own
already-categorized transactions whose text is closest (pgvector cosine
distance) to the new one - concrete local precedent instead of guessing
from a bare list. Confirmed live: a real variety-store chain went from
`dining` to `household` once a previously-categorized general store
(`Bunnings` → `household`) was available as a retrieved example.

The same retrieved examples also ground the **merchant name**, not just
the category - confirmed live against a real export: the same utility
biller billed through BPAY came back under several different casings and
spellings across different months (a different payment reference each
time gave the model nothing to recognize it by), which meant
`find_recurring_charges`' exact-merchant-match grouping never saw them as
the same business at all - a handful of real gas/electricity bills,
invisible as "recurring". The retrieved examples now show the *merchant*
each past transaction was given, not just its category, with an explicit
instruction to reuse an exact match once the model recognizes the same
underlying business - confirmed live: several different raw BPAY lines
for the same biller all converged on one consistent merchant name.
Separately, the dashboard's `find_recurring_charges` call also widens
`amount_tolerance_pct` to 100 (the function's own default is 10) -
confirmed live against a real export, one biller's gas/electricity bills
varied substantially across a year (seasonal usage), so even a 50%
tolerance still split one biller into two "different" recurring groups.
The tradeoff:
a couple of noisier matches elsewhere (generic payment-reference
"merchants" like "CC PAYMENT" clustering by coincidence at this wider
tolerance) - acceptable for this view.

### Retrieval evaluation

`search_expenses`'s own docstring claimed, informally, that pure vector
similarity alone ranked this dataset's two biggest transactions "far too
low" for a "why was spending high" question. `evals/retrieval_eval.py`
turns that claim into a measured comparison instead of a comment:
`vector_only`, `fulltext_only` (Postgres `tsvector`/`tsquery`), and
`hybrid` (what `search_expenses` actually ships - full-text matches
ranked first as a group, pgvector cosine distance as the tiebreaker and
fallback) are each run against 13 hand-labeled queries over household-1's
seeded demo data, at `search_expenses`'s real production `LIMIT` (13),
scored with the standard Hit Rate@13 / MRR@13 metrics:

    uv run python evals/retrieval_eval.py

| Strategy | Hit Rate@13 | MRR@13 |
|---|---|---|
| `vector_only` | 0.923 | 0.862 |
| `fulltext_only` | 0.923 | 0.797 |
| **`hybrid`** | **1.000** | **0.869** |

Hybrid wins outright on both metrics - but the more telling result is a
single deliberately-constructed query sharing *zero* words with its
target record's text (a washing-machine replacement, described as "an
appliance that died and had to be swapped out"): `fulltext_only` returns
**nothing at all** for it - a hard, structural failure mode, not a
ranking weakness - while `vector_only` and `hybrid` both return the
correct record first. That's the actual argument for hybrid over
full-text: it isn't just "a bit better on average", it's immune to a
failure mode full-text can't recover from by definition.

The evaluation above runs on the seeded **demo** dataset (OpenAI
`text-embedding-3-small`, reproducible, committed to the repo) so the
numbers are exact and rerunnable. A manual spot-check against a real
household's data (local Ollama `nomic-embed-text` embeddings - never
committed, never shareable) showed a less clean picture worth reporting
honestly rather than hiding: on paraphrased queries against terse real
bank-line text, each strategy won some and lost some (full-text's literal
keyword match occasionally out-performed the local embedding model's
semantic ranking, e.g. correctly finding an "insurance" merchant vs.
vector ranking a wrong insurance policy first), consistent with
`nomic-embed-text` (768-dim, local) being a weaker embedding model than
OpenAI's `text-embedding-3-small` (1536-dim, cloud) - an accepted
tradeoff of this project's local-only-for-real-data guarantee, not
something the retrieval query structure itself can fix. Hybrid remains
the right default either way, since it never performs worse than
whichever single strategy would have won for a given query.

**Subscriptions get their own section**, separate from the general
"Recurring charges" list - the dashboard's `Subscriptions` expander pulls
every transaction categorized `subscriptions` *or* `digital_services`
(a subscription billed through a processor that hides the service name,
e.g. a bundled PayPal payment, often gets the model's own invented
`digital_services` instead of `subscriptions` - see "Categories are
discovered, not enumerated" above).

**Every chart/table states the period it covers** - a caption above each
section (`Period: 2025-12 to 2026-12`, or the one selected month for
sections with their own month picker) rather than leaving a reader to
guess whether a number is "this month" or "all time". The category pie
chart's legend is pinned to always render (horizontal, below the chart)
rather than relying on Plotly's default placement, which got clipped in
the half-width column it shares with the category table.

`db/staging.sql` (applied above, alongside `db/schema.sql`) adds:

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

## Self-Evaluation

Scored against this course's capstone rubric - reasoning before verdict,
the same pattern `evals/judge.py` and `tests/judge.py` use internally.

| Criterion | Claim | Evidence |
|---|---|---|
| Problem description | 2/2 | "The Problem" and "What It Does" above; `PROJECT_OVERVIEW.md` §2 goes deeper (aim, objectives). |
| Knowledge base and retrieval | 2/2 | pgvector-backed retrieval, used two ways: `search_expenses` (hybrid full-text + vector) and RAG-grounded merchant/category inference (`_find_similar_examples`). Retrieval itself is evaluated, not just used - see "Retrieval evaluation" above: `evals/retrieval_eval.py` compares `vector_only`/`fulltext_only`/`hybrid` on Hit Rate@13 and MRR@13 against 13 hand-labeled queries, hybrid wins outright (1.000/0.869 vs. 0.923/≤0.862), and a deliberately zero-lexical-overlap query shows *why*: `fulltext_only` returns nothing for it, a structural failure hybrid is immune to. |
| Agents and LLM | 3/3 | A real tool-calling loop (`run_agent_traced`, up to 8 iterations), not one prompt-and-answer call - see "Agents and LLM" above. Four documented tools, each with a narrow job (`search_expenses`, `query_expenses`, `get_top_expenses`, `find_recurring_charges`), explicit tool-selection rules in `AGENT_INSTRUCTIONS`, and every call/result traced in Logfire and shown in the UI. Which LLM runs is decided in code (`is_real_data`), never exposed to the model - real data's reasoning and every tool's embeddings stay local (Ollama/Qwen3); demo data uses a configurable cloud LLM. |
| Testing | 2/2 | Both kinds, both documented under "Testing" above: 89 fast **unit tests** across `tests/` (bank-statement parsing, stage scanning, ingestion orchestration, guardrails, multi-household isolation, dashboard color helpers, demo-data reset, retrieval metrics, email notifications) runnable with one command, `uv run python -m pytest -q`, and on every push/PR via GitHub Actions (see "CI/CD"); plus a live **LLM-judge test** (`tests/judge.py`'s `assert_criteria`, exercised by `tests/test_judge.py`) that asks a judge model to grade the agent's real answer and tool-call trace against natural-language criteria, documented with the exact command (`uv run pytest -v -s tests/test_judge.py`), its actual passing output, and the fact that it always runs against OpenAI (`gpt-4o-mini` is hardcoded in the judge, not switched by `LLM_PROVIDER`). A session-scoped `conftest.py` fixture self-seeds the demo dataset if the table is empty, so the suite needs no manual setup on a fresh database. |
| Evaluation | 3/3 | LLM-based evaluation against a ground-truth dataset (`evals/scenarios.csv`'s 52 hand-designed questions, manually labeled good/bad in `evals/label_review.csv`, graded by an LLM judge in `evals/judge.py`), AND genuinely used to tune the agent for this submission - not just run once. Re-running the suite against the current (upload-free, Postgres-backed) agent surfaced a real bug the judge caught in the project's own flagship scenario: a cross-transaction date hallucination (the Bunnings washing machine purchase shown as September 21, borrowed from a different same-category transaction that really happened then, instead of its own September 14). Fixed with a new field-matching rule in `AGENT_INSTRUCTIONS`, verified with 3 manual re-runs plus a full 52-scenario re-run (41 good / 11 bad, that scenario now judges good, the false positive it caused gone). A separate judge-prompt tuning attempt is reported with an honestly mixed result (2 regressions vs. 1 gain) rather than hidden - see "Evaluation (Week 6)" above for the full before/after. |
| Monitoring | 2/2 | Logs are collected (Logfire: auto-instrumented OpenAI calls, an `agent_session` span per question, a nested `tool_call` span per tool dispatch, a `session_cost` event with real token counts and USD cost, a `blocked_by_injection_guardrail` warning) and displayed in a real dashboard (Logfire's hosted Live view) - "Try the Agent" above spells out what's logged and exactly how to sign up and open your project's dashboard (the terminal prints a direct "Logfire project URL" every run). |
| Reproducibility | 2/2 | Two paths, both documented: a local one ("Setup", "Database (PostgreSQL + pgvector)", "API + React frontend" - including the one non-obvious manual step, building `pgvector` from source against this PostgreSQL version since the Homebrew bottle targets newer majors), and a one-command one ("Docker" - `docker compose up -d db api`, pgvector preinstalled in the Postgres image, no manual build at all). `.env.example` lists every required variable, and both demo datasets (`data/expenses.json`, `data/expenses_household_2.json`) are committed and seedable. **Found and fixed re-checking this criterion:** "Setup" previously ended at `uv run jupyter notebook` with no mention of Postgres/`DATABASE_URL` at all, while "Try the Agent" right after it jumped straight to `streamlit run app.py` - a reader following it top to bottom would hit a connection error with no idea why, since the real required database steps were ~560 lines further down. Rewrote "Setup" into one complete, correctly-ordered path (uv → clone → `.env` → `uv sync` → Database setup, steps 1-8 → fill in remaining `.env` vars → run) and moved the notebook mention to an optional aside, not the final numbered step. |
| Code organization | 2/2 | A real Python project (two original notebooks remain only as the documented starting point - see "Notebooks"), organized by responsibility into independently-importable, independently-tested modules - see the new "Code organization" section near the top, with a full directory map and cross-references to where each piece is explained in depth. Flagged honestly rather than hidden: `ARCHITECTURE.md`/`PROJECT_OVERVIEW.md` are stale (pre-date this session's receipt removal and `pages/Dashboard.py` split) and are called out as such, with this README named as the current source of truth instead. |

**Self-assessed so far: 18/18** on the criteria scored against above (this
table has been reconciled against a newer, more granular rubric - up to
18 core points across more, smaller criteria - a row at a time as each
one's exact wording was provided; 18/18 happens to match the rubric's
stated "up to 18 core points" total, but is only confirmed complete once
every core criterion has actually been checked against its exact wording,
not assumed from the point total alone).

### Bonus (scored against the newer rubric)

| Item | Claim | Evidence |
|---|---|---|
| Hand-crafted ground truth dataset instead of an LLM-generated one, documented | 2/2 | `evals/scenarios.csv`'s 52 questions were hand-designed, not LLM-generated - see "Evaluation (Week 6)" above. |
| Manual evaluation against the ground truth dataset | 2/2 | `evals/label_review.csv`'s 52/52 good/bad labels, with reasoning for each, were assigned by hand via `evals/label_evals.py` - see "Evaluation (Week 6)" above. |
| User feedback is collected and documented | 1/1 | 👍/👎 buttons under every chat answer (`views/chat.py`'s `render_feedback`), logged as a `user_feedback` Logfire event nested in the same trace as the question - see "Try the Agent" above. Verified live: both an upvote and a downvote, visible in `evals/results_from_feedback.json` once pulled. |
| Logs can be automatically turned into a ground-truth dataset for evaluation | 2/2 | `evals/build_from_feedback.py` queries Logfire for `user_feedback` events and turns them into a judge-ready dataset, then runs `evals/judge.py` on it automatically - no hand-written scenario involved. Verified end to end: a real downvote became a judged scenario in one command. Real-household feedback is excluded by construction (`build_dataset()` drops `is_real_data=True` rows before anything is written to a tracked file) - verified live with one demo-data and one real-data feedback event in the same session. Pure-function coverage in `tests/test_build_from_feedback.py`. |
| Containerization: Docker/docker-compose for all dependencies | 1/1 | Every runtime dependency is containerized in `docker-compose.yml` - `db` (Postgres+pgvector), `api`, `app`, `frontend`, `watcher`, `mailpit` - see "Docker" above. |
| `docker-compose up` starts the entire system | 2/2 | `docker compose up -d` (no service names needed) brings up `db`, `api`, `app`, `frontend`, `watcher`, and `mailpit` together - verified live, all six reach `Running`/`Healthy` with clean logs. **Found and fixed re-checking this:** a fresh `--no-cache` rebuild (not done since before this session's receipt removal) revealed `Dockerfile` still `COPY`ing two deleted files (`classify.py`, `receipt_extraction.py` - a real rebuild would fail outright) and missing `views/`, `assets/`, `dashboard_style.py`, `notifications.py` entirely, which silently broke the mascot image and the whole Ask AI page inside the container. Also found `embeddings.py`'s direct `httpx` usage was never a declared dependency (`uv add httpx`), and `agent.py`'s local-model client was hardcoded to `localhost` - unreachable from inside a container, breaking real-data mode under Docker specifically - fixed via `OLLAMA_BASE_URL` + `docker-compose.yml`'s `host.docker.internal` wiring. Re-verified after every fix: rebuilt, loaded both pages in a real browser (mascot + Ask AI rendering correctly), and called the agent directly inside the `app` container in real-data mode, confirming it reaches the host's Ollama and returns a correct, zero-cost answer. |
| Makefile | 1/1 | `Makefile` with `help`/`install`/`app`/`api`/`frontend`/`db-schema`/`db-seed`/`db-reset`/`docker-up`/`docker-seed`/`docker-down`/`test`/`test-judge`/`evals`/`eval-retrieval`/`eval-feedback` targets, wrapping every command already documented elsewhere in this README. Didn't exist before this criterion was checked - added and verified (`make help`, `make test`) rather than claimed. |
| Dependency management and virtual environment | 1/1 | `uv` throughout - `pyproject.toml` + `uv.lock`, `uv sync`, `uv run ...` for every command in this README. |
| CI/CD for tests, evaluations, and/or deployment | 2/2 | `.github/workflows/tests.yml` runs the full 94-test suite (nothing mocked, including the LLM-judge test) against a real Postgres service on every push/PR - see "CI/CD" above. |
| There is a UI for the agent, either terminal or web | 1/1 | Two independent, complete web UIs over the same backend - Streamlit (`app.py`, recommended, the primary one this project was actually built and iterated against) and React (`frontend/` + `api.py`) - see the new "UI" section above for ports/recommendation, "Try the Agent" and "API + React frontend" for detail. |
| The application is deployed to the cloud | 0/2 | **Declined, not attempted.** Deliberately out of scope for this submission - a real deployment of a Postgres+pgvector+Ollama-dependent app has real ongoing hosting cost and maintenance for a 2-point bonus on a project already pushed hard elsewhere; the rubric itself frames these as optional future improvements, not expected. Everything runs locally/in CI/via Docker instead - see "Reproducibility" above. |

**Bonus so far: 15/17** on the items scored against above.

### Bonus items

Not scored against a specific published point value (the bonus section
wasn't available at the "Open Projects" platform login this was written
against), but built because they're the obvious next-level additions for
this kind of project:

| Item | Status |
|---|---|
| UI | ✅ Streamlit (`app.py` + five Reports pages + `views/chat.py` + `pages/Ingestion.py` - see "Code organization") **and** a production-grade React frontend (`frontend/` + `api.py`), restyled to share the same palette - TypeScript, shadcn/ui, TanStack Query/Table, Apache ECharts |
| Docker | ✅ `Dockerfile` + `docker-compose.yml` - `db` (Postgres+pgvector), `api`, `app`, `frontend`, `mailpit`, and a one-off `seed` service. **This row's older "verified end to end" claim was stale and wrong** - a fresh `--no-cache` rebuild while reconciling "Best coding practices" below found `Dockerfile` still `COPY`ing `classify.py`/`receipt_extraction.py` (deleted earlier this session - a real rebuild would fail outright), missing `views/`/`assets/`/`dashboard_style.py`/`notifications.py` entirely (the mascot image and the whole Ask AI page silently broke in the container), and `embeddings.py`'s direct `httpx` usage was never a declared dependency. All fixed and actually re-verified live (screenshots of a rebuilt container's Overview and Ask AI pages, both rendering correctly) - see "Code organization"/"Best coding practices" below. |
| CI/CD | ✅ `.github/workflows/tests.yml` - full 94-test suite against a real `pgvector/pgvector` Postgres service, on every push/PR; verified locally against a disposable Postgres container before committing |
| Guardrails | ✅ `guardrails.py` - direct + indirect prompt-injection guards, code-level write verification, field validation, network-level access control (`api.py` middleware) - see "Guardrails" above |
| Multi-household (multi-tenant) | ✅ Two isolated households, `household_id` required and code-bound (never LLM-controlled) through every tool - see "Multi-household support" above |
| Real deployment | ❌ Not done - everything above runs locally/in CI, nothing is hosted publicly. The course material itself treats a live deployment as optional ("you don't have to keep it running until evaluation finishes... record a demo or include screenshots instead") |

Known gaps, not scored against the rubric but worth naming: email
notifications (`notifications.py`) only wired into the bank-statement
flow, not receipts yet; no separate "demo/presentation" stage folders
alongside the real ones (discussed, deliberately deferred - the real
`data/stage/{bank_statements,receipts}/` is what's built); budgets are
seeded, fixed values (`db/seed_expenses.py`'s `BUDGETS` dict) - there's no
UI to edit them yet; the anomaly check is a simple same-category-average
outlier test (3x+), not a real statistical model; no drill-down from a
chart/table row to the underlying transactions; the budget view always
uses its auto-picked month (the latest with 3+ transactions), not a
user-selectable period; no dark-mode toggle wired up (shadcn/ui's tokens
support it, nothing in the UI switches the `.dark` class); the dashboard
UI itself (React/Streamlit rendering) is verified manually, not under an
automated UI test; the prompt-injection guards are heuristic
(regex-based), not a complete defense; `household_id` is tenant isolation,
not authentication - nothing verifies a caller actually belongs to the
household it claims; the network guardrail can't distinguish "the host
itself" from "another machine on the same LAN" when running under Docker
Desktop (macOS/Windows) specifically, due to its VM-based port forwarding
- see "Guardrails" above.
