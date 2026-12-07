# Run from the project root: uv run python evals/build_from_feedback.py
#
# Closes the loop from "a real user downvoted this answer" (the 👍/👎
# buttons on views/chat.py's Ask AI page, logged as "user_feedback" events
# in Logfire - see "Monitoring" in README.md) to "this is now an eval
# scenario, judged" - without hand-writing anything. Queries Logfire
# directly (needs LOGFIRE_READ_TOKEN, a *read*-capability key - distinct
# from LOGFIRE_TOKEN's write-only one; see README.md's "Monitoring bonus"
# section for how to create one), builds a dataset in the same shape
# evals/judge.py already reads, and runs the judge on it.
#
# Privacy: real-household rows (is_real_data=True) are always excluded
# from the dataset this writes - that file is git-tracked, and this
# project's hard rule is that real financial data never lands in a
# tracked file, even indirectly via a feedback log.

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()

from logfire.query_client import LogfireQueryClient

from evals.judge import run_all as judge_run_all


def fetch_feedback_events(min_timestamp=None, feedback=None):
    """Queries Logfire for user_feedback log events (logged by
    views/chat.py's render_feedback()). feedback=-1 narrows to downvotes
    only - the actually useful signal for surfacing real failures;
    feedback=None returns both up- and down-votes."""
    token = os.environ["LOGFIRE_READ_TOKEN"]
    client = LogfireQueryClient(read_token=token)
    if min_timestamp is None:
        min_timestamp = datetime.now(timezone.utc) - timedelta(days=30)

    where_feedback = f"AND attributes->>'feedback' = '{feedback}'" if feedback is not None else ""
    result = client.query_json_rows(
        sql=f"""
        SELECT trace_id, start_timestamp, attributes
        FROM records
        WHERE message = 'user_feedback' {where_feedback}
        ORDER BY start_timestamp DESC
        """,
        min_timestamp=min_timestamp,
    )
    return result["rows"]


def build_dataset(rows):
    """Converts raw Logfire feedback rows into the same shape
    evals/run_scenarios.py's results.json already uses (question, output,
    tool_calls) - so evals/judge.py's existing judge runs on them
    unmodified. Real-household rows are dropped, not just flagged - see
    the privacy note in this file's module docstring. Same question
    downvoted more than once keeps only the most recent occurrence."""
    dataset = []
    seen_questions = set()
    skipped_real = 0

    for row in rows:
        attrs = row["attributes"]
        if attrs.get("is_real_data"):
            skipped_real += 1
            continue

        question = attrs["question"]
        if question in seen_questions:
            continue
        seen_questions.add(question)

        tool_calls = attrs.get("tool_calls") or "[]"
        if isinstance(tool_calls, str):
            tool_calls = json.loads(tool_calls)

        dataset.append({
            "question": question,
            "category": "from_logs",
            "type": "negative_feedback" if attrs.get("feedback") == -1 else "positive_feedback",
            "output": attrs["answer"],
            "tool_calls": tool_calls,
            "trace_id": row["trace_id"],
            "logged_at": str(row["start_timestamp"]),
        })

    if skipped_real:
        print(f"Skipped {skipped_real} real-household feedback event(s) - never written to a tracked file.")

    return dataset


def main(
    output_path="evals/results_from_feedback.json",
    judged_output_path="evals/results_from_feedback_judged.json",
    feedback=-1,
    run_judge=True,
):
    rows = fetch_feedback_events(feedback=feedback)
    dataset = build_dataset(rows)

    with open(output_path, "w") as f:
        json.dump(dataset, f, indent=2, default=str)
    print(f"Pulled {len(rows)} feedback event(s) -> {len(dataset)} unique scenario(s) -> {output_path}")

    if not dataset:
        print("Nothing to judge - no demo-data feedback events found in the lookback window.")
        return dataset

    if run_judge:
        judge_run_all(results_path=output_path, output_path=judged_output_path)

    return dataset


if __name__ == "__main__":
    main()
