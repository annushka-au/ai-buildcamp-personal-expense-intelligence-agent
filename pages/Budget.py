"""
Budget vs. actual - its own page rather than a section buried under
Overview.
"""

import pandas as pd
import streamlit as st

from agent import get_budget_comparison
from dashboard_style import STATUS_CRITICAL

st.title("Budget vs. actual")

household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

budget = get_budget_comparison(household_id, is_real_data=is_real_data)

st.caption(f"Period: {budget['month']}" if budget["month"] else "No data yet")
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
        style = f"background-color: rgba(226,87,76,0.18); color: {STATUS_CRITICAL}" if row["Over budget"] == "⚠️ Yes" else ""
        return [style] * len(row)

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
