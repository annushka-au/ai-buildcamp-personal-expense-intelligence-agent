"""
Subscriptions - digital subscriptions (streaming, software, AI tools,
etc.), its own page rather than a section buried under Overview.
"""

import pandas as pd
import plotly.express as px
import streamlit as st

from agent import query_expenses
from dashboard_style import render_pie

st.title("Subscriptions")

household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

by_month = query_expenses(household_id, group_by="month", aggregate="sum", is_real_data=is_real_data)
all_months = sorted(m["group"] for m in by_month)
period_label = f"Period: {all_months[0]} to {all_months[-1]}" if all_months else "No data yet"

st.caption(f"{period_label} - digital subscriptions (streaming, software, AI tools, etc.)")
# Two categories, not one - "subscriptions" is one of the starting
# categories, but a subscription billed through a processor that doesn't
# surface the service name (e.g. "PAYMENT BY AUTHORITY TO CC PAYMENT...")
# often gets the model's own invented "digital_services" instead (see
# "Categories are discovered, not enumerated" in README.md) - both
# belong here.
subscription_rows = []
for cat in ("subscriptions", "digital_services"):
    subscription_rows += query_expenses(household_id, filters={"category": cat}, is_real_data=is_real_data)
subscription_rows.sort(key=lambda r: r["date"])

if subscription_rows:
    sub_total = sum(r["total"] for r in subscription_rows if not r["is_transfer"])
    st.caption(f"{len(subscription_rows)} transaction(s), ${sub_total:,.2f} total")

    by_merchant = {}
    for r in subscription_rows:
        if not r["is_transfer"]:
            by_merchant[r["merchant"]] = by_merchant.get(r["merchant"], 0) + r["total"]
    merchant_df = pd.DataFrame(
        sorted(by_merchant.items(), key=lambda kv: kv[1], reverse=True),
        columns=["Merchant", "Total"],
    )

    col_chart, col_table = st.columns([1, 1])
    with col_chart:
        render_pie(st, px, merchant_df, "Merchant", "Total")
    with col_table:
        sub_df = pd.DataFrame(subscription_rows)[
            ["date", "merchant", "category", "description", "total", "account"]
        ].rename(columns=lambda c: c.capitalize())
        st.dataframe(sub_df, hide_index=True)
    st.download_button(
        "⬇ Export CSV", sub_df.to_csv(index=False), file_name="subscriptions.csv",
        mime="text/csv", key="export_subscriptions",
    )

    by_sub_month = {}
    for r in subscription_rows:
        if not r["is_transfer"]:
            month = r["date"][:7]
            by_sub_month[month] = by_sub_month.get(month, 0) + r["total"]
    st.subheader("Subscriptions by month")
    month_series = pd.Series(by_sub_month).sort_index()
    st.bar_chart(month_series)
else:
    st.info(
        "No subscription charges detected yet - a subscription billed through a "
        "processor that hides the service name (e.g. a bundled PayPal payment) "
        "may not be identifiable as a specific subscription from the bank line alone."
    )
