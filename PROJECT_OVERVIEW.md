% Personal Expense Intelligence Agent
% Project Overview & Technical Roadmap
% 2026-10-30

# 1. Executive Summary

The Personal Expense Intelligence Agent is an AI system that turns everyday
household paperwork — receipts, bills, invoices — into structured financial
data, and lets the household ask questions about their own spending in plain
language instead of maintaining a spreadsheet.

The project is organized around three distinct directions: **collecting**
data from documents, **analysing** that data through natural-language
conversation, and **dashboarding** it visually. All three are now built,
powered by a tool-using AI agent, a retrieval-augmented question-answering
flow backed by a real PostgreSQL + pgvector database, and a dashboard view
available in both the original Streamlit prototype and a newer React
frontend behind a FastAPI layer.

This document describes the aim of the project, how each of the three
directions works, where the system's AI techniques (retrieval-augmented
generation, autonomous tool use) are applied, and the technical path from
today's lightweight prototype to a production-ready data and interface
layer.

---

# 2. Aim and Objectives

## 2.1 The Problem

Individuals and households want to understand their spending, but manually
entering every transaction from receipts, bills, and invoices is tedious,
and most people give up on it. Without structured data, it is hard to
answer even simple questions such as *"Why did I spend more this month?"*
or *"How much did I spend on groceries in September?"*

## 2.2 The Aim

Remove the manual data-entry burden, and replace it with a conversational
interface that can explain spending the way a knowledgeable friend would —
grounded in the household's real transactions, never guessing.

## 2.3 Objectives

- Convert unstructured documents into structured, queryable transaction
  records with minimal manual effort.
- Correctly answer both **exact** questions (totals, comparisons, specific
  charges) and **open-ended** questions (explanations, patterns, anomalies).
- Ground every answer in real transaction data — the system must never
  invent a dollar figure it cannot point back to.
- Keep the system fully observable: what the agent did, which tools it
  used, and what each interaction cost, for every single session.

---

# 3. The Three Directions

The project is organized around three flows. The first two share one agent
process; the third reads from the same data through a separate dashboard
view. All three are built.

**Direction 1 — Collection.** A user uploads a receipt, bill, or invoice
through the chat agent, or drops a file into a stage folder for `ingest.py`
to process in batch. The system reads it, extracts the key fields, checks
it isn't a duplicate, and stores it as a structured record.

**Direction 2 — Analysis.** A user asks a question in natural language. The
system decides which underlying tool best answers it — a semantic search
over transaction text, an exact calculation, or a pattern-detection pass
over recurring charges — and answers grounded in the real data it retrieves.

**Direction 3 — Dashboarding.** A visual, always-available view of the same
underlying spending data: trends by category and month, a budget-vs-actual
table, anomaly flags (transactions well outside a household's own typical
spend per category), and a recurring-charges table. This complements the
conversational interface rather than replacing it — chat answers a
specific question, a dashboard shows the overall shape of spending at a
glance. Available both as a Streamlit page and a React view, both sourced
from the same underlying query functions.

## 3.1 Direction 1: Collection, in detail

This is the **write-heavy** side of the system — the only flow that
modifies stored data. The flow has four steps:

1. The raw content of the uploaded document is retrieved.
2. **The language model itself extracts the structured fields** — merchant,
   date, category, description, and total — as part of its own reasoning
   over the document text. This is a deliberate design choice: extraction
   is not a separate, rigid pipeline step, but part of the model's
   judgment, the same way a person reading a receipt would identify the
   relevant details.
3. The system checks whether an identical transaction (same merchant, date,
   and amount) already exists, to prevent double-counting a document
   uploaded more than once.
4. Only once extraction is complete and the duplicate check has passed is
   the new record permanently stored.

## 3.2 Direction 2: Analysis, in detail

This is the **read-only** side of the system. When a user asks a question,
the agent chooses between three ways of answering it:

- **Semantic search** over the wording of each transaction (merchant,
  category, description) — used for open-ended or explanatory questions,
  where retrieving the most relevant transactions and reasoning over them
  produces a better answer than a rigid calculation. This is the project's
  **retrieval-augmented generation (RAG)** component: the model is given
  real, retrieved transaction data as context, and answers from that
  context rather than from its own prior knowledge or guesswork.
- **Exact filtering and aggregation** — used whenever the answer needs a
  real, deterministic number: a total, a month-over-month comparison, or a
  check for a specific charge.
- **Recurring-charge detection** — groups transactions by merchant across
  months and flags ones that repeat at a similar amount, to surface
  subscriptions and recurring bills the user may have forgotten about.

## 3.3 Direction 3: Dashboarding, in detail

A visual complement to the chat interface: spending broken down by category
and by month, a budget-versus-actual table (highlighting categories over
their monthly target for the most recent month with meaningful data), an
anomalies view (transactions 3x+ a household's own typical spend in that
category - a same-category-average outlier check, not a full statistical
model), and a recurring-charges table — all drawing on the same underlying
`query_expenses`/`find_recurring_charges`/`get_budget_comparison`/
`find_anomalies` calls the conversational agent and `api.py` already use,
so none of chat, Streamlit, or React can ever disagree with each other.
Built twice: `pages/Dashboard.py` (Streamlit) and the React frontend's
Dashboard view (via `GET /dashboard` in `api.py`). Every table exports to
CSV in both; the React view also exports the whole dashboard (charts
included) as a single-page PDF snapshot.

---

# 4. Where the AI Techniques Are Used

| Technique | Role in this project |
|---|---|
| **Autonomous agent** | A tool-using agent loop decides, per user message, which action to take next — search, calculate, or write — rather than following a fixed script. The same underlying loop currently serves both the Collection and Analysis directions, which are conceptually two separate agent roles sharing one process today. |
| **Tools** | Each agent action is a discrete, named tool with a defined input and output, grouped into three kinds: tools that *search* unstructured text, tools that *fetch and read* structured data, and the one tool that *writes* new data. Keeping these separate and explicit is what allows the agent's reasoning to stay auditable — every action it takes is a visible, named step, not a hidden side effect. |
| **Retrieval-augmented generation (RAG)** | The semantic-search tool retrieves the transactions most relevant to a question and gives them to the model as grounding context before it answers — the model is reasoning over real retrieved data, not recalling facts from its own training. |
| **Observability / monitoring** | Every single interaction — every model call, every tool call, and the full conversation session — is captured as a structured trace, along with the exact token usage and cost for that session. Nothing the system does is a black box; every answer can be traced back to exactly what the agent did to produce it. |

---

# 5. Architecture

## 5.1 Data Layer

**PostgreSQL is the system of record** for structured transaction data —
replacing the earlier flat JSON file. Real schema, constraints, and
`query_expenses`/`find_recurring_charges` run true SQL aggregation instead
of looping over records in application code. `ingest.py`'s `staged_files`
table tracks every file that's ever landed in a stage folder, independent
of `expenses`.

**Multi-tenant: two households, isolated.** Every row in `expenses` and
`staged_files` belongs to a `household_id`, and every `agent.py` tool
takes it as a required, code-bound parameter rather than a model-fillable
one — the LLM has no way to request another household's data regardless
of phrasing. This is tenant isolation, not authentication: nothing yet
verifies a caller actually belongs to the household it specifies (see
"What's Still Open" below).

**Semantic search: pgvector, fused with Postgres full-text search.**
pgvector (a PostgreSQL extension storing vector embeddings alongside the
structured row - one engine, one connection, one transactional boundary)
was chosen over the Elasticsearch alternative considered earlier, since
this project's scale doesn't need a dedicated search engine. In practice,
pgvector cosine similarity alone wasn't sufficient: it ranked this
dataset's two biggest transactions (a flight, a washing machine) too low
for a "why was spending high" question, since their wording reads as
ordinary purchases rather than "expensive". `search_expenses` now ranks
two-tier — rows matching a literal query term via Postgres full-text
search first, ordered within that group by cosine distance, with pure
cosine distance filling any remaining slots — so a query that shares no
wording with any record still gets a genuinely semantic result.

## 5.2 Interface Layer

**Two interfaces, both calling the same `agent.py` functions:**

- **Streamlit** (`app.py` + `pages/Dashboard.py`) — the original prototype,
  kept for quick local testing. Calls the agent's functions directly, in
  the same process.
- **React + FastAPI** (`frontend/` + `api.py`) — the production path.
  `api.py` wraps the agent's logic behind `POST /chat` and
  `GET /dashboard`; the React frontend — React 19 + TypeScript + Vite,
  shadcn/ui (Radix UI + Tailwind v4) for every component, TanStack Query
  for data fetching, TanStack Table + Apache ECharts for the dashboard's
  tables and charts — consumes that API with a Chat view and a Dashboard
  view living side by side — the multi-view layout that motivated moving
  off Streamlit in the first place.

---

# 6. Summary Status

| Direction | Core logic | Data store | Search backend | Interface | Monitoring |
|---|---|---|---|---|---|
| 1. Collection | Built (interactive + `ingest.py` batch) | PostgreSQL | — | Streamlit + React | Built |
| 2. Analysis | Built | PostgreSQL | pgvector + full-text (hybrid) | Streamlit + React | Built |
| 3. Dashboarding | Built (category/month, budget-vs-actual, anomalies, recurring) | Same tables + `budgets` | — | Streamlit + React | — |

---

# 7. What's Still Open

- A long-running file watcher for `data/stage/` — `ingest.py` today is an
  on-demand pass (`run_ingestion(household_id)`), not a background watcher.
- An editable UI for budgets — they're seeded fixed values
  (`db/seed_expenses.py`'s `BUDGETS` dict) today, not user-adjustable.
- A real statistical model behind anomaly detection — today it's a simple
  same-category-average outlier check (3x+), not trend- or
  seasonality-aware.
- Drill-down from a chart/table row into the underlying transactions, and
  a user-selectable period for the budget view (today, auto-picked: the
  latest month with 3+ transactions).
- Real authentication in front of multi-tenancy: the data layer and agent
  now serve multiple households (see README's "Multi-household support"),
  with `household_id` required and code-bound through every tool - but
  nothing yet verifies a caller is actually a member of the household it
  claims. `household_id` is tenant isolation, not an identity check.
