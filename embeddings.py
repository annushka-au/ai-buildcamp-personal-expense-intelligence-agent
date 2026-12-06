"""
Shared embedding helpers for the Postgres/pgvector-backed semantic search.

Both the one-off seed script (db/seed_expenses.py) and the live
write_expense_record/search_expenses tools in agent.py need to embed the
exact same text shape, or newly written records would end up in a
different embedding space than the seeded ones.
"""

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536


def expense_embedding_text(merchant, category, description):
    """Same three fields minsearch indexed (merchant, category,
    description), concatenated into one string for the embeddings API."""
    return f"{merchant} {category} {description}"


def embed_text(openai_client, text):
    response = openai_client.embeddings.create(model=EMBEDDING_MODEL, input=text)
    return response.data[0].embedding


def embed_texts(openai_client, texts):
    """Batch form - one API call for many records (used by the seed script)."""
    response = openai_client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [d.embedding for d in response.data]
