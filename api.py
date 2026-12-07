"""
API layer for the planned React frontend (see ARCHITECTURE.md's "UI layer")
- wraps agent.py's logic rather than a client calling it directly, same
split app.py's Streamlit chat never needed since it ran in the same
process as the agent.

Run:
    uv run uvicorn api:app --reload
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from agent import (
    find_anomalies,
    find_recurring_charges,
    get_budget_comparison,
    list_households,
    query_expenses,
    run_agent_traced,
)
from guardrails import is_client_network_allowed

app = FastAPI(title="Personal Expense Intelligence Agent API")

# The React dev server runs on a different origin (Vite's default
# localhost:5173) than this API - a prototype's CORS policy, not a
# production allowlist.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def restrict_to_allowed_network(request: Request, call_next):
    """Network-level access control: only requests from an allowed
    network (ALLOWED_NETWORKS in .env, defaults to localhost only - see
    guardrails.py) reach any route below. This restricts *where* a
    request can come from, not *who* is making it - it's not a
    replacement for the household_id tenant isolation or for real
    authentication, just an additional layer in front of both."""
    client_host = request.client.host if request.client else None
    if not is_client_network_allowed(client_host):
        return JSONResponse(
            status_code=403,
            content={"detail": f"Access denied: {client_host!r} is not in an allowed network"},
        )
    return await call_next(request)


class ChatRequest(BaseModel):
    question: str
    household_id: str
    is_real_data: bool = False


class ChatResponse(BaseModel):
    answer: str
    tool_calls: list


@app.get("/households")
def households():
    """Lets a client (the React frontend's household picker) discover which
    households exist, rather than hardcoding ids. This is multi-tenancy,
    not authentication - anyone calling this API can pick any household_id
    they see here. A real deployment would put real auth in front of this
    endpoint instead of listing every tenant openly."""
    return list_households()


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    answer, tool_calls = run_agent_traced(
        request.question, request.household_id, is_real_data=request.is_real_data,
    )
    return {"answer": answer, "tool_calls": tool_calls}


@app.get("/dashboard")
def dashboard(household_id: str, is_real_data: bool = False):
    """Same calls pages/Dashboard.py's Streamlit page makes, so the React
    dashboard and the Streamlit one can never disagree."""
    return {
        "by_category": query_expenses(household_id, group_by="category", aggregate="sum", is_real_data=is_real_data),
        "by_month": query_expenses(household_id, group_by="month", aggregate="sum", is_real_data=is_real_data),
        "recurring": find_recurring_charges(household_id, is_real_data=is_real_data),
        "budget": get_budget_comparison(household_id, is_real_data=is_real_data),
        "anomalies": find_anomalies(household_id, is_real_data=is_real_data),
    }
