"""
Tests get_budget_comparison and find_anomalies against the real seeded
database (nothing mocked) - both are dashboard helpers in agent.py, not
LLM tools. household-1's September spike (the Qantas flight, the Bunnings
washing machine - the same two transactions cited throughout this
project's RAG examples) is exactly what both functions should flag;
household-2's seeded data is deliberately calmer and should flag nothing.
"""

from agent import find_anomalies, get_budget_comparison


def test_budget_comparison_picks_the_spike_month_not_a_sparse_trailing_one():
    result = get_budget_comparison("household-1")

    # August/September both have real data; October has only a single demo
    # upload-receipt transaction - the sparse-month skip must pick
    # September, not October.
    assert result["month"] == "2026-09"


def test_budget_comparison_flags_the_known_overspend_categories():
    result = get_budget_comparison("household-1")
    by_category = {c["category"]: c for c in result["categories"]}

    # household and transport are over budget because of the Bunnings
    # washing machine and the Qantas flight, respectively.
    assert by_category["household"]["over_budget"] is True
    assert by_category["household"]["actual"] == 797.0
    assert by_category["transport"]["over_budget"] is True
    assert by_category["transport"]["actual"] == 456.4

    # utilities stayed under budget that month.
    assert by_category["utilities"]["over_budget"] is False


def test_budget_comparison_handles_a_household_with_no_budgets():
    result = get_budget_comparison("no-such-household")

    assert result["categories"] == []


def test_find_anomalies_flags_the_known_outlier_transactions():
    anomalies = find_anomalies("household-1")
    flagged_merchants = {a["merchant"] for a in anomalies}

    assert "Qantas" in flagged_merchants
    assert "Bunnings Warehouse" in flagged_merchants

    qantas = next(a for a in anomalies if a["merchant"] == "Qantas")
    assert qantas["total"] == 389.0
    assert qantas["multiple"] >= 3


def test_find_anomalies_does_not_flag_household_2_at_default_threshold():
    """household-2's seeded data is deliberately calmer - no transaction
    is a 3x+ outlier within its own category."""
    assert find_anomalies("household-2") == []


def test_find_anomalies_respects_a_custom_threshold():
    # A low enough threshold should flag at least the two known outliers;
    # a too-high one should flag nothing.
    assert len(find_anomalies("household-1", threshold_multiplier=2)) >= 2
    assert find_anomalies("household-1", threshold_multiplier=100) == []
