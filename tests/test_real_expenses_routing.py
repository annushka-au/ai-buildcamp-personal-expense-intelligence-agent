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
from unittest.mock import MagicMock

import pytest

import agent
from agent import (
    db_connection,
    find_anomalies,
    find_recurring_charges,
    get_budget_comparison,
    query_expenses,
    run_agent_traced,
    search_expenses,
    write_expense_record,
)

HOUSEHOLD = "household-1"


def _mock_llm_client(answer_text):
    """A fake OpenAI client whose .responses.create() returns immediately
    with a final answer and no function calls - just enough for
    run_agent_traced's loop to exit on the first iteration without a real
    network call, so this test can prove *which* client got called
    without depending on a real LLM (cloud or local) actually running."""
    client = MagicMock()
    response = MagicMock()
    response.usage.input_tokens = 1
    response.usage.output_tokens = 1
    response.output = []
    response.output_text = answer_text
    client.responses.create.return_value = response
    return client


def test_is_real_data_routes_chat_reasoning_to_local_client_never_cloud(monkeypatch):
    """The chat/reasoning step (not just embeddings) must stay local for
    is_real_data=True, regardless of LLM_PROVIDER - this is what actually
    generates the final answer from search_expenses/query_expenses'
    results, which can contain a real household's real merchant
    names/amounts."""
    mock_local = _mock_llm_client("local answer")
    mock_cloud = _mock_llm_client("cloud answer")
    monkeypatch.setattr(agent, "local_chat_client", mock_local)
    monkeypatch.setattr(agent, "openai_client", mock_cloud)

    real_answer, _ = run_agent_traced("any question", HOUSEHOLD, is_real_data=True)

    assert real_answer == "local answer"
    mock_local.responses.create.assert_called_once()
    mock_cloud.responses.create.assert_not_called()

    demo_answer, _ = run_agent_traced("any question", HOUSEHOLD, is_real_data=False)

    assert demo_answer == "cloud answer"
    mock_cloud.responses.create.assert_called_once()
    mock_local.responses.create.assert_called_once()  # still just the one call from above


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


def test_is_transfer_is_visible_in_the_ledger_but_excluded_from_calculations(monkeypatch):
    """Confirmed live against a real export: three internal-transfer rows
    (to a term deposit and two other own accounts) totalled $12,000 and
    inflated one month's reported "spend" ~40x before this was caught.
    is_transfer rows must still show up in query_expenses' plain list
    (the ledger - tagged, not hidden) but never in any aggregate."""
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.1] * 768)

    normal_id = f"test-normal-{uuid.uuid4().hex[:8]}"
    transfer_id = f"test-transfer-{uuid.uuid4().hex[:8]}"
    merchant = f"TransferTest {uuid.uuid4().hex[:8]}"
    write_expense_record(
        HOUSEHOLD, normal_id, "2026-09-01", merchant, "household",
        "a real purchase", 50.0, source_type="bank_statement", is_real_data=True,
    )
    write_expense_record(
        HOUSEHOLD, transfer_id, "2026-09-02", merchant, "transfer",
        "WITHDRAWAL ONLINE TFR Fixed Optio", 250000.0,
        source_type="bank_statement", is_real_data=True, is_transfer=True,
    )

    try:
        ledger = query_expenses(HOUSEHOLD, filters={"merchant": merchant}, is_real_data=True)
        assert len(ledger) == 2
        by_id = {r["id"]: r for r in ledger}
        assert by_id[normal_id]["is_transfer"] is False
        assert by_id[transfer_id]["is_transfer"] is True

        by_category = query_expenses(
            HOUSEHOLD, filters={"merchant": merchant}, group_by="category",
            aggregate="sum", is_real_data=True,
        )
        total = sum(g["value"] for g in by_category)
        assert total == 50.0  # the $250,000 transfer must not be in here

        budget = get_budget_comparison(HOUSEHOLD, month="2026-09", is_real_data=True)
        household_cat = next(c for c in budget["categories"] if c["category"] == "household")
        assert household_cat["actual"] < 250000  # transfer excluded from the budget total too

        recurring = find_recurring_charges(HOUSEHOLD, is_real_data=True)
        assert not any(r["merchant"] == merchant for r in recurring)  # only 1 non-transfer txn anyway
    finally:
        with db_connection.cursor() as cur:
            cur.execute("DELETE FROM real_expenses WHERE id IN (%s, %s)", (normal_id, transfer_id))


def test_find_recurring_charges_merges_inconsistent_merchant_casing(monkeypatch):
    """Confirmed live against a real export: "example health fund" and "EXAMPLE HEALTH FUND
    AUSTRALIA" are the same real-world merchant (inconsistent casing from
    LLM extraction across different transactions) but were counted as
    two separate recurring charges under exact-string grouping - one
    clear pattern split into two confusing ones."""
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.1] * 768)

    # A unique suffix, not a fixed real-looking name - this household's
    # real_expenses may already contain real transactions for a genuine
    # merchant like "example health fund", which would otherwise collide with
    # this test's own count.
    base_name = f"CasingTest {uuid.uuid4().hex[:8]}"
    ids = []
    for i, (merchant, amount) in enumerate([
        (base_name.lower(), 100.0), (base_name.upper(), 101.0), (base_name.title(), 99.5),
    ]):
        expense_id = f"test-casing-{uuid.uuid4().hex[:8]}"
        ids.append(expense_id)
        write_expense_record(
            HOUSEHOLD, expense_id, f"2026-09-0{i + 1}", merchant, "health",
            "insurance premium", amount, source_type="bank_statement", is_real_data=True,
        )

    try:
        recurring = find_recurring_charges(HOUSEHOLD, is_real_data=True)
        matches = [r for r in recurring if r["merchant"].strip().lower() == base_name.lower()]
        assert len(matches) == 1
        assert len(matches[0]["occurrences"]) == 3
    finally:
        with db_connection.cursor() as cur:
            cur.execute("DELETE FROM real_expenses WHERE id = ANY(%s)", (ids,))
