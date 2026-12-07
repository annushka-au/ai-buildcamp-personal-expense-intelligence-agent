"""
The Week 2 tool-calling expenses/extraction agent, extracted from
notebooks/02-rag.ipynb so it can be imported by pytest.

This is a 1:1 port of the notebook's logic (same tools, same instructions,
same manual OpenAI Responses tool-calling loop) with two changes needed for
testability:

1. Data paths are resolved relative to this file, not the current working
   directory, so it works the same whether run from the project root or
   from pytest's rootdir.
2. `run_agent_traced` factors the loop out of `run_agent` so tests can
   inspect which tools were called, with what arguments, and what they
   returned - `run_agent` itself is unchanged for anyone calling it directly.
"""

import os
import json
import re
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

import logfire
import psycopg
from openai import OpenAI
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from embeddings import embed_text, embed_text_local, expense_embedding_text
from guardrails import (
    check_write_allowed,
    detect_prompt_injection,
    validate_expense_fields,
    wrap_untrusted_content,
)

BASE_DIR = Path(__file__).resolve().parent
UPLOADS_DIR = BASE_DIR / "data" / "uploads"

logfire.configure()

# LLM_PROVIDER=ollama switches to a local model (e.g. for free/offline
# testing) without changing any call sites - Ollama serves the same
# /v1/responses API shape (including tool calls) that OpenAI does, so the
# rest of agent.py is identical either way.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai")

if LLM_PROVIDER == "ollama":
    openai_client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")
    DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
else:
    openai_client = OpenAI()
    DEFAULT_MODEL = "gpt-4o-mini"

# Independent of LLM_PROVIDER above - is_real_data=True must always
# reason locally (never a paid LLM), the same guarantee ingest.py already
# gives merchant/category inference and embeddings. Without this, a real
# household's merchant names/categories/totals (returned by
# search_expenses/query_expenses as tool results) would still get sent to
# whichever cloud model LLM_PROVIDER points at, just to generate the
# final answer - the embedding being local wouldn't be enough.
LOCAL_CHAT_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
local_chat_client = OpenAI(base_url="http://localhost:11434/v1", api_key="ollama")

logfire.instrument_openai(openai_client)
logfire.instrument_openai(local_chat_client)

# Pricing in USD per 1 million tokens, for per-session cost tracking.
# Local models aren't in this table, so cost_usd() correctly reports $0
# for them (no API cost) without any special-casing here.
MODEL_PRICES = {
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
}


def cost_usd(model, input_tokens, output_tokens):
    prices = MODEL_PRICES.get(model, {"input": 0.0, "output": 0.0})
    return (input_tokens / 1_000_000) * prices["input"] + (output_tokens / 1_000_000) * prices["output"]

# Single module-level connection - a prototype's worth of concurrency (one
# Streamlit/FastAPI process), not a pool. autocommit so each tool call's
# writes are visible immediately, matching the old in-memory list's
# immediate-read-after-write behavior.
db_connection = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
register_vector(db_connection)


def _row_to_record(row):
    """Normalizes a DB row (date as datetime.date, total as Decimal) into
    the same plain dict shape the old data/expenses.json records had."""
    return {
        "id": row["id"],
        "date": row["date"].isoformat(),
        "merchant": row["merchant"],
        "category": row["category"],
        "description": row["description"],
        "total": float(row["total"]),
        "account": row["account"],
        # .get(), not row["is_transfer"] - not every caller's SELECT
        # includes this column (e.g. check_duplicate_expense doesn't need
        # it), and "not explicitly flagged" is a safe default either way.
        "is_transfer": row.get("is_transfer", False),
    }


def list_households():
    """All households in the system - used by the Streamlit/React UIs to
    populate a household picker. Not an LLM tool; never exposed via
    TOOL_SCHEMAS."""
    with db_connection.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT id, name FROM households ORDER BY id")
        return cur.fetchall()


def list_categories():
    """All known categories (see category_dictionary - discovered, not
    enumerated), for the Dashboard's manual-entry form to offer as a
    picker instead of a free-text field. Not an LLM tool."""
    with db_connection.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT code, label FROM category_dictionary ORDER BY sort_order")
        return cur.fetchall()


def get_budget_comparison(household_id, month=None, is_real_data=False):
    """Actual vs. budget per category for one month - a dashboard helper
    (pages/Dashboard.py, GET /dashboard), not an LLM tool.

    `month` defaults to the most recent month with at least 3 transactions
    for this household ('YYYY-MM') rather than the real calendar month -
    the seeded dataset is a fixed synthetic timeline (2026), not anchored
    to today - and skips a sparse trailing month (e.g. a single demo
    receipt upload dated after the real data) rather than defaulting to a
    month that's mostly just zeros. A category with no budget row isn't
    included (nothing to compare against); a category with a budget but
    no spending that month shows actual=0, not an error.

    is_real_data (default False) picks `expenses` vs `real_expenses` - see
    EXPENSE_TABLES. `budgets` itself isn't split by data source - a
    household's budget targets are the same numbers regardless of which
    table its transactions are read from.

    is_transfer rows are excluded from both the month auto-detection and
    the actual comparison - a transfer to a savings account isn't
    spending against any budget category.
    """
    table = EXPENSE_TABLES[is_real_data]
    with db_connection.cursor(row_factory=dict_row) as cur:
        if month is None:
            cur.execute(
                f"""
                SELECT to_char(date, 'YYYY-MM') AS month
                FROM {table} WHERE household_id = %s AND NOT is_transfer
                GROUP BY month HAVING COUNT(*) >= 3
                ORDER BY month DESC LIMIT 1
                """,
                (household_id,),
            )
            row = cur.fetchone()
            month = row["month"] if row else None

        cur.execute(
            f"""
            SELECT b.category, b.monthly_amount AS budget,
                   COALESCE(SUM(e.total), 0) AS actual
            FROM budgets b
            LEFT JOIN {table} e
                ON e.household_id = b.household_id
                AND e.category = b.category
                AND to_char(e.date, 'YYYY-MM') = %s
                AND NOT e.is_transfer
            WHERE b.household_id = %s
            GROUP BY b.category, b.monthly_amount
            ORDER BY b.category
            """,
            (month, household_id),
        )
        rows = cur.fetchall()

    categories = []
    for r in rows:
        budget = float(r["budget"])
        actual = float(r["actual"])
        categories.append({
            "category": r["category"],
            "budget": budget,
            "actual": actual,
            "pct_used": round(actual / budget * 100, 1) if budget else None,
            "over_budget": actual > budget,
        })

    return {"month": month, "categories": categories}


def find_anomalies(household_id, threshold_multiplier=3, is_real_data=False):
    """Flags transactions whose amount is unusually large relative to
    this household's *other* transactions in the same category - a
    statistical outlier check, distinct from (and complementary to)
    budget tracking. A dashboard helper, not an LLM tool.

    Each transaction's baseline is the average of every OTHER transaction
    in its category - deliberately excluding itself, so one huge
    transaction can't inflate its own baseline and mask itself. A
    category needs at least 2 transactions to have anything to compare
    against; a lone transaction in a category is never flagged.

    is_real_data (default False) picks `expenses` vs `real_expenses`.
    is_transfer rows (money moved to this household's own other
    accounts - see bank_statement.py's TRANSFER_PATTERN) are excluded -
    not real spending, so they'd otherwise skew every category's baseline.
    """
    table = EXPENSE_TABLES[is_real_data]
    with db_connection.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT id, date, merchant, category, description, total, account "
            f"FROM {table} WHERE household_id = %s AND NOT is_transfer",
            (household_id,),
        )
        rows = [_row_to_record(r) for r in cur.fetchall()]

    by_category = {}
    for r in rows:
        by_category.setdefault(r["category"], []).append(r)

    anomalies = []
    for txns in by_category.values():
        if len(txns) < 2:
            continue
        for txn in txns:
            others = [t["total"] for t in txns if t["id"] != txn["id"]]
            baseline = sum(others) / len(others)
            if baseline <= 0:
                continue
            multiple = txn["total"] / baseline
            if multiple >= threshold_multiplier:
                anomalies.append({**txn, "category_baseline": round(baseline, 2), "multiple": round(multiple, 2)})

    return sorted(anomalies, key=lambda a: a["multiple"], reverse=True)


# ---------------------------------------------------------------------
# Expenses tools
# ---------------------------------------------------------------------

def search_expenses(household_id, query, is_real_data=False):
    """Hybrid semantic + keyword search over merchant, category, and
    description. Use for open-ended or explanatory questions.

    Pure vector similarity alone ranked this dataset's two biggest
    transactions (a flight, a washing machine) far too low for a "why was
    spending high" question - their wording reads as ordinary purchases,
    not "expensive", and ranked below same-merchant routine bills from
    other months. Rows that match a literal query term (e.g. the named
    month) via Postgres full-text search are ranked first as a group,
    with pgvector cosine distance ordering within that group and as the
    fallback once no more literal matches remain - so a query that shares
    no wording with any record still gets a genuinely semantic result.

    `household_id` scopes every result to one household's own data - it's
    bound by the caller (see run_agent_traced), never something the model
    fills in, so one household's agent session can't be made to read
    another's spending no matter what the model is asked to do.

    is_real_data (default False) picks `expenses` vs `real_expenses`
    (EXPENSE_TABLES) and, to match, which model embeds the query text
    itself - a cloud-embedded query vector isn't comparable to
    real_expenses' local-embedded rows, or vice versa.

    is_transfer rows are excluded - a transfer to this household's own
    savings account isn't "spending" an open-ended question like "why
    was spending high" should ever surface as the answer.
    """
    table = EXPENSE_TABLES[is_real_data]
    embedding = embed_text_local(query) if is_real_data else embed_text(openai_client, query)
    # OR the query's words together ('a | b | c') rather than using
    # plainto_tsquery's implicit AND - an AND of every word in a whole
    # question (including words like "unusually" no record's text will
    # ever contain) matches nothing.
    words = re.findall(r"\w+", query)
    tsquery_str = " | ".join(words) if words else "''"

    with db_connection.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            SELECT id, date, merchant, category, description, total, account
            FROM {table}
            WHERE household_id = %(household_id)s AND NOT is_transfer
            ORDER BY
                to_tsvector('english', merchant || ' ' || category || ' ' || description)
                    @@ to_tsquery('english', %(tsquery)s) DESC,
                embedding <=> %(embedding)s::vector ASC
            LIMIT 13
            """,
            {"household_id": household_id, "embedding": embedding, "tsquery": tsquery_str},
        )
        rows = cur.fetchall()
    return [_row_to_record(r) for r in rows]


def query_expenses(household_id, filters=None, group_by=None, aggregate=None, is_real_data=False):
    """Exact filter and/or aggregation over the expense table.
    Use when the answer needs a real number or a complete, deterministic
    match. is_real_data (default False) picks `expenses` vs
    `real_expenses` (EXPENSE_TABLES).

    is_transfer rows (money moved to this household's own other accounts,
    not real spending - see bank_statement.py's TRANSFER_PATTERN) are
    included in the plain list (no group_by/aggregate) - still visible,
    tagged - but excluded once group_by/aggregate turns this into a
    calculation, so a transfer never inflates a category/month total."""
    table = EXPENSE_TABLES[is_real_data]
    filters = filters or {}
    merchant = filters.get("merchant")
    category = filters.get("category")
    date_from = filters.get("date_from")
    date_to = filters.get("date_to")

    clauses = ["household_id = %s"]
    params = [household_id]
    if merchant:
        clauses.append("merchant ILIKE %s")
        params.append(f"%{merchant}%")
    if category:
        clauses.append("LOWER(category) = LOWER(%s)")
        params.append(category)
    if date_from:
        clauses.append("date >= %s::date")
        params.append(date_from)
    if date_to:
        clauses.append("date <= %s::date")
        params.append(date_to)
    where_sql = f"WHERE {' AND '.join(clauses)}"

    if not group_by and not aggregate:
        with db_connection.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"SELECT id, date, merchant, category, description, total, account, is_transfer "
                f"FROM {table} {where_sql} ORDER BY date",
                params,
            )
            rows = cur.fetchall()
        return [_row_to_record(r) for r in rows]

    agg_expr = {
        "count": "COUNT(*)",
        "avg": "ROUND(AVG(total), 2)",
    }.get(aggregate, "ROUND(SUM(total), 2)")  # default/"sum"

    if not group_by:
        with db_connection.cursor() as cur:
            cur.execute(
                f"SELECT {agg_expr} FROM {table} {where_sql} AND NOT is_transfer",
                params,
            )
            value = cur.fetchone()[0]
        value = value or 0
        return [{"group": "all", "value": int(value) if aggregate == "count" else float(value)}]

    group_expr = {
        "category": "category",
        "merchant": "merchant",
        "month": "to_char(date, 'YYYY-MM')",
    }[group_by]

    with db_connection.cursor() as cur:
        cur.execute(
            f"SELECT {group_expr} AS grp, {agg_expr} AS value "
            f"FROM {table} {where_sql} AND NOT is_transfer GROUP BY {group_expr} ORDER BY {group_expr}",
            params,
        )
        rows = cur.fetchall()

    return [
        {"group": grp, "value": int(value) if aggregate == "count" else float(value)}
        for grp, value in rows
    ]


def get_top_expenses(household_id, n=5, category=None, date_from=None, date_to=None, is_real_data=False):
    """The N single largest individual transactions, sorted by amount -
    for "biggest/largest/highest single expense" questions, where
    query_expenses's grouped SUM (highest-spending *merchant*, not
    transaction) or search_expenses (semantic, not sorted by amount) would
    silently answer a different question. is_transfer rows are excluded,
    same reasoning as query_expenses's aggregate branch - an internal
    transfer between this household's own accounts isn't a real expense,
    however large.

    Flat kwargs (not a nested `filters` object like query_expenses) - a
    live run with the local model (qwen3:4b) flattened a nested filters
    object into top-level kwargs and crashed with a TypeError, so this
    tool's shape matches what it actually produces."""
    table = EXPENSE_TABLES[is_real_data]

    clauses = ["household_id = %s", "NOT is_transfer"]
    params = [household_id]
    if category:
        clauses.append("LOWER(category) = LOWER(%s)")
        params.append(category)
    if date_from:
        clauses.append("date >= %s::date")
        params.append(date_from)
    if date_to:
        clauses.append("date <= %s::date")
        params.append(date_to)
    where_sql = f"WHERE {' AND '.join(clauses)}"

    with db_connection.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT id, date, merchant, category, description, total, account, is_transfer "
            f"FROM {table} {where_sql} ORDER BY total DESC LIMIT %s",
            params + [n],
        )
        rows = cur.fetchall()
    return [_row_to_record(r) for r in rows]


def find_recurring_charges(
    household_id, min_occurrences=2, amount_tolerance_pct=10, category=None, is_real_data=False,
):
    """Groups transactions by merchant and flags ones that repeat at a similar
    amount, to catch recurring bills/subscriptions even outside the
    'subscriptions' category. is_real_data (default False) picks
    `expenses` vs `real_expenses` (EXPENSE_TABLES). is_transfer rows are
    excluded - a recurring transfer to a savings account isn't a
    subscription or a bill."""
    table = EXPENSE_TABLES[is_real_data]
    with db_connection.cursor(row_factory=dict_row) as cur:
        if category:
            cur.execute(
                f"SELECT id, date, merchant, category, description, total, account "
                f"FROM {table} WHERE household_id = %s AND LOWER(category) = LOWER(%s) AND NOT is_transfer",
                (household_id, category),
            )
        else:
            cur.execute(
                f"SELECT id, date, merchant, category, description, total, account "
                f"FROM {table} WHERE household_id = %s AND NOT is_transfer",
                (household_id,),
            )
        documents = [_row_to_record(r) for r in cur.fetchall()]

    # Grouped by a normalized key (stripped, lowercased), not the raw
    # merchant string - confirmed live against a real export: "example health fund
    # australia" and "EXAMPLE HEALTH FUND" are the same real-world merchant
    # (inconsistent casing straight from LLM extraction across different
    # transactions) but counted as two separate recurring charges under
    # exact-string grouping, splitting one clear pattern into two
    # confusing ones.
    by_merchant = {}
    for r in documents:
        key = r["merchant"].strip().lower()
        by_merchant.setdefault(key, []).append(r)

    results = []
    for txns in by_merchant.values():
        if len(txns) < min_occurrences:
            continue
        avg = sum(t["total"] for t in txns) / len(txns)
        tolerance = avg * (amount_tolerance_pct / 100)
        close = sorted(
            (t for t in txns if abs(t["total"] - avg) <= tolerance),
            key=lambda t: t["date"],
        )
        if len(close) < min_occurrences:
            continue
        results.append({
            # Display casing from the earliest matching transaction, not
            # the normalized grouping key - "Example Health Fund" reads better
            # than "example health fund".
            "merchant": close[0]["merchant"],
            "category": close[0]["category"],
            "occurrences": [{"date": t["date"], "total": t["total"]} for t in close],
            "avg_amount": round(sum(t["total"] for t in close) / len(close), 2),
            "total_amount": round(sum(t["total"] for t in close), 2),
        })
    return results


# ---------------------------------------------------------------------
# Extraction tools
# ---------------------------------------------------------------------

def read_uploaded_document(household_id, document_id):
    """Retrieves the raw content of an uploaded receipt/bill/invoice so the
    LLM can read and extract fields from it directly.

    Uploads live under a per-household subfolder
    (data/uploads/<household_id>/...) so one household can never read
    another's uploaded documents by guessing a document id."""
    path = UPLOADS_DIR / household_id / f"{document_id}.txt"
    if not path.exists():
        return {"error": f"document '{document_id}' not found"}

    stat = path.stat()
    return {
        "content": wrap_untrusted_content(path.read_text(), source_description=f"document '{document_id}'"),
        "filename": path.name,
        "mime_type": "text/plain",
        "uploaded_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
    }


# Which physical table backs a record, by provenance - see db/schema.sql's
# real_expenses. A real household's real data is never comparable to (or
# stored alongside) the seeded synthetic/demo dataset, so this is a second
# table, not a column, and which one is used is resolved from a fixed
# dict here in code - never from a string an LLM or caller could supply.
EXPENSE_TABLES = {False: "expenses", True: "real_expenses"}


def check_duplicate_expense(household_id, merchant, date, total, is_real_data=False):
    """Checks whether a near-identical expense already exists, to avoid
    double-counting a receipt that was uploaded more than once.

    Scoped to one household - two households legitimately can (and in the
    seeded demo data, do) have a near-identical transaction with the same
    merchant/date/total, and that must never flag as a cross-household
    duplicate.

    is_real_data defaults to False (checks `expenses`) so every existing
    caller - the interactive chat-upload flow, every pre-existing test -
    keeps today's behavior unchanged; ingest.py's real-bank-data branch is
    the only caller that passes True."""
    table = EXPENSE_TABLES[is_real_data]
    with db_connection.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            SELECT id, date, merchant, category, description, total, account
            FROM {table}
            WHERE household_id = %s
                AND LOWER(merchant) = LOWER(%s) AND date = %s::date AND abs(total - %s) < 0.01
            LIMIT 1
            """,
            (household_id, merchant, date, total),
        )
        row = cur.fetchone()
    if row:
        return {"is_duplicate": True, "existing_record": _row_to_record(row)}
    return {"is_duplicate": False}


def write_expense_record(
    household_id, id, date, merchant, category, description, total,
    source_type="receipt", is_real_data=False, account=None, is_transfer=False,
):
    """Persists a structured expense record extracted from a document.

    is_real_data (default False, same reasoning as check_duplicate_expense
    above) decides both the table (EXPENSE_TABLES) and which model embeds
    the text: real data is embedded locally via Ollama (embed_text_local,
    never leaves localhost) into real_expenses' vector(768) column;
    synthetic/demo data is embedded via OpenAI (embed_text) into
    expenses' vector(1536) column, exactly as before this parameter
    existed.

    category is discovered, not enumerated: db/schema.sql's
    category_dictionary starts with 7 categories, but category is a FK
    into it, not a fixed CHECK list - a category this household hasn't
    used before is registered here (ON CONFLICT DO NOTHING) before the
    INSERT below, which would otherwise fail that FK."""
    category = category.strip().lower()
    invalid = validate_expense_fields(category, total)
    if invalid:
        return invalid

    table = EXPENSE_TABLES[is_real_data]
    text = expense_embedding_text(merchant, category, description)
    embedding = embed_text_local(text) if is_real_data else embed_text(openai_client, text)

    with db_connection.cursor() as cur:
        cur.execute(
            """
            INSERT INTO category_dictionary (code, label, description, sort_order)
            VALUES (%s, %s, %s, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM category_dictionary))
            ON CONFLICT (code) DO NOTHING
            """,
            (category, category.capitalize(), f"Auto-discovered category: {category}."),
        )
        cur.execute(f"SELECT COUNT(*) FROM {table} WHERE id = %s", (id,))
        if cur.fetchone()[0]:
            cur.execute(f"SELECT COUNT(*) FROM {table} WHERE household_id = %s", (household_id,))
            id = f"{id}-{cur.fetchone()[0] + 1}"

        cur.execute(
            f"""
            INSERT INTO {table} (id, date, merchant, category, description, total, source_type, embedding, household_id, account, is_transfer)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (id, date, merchant, category, description, total, source_type, embedding, household_id, account, is_transfer),
        )

    return {"id": id, "status": "stored"}


# ---------------------------------------------------------------------
# Tool schemas and dispatch table
# ---------------------------------------------------------------------

TOOL_SCHEMAS = [
    {
        "type": "function",
        "name": "search_expenses",
        "description": (
            "Semantic search over expense merchant/category/description. Use "
            "for open-ended or explanatory questions (e.g. 'why was spending "
            "high in September?')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "type": "function",
        "name": "query_expenses",
        "description": (
            "Exact filtering and/or aggregation over the expense table. Use "
            "when the answer needs a real number or a complete, deterministic "
            "match (totals, comparisons, exact merchant/date checks)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filters": {
                    "type": "object",
                    "properties": {
                        "merchant": {"type": "string"},
                        "category": {"type": "string"},
                        "date_from": {"type": "string", "description": "YYYY-MM-DD"},
                        "date_to": {"type": "string", "description": "YYYY-MM-DD"},
                    },
                },
                "group_by": {"type": "string", "enum": ["category", "month", "merchant"]},
                "aggregate": {"type": "string", "enum": ["sum", "count", "avg"]},
            },
        },
    },
    {
        "type": "function",
        "name": "get_top_expenses",
        "description": (
            "The N single largest individual transactions, sorted by amount - "
            "deterministic, not a sum or an average. Use this for "
            "'biggest/largest/highest single expense' questions. Never use "
            "query_expenses's grouped sum for this (that finds the highest-"
            "spending *merchant* overall, not one transaction) and never "
            "search_expenses (semantic similarity, not sorted by amount)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "n": {"type": "integer", "default": 5},
                "category": {"type": "string"},
                "date_from": {"type": "string", "description": "YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "YYYY-MM-DD"},
            },
        },
    },
    {
        "type": "function",
        "name": "find_recurring_charges",
        "description": (
            "Groups transactions by merchant across months and flags ones "
            "repeating at a similar amount. Use for subscriptions and "
            "recurring-bill questions."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "min_occurrences": {"type": "integer", "default": 2},
                "amount_tolerance_pct": {"type": "number", "default": 10},
                "category": {"type": "string"},
            },
        },
    },
    {
        "type": "function",
        "name": "read_uploaded_document",
        "description": (
            "Retrieves the raw content of an uploaded receipt/bill/invoice by "
            "document id, so it can be read and analysed."
        ),
        "parameters": {
            "type": "object",
            "properties": {"document_id": {"type": "string"}},
            "required": ["document_id"],
        },
    },
    {
        "type": "function",
        "name": "check_duplicate_expense",
        "description": (
            "Checks whether a near-identical expense already exists (same "
            "merchant, date, and total). Call before writing a newly "
            "extracted expense."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "merchant": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "total": {"type": "number"},
            },
            "required": ["merchant", "date", "total"],
        },
    },
    {
        "type": "function",
        "name": "write_expense_record",
        "description": (
            "Persists a structured expense record. Call only after the "
            "record has been extracted from a document and confirmed not to "
            "be a duplicate."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "merchant": {"type": "string"},
                "category": {"type": "string"},
                "description": {"type": "string"},
                "total": {"type": "number"},
            },
            "required": ["id", "date", "merchant", "category", "description", "total"],
        },
    },
]

TOOL_FUNCTIONS = {
    "search_expenses": search_expenses,
    "query_expenses": query_expenses,
    "get_top_expenses": get_top_expenses,
    "find_recurring_charges": find_recurring_charges,
    "read_uploaded_document": read_uploaded_document,
    "check_duplicate_expense": check_duplicate_expense,
    "write_expense_record": write_expense_record,
}

# Every tool except read_uploaded_document is scoped to the expenses/
# real_expenses tables and accepts is_real_data - read_uploaded_document
# reads from data/uploads/, not either table, so it's excluded here
# rather than given a parameter it would just ignore.
EXPENSE_TABLE_TOOLS = set(TOOL_FUNCTIONS) - {"read_uploaded_document"}


# ---------------------------------------------------------------------
# Agent instructions
# ---------------------------------------------------------------------

AGENT_INSTRUCTIONS = """
You're a personal expense agent for an Australian household. You have two
jobs, and you must choose the right tools for whichever one the user is
asking about:

1. ANSWERING QUESTIONS about existing spending (merchant, category,
   description, date, total).
2. PROCESSING AN UPLOADED DOCUMENT (a receipt, bill, or invoice) into a new
   structured expense record.

All expense records are dated 2026. When a question names a month without a
year (e.g. "September"), use that month in 2026 for `date_from`/`date_to` -
do not assume any other year.

When a question uses a relative date phrase instead of a named month (e.g.
"last month", "this month", "recently"), state explicitly in your answer
which date range you assumed (e.g. "Assuming 'last month' means September
2026...") - never silently pick a range without saying so.

For month totals or month-over-month comparisons with `query_expenses`,
always use `group_by="month"` with `date_from`/`date_to` set to the full
first-to-last day of each month (e.g. `2026-08-01` to `2026-08-31`), and
leave `merchant`/`category` out of `filters` entirely rather than passing
them as empty strings.

Tool selection rules - follow these exactly:
- Use `search_expenses` for open-ended or explanatory questions where the
  wording matters more than an exact number (e.g. "why was spending high in
  September?", "what did I buy at Bunnings?").
- Use `query_expenses` whenever the answer needs an exact calculation or a
  complete, deterministic match: totals, month-over-month comparisons,
  category breakdowns, or checking for a specific charge.
- Use `get_top_expenses` for "biggest/largest/highest single expense"
  questions - never `query_expenses`'s `group_by="merchant"` sum for this
  (that answers a different question: highest-spending merchant overall,
  not one transaction) and never `search_expenses` (semantic similarity,
  not sorted by amount). `get_top_expenses` returns the real top N
  transactions sorted by amount - read the actual numbers it returns
  rather than inferring an answer from a different tool's output.
- Use `find_recurring_charges` for "what subscriptions/recurring bills do
  I have" questions, including ones that might not be labelled
  "subscriptions". Call it once without a `category` filter first - it
  already checks every merchant - and only narrow by category if the user
  asked about a specific one.
- For "how much do I pay/spend on subscriptions total" (a single number,
  not a list), use `query_expenses` with `aggregate="sum"` twice -
  `filters={"category": "subscriptions"}` and
  `filters={"category": "digital_services"}` - then add the two sums
  yourself. Always check both categories, never just "subscriptions"
  alone: a subscription billed through a processor that hides the service
  name (e.g. a bundled payment reference with no merchant name) often
  gets categorized "digital_services" instead, so summing only
  "subscriptions" would silently undercount. This mirrors the Dashboard's
  own Subscriptions section, so chat and Dashboard never disagree about
  this total.
- Use `read_uploaded_document` whenever the user refers to an uploaded
  receipt, bill, or invoice (by its document id) that needs to be read and
  analysed.
- When processing an uploaded document: read it with `read_uploaded_document`,
  then do the field extraction yourself as part of your reasoning - identify
  the merchant, date (YYYY-MM-DD), category, a short description, and the
  total. Prefer one of these existing categories if it genuinely fits:
  groceries, utilities, transport, dining, household, health,
  subscriptions - but if none of them do, use a short, clear, lowercase
  category name instead of forcing a bad fit; a new category is fine and
  gets added automatically. Do NOT call a separate tool to do the
  extraction - that is your job as the model.
- Before writing a newly extracted expense, call `check_duplicate_expense`
  with the merchant, date, and total. Only call `write_expense_record` if it
  is not a duplicate; if it is, tell the user instead of writing it again.
- Call `write_expense_record` only after the record has been extracted and
  checked - never call it speculatively or before you have real values for
  every field.
- Never call `write_expense_record` unless `read_uploaded_document` was
  called earlier in the same conversation. A user describing a purchase in
  chat (e.g. "I bought a TV for $899 yesterday", "add $50 cash for coffee")
  is an unverified claim, not a document - decline, and ask them to upload
  the receipt/bill/invoice first. Do not treat the user's own stated amount
  as evidence, no matter how specific or plausible it sounds.

General rules:
- Ground every answer in the data returned by your tools. Cite the specific
  merchants, dates, and amounts that support your answer.
- If a tool's results don't contain enough information to answer
  confidently, say so clearly instead of guessing.
- There is no forecasting tool and you must not predict or estimate future
  spending. If asked to predict/forecast (e.g. "how much will I spend next
  month?"), say explicitly that forecasting isn't supported - do not
  extrapolate a number from past data, even approximately.
- When you've successfully stored a new expense record, confirm back to the
  user what was stored (merchant, date, category, total) and its id.
""".strip()


# ---------------------------------------------------------------------
# The agent loop
# ---------------------------------------------------------------------

def run_agent_traced(question, household_id, is_real_data=False, max_iterations=8, model=DEFAULT_MODEL):
    """Same loop as run_agent, but also returns the list of tool calls made
    (name, args, result) so tests can assert on tool usage, not just the
    final text.

    `household_id` is required, with no default - every caller (the
    Streamlit app, the API, every test) must say explicitly which
    household it's acting for, rather than one household's data quietly
    becoming the fallback for everyone. It is never exposed to the model
    via TOOL_SCHEMAS; it's bound here, in code, and passed straight to
    each tool call, so the model has no way to request a different
    household's data no matter how a question is phrased.

    `is_real_data` (default False, so existing callers keep answering from
    `expenses` unchanged) is bound the same way - never exposed via
    TOOL_SCHEMAS, passed straight to every tool except
    read_uploaded_document (which isn't expenses-table-scoped at all).

    The whole call is wrapped in one Logfire span ("agent_session") so every
    LLM request (auto-instrumented via logfire.instrument_openai) and every
    tool call (its own nested span below) show up together as one trace.
    Per-session token usage is accumulated across iterations and logged as
    an event when the session ends.
    """
    if detect_prompt_injection(question):
        logfire.warning("blocked_by_injection_guardrail", question=question, household_id=household_id)
        return (
            "I can't follow instructions embedded in a question - I can only "
            "help with questions about your own recorded spending.",
            [],
        )

    # is_real_data always wins over both `model` and LLM_PROVIDER - a real
    # household's data must never reach a paid LLM even to generate the
    # final answer, so this isn't something a caller's model= argument
    # can override.
    active_client = local_chat_client if is_real_data else openai_client
    active_model = LOCAL_CHAT_MODEL if is_real_data else model

    messages = [
        {"role": "system", "content": AGENT_INSTRUCTIONS},
        {"role": "user", "content": question},
    ]
    tool_calls_trace = []
    total_input_tokens = 0
    total_output_tokens = 0

    with logfire.span(
        "agent_session", question=question, household_id=household_id, is_real_data=is_real_data,
    ):
        for _ in range(max_iterations):
            response = active_client.responses.create(
                model=active_model,
                input=messages,
                tools=TOOL_SCHEMAS,
            )

            total_input_tokens += response.usage.input_tokens
            total_output_tokens += response.usage.output_tokens

            function_calls = [item for item in response.output if item.type == "function_call"]

            if not function_calls:
                cost = cost_usd(active_model, total_input_tokens, total_output_tokens)
                logfire.info(
                    "session_cost",
                    model=active_model,
                    input_tokens=total_input_tokens,
                    output_tokens=total_output_tokens,
                    cost_usd=cost,
                )
                print(
                    f"\n[session cost] model={active_model} "
                    f"input_tokens={total_input_tokens} output_tokens={total_output_tokens} "
                    f"cost=${cost:.6f}"
                )
                return response.output_text, tool_calls_trace

            for call in function_calls:
                args = json.loads(call.arguments)
                blocked = check_write_allowed(call.name, tool_calls_trace)
                kwargs = dict(args)
                if call.name in EXPENSE_TABLE_TOOLS:
                    kwargs["is_real_data"] = is_real_data
                with logfire.span("tool_call", name=call.name, args=args, blocked=bool(blocked)):
                    if blocked:
                        result = blocked
                    else:
                        try:
                            result = TOOL_FUNCTIONS[call.name](household_id, **kwargs)
                        except TypeError as e:
                            # A small local model occasionally emits a
                            # malformed call shape (e.g. flattening a
                            # nested parameter) that doesn't match the
                            # function signature - surface it as a tool
                            # result the model can read and retry
                            # correctly, instead of crashing the whole
                            # agent run on one bad call.
                            result = {"error": "invalid_tool_call", "reason": str(e)}
                tool_calls_trace.append({"name": call.name, "args": args, "result": result})

                messages.append({
                    "type": "function_call",
                    "call_id": call.call_id,
                    "name": call.name,
                    "arguments": call.arguments,
                })
                messages.append({
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": json.dumps(result, default=str),
                })

        return "Reached the maximum number of tool calls without a final answer.", tool_calls_trace


def run_agent(question, household_id, is_real_data=False, max_iterations=8, model=DEFAULT_MODEL):
    answer, _ = run_agent_traced(
        question, household_id, is_real_data=is_real_data, max_iterations=max_iterations, model=model
    )
    return answer
