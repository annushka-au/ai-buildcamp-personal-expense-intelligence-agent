"""
API layer for the planned React frontend (see ARCHITECTURE.md's "UI layer")
- wraps agent.py's logic rather than a client calling it directly, same
split app.py's Streamlit chat never needed since it ran in the same
process as the agent.

Run:
    uv run uvicorn api:app --reload
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from agent import find_recurring_charges, list_households, query_expenses, run_agent_traced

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


class ChatRequest(BaseModel):
    question: str
    household_id: str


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
    answer, tool_calls = run_agent_traced(request.question, request.household_id)
    return {"answer": answer, "tool_calls": tool_calls}


@app.get("/dashboard")
def dashboard(household_id: str):
    """Same three calls pages/Dashboard.py's Streamlit page makes, so the
    React dashboard and the Streamlit one can never disagree."""
    return {
        "by_category": query_expenses(household_id, group_by="category", aggregate="sum"),
        "by_month": query_expenses(household_id, group_by="month", aggregate="sum"),
        "recurring": find_recurring_charges(household_id),
    }
