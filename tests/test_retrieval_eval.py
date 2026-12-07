"""
Tests evals/retrieval_eval.py's hit_rate/mrr metric functions directly,
with synthetic (relevant, retrieved) pairs - no DB/embeddings involved,
so these are fast and don't depend on the seeded dataset's exact
contents. The live comparison itself (evals/retrieval_eval.py's own
__main__) is documented in README.md's "Retrieval evaluation" section,
not re-asserted here as numeric constants that would need updating every
time the demo dataset changes.
"""

from evals.retrieval_eval import hit_rate, mrr


def test_hit_rate_is_one_when_every_query_has_a_relevant_hit():
    results = [
        (["a"], ["x", "a", "y"]),
        (["b", "c"], ["c", "z"]),
    ]

    assert hit_rate(results) == 1.0


def test_hit_rate_is_zero_when_nothing_matches():
    results = [
        (["a"], ["x", "y", "z"]),
        (["b"], ["p", "q"]),
    ]

    assert hit_rate(results) == 0.0


def test_hit_rate_is_the_fraction_of_queries_with_at_least_one_hit():
    results = [
        (["a"], ["a"]),       # hit
        (["b"], ["x", "y"]),  # miss
    ]

    assert hit_rate(results) == 0.5


def test_mrr_rewards_a_relevant_result_ranked_first():
    results = [(["a"], ["a", "b", "c"])]

    assert mrr(results) == 1.0


def test_mrr_penalizes_a_lower_rank():
    results = [(["a"], ["x", "y", "a"])]  # relevant doc is 3rd

    assert mrr(results) == 1 / 3


def test_mrr_is_zero_when_the_relevant_doc_is_never_retrieved():
    results = [(["a"], ["x", "y", "z"])]

    assert mrr(results) == 0.0


def test_mrr_averages_across_queries():
    results = [
        (["a"], ["a", "x"]),  # rank 1 -> 1.0
        (["b"], ["x", "b"]),  # rank 2 -> 0.5
    ]

    assert mrr(results) == (1.0 + 0.5) / 2
