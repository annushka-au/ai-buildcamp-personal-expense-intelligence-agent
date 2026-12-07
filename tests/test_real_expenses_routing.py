"""
Proves is_real_data correctly isolates every read-path dashboard/agent
function to real_expenses, not just the write path (test_ingest.py
already covers write_expense_record/check_duplicate_expense).

Runs against the real database (nothing mocked at the DB layer) -
embed_text_local is monkeypatched purely for determinism/no live-Ollama
dependency in the normal test run, same reasoning as test_ingest.py's
equivalent test.
"""

import uuid

import pytest

import agent
from agent import (
    db_connection,
    find_anomalies,
    find_recurring_charges,
    get_budget_comparison,
    query_expenses,
    search_expenses,
    write_expense_record,
)

HOUSEHOLD = "household-1"


def _write_real_rows(merchant, amounts):
    ids = []
    for i, total in enumerate(amounts):
        expense_id = f"test-real-{uuid.uuid4().hex[:8]}"
        write_expense_record(
            HOUSEHOLD, expense_id, f"2026-09-0{i + 1}", merchant, "household",
            "routing test row", total, source_type="bank_statement", is_real_data=True,
        )
        ids.append(expense_id)
    return ids


@pytest.fixture
def real_expense_rows(monkeypatch):
    """Four closely-clustered amounts under one merchant, written into
    real_expenses only (never expenses) - close enough together that
    find_recurring_charges' tolerance check finds them as a group."""
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.1] * 768)

    merchant = f"RealRoutingTest {uuid.uuid4().hex[:8]}"
    ids = _write_real_rows(merchant, [12.0, 12.5, 13.0, 12.8])

    yield merchant, ids

    with db_connection.cursor() as cur:
        for expense_id in ids:
            cur.execute("DELETE FROM real_expenses WHERE id = %s", (expense_id,))


@pytest.fixture
def real_expense_rows_with_outlier(monkeypatch):
    """One huge outlier among otherwise-normal amounts, for
    find_anomalies/get_budget_comparison - deliberately NOT clustered
    (the opposite of real_expense_rows above), since an outlier needs
    other same-category transactions to look large *relative to*."""
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.1] * 768)

    merchant = f"RealRoutingTest {uuid.uuid4().hex[:8]}"
    ids = _write_real_rows(merchant, [500.0, 12.0, 12.5, 13.0])

    yield merchant, ids

    with db_connection.cursor() as cur:
        for expense_id in ids:
            cur.execute("DELETE FROM real_expenses WHERE id = %s", (expense_id,))


def test_query_expenses_is_real_data_only_sees_real_expenses(real_expense_rows):
    merchant, _ = real_expense_rows

    real_result = query_expenses(HOUSEHOLD, filters={"merchant": merchant}, is_real_data=True)
    demo_result = query_expenses(HOUSEHOLD, filters={"merchant": merchant}, is_real_data=False)

    assert len(real_result) == 4
    assert demo_result == []


def test_find_recurring_charges_is_real_data_only_sees_real_expenses(real_expense_rows):
    merchant, _ = real_expense_rows

    real_recurring = find_recurring_charges(HOUSEHOLD, is_real_data=True)
    demo_recurring = find_recurring_charges(HOUSEHOLD, is_real_data=False)

    assert any(r["merchant"] == merchant for r in real_recurring)
    assert not any(r["merchant"] == merchant for r in demo_recurring)


def test_find_anomalies_is_real_data_only_sees_real_expenses(real_expense_rows_with_outlier):
    merchant, _ = real_expense_rows_with_outlier

    real_anomalies = find_anomalies(HOUSEHOLD, is_real_data=True)
    demo_anomalies = find_anomalies(HOUSEHOLD, is_real_data=False)

    assert any(a["merchant"] == merchant for a in real_anomalies)
    assert not any(a["merchant"] == merchant for a in demo_anomalies)


def test_get_budget_comparison_is_real_data_reads_real_expenses_actuals(real_expense_rows_with_outlier):
    merchant, _ = real_expense_rows_with_outlier

    real_budget = get_budget_comparison(HOUSEHOLD, month="2026-09", is_real_data=True)
    demo_budget = get_budget_comparison(HOUSEHOLD, month="2026-09", is_real_data=False)

    real_household_cat = next(c for c in real_budget["categories"] if c["category"] == "household")
    demo_household_cat = next(c for c in demo_budget["categories"] if c["category"] == "household")

    # The 4 real-only rows sum to 537.5 - must show up in the real-data
    # comparison's "household" actual, but not inflate the demo one.
    assert real_household_cat["actual"] >= 537.5
    assert real_household_cat["actual"] != demo_household_cat["actual"]


def test_search_expenses_is_real_data_only_sees_real_expenses(real_expense_rows):
    merchant, _ = real_expense_rows

    real_results = search_expenses(HOUSEHOLD, merchant, is_real_data=True)
    demo_results = search_expenses(HOUSEHOLD, merchant, is_real_data=False)

    assert any(r["merchant"] == merchant for r in real_results)
    assert not any(r["merchant"] == merchant for r in demo_results)
