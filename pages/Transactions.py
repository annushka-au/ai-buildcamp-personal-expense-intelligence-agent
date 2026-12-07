"""
All transactions for a month - its own page rather than a section buried
under Overview.
"""

import calendar

import pandas as pd
import plotly.express as px
import streamlit as st

from agent import get_budget_comparison, query_expenses
from dashboard_style import render_pie

st.title("Transactions")

household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

by_month = query_expenses(household_id, group_by="month", aggregate="sum", is_real_data=is_real_data)
available_months = [m["group"] for m in by_month]

if available_months:
    budget = get_budget_comparison(household_id, is_real_data=is_real_data)
    # Defaults to the same auto-selected month get_budget_comparison
    # picks, so this page and Budget agree unless you deliberately look
    # at a different month.
    default_month = budget["month"] if budget["month"] in available_months else available_months[-1]
    selected_month = st.selectbox(
        "Select Month", sorted(available_months, reverse=True),
        index=sorted(available_months, reverse=True).index(default_month),
        key="transactions_month",
    )
    year, month_num = (int(p) for p in selected_month.split("-"))
    last_day = calendar.monthrange(year, month_num)[1]
    month_transactions = query_expenses(
        household_id,
        filters={"date_from": f"{selected_month}-01", "date_to": f"{selected_month}-{last_day:02d}"},
        is_real_data=is_real_data,
    )
    month_total = sum(t["total"] for t in month_transactions if not t["is_transfer"])
    transfer_total = sum(t["total"] for t in month_transactions if t["is_transfer"])
    caption = f"Period: {selected_month} - {len(month_transactions)} transaction(s), ${month_total:,.2f} total"
    if transfer_total:
        caption += f" (+ ${transfer_total:,.2f} in internal transfers, excluded)"
    st.caption(caption)
    if month_transactions:
        merchant_options = ["All merchants"] + sorted({t["merchant"] for t in month_transactions})
        selected_merchant = st.selectbox("Filter by merchant", merchant_options, key="transactions_merchant_filter")
        if selected_merchant != "All merchants":
            month_transactions = [t for t in month_transactions if t["merchant"] == selected_merchant]

        month_by_category = {}
        for t in month_transactions:
            if not t["is_transfer"]:
                month_by_category[t["category"]] = month_by_category.get(t["category"], 0) + t["total"]

        if month_by_category:
            month_cat_df = pd.DataFrame(
                sorted(month_by_category.items(), key=lambda kv: kv[1], reverse=True),
                columns=["Category", "Total"],
            )
            col_chart, col_table = st.columns([1, 1])
            with col_chart:
                render_pie(st, px, month_cat_df, "Category", "Total")
            with col_table:
                transactions_df = pd.DataFrame(month_transactions)[
                    ["date", "merchant", "category", "description", "total", "account", "is_transfer"]
                ].rename(columns=lambda c: c.capitalize())
                st.dataframe(transactions_df, hide_index=True)
        else:
            transactions_df = pd.DataFrame(month_transactions)[
                ["date", "merchant", "category", "description", "total", "account", "is_transfer"]
            ].rename(columns=lambda c: c.capitalize())
            st.dataframe(transactions_df, hide_index=True)

        st.download_button(
            "⬇ Export CSV", transactions_df.to_csv(index=False),
            file_name=f"transactions-{selected_month}.csv", mime="text/csv", key="export_transactions",
        )
    else:
        st.info(f"No transactions found for {selected_month}.")
else:
    st.info("No expense records yet.")
