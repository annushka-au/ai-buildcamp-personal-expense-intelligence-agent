"""
One-off seed: loads the project's synthetic data/expenses.json into the
Postgres `expenses` table, computing each record's embedding so
search_expenses (now pgvector-backed) can find it immediately.

Safe to re-run: ON CONFLICT (id) DO NOTHING, so it never duplicates rows
if some records were already seeded or written live by the agent.

Usage:
    uv run python db/seed_expenses.py
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

import psycopg
from openai import OpenAI
from pgvector.psycopg import register_vector

from embeddings import embed_texts, expense_embedding_text

BASE_DIR = Path(__file__).resolve().parent.parent
EXPENSES_PATH = BASE_DIR / "data" / "expenses.json"
DATABASE_URL = os.environ["DATABASE_URL"]


def seed():
    with open(EXPENSES_PATH) as f:
        records = json.load(f)

    openai_client = OpenAI()
    texts = [
        expense_embedding_text(r["merchant"], r["category"], r["description"])
        for r in records
    ]
    embeddings = embed_texts(openai_client, texts)

    with psycopg.connect(DATABASE_URL) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            for record, embedding in zip(records, embeddings):
                cur.execute(
                    """
                    INSERT INTO expenses
                        (id, date, merchant, category, description, total, source_type, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, 'receipt', %s)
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
                    ),
                )
        conn.commit()

    print(f"Seeded {len(records)} records into expenses.")


if __name__ == "__main__":
    seed()
