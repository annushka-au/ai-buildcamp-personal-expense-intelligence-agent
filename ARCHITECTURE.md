# Architecture & Vision

## Aim

Help a household turn messy, manual expense tracking into something they can
just ask questions about. Instead of maintaining a spreadsheet or remembering
every transaction, the user uploads whatever paperwork they already have
(receipts, bills, invoices) and asks questions in plain language: *"Why was
September expensive?"*, *"How much do I spend on groceries?"*, *"Am I paying
for any subscriptions I forgot about?"*

## Objectives

- Turn unstructured documents (receipts, bills, invoices) into structured,
  queryable transaction records, with minimal manual data entry.
- Answer both exact questions (totals, comparisons, specific charges) and
  open-ended questions (explanations, patterns, anomalies) correctly and
  without hallucinating numbers.
- Make every answer traceable back to real transaction data - never a
  fabricated figure.
- Keep the system observable: know what the agent did, which tools it used,
  and what it cost, for every interaction.

## The three directions

The project has three distinct flows. All three are now built.

```
 1. COLLECTION                2. ANALYSIS                 3. DASHBOARDING
 ──────────────              ───────────────              ───────────────
 receipt/bill/invoice   →    structured records     →     visual trends,
 upload, or a stage          + natural-language            budgets, alerts
 folder scanned by           Q&A over them                      │
 ingest.py                        │                              │
      │                      Expenses/Q&A Agent            pages/Dashboard.py
  Extraction Agent           (read-only)                    + GET /dashboard
  (write-heavy)
```

### 1. Collection - turning a document into a record

**Status: implemented**, two ways in:

- **Interactive, via the agent in `agent.py`** (chat upload flow):
  1. `read_uploaded_document` tool fetches the raw document content.
  2. **The LLM itself** extracts the structured fields (merchant, date,
     category, description, total) as part of its own reasoning - this is
     deliberately *not* a separate tool call. The model reads the document
     the same way a person would, rather than running a fixed extraction
     pipeline.
  3. `check_duplicate_expense` checks whether this exact transaction (same
     merchant/date/total) already exists, to avoid double-counting a
     receipt uploaded twice.
  4. `write_expense_record` persists the new structured record, only once
     extraction and the duplicate check are both done.
- **Batch, via `ingest.py`** (stage-folder flow, see README.md's
  "Ingestion staging"): `stage_scanner.py` finds what's waiting in
  `data/stage/{receipts,bank_statements}/`; `receipt_extraction.py`
  extracts and reconciles receipt images (self-correcting on a failed
  reconciliation, flagging `needs_human_review` if it still doesn't
  balance); `bank_statement.py` parses a CSV's raw transaction rows, which
  `ingest.py` then runs through an LLM merchant/category inference step
  (lower-confidence than a receipt's own itemized detail - no receipt to
  check against). Bank statements are split by subfolder into `real/`
  (always a local Ollama model - never leaves the machine) and
  `synthetic/` (a configurable cloud LLM) - see README's "Local-only
  processing for real bank data". Both paths share the same
  duplicate-check-then-write logic as the interactive flow, and record one
  `staged_files` row per file with the outcome. The bank-statement path
  also sends email notifications (`notifications.py`, SMTP) - one when a
  file is confirmed new, one when it's processed - not yet wired into the
  receipt path.

This is the **write-heavy** side of the system - the only flow that mutates
data.

### 2. Analysis - answering questions about the data

**Status: implemented**, in the same `agent.py` / exposed via `app.py`.

A user asks a question in natural language. The agent (a tool-calling loop
over the OpenAI Responses API) picks the right tool for the question:

- **`search_expenses`** - semantic/fuzzy search over merchant, category, and
  description. Used for open-ended or explanatory questions ("why was
  spending high in September?"). This is the project's **RAG** component:
  it retrieves the relevant transaction records as context, which the model
  then reasons over and cites in its answer, rather than answering from
  memory. Backed by pgvector cosine similarity over
  `text-embedding-3-small` embeddings, fused with Postgres full-text
  ranking - see "Data layer" below for why pure vector similarity alone
  wasn't enough on its own.
- **`query_expenses`** - exact filtering and aggregation (sum/count/avg,
  grouped by category/month/merchant). Used whenever the answer needs a
  real, deterministic number rather than a retrieved/ranked result.
- **`find_recurring_charges`** - groups transactions by merchant and flags
  similar-amount repeats, to catch subscriptions and recurring bills.

This is the **read-only** side of the system - it never writes data.

### 3. Dashboarding - visual, not conversational, access to the same data

**Status: implemented.** `pages/Dashboard.py` (a second Streamlit page,
next to `app.py`'s chat) and `GET /dashboard` (the FastAPI equivalent for
the React frontend) both show: spend by category, spend by month, a
budget-vs-actual table (`get_budget_comparison` - seeded monthly targets
per category per household, highlighting over-budget categories for the
most recent month with enough data to be meaningful), anomaly flags
(`find_anomalies` - transactions 3x+ a household's own typical spend in
that category, not just "this merchant recurs"), and a recurring-charges
table. All of this comes from `agent.py`'s own
`query_expenses`/`find_recurring_charges`/`get_budget_comparison`/
`find_anomalies` - the same functions the chat agent and `api.py` use - so
chat, Streamlit, and React can never disagree.

## Where RAG, Agents, and Tools show up

| Concept | Where |
|---|---|
| **Agent** | `agent.py`'s `run_agent_traced` loop - a manual OpenAI Responses-API tool-calling loop. Conceptually two agent *roles* (extraction, read-only Q&A) that currently live in one process/one set of `AGENT_INSTRUCTIONS`, not two separate deployed agents yet. |
| **Tools** | Six functions in `agent.py`, split by the course's own Search / Fetch-Read / Write-Update framing: **Search** - `search_expenses`. **Fetch/Read** - `query_expenses`, `find_recurring_charges`, `read_uploaded_document`, `check_duplicate_expense`. **Write/Update** - `write_expense_record`. |
| **RAG** | `search_expenses`: retrieves relevant expense records as context, the model answers grounded in that retrieved context rather than from its own training data or guesswork. |
| **Monitoring** | `logfire.instrument_openai()` + a `logfire.span("agent_session")` per interaction, a nested `tool_call` span per tool dispatch, and a `session_cost` event with accumulated token usage - every LLM call, tool call, and cost is traceable per session. |

## Data layer

**PostgreSQL is the system of record.** `agent.py` has no in-memory data
layer - `expenses` is a real table with real schema, constraints, and
`query_expenses`/`find_recurring_charges` run actual SQL (filtering,
`GROUP BY`, aggregates) rather than looping over a Python list. See
README.md's "Database (PostgreSQL + pgvector)" for setup.

**Semantic search: pgvector, fused with Postgres full-text search** -
replacing the earlier `minsearch` (in-memory TF-IDF) index.
`search_expenses` embeds the query (`text-embedding-3-small`) and ranks
candidates two-tier: rows matching a literal query term (via Postgres
full-text search) are ranked first as a group, ordered within that group by
pgvector cosine distance; any remaining slots are filled by pure cosine
distance. Pure vector similarity alone was tried first and ranked this
dataset's two biggest transactions (a flight, a washing machine) too low
for a "why was spending high" question - their wording reads as ordinary
purchases, not "expensive". The full-text tier fixes that by catching
literal terms (like the asked-about month) that a dense embedding doesn't
weight the same way a keyword search does.

Elasticsearch (the other option originally considered alongside pgvector)
wasn't needed - one engine, one connection, one transaction boundary
covers this project's actual scale.

**Multi-tenant.** Every `expenses`/`staged_files` row carries a
`household_id`, and every tool function takes it as a required, code-bound
parameter, never part of `TOOL_SCHEMAS` - the model can't request another
household's data no matter how a question is phrased. See README.md's
"Multi-household support" for the isolation guarantees this actually
proves (and what it deliberately doesn't - real authentication).

**Real vs. synthetic data is a second, orthogonal isolation axis - by
table, not just by row.** `real_expenses` (a real household's real bank/
receipt data, `vector(768)` local embeddings) and `expenses` (the seeded
synthetic/demo dataset, `vector(1536)` OpenAI embeddings) are physically
separate tables, not a shared one filtered by a column. Every tool
function that touches either table - `write_expense_record`,
`check_duplicate_expense`, `query_expenses`, `search_expenses`,
`find_recurring_charges`, `get_budget_comparison`, `find_anomalies` -
takes `is_real_data` (default `False`, never exposed via `TOOL_SCHEMAS`,
same guardrail shape as `household_id`) and resolves both the table and
(for the two embedding-touching functions) the embedding model from
`agent.py`'s `EXPENSE_TABLES` dict. Every UI exposes this as an explicit
"Demo data" / "Real data" picker next to the household picker, with a
banner stating which is active - see README.md's "Local-only processing
for real bank data".

## UI layer

**Two interfaces, sharing one API-equivalent surface:**

- **Streamlit** (`app.py` + `pages/Dashboard.py`) - the original prototype,
  kept for quick local testing. Calls `agent.py`'s functions directly, in
  the same process.
- **React + FastAPI** (`frontend/` + `api.py`) - the production path.
  `api.py` wraps `agent.py`'s logic behind `POST /chat` and
  `GET /dashboard`; `frontend/` (React 19 + TypeScript + Vite, shadcn/ui
  components on Radix UI + Tailwind v4, TanStack Query for data fetching,
  TanStack Table + Apache ECharts for the dashboard's tables and charts)
  consumes that API with a Chat view and a Dashboard view. Neither
  interface calls the
  through the API, so they can't drift apart.

## Summary: what's built

| | Collection | Analysis | Dashboarding |
|---|---|---|---|
| Logic | ✅ interactive (agent) + batch (`ingest.py`) | ✅ built (3 tools) | ✅ built (category/month, budget-vs-actual, anomalies, recurring) |
| Data store | ✅ PostgreSQL (`expenses`, `staged_files`) | ✅ PostgreSQL | ✅ same tables + `budgets` |
| Search | ✅ pgvector + full-text (hybrid) | ✅ pgvector + full-text (hybrid) | n/a |
| UI | ✅ Streamlit chat + React chat (`api.py`) | ✅ Streamlit chat + React chat | ✅ Streamlit + React dashboard pages |
| Monitoring | ✅ Logfire | ✅ Logfire | n/a |

Still open: a long-running file watcher for `data/stage/` (today,
`ingest.py` is an on-demand pass, not a watcher); budgets are seeded fixed
values with no UI to edit them; the anomaly check is a simple
same-category-average outlier test, not a real statistical model; no
drill-down from a chart/table into the underlying transactions. Export
(CSV per table everywhere, a full-dashboard PDF snapshot in the React UI)
is built - see README's "Try the Agent" and "API + React frontend".
