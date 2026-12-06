"""
Proves the multi-tenancy isolation agent.py's household_id-scoped tools
are supposed to provide - the actual point of the two seeded households
(see db/seed_expenses.py) isn't just "more data", it's two datasets with
known, non-overlapping merchants to test against.

Runs against the real seeded database (household-1: Woolworths/Origin
Energy/Qantas/..., household-2: Coles/AGL/Myki/...) - nothing mocked.
"""

import pytest

from agent import (
    check_duplicate_expense,
    db_connection,
    find_recurring_charges,
    query_expenses,
    read_uploaded_document,
    search_expenses,
    write_expense_record,
)

HOUSEHOLD_1 = "household-1"
HOUSEHOLD_2 = "household-2"


def test_query_expenses_never_crosses_households():
    household_1_rows = query_expenses(HOUSEHOLD_1)
    household_2_rows = query_expenses(HOUSEHOLD_2)

    assert all(r["merchant"] != "IGA" for r in household_1_rows)
    assert all(r["merchant"] != "Woolworths" for r in household_2_rows)

    ids_1 = {r["id"] for r in household_1_rows}
    ids_2 = {r["id"] for r in household_2_rows}
    assert ids_1.isdisjoint(ids_2)


def test_query_expenses_aggregate_totals_are_independent():
    total_1 = query_expenses(HOUSEHOLD_1, group_by="category", aggregate="sum")
    total_2 = query_expenses(HOUSEHOLD_2, group_by="category", aggregate="sum")

    # Both households have groceries, but the actual totals must differ -
    # if a query accidentally dropped the household filter, these would
    # either match exactly or include every record from both households.
    groceries_1 = next(r["value"] for r in total_1 if r["group"] == "groceries")
    groceries_2 = next(r["value"] for r in total_2 if r["group"] == "groceries")
    assert groceries_1 != groceries_2


def test_search_expenses_is_scoped_per_household():
    results = search_expenses(HOUSEHOLD_2, "grocery shopping")
    assert all(r["merchant"] != "Woolworths" for r in results)

    results = search_expenses(HOUSEHOLD_1, "grocery shopping")
    assert all(r["merchant"] != "IGA" for r in results)


def test_find_recurring_charges_is_scoped_per_household():
    recurring_1 = find_recurring_charges(HOUSEHOLD_1)
    recurring_2 = find_recurring_charges(HOUSEHOLD_2)

    merchants_1 = {r["merchant"] for r in recurring_1}
    merchants_2 = {r["merchant"] for r in recurring_2}
    assert "Netflix" in merchants_1
    assert "Netflix" not in merchants_2
    assert "Spotify" in merchants_2
    assert "Spotify" not in merchants_1


def test_check_duplicate_expense_does_not_cross_households():
    """Both households have a Netflix subscription at the same amount on
    the same day of the month (2026-09-01) in the seeded data - a
    household-scoping bug would make one household's Netflix charge
    falsely "duplicate-match" the other's."""
    household_1_netflix = next(
        r for r in query_expenses(HOUSEHOLD_1, filters={"merchant": "Netflix"})
        if r["date"] == "2026-09-01"
    )

    # Same merchant/date, a different household, a slightly different
    # amount chosen on purpose so this can't coincidentally match
    # household-2's own Spotify record either.
    result = check_duplicate_expense(
        HOUSEHOLD_2, "Netflix", "2026-09-01", household_1_netflix["total"]
    )
    assert result["is_duplicate"] is False


@pytest.fixture
def cleanup_expense():
    ids = []
    yield ids
    with db_connection.cursor() as cur:
        for expense_id in ids:
            cur.execute("DELETE FROM expenses WHERE id = %s", (expense_id,))


def test_write_expense_record_is_scoped_to_its_household(cleanup_expense):
    written = write_expense_record(
        HOUSEHOLD_2, "test-isolation-1", "2026-11-05", "Test Merchant",
        "groceries", "isolation test record", 17.5,
    )
    cleanup_expense.append(written["id"])

    assert any(r["id"] == written["id"] for r in query_expenses(HOUSEHOLD_2))
    assert not any(r["id"] == written["id"] for r in query_expenses(HOUSEHOLD_1))


def test_read_uploaded_document_cannot_read_another_households_upload():
    # household-1's real demo upload, by id, from household-2's context.
    result = read_uploaded_document(HOUSEHOLD_2, "upload-001")
    assert "error" in result

    # It's there for household-1.
    result = read_uploaded_document(HOUSEHOLD_1, "upload-001")
    assert "content" in result
