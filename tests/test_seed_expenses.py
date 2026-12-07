"""
Tests db/seed_expenses.py's reset_and_seed() - the "Reset demo data"
button on pages/Ingestion.py - against the real database. Destructive by
design (wipes both seeded demo households' expenses/budgets before
reseeding), so these tests end by leaving the demo data correctly
reseeded, same as the function itself guarantees.
"""

import uuid

from agent import db_connection
from db.seed_expenses import DATASETS, reset_and_seed

HOUSEHOLD_1 = "household-1"


def test_reset_and_seed_restores_the_exact_known_counts():
    reset_and_seed()

    with db_connection.cursor() as cur:
        cur.execute("SELECT household_id, COUNT(*) FROM expenses GROUP BY household_id")
        counts = dict(cur.fetchall())

    assert counts["household-1"] == 25
    assert counts["household-2"] == 15


def test_reset_and_seed_is_stable_across_repeated_calls():
    reset_and_seed()
    reset_and_seed()  # a second click of the button shouldn't double anything

    with db_connection.cursor() as cur:
        cur.execute("SELECT household_id, COUNT(*) FROM expenses GROUP BY household_id")
        counts = dict(cur.fetchall())

    assert counts["household-1"] == 25
    assert counts["household-2"] == 15


def test_reset_and_seed_never_touches_real_expenses():
    with db_connection.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM real_expenses")
        before = cur.fetchone()[0]

    reset_and_seed()

    with db_connection.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM real_expenses")
        after = cur.fetchone()[0]

    assert before == after


def test_reset_and_seed_unlinks_rather_than_blocks_on_a_referencing_staged_file():
    # staged_files.expense_id has no ON DELETE behavior - without the
    # UPDATE ... SET expense_id = NULL step, deleting a referenced
    # expenses row would raise a foreign-key violation instead of
    # completing the reset.
    file_name = f"test-seed-reset-{uuid.uuid4().hex[:8]}.csv"
    with db_connection.cursor() as cur:
        cur.execute("SELECT id FROM expenses WHERE household_id = %s LIMIT 1", (HOUSEHOLD_1,))
        existing_expense_id = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO staged_files
                (household_id, file_name, source_type, status, result, destination_table, expense_id)
            VALUES (%s, %s, 'bank_statement', 'processed', 'success', 'expenses', %s)
            """,
            (HOUSEHOLD_1, file_name, existing_expense_id),
        )

    try:
        reset_and_seed()  # must not raise a ForeignKeyViolation

        with db_connection.cursor() as cur:
            cur.execute("SELECT expense_id FROM staged_files WHERE file_name = %s", (file_name,))
            assert cur.fetchone()[0] is None  # un-linked, not left dangling
    finally:
        with db_connection.cursor() as cur:
            cur.execute("DELETE FROM staged_files WHERE file_name = %s", (file_name,))


def test_datasets_covers_exactly_the_two_seeded_households():
    assert set(DATASETS.keys()) == {"household-1", "household-2"}
