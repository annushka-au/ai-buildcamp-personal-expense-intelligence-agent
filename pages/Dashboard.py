"""
Direction 3 (Dashboarding) - a visual, always-available view of the same
spending data the chat agent reasons over. Streamlit auto-adds any file in
pages/ as a second page next to app.py's chat, no routing code needed.

Every number here comes from agent.py's own query_expenses/
find_recurring_charges/get_budget_comparison/find_anomalies - the same
functions the chat agent and api.py's /dashboard both use - so chat,
Streamlit, and React can never disagree about what the data says.
"""

import pandas as pd
import streamlit as st

from agent import find_anomalies, find_recurring_charges, get_budget_comparison, list_households, query_expenses

st.set_page_config(page_title="Expense Dashboard", page_icon="📊")
st.title("📊 Spending Dashboard")

# Same session_state key as app.py's picker, so a household chosen on
# either page is remembered when you switch between them.
households = list_households()
selected_household = st.selectbox(
    "Household", households, format_func=lambda h: h["name"], key="household"
)
household_id = selected_household["id"]

by_category = query_expenses(household_id, group_by="category", aggregate="sum")
if by_category:
    st.subheader("Spend by category")
    df = pd.DataFrame(by_category).set_index("group")
    st.bar_chart(df["value"])
else:
    st.info("No expense records yet.")

by_month = query_expenses(household_id, group_by="month", aggregate="sum")
if by_month:
    st.subheader("Spend by month")
    df = pd.DataFrame(by_month).set_index("group")
    st.line_chart(df["value"])

budget = get_budget_comparison(household_id)
st.subheader(f"Budget vs. actual ({budget['month']})" if budget["month"] else "Budget vs. actual")
if budget["categories"]:
    table = pd.DataFrame([
        {
            "Category": c["category"],
            "Budget": c["budget"],
            "Actual": c["actual"],
            "% used": c["pct_used"],
            "Over budget": "⚠️ Yes" if c["over_budget"] else "No",
        }
        for c in budget["categories"]
    ])

    def _highlight_over_budget(row):
        color = "background-color: #fde2e2" if row["Over budget"] == "⚠️ Yes" else ""
        return [color] * len(row)

    styled = table.style.apply(_highlight_over_budget, axis=1).format(
        {"Budget": "${:.2f}", "Actual": "${:.2f}", "% used": "{:.1f}%"}
    )
    st.dataframe(styled, hide_index=True)
    st.download_button(
        "⬇ Export CSV", table.to_csv(index=False), file_name="budget-vs-actual.csv",
        mime="text/csv", key="export_budget",
    )
else:
    st.info("No budgets set for this household yet.")

anomalies = find_anomalies(household_id)
st.subheader("Anomalies")
if anomalies:
    st.warning(
        f"{len(anomalies)} transaction(s) are unusually large for their category "
        "(3x+ the household's own typical spend in that category)."
    )
    table = [
        {
            "Date": a["date"],
            "Merchant": a["merchant"],
            "Category": a["category"],
            "Total": a["total"],
            "Typical for category": a["category_baseline"],
            "× typical": a["multiple"],
        }
        for a in anomalies
    ]
    anomalies_df = pd.DataFrame(table)
    st.dataframe(anomalies_df, hide_index=True)
    st.download_button(
        "⬇ Export CSV", anomalies_df.to_csv(index=False), file_name="anomalies.csv",
        mime="text/csv", key="export_anomalies",
    )
else:
    st.info("No anomalies detected - every transaction is in line with this household's own typical spending per category.")

st.subheader("Recurring charges")
recurring = find_recurring_charges(household_id)
if recurring:
    table = [
        {
            "Merchant": r["merchant"],
            "Category": r["category"],
            "Occurrences": len(r["occurrences"]),
            "Avg amount": r["avg_amount"],
            "Total": r["total_amount"],
        }
        for r in recurring
    ]
    recurring_df = pd.DataFrame(table)
    st.dataframe(recurring_df, hide_index=True)
    st.download_button(
        "⬇ Export CSV", recurring_df.to_csv(index=False), file_name="recurring-charges.csv",
        mime="text/csv", key="export_recurring",
    )
else:
    st.info("No recurring charges detected yet.")
