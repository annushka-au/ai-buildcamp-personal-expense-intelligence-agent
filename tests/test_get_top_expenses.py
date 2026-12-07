"""
Tests get_top_expenses (agent.py) against the real seeded database -
added for "what's my single biggest expense" questions after a live
chat run showed the model guessing wrong (summing by merchant, or citing
a recurring-charge frequency) with no deterministic tool to answer this
class of question correctly. household-1's seeded data has a known,
fixed top-5 by total: Bunnings $648.00, Qantas $389.00, Coles $156.80,
Kmart $149.00, Origin Energy $122.50 (September bill).
"""

import os
import uuid

import pytest

from agent import db_connection, get_top_expenses, write_expense_record

HOUSEHOLD_1 = "household-1"
HOUSEHOLD_2 = "household-2"


@pytest.fixture
def cleanup_real_expense():
    ids = []
    yield ids
    if ids:
        with db_connection.cursor() as cur:
            cur.execute("DELETE FROM real_expenses WHERE id = ANY(%s)", (ids,))


def test_returns_top_n_sorted_by_total_descending():
    result = get_top_expenses(HOUSEHOLD_1, n=3)

    assert [r["merchant"] for r in result] == ["Bunnings Warehouse", "Qantas", "Coles"]
    assert [r["total"] for r in result] == [648.0, 389.0, 156.8]


def test_default_n_is_5():
    result = get_top_expenses(HOUSEHOLD_1)

    assert len(result) == 5


def test_respects_a_custom_n():
    result = get_top_expenses(HOUSEHOLD_1, n=1)

    assert len(result) == 1
    assert result[0]["merchant"] == "Bunnings Warehouse"


def test_filters_by_category():
    result = get_top_expenses(HOUSEHOLD_1, n=10, category="groceries")

    assert all(r["category"] == "groceries" for r in result)
    assert result[0]["merchant"] == "Coles"  # the biggest grocery run, $156.80


def test_filters_by_date_range():
    # August only - excludes September's bigger Bunnings/Qantas totals.
    result = get_top_expenses(HOUSEHOLD_1, n=3, date_from="2026-08-01", date_to="2026-08-31")

    assert all(r["date"] <= "2026-08-31" for r in result)
    assert "Bunnings Warehouse" not in [r["merchant"] for r in result]


def test_household_isolation():
    household_1_top = get_top_expenses(HOUSEHOLD_1, n=1)
    household_2_top = get_top_expenses(HOUSEHOLD_2, n=1)

    # Different seeded datasets - household-2 never has a $648 Bunnings row.
    assert household_1_top[0]["merchant"] != household_2_top[0]["merchant"] or (
        household_1_top[0]["total"] != household_2_top[0]["total"]
    )


@pytest.mark.skipif(
    os.environ.get("CI") == "true",
    reason="needs a local Ollama server (embed_text_local) - not available on the CI runner",
)
def test_is_real_data_routes_to_the_real_expenses_table_not_demo(cleanup_real_expense):
    # A huge real_expenses row (bigger than anything in the demo data)
    # must only ever show up with is_real_data=True - proves the two
    # tables are actually independent, not just a flag on one.
    expense_id = f"test-top-real-{uuid.uuid4().hex[:8]}"
    cleanup_real_expense.append(expense_id)
    write_expense_record(
        HOUSEHOLD_1, expense_id, "2026-11-01", "Test Big Real Merchant",
        "household", "a one-off large real expense for this test", 999999.0,
        is_real_data=True,
    )

    demo_top = get_top_expenses(HOUSEHOLD_1, n=1, is_real_data=False)
    real_top = get_top_expenses(HOUSEHOLD_1, n=1, is_real_data=True)

    assert demo_top[0]["merchant"] == "Bunnings Warehouse"  # unaffected by the real write
    assert real_top[0]["merchant"] == "Test Big Real Merchant"
    assert real_top[0]["total"] == 999999.0
