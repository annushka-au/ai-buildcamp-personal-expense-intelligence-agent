"""
Overview - the landing dashboard page: headline KPIs, spend by category,
and the spend-by-month trend. The other report sections (Subscriptions,
Recurring, Budget, Anomalies, Transactions) are each their own page now,
not expanders stacked under one giant Dashboard page - see app.py's nav.

Every number here comes from agent.py's own query_expenses - the same
function the chat agent and api.py's /dashboard both use - so chat,
Streamlit, and React can never disagree about what the data says.
"""

import uuid
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from agent import check_duplicate_expense, list_categories, query_expenses, write_expense_record
from dashboard_style import render_pie

st.title("Overview")

# Household/data-source are picked once in app.py's shared sidebar, not
# duplicated on this page - read the same session_state keys it writes.
household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

with st.expander("➕ Add transaction manually", expanded=False):
    st.caption("For a transaction with no bank line or receipt to ingest - e.g. cash.")
    known_categories = list_categories()
    category_options = [c["code"] for c in known_categories] + ["Other (new category)"]

    manual_date = st.date_input("Date", value=date.today(), key="manual_date")
    manual_merchant = st.text_input("Merchant", key="manual_merchant")
    manual_category_choice = st.selectbox("Category", category_options, key="manual_category_choice")
    manual_category = (
        st.text_input("New category name", key="manual_category_new")
        if manual_category_choice == "Other (new category)"
        else manual_category_choice
    )
    manual_description = st.text_input("Description", key="manual_description")
    manual_total = st.number_input("Amount", min_value=0.0, step=0.01, format="%.2f", key="manual_total")
    manual_account = st.text_input("Account/card (optional)", key="manual_account")
    manual_is_transfer = st.checkbox("This is an internal transfer, not real spending", key="manual_is_transfer")

    force_insert = st.session_state.get("manual_force_insert", False)
    if st.button("Add transaction", key="manual_submit"):
        if not manual_merchant.strip() or not manual_category.strip() or manual_total <= 0:
            st.error("Merchant, category, and a positive amount are all required.")
        else:
            duplicate = None
            if not force_insert:
                dup_check = check_duplicate_expense(
                    household_id, manual_merchant, manual_date.isoformat(), manual_total, is_real_data=is_real_data,
                )
                if dup_check["is_duplicate"]:
                    duplicate = dup_check["existing_record"]
            if duplicate:
                st.session_state["manual_force_insert"] = True
                st.warning(
                    f"A near-identical transaction already exists: {duplicate['date']} - "
                    f"{duplicate['merchant']} - ${duplicate['total']:.2f}. "
                    "Click 'Add transaction' again to insert anyway."
                )
            else:
                st.session_state["manual_force_insert"] = False
                result = write_expense_record(
                    household_id, str(uuid.uuid4()), manual_date.isoformat(), manual_merchant,
                    manual_category, manual_description, manual_total,
                    source_type="manual", is_real_data=is_real_data,
                    account=manual_account or None, is_transfer=manual_is_transfer,
                )
                if result.get("status") == "stored":
                    st.success(f"Added: {manual_date} - {manual_merchant} - ${manual_total:.2f}")
                    st.rerun()
                else:
                    st.error(result.get("reason", "Could not add this transaction."))

@st.fragment(run_every="10s")
def render_dashboard(household_id, is_real_data):
    """Re-runs on its own every 10s, independent of the rest of the page
    (the manual-entry form above keeps whatever the user is mid-typing) -
    so the KPIs/charts/tables reflect new data (e.g. the ingestion watcher
    writing real_expenses rows in the background) without anyone having
    to hit browser refresh. st.fragment(run_every=...) is the native
    Streamlit mechanism for this, not a hand-rolled polling loop."""
    by_month = query_expenses(household_id, group_by="month", aggregate="sum", is_real_data=is_real_data)
    all_months = sorted(m["group"] for m in by_month)
    period_label = f"Period: {all_months[0]} to {all_months[-1]}" if all_months else "No data yet"
    by_category = query_expenses(household_id, group_by="category", aggregate="sum", is_real_data=is_real_data)

    # KPI row - the handful of headline numbers a reader wants before
    # drilling into any one chart (dataviz skill: "a handful of headline
    # numbers -> a KPI row of stat tiles", not buried in a table).
    if by_month:
        total_count = query_expenses(household_id, aggregate="count", is_real_data=is_real_data)[0]["value"]
        total_spend = sum(m["value"] for m in by_month)
        this_month = max(all_months)
        this_month_spend = next((m["value"] for m in by_month if m["group"] == this_month), 0)
        top_category = max(by_category, key=lambda c: c["value"])["group"] if by_category else "-"

        kpi1, kpi2, kpi3, kpi4 = st.columns(4)
        kpi1.metric("Total spend", f"${total_spend:,.2f}")
        kpi2.metric(f"This month ({this_month})", f"${this_month_spend:,.2f}")
        kpi3.metric("Transactions", f"{total_count:,}")
        kpi4.metric("Top category", top_category.capitalize())

    with st.expander("Spend by category", expanded=True):
        st.caption(period_label)
        if by_category:
            cat_df = pd.DataFrame(by_category).rename(columns={"group": "Category", "value": "Total"})
            cat_df = cat_df.sort_values("Total", ascending=False)
            cat_df["% of total"] = (cat_df["Total"] / cat_df["Total"].sum() * 100).round(1)

            col_chart, col_table = st.columns([1, 1])
            with col_chart:
                render_pie(st, px, cat_df, "Category", "Total")
            with col_table:
                st.dataframe(
                    cat_df.style.format({"Total": "${:.2f}", "% of total": "{:.1f}%"}),
                    hide_index=True,
                )

            # Search by category - pick one, see every matching transaction
            # (not scoped to a single month).
            category_options = ["All categories"] + list(cat_df["Category"])
            selected_category = st.selectbox("Search by category", category_options, key="category_search")
            if selected_category != "All categories":
                category_transactions = query_expenses(
                    household_id, filters={"category": selected_category}, is_real_data=is_real_data,
                )
                st.caption(f"{len(category_transactions)} transaction(s) in '{selected_category}'")
                if category_transactions:
                    cat_txn_df = pd.DataFrame(category_transactions)[
                        ["date", "merchant", "description", "total", "account", "is_transfer"]
                    ].rename(columns=lambda c: c.capitalize())
                    st.dataframe(cat_txn_df, hide_index=True)
                    st.download_button(
                        "⬇ Export CSV", cat_txn_df.to_csv(index=False),
                        file_name=f"transactions-{selected_category}.csv", mime="text/csv",
                        key="export_category_search",
                    )
        else:
            st.info("No expense records yet.")

    with st.expander("Spend by month", expanded=True):
        st.caption(period_label)
        if by_month:
            df = pd.DataFrame(by_month).set_index("group")
            st.line_chart(df["value"])
        else:
            st.info("No expense records yet.")


render_dashboard(household_id, is_real_data)
