"""
Tests evals/build_from_feedback.py's build_dataset() - the pure
transform from raw Logfire "user_feedback" rows to a judge-ready
dataset. Synthetic rows, no Logfire/network dependency, so these don't
depend on what's actually been logged. fetch_feedback_events() itself
(the live Logfire query) is exercised manually - see "Monitoring" in
README.md - not re-asserted here as it would require network access
and a real LOGFIRE_READ_TOKEN to run in CI.
"""

from evals.build_from_feedback import build_dataset


def _row(question, feedback, is_real_data=False, trace_id="t1", tool_calls=None):
    return {
        "trace_id": trace_id,
        "start_timestamp": "2026-12-07T00:00:00Z",
        "attributes": {
            "question": question,
            "answer": f"answer to: {question}",
            "feedback": feedback,
            "is_real_data": is_real_data,
            "household_id": "household-1",
            "tool_calls": tool_calls if tool_calls is not None else [],
        },
    }


def test_real_household_rows_are_never_included():
    rows = [_row("real question", feedback=-1, is_real_data=True)]

    dataset = build_dataset(rows)

    assert dataset == []


def test_demo_rows_are_included_with_the_expected_shape():
    rows = [_row("why was it high", feedback=-1)]

    dataset = build_dataset(rows)

    assert len(dataset) == 1
    row = dataset[0]
    assert row["question"] == "why was it high"
    assert row["output"] == "answer to: why was it high"
    assert row["type"] == "negative_feedback"
    assert row["category"] == "from_logs"
    assert row["tool_calls"] == []


def test_positive_feedback_is_labeled_distinctly_from_negative():
    rows = [_row("q1", feedback=1)]

    dataset = build_dataset(rows)

    assert dataset[0]["type"] == "positive_feedback"


def test_same_question_downvoted_twice_keeps_only_the_first_seen():
    rows = [
        _row("same question", feedback=-1, trace_id="newer"),
        _row("same question", feedback=-1, trace_id="older"),
    ]

    dataset = build_dataset(rows)

    assert len(dataset) == 1
    assert dataset[0]["trace_id"] == "newer"  # rows arrive newest-first from the query's ORDER BY


def test_tool_calls_stored_as_a_json_string_are_parsed_back_into_a_list():
    import json

    rows = [_row("q", feedback=-1, tool_calls=None)]
    rows[0]["attributes"]["tool_calls"] = json.dumps([{"name": "query_expenses", "args": {}, "result": []}])

    dataset = build_dataset(rows)

    assert dataset[0]["tool_calls"] == [{"name": "query_expenses", "args": {}, "result": []}]
