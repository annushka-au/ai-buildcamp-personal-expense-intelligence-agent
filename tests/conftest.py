import pytest

import agent as agent_module
from agent import db_connection
from db.seed_expenses import seed


@pytest.fixture(scope="session", autouse=True)
def ensure_demo_data_seeded():
    """Several tests (test_dashboard_analytics.py, test_judge.py,
    test_multi_household.py) assert against the bundled demo dataset's
    known values (household-1's September spike, both households' same-
    day Netflix charge, ...) rather than synthetic per-test fixtures -
    confirmed live that emptying the demo `expenses` table reproduces
    exactly these failures and no others. Rather than rewrite each test
    to insert its own rows, this guarantees that ambient seed data
    exists before any test runs, regardless of whether `expenses`
    happened to be empty going in. Only calls seed() (which hits OpenAI
    for embeddings) when the table is actually empty - a fast no-op
    otherwise, not a real seed-every-run cost."""
    with db_connection.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM expenses")
        already_seeded = cur.fetchone()[0] > 0
    if not already_seeded:
        seed()


@pytest.fixture(scope="session")
def agent():
    """The expenses agent module - exposes run_agent_traced() for tests
    that need to inspect tool calls, not just the final answer."""
    return agent_module
