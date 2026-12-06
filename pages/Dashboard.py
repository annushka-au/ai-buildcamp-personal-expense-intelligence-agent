"""
Direction 3 (Dashboarding) - a visual, always-available view of the same
spending data the chat agent reasons over. Streamlit auto-adds any file in
pages/ as a second page next to app.py's chat, no routing code needed.

Every number here comes from agent.py's own query_expenses/
find_recurring_charges - the same tools the chat agent calls - so chat and
dashboard can never disagree about what the data says.
"""

import pandas as pd
import streamlit as st

from agent import find_recurring_charges, list_households, query_expenses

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
    st.dataframe(pd.DataFrame(table), hide_index=True)
else:
    st.info("No recurring charges detected yet.")
