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
| **1. Collection** | Document → structured record | ✅ Built |
| **2. Analysis** | Question → grounded answer | ✅ Built |
| **3. Dashboarding** | Visual trends, budgets, alerts | ❌ Not started |

Collection and Analysis share one agent today; Dashboarding is a documented future direction.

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

- The `search_expenses` tool indexes every transaction (merchant, category, description) at startup.
- When a question is open-ended, that tool retrieves the most relevant **real** transactions.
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

# 10. Current Tech Stack (Prototype Stage)

- **Data:** a flat JSON file, loaded into memory at startup — no real database yet.
- **Search:** `minsearch`, an in-memory keyword index — a lightweight stand-in for real vector search.
- **Interface:** a minimal Streamlit chat app — built to collect real usage data, not for production.
- Deliberately simple, to prove the agent logic works before investing in infrastructure.

---

# 11. Planned Architecture

- **PostgreSQL** — becomes the real system of record for transactions.
- **pgvector or Elasticsearch** — real semantic search, replacing the in-memory index.
  - Postgres stays the source of truth; the search engine holds a search-optimized copy, joined by transaction ID.
- **React** — a real frontend, replacing the Streamlit prototype, supporting chat *and* the future dashboard side by side.

---

# 12. What Real Usage Testing Found

Running 24 real queries surfaced three genuine bugs, all fixed the same day:

1. A month-comparison question occasionally claimed "no data" when data existed.
2. A forecasting question wasn't being refused — the agent guessed instead of declining.
3. "Last month" was resolved silently, without saying which month was assumed.

All three fixed by tightening the agent's instructions — then verified with live re-runs.

---

# 13. Why This Matters

- The agent is only as trustworthy as its grounding — RAG and strict tool-selection rules are what keep it from guessing.
- Real usage testing (not just unit tests) is what caught the actual bugs that mattered.
- Observability means every claim the agent makes is checkable, not just plausible-sounding.

---

# 14. Summary & Next Steps

**Built today:** extraction + Q&A agent, RAG-based retrieval, full observability, a working chat prototype, real usage data.

**Next:** PostgreSQL + real vector search, a React frontend, and the dashboarding direction.

**The core idea stays constant throughout:** every answer must trace back to a real transaction.
