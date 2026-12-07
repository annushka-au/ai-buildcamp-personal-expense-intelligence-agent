"""
Anomalies - transactions unusually large for their category, its own
page rather than a section buried under Overview.
"""

import pandas as pd
import streamlit as st

from agent import find_anomalies, query_expenses

st.title("Anomalies")

household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

by_month = query_expenses(household_id, group_by="month", aggregate="sum", is_real_data=is_real_data)
all_months = sorted(m["group"] for m in by_month)
period_label = f"Period: {all_months[0]} to {all_months[-1]}" if all_months else "No data yet"

st.caption(f"{period_label} (scans this household's whole history, not just one month)")
anomalies = find_anomalies(household_id, is_real_data=is_real_data)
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
