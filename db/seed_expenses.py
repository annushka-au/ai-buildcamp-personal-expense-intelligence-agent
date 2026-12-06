"""
One-off seed: loads two synthetic datasets - data/expenses.json
("household-1") and data/expenses_household_2.json ("household-2") - into
the Postgres `expenses` table, computing each record's embedding so
search_expenses (pgvector-backed) can find it immediately. Two separate
households, not one bigger one, so the multi-tenancy isolation (see
agent.py's household_id-scoped tools) has something real to prove against.

Safe to re-run: ON CONFLICT (id) DO NOTHING, so it never duplicates rows
if some records were already seeded or written live by the agent.

Usage:
    uv run python db/seed_expenses.py
"""

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

import psycopg
from openai import OpenAI
from pgvector.psycopg import register_vector

BASE_DIR = Path(__file__).resolve().parent.parent
# embeddings.py lives at the project root, not under db/ - running this
# script as `python db/seed_expenses.py` puts db/ (not the root) on
# sys.path by default, so the plain `from embeddings import ...` below
# would otherwise fail with ModuleNotFoundError.
sys.path.insert(0, str(BASE_DIR))

from embeddings import embed_texts, expense_embedding_text
DATASETS = {
    "household-1": BASE_DIR / "data" / "expenses.json",
    "household-2": BASE_DIR / "data" / "expenses_household_2.json",
}
DATABASE_URL = os.environ["DATABASE_URL"]


def seed():
    openai_client = OpenAI()

    with psycopg.connect(DATABASE_URL) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            total_seeded = 0
            for household_id, path in DATASETS.items():
                with open(path) as f:
                    records = json.load(f)

                texts = [
                    expense_embedding_text(r["merchant"], r["category"], r["description"])
                    for r in records
                ]
                embeddings = embed_texts(openai_client, texts)

                for record, embedding in zip(records, embeddings):
                    cur.execute(
                        """
                        INSERT INTO expenses
                            (id, date, merchant, category, description, total, source_type, embedding, household_id)
                        VALUES (%s, %s, %s, %s, %s, %s, 'receipt', %s, %s)
                        ON CONFLICT (id) DO NOTHING
                        """,
                        (
                            record["id"],
                            record["date"],
                            record["merchant"],
                            record["category"],
                            record["description"],
                            record["total"],
                            embedding,
                            household_id,
                        ),
                    )
                print(f"Seeded {len(records)} records into expenses for {household_id}.")
                total_seeded += len(records)
        conn.commit()

    print(f"Done - {total_seeded} records total across {len(DATASETS)} households.")


if __name__ == "__main__":
    seed()
