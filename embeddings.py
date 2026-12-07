"""
Shared embedding helpers for the Postgres/pgvector-backed semantic search.

Both the one-off seed script (db/seed_expenses.py) and the live
write_expense_record/search_expenses tools in agent.py need to embed the
exact same text shape, or newly written records would end up in a
different embedding space than the seeded ones.

Two embedding spaces exist, for two different tables (see db/schema.sql's
real_expenses) - they are never comparable to each other and never stored
in the same column:
- cloud (OpenAI text-embedding-3-small, 1536 dims) - synthetic/demo data,
  stored in `expenses`.
- local (Ollama nomic-embed-text, 768 dims) - a real household's real
  data, stored in `real_expenses`; this call never leaves localhost.
"""

import os

import httpx

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LOCAL_EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "nomic-embed-text")
LOCAL_EMBEDDING_DIMENSIONS = 768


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


def embed_text_local(text):
    """Local equivalent of embed_text() - Ollama's native /api/embed
    (not the OpenAI-compatible /v1 endpoint - kept consistent with
    ingest.py's chat call, which hits the same native API for the same
    reason: fewer compatibility surprises than the OpenAI-shim layer)."""
    response = httpx.post(
        f"{OLLAMA_BASE_URL}/api/embed",
        json={"model": LOCAL_EMBEDDING_MODEL, "input": text},
        timeout=60,
    )
    response.raise_for_status()
    return response.json()["embeddings"][0]
