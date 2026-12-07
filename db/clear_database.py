"""
Wipes both expense-data branches completely - `expenses` (synthetic/demo)
and `real_expenses` (a real household's real data) - plus `staged_files`
(the ingestion audit trail, which has foreign keys into both, so it must
be cleared alongside them). Does NOT touch `households` or `budgets` -
those are configuration, not expense records.

This is destructive and affects every household, not just one - there's
no household_id scoping here on purpose, since "clear the database" means
all of it. clear_database() requires confirm=True so it can never run by
just being imported; the CLI entry point below requires --yes for the
same reason.

Clearing `expenses` also wipes the seeded demo dataset most of this
project's test suite depends on (test_agent.py, test_judge.py,
test_dashboard_analytics.py, test_multi_household.py, ...) - re-run
`uv run python db/seed_expenses.py` afterward before running tests again.

Usage:
    uv run python db/clear_database.py --yes
"""

import os

from dotenv import load_dotenv

load_dotenv(override=True)

import psycopg

TABLES = ["staged_files", "expenses", "real_expenses"]


def clear_database(confirm=False):
    """Deletes every row from staged_files, expenses, and real_expenses.
    Raises ValueError unless confirm=True is passed explicitly - this
    function is destructive and global (every household), so it must
    never run as a side effect of an import or a default argument."""
    if not confirm:
        raise ValueError("clear_database() requires confirm=True - this deletes everything.")

    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        with conn.cursor() as cur:
            # One statement, not three - lets Postgres resolve the FK
            # between staged_files and expenses/real_expenses itself,
            # rather than needing CASCADE or a specific delete order.
            cur.execute(f"TRUNCATE TABLE {', '.join(TABLES)}")


if __name__ == "__main__":
    import sys

    if "--yes" not in sys.argv:
        sys.exit(
            "This deletes ALL rows from staged_files, expenses, and real_expenses "
            "(every household, both branches). Re-run with --yes to confirm."
        )
    clear_database(confirm=True)
    print("Cleared: " + ", ".join(TABLES))
