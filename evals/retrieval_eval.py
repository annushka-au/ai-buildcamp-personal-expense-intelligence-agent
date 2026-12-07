"""
Retrieval evaluation for search_expenses - compares three search
strategies (pure pgvector, pure Postgres full-text, and the hybrid this
project actually ships) against a hand-labeled query set, using the
standard Hit Rate@5 / MRR@5 metrics.

Runs against household-1's seeded demo data (data/expenses.json, 25
records) - fixed, reproducible, and already the ground truth
`agent.py`'s own search_expenses docstring cites informally ("pure
vector similarity alone ranked this dataset's two biggest transactions
... far too low"). This script turns that into a measured comparison,
not just a comment.

Usage:
    uv run python evals/retrieval_eval.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import db_connection, embed_text, openai_client

HOUSEHOLD_ID = "household-1"
TOP_K = 13  # matches agent.py's search_expenses production LIMIT

# Ground truth: query -> every expense id that should count as a correct
# result. Mixes two kinds of queries on purpose:
# - literal-overlap queries ("water bill") a keyword search can win on
#   outright, used as a sanity check that the hybrid doesn't regress them.
# - semantic-only queries that share no wording with the target record's
#   text ("a big one-off purchase, not a routine bill" -> a washing
#   machine bought at Bunnings) - these are where pure full-text search
#   returns nothing at all, and where vector/hybrid has to carry the
#   whole answer.
QUERIES = [
    {"query": "water bill", "relevant": ["exp-003", "exp-015"]},
    {"query": "electricity bill", "relevant": ["exp-002", "exp-014"]},
    {"query": "Netflix subscription", "relevant": ["exp-011", "exp-024"]},
    {"query": "prescription refill", "relevant": ["exp-010"]},
    {"query": "GP consultation", "relevant": ["exp-023"]},
    {"query": "groceries before visitors arrived", "relevant": ["exp-013"]},
    {"query": "dinner with friends", "relevant": ["exp-007", "exp-020"]},
    {"query": "why was spending unusually high in September", "relevant": ["exp-017", "exp-021"]},
    {"query": "a big one-off purchase, not a routine bill", "relevant": ["exp-021", "exp-017"]},
    {"query": "money spent getting to and from the airport", "relevant": ["exp-018"]},
    {"query": "furniture bought for the home office", "relevant": ["exp-022"]},
    {"query": "a flight booked to visit family", "relevant": ["exp-017"]},
    # Genuinely zero lexical overlap with its target record's text ("...
    # Replacement washing machine bought in September after the old one
    # broke") - every content word here is a paraphrase, not a match.
    # This is the case pure full-text search cannot answer at all.
    {"query": "an appliance that died and had to be swapped out", "relevant": ["exp-021"]},
]


def _tsquery(query):
    import re
    words = re.findall(r"\w+", query)
    return " | ".join(words) if words else "''"


def search_vector_only(query_embedding, limit):
    with db_connection.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM expenses
            WHERE household_id = %s AND NOT is_transfer
            ORDER BY embedding <=> %s::vector ASC
            LIMIT %s
            """,
            (HOUSEHOLD_ID, query_embedding, limit),
        )
        return [row[0] for row in cur.fetchall()]


def search_fulltext_only(tsquery_str, limit):
    with db_connection.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM expenses
            WHERE household_id = %s AND NOT is_transfer
                AND to_tsvector('english', merchant || ' ' || category || ' ' || description)
                    @@ to_tsquery('english', %s)
            ORDER BY ts_rank(
                to_tsvector('english', merchant || ' ' || category || ' ' || description),
                to_tsquery('english', %s)
            ) DESC
            LIMIT %s
            """,
            (HOUSEHOLD_ID, tsquery_str, tsquery_str, limit),
        )
        return [row[0] for row in cur.fetchall()]


def search_hybrid(tsquery_str, query_embedding, limit):
    """Exact copy of agent.py's search_expenses query - full-text matches
    ranked first as a group, pgvector distance as the tiebreaker and the
    fallback once no more literal matches remain."""
    with db_connection.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM expenses
            WHERE household_id = %s AND NOT is_transfer
            ORDER BY
                to_tsvector('english', merchant || ' ' || category || ' ' || description)
                    @@ to_tsquery('english', %s) DESC,
                embedding <=> %s::vector ASC
            LIMIT %s
            """,
            (HOUSEHOLD_ID, tsquery_str, query_embedding, limit),
        )
        return [row[0] for row in cur.fetchall()]


def hit_rate(results_per_query):
    hits = sum(1 for relevant, retrieved in results_per_query if set(relevant) & set(retrieved))
    return hits / len(results_per_query)


def mrr(results_per_query):
    total = 0.0
    for relevant, retrieved in results_per_query:
        for rank, doc_id in enumerate(retrieved, start=1):
            if doc_id in relevant:
                total += 1 / rank
                break
    return total / len(results_per_query)


def evaluate():
    strategies = {"vector_only": [], "fulltext_only": [], "hybrid": []}
    zero_overlap_query = "an appliance that died and had to be swapped out"

    for case in QUERIES:
        query, relevant = case["query"], case["relevant"]
        embedding = embed_text(openai_client, query)
        tsquery_str = _tsquery(query)

        strategies["vector_only"].append((relevant, search_vector_only(embedding, TOP_K)))
        strategies["fulltext_only"].append((relevant, search_fulltext_only(tsquery_str, TOP_K)))
        strategies["hybrid"].append((relevant, search_hybrid(tsquery_str, embedding, TOP_K)))

        if query == zero_overlap_query:
            fulltext_hit = strategies["fulltext_only"][-1][1]
            print(
                f'Zero-lexical-overlap check ("{query}"): '
                f"fulltext_only returned {fulltext_hit or 'NOTHING'} "
                f"- pure keyword search cannot answer this at all.\n"
            )

    print(f"Retrieval evaluation - {len(QUERIES)} queries, top-{TOP_K}, household-1 demo data\n")
    print(f"{'Strategy':<15} {'Hit Rate@' + str(TOP_K):<12} {'MRR@' + str(TOP_K):<8}")
    for name, results in strategies.items():
        print(f"{name:<15} {hit_rate(results):<12.3f} {mrr(results):<8.3f}")

    return strategies


if __name__ == "__main__":
    evaluate()
