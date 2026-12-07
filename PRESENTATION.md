# Personal Expense Intelligence Agent

### An AI agent for understanding household spending

*15-minute presentation · AI Engineering BuildCamp capstone*

---

# 1. The Problem

- Manually entering every receipt, bill, and invoice is tedious — most people give up on it.
- Without structured data, even simple questions are hard to answer:
  - *"Why did I spend more this month?"*
  - *"How much did I spend on groceries in September?"*
- The data exists (on paper, in inboxes) — it's just never turned into something you can ask questions about.

---

# 2. The Idea

- Upload whatever paperwork you already have — receipts, bills, invoices.
- Ask questions about your spending in plain language.
- Get answers **grounded in your real transactions** — never a guessed number.
- Think of it as a knowledgeable friend who actually read every receipt.

---

# 3. Three Directions

| Direction | What it does | Status |
|---|---|---|
| **1. Collection** | Document → structured record (interactive + batch) | ✅ Built |
| **2. Analysis** | Question → grounded answer | ✅ Built |
| **3. Dashboarding** | Category/month trends, budget vs. actual, anomaly flags, recurring charges | ✅ Built |

All three are built: Collection and Analysis share one agent; Dashboarding
reads the same underlying data through a separate Streamlit page and a
React view.

---

# 4. Direction 1 — Collection

The **write-heavy** side of the system. Four steps:

1. Read the uploaded document's raw content.
2. **The model itself** extracts merchant, date, category, description, total — as part of its own reasoning, not a separate fixed pipeline.
3. Check whether this exact transaction already exists (avoid double-counting).
4. Only then, store the new record.

---

# 5. Direction 2 — Analysis

The **read-only** side. The agent picks one of three tools per question:

- **Semantic search** — open-ended, explanatory questions ("why was spending high?")
- **Exact filter/aggregation** — questions needing a real number (totals, comparisons)
- **Recurring-charge detection** — subscriptions and repeated bills

---

# 6. Where RAG Is Used

**Retrieval-Augmented Generation = retrieve real data, then answer using it.**

- The `search_expenses` tool ranks transactions by **pgvector cosine similarity** over `text-embedding-3-small` embeddings, fused with Postgres full-text search.
- Pure vector similarity alone wasn't enough on its own: it ranked this dataset's two biggest transactions (a flight, a washing machine) too low for a "why was spending high" question, since their wording reads as ordinary purchases, not "expensive". Rows matching a literal query term (e.g. the named month) are now ranked first as a group, with cosine distance as the tie-breaker and the fallback.
- Those retrieved records are handed back to the model as context — the model answers from them, not from memory or a guess.

**Example:** *"Why were my expenses high in September?"* → retrieves the Qantas flight, the washing machine replacement, the bulk grocery run → answer cites all three, with real dollar amounts.

**Not used for:** exact-number questions — those go straight to calculation, no retrieval needed.

---

# 7. Where Tooling Is Used

The agent doesn't follow a fixed script — it's a **tool-calling loop**: given a question, the model decides which tool (if any) to call, reads the result, and decides what to do next.

Six tools, by category:

- **Search** — `search_expenses`
- **Fetch / Read** — `query_expenses`, `find_recurring_charges`, `read_uploaded_document`, `check_duplicate_expense`
- **Write / Update** — `write_expense_record`

Every tool call is a visible, named, auditable step — never a hidden side effect.

---

# 8. How It Fits Together (One Question, End to End)

For an open-ended question:

1. **Model call 1** — decide which tool to use
2. **Tool call** — `search_expenses` retrieves matching transactions *(this is the RAG step)*
3. Retrieved records become context
4. **Model call 2** — generate the answer, grounded in that context
5. Answer returned to the user

Two model calls bracket exactly one retrieval step — never conflated.

---

# 9. Observability — Nothing Is a Black Box

- Every model call, every tool call, and the full session are captured as one structured trace (via **Logfire**).
- Every session's token usage and dollar cost is logged automatically.
- **Real numbers from testing:** 28 real sessions collected, averaging ~2,500 tokens and **under half a cent** per session.
- Any answer can be traced back to exactly what the agent did to produce it.

---

# 10. Current Tech Stack

- **Data:** PostgreSQL — real schema, constraints, SQL aggregation (`query_expenses`), not an in-memory list.
- **Multi-tenant:** two isolated households, `household_id` required by every tool and never exposed to the model - it can't request another household's data by phrasing a question differently.
- **Search:** pgvector cosine similarity + Postgres full-text, fused (see slide 6).
- **Interface:** both a Streamlit prototype (`app.py` + a Dashboard page) and a production-grade React frontend (TypeScript, shadcn/ui, TanStack Query/Table, Apache ECharts) behind a FastAPI layer (`api.py`), sharing the same underlying tools.
- **Ingestion:** interactive (chat upload) and batch (`ingest.py` scans stage folders, extracts/reconciles receipts, parses bank CSVs).
- **Containerized:** `docker compose up` runs the entire stack — Postgres+pgvector, the API, the Streamlit app, the React frontend.

---

# 11. Guardrails, Testing, and CI/CD

- **Guardrails as code, not just prompt text:** `write_expense_record` is blocked in the tool-dispatch loop unless a document was actually read earlier in the conversation — doesn't depend on the model choosing to comply. Field validation (category/total) returns a clean error instead of crashing on a bad value. Regex guards screen for both direct prompt injection (the chat question) and indirect injection (a crafted document's own content). A FastAPI middleware restricts the API to an allowed network (localhost by default) before any route runs — verified live: localhost gets 200, a real LAN IP gets 403.
- **36 tests**, nothing mocked for the agent-behavior ones — real OpenAI calls, same as production.
- **CI:** every push/PR runs the full suite against a real pgvector-backed Postgres service in GitHub Actions.

---

# 12. What Real Usage Testing Found

Running 24 real queries surfaced three genuine bugs, all fixed the same day:

1. A month-comparison question occasionally claimed "no data" when data existed.
2. A forecasting question wasn't being refused — the agent guessed instead of declining.
3. "Last month" was resolved silently, without saying which month was assumed.

All three fixed by tightening the agent's instructions — then verified with live re-runs.

**A second, later finding:** re-running the Week 6 eval suite (52 scenarios)
against the Postgres-backed agent caught the model writing an expense
record from a bare chat claim ("I bought a TV for $899 yesterday"), with no
document behind it. A prompt-only rule isn't a guarantee — this one got
fixed twice: once in `AGENT_INSTRUCTIONS`, and again as a **code-level
guardrail** that blocks the write regardless of what the model decides.

---

# 13. Why This Matters

- The agent is only as trustworthy as its grounding — RAG and strict tool-selection rules are what keep it from guessing.
- Real usage testing (not just unit tests) is what caught the actual bugs that mattered.
- Observability means every claim the agent makes is checkable, not just plausible-sounding.

---

# 14. Summary & Next Steps

**Built today:** extraction + Q&A agent (interactive + batch ingestion), hybrid RAG retrieval (pgvector + full-text), a PostgreSQL system of record, multi-household isolation (two households, `household_id` required and code-bound through every tool), a dashboard with budget-vs-actual, anomaly flags, and CSV/PDF export (Streamlit + a production-grade React frontend), code-level and network-level guardrails, full observability, Docker + CI/CD, and real usage/eval data.

**Next:** real authentication in front of the multi-household model (today it's tenant isolation, not an identity check); a long-running file watcher for the stage folders (today, an on-demand pass); an editable UI for budgets (today, seeded fixed values) and a real statistical model behind anomaly detection (today, a same-category-average outlier check).

**The core idea stays constant throughout:** every answer must trace back to a real transaction.
