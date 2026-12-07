"""
Direction 3 (Dashboarding) - a visual, always-available view of the same
spending data the chat agent reasons over. Streamlit auto-adds any file in
pages/ as a second page next to app.py's chat, no routing code needed.

Every number here comes from agent.py's own query_expenses/
find_recurring_charges/get_budget_comparison/find_anomalies - the same
functions the chat agent and api.py's /dashboard both use - so chat,
Streamlit, and React can never disagree about what the data says.
"""

import calendar
import uuid
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from agent import (
    check_duplicate_expense,
    find_anomalies,
    find_recurring_charges,
    get_budget_comparison,
    list_categories,
    list_households,
    query_expenses,
    write_expense_record,
)

# A fixed 8-hue order (never cycled/regenerated per render) so the same
# category is always the same color everywhere on this page. Matches the
# indigo/soft-badge palette from ~/Code/cats-neo4j-demo2's index.css
# (--color-primary/--color-parent/--color-sister/--color-play/--color-food)
# rather than a generic chart palette. A 9th+ distinct category folds into
# "Other" for the pie specifically, rather than reusing/generating a hue.
CATEGORY_HUES = [
    "#4338ca", "#2563eb", "#16a34a", "#d97706",
    "#db2777", "#0d9488", "#7c3aed", "#dc2626",
]
STATUS_CRITICAL = "#b91c1c"


def category_color_map(categories):
    ordered = sorted(categories)[:len(CATEGORY_HUES)]
    return dict(zip(ordered, CATEGORY_HUES))


st.title("📊 Spending Dashboard")

# Same session_state keys as app.py's pickers, so a choice made on either
# page is remembered when you switch between them.
col1, col2 = st.columns([2, 1])
with col1:
    households = list_households()
    selected_household = st.selectbox(
        "Household", households, format_func=lambda h: h["name"], key="household"
    )
    household_id = selected_household["id"]
with col2:
    data_source = st.radio(
        "Data source", ["Demo data", "Real data"], key="data_source", horizontal=True,
    )
    is_real_data = data_source == "Real data"

if is_real_data:
    st.warning("🔴 **REAL DATA** - this household's actual spending, answered locally (never a paid LLM).")
else:
    st.info("🟢 **DEMO DATA** - the seeded synthetic dataset, for testing/presentation.")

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

# Computed once, up front, so every section below that aggregates across
# this household's whole history (not just one selected month) can say
# exactly what period that covers - every chart/table needs this, not
# just the ones with their own month picker.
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

        # Fold anything past the fixed 8-hue ceiling into "Other" for the
        # PIE only (dataviz skill: never cram more series than the token
        # ceiling into one pie - a real household's data had 26 discovered
        # categories, which crammed into one pie as unreadable sub-1%
        # slivers with overlapping labels). The table/search below still
        # shows every category - only the chart folds.
        cat_pie_df = cat_df[["Category", "Total"]].copy()
        if len(cat_pie_df) > len(CATEGORY_HUES):
            head = cat_pie_df.iloc[: len(CATEGORY_HUES) - 1]
            other_total = cat_pie_df.iloc[len(CATEGORY_HUES) - 1 :]["Total"].sum()
            cat_pie_df = pd.concat(
                [head, pd.DataFrame([{"Category": "Other", "Total": other_total}])],
                ignore_index=True,
            )
        cat_pie_color_map = category_color_map([c for c in cat_pie_df["Category"] if c != "Other"])
        cat_pie_color_map["Other"] = "#9a9a9a"  # neutral gray, not a competing categorical hue

        col_chart, col_table = st.columns([1, 1])
        with col_chart:
            # Fixed per-category colors (not Plotly's auto-generated,
            # re-shuffled-per-render default) - a category keeps the same
            # color everywhere on this page, every time.
            fig = px.pie(
                cat_pie_df, names="Category", values="Total",
                color="Category", color_discrete_map=cat_pie_color_map,
            )
            # A legend must always be visible next to the pie, not just
            # implied by slice color - placed below the pie (horizontal)
            # so it doesn't get clipped in this half-width column the way
            # Plotly's default right-side legend would.
            fig.update_layout(
                showlegend=True,
                legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
                margin=dict(l=0, r=0, t=0, b=0),
            )
            st.plotly_chart(fig, use_container_width=True)
        with col_table:
            st.dataframe(
                cat_df.style.format({"Total": "${:.2f}", "% of total": "{:.1f}%"}),
                hide_index=True,
            )

        # Search by category - pick one, see every matching transaction
        # (not scoped to a single month, unlike the section below).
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

with st.expander("Subscriptions", expanded=True):
    st.caption(f"{period_label} - digital subscriptions (streaming, software, AI tools, etc.)")
    # Two categories, not one - "subscriptions" is one of the 7 starting
    # categories, but a subscription billed through a processor that
    # doesn't surface the service name (e.g. "PAYMENT BY AUTHORITY TO CC
    # PAYMENT...") often gets the model's own invented "digital_services"
    # instead (see "Categories are discovered, not enumerated" in
    # README.md) - both belong in this section.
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
        # Fold anything past the fixed 8-hue ceiling into "Other" rather
        # than let Plotly auto-generate an indistinguishable 9th+ color
        # (dataviz skill: never cycle/generate past the token ceiling).
        if len(merchant_df) > len(CATEGORY_HUES):
            head = merchant_df.iloc[: len(CATEGORY_HUES) - 1]
            other_total = merchant_df.iloc[len(CATEGORY_HUES) - 1 :]["Total"].sum()
            merchant_df = pd.concat(
                [head, pd.DataFrame([{"Merchant": "Other", "Total": other_total}])],
                ignore_index=True,
            )

        sub_color_map = category_color_map([m for m in merchant_df["Merchant"] if m != "Other"])
        sub_color_map["Other"] = "#9a9a9a"  # neutral gray, not a competing categorical hue

        col_chart, col_table = st.columns([1, 1])
        with col_chart:
            fig = px.pie(
                merchant_df, names="Merchant", values="Total",
                color="Merchant", color_discrete_map=sub_color_map,
            )
            fig.update_layout(
                showlegend=True,
                legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
                margin=dict(l=0, r=0, t=0, b=0),
            )
            st.plotly_chart(fig, use_container_width=True)
        with col_table:
            sub_df = pd.DataFrame(subscription_rows)[
                ["date", "merchant", "category", "description", "total", "account"]
            ].rename(columns=lambda c: c.capitalize())
            st.dataframe(sub_df, hide_index=True)
        st.download_button(
            "⬇ Export CSV", sub_df.to_csv(index=False), file_name="subscriptions.csv",
            mime="text/csv", key="export_subscriptions",
        )
    else:
        st.info(
            "No subscription charges detected yet - a subscription billed through a "
            "processor that hides the service name (e.g. a bundled PayPal payment) "
            "may not be identifiable as a specific subscription from the bank line alone."
        )

with st.expander("Spend by month", expanded=True):
    st.caption(period_label)
    if by_month:
        df = pd.DataFrame(by_month).set_index("group")
        st.line_chart(df["value"])
    else:
        st.info("No expense records yet.")

budget = get_budget_comparison(household_id, is_real_data=is_real_data)

with st.expander("All transactions for a month", expanded=True):
    available_months = [m["group"] for m in by_month]
    if available_months:
        # Defaults to the same auto-selected month get_budget_comparison
        # below picks, so the two sections agree unless you deliberately
        # look at a different month.
        default_month = budget["month"] if budget["month"] in available_months else available_months[-1]
        selected_month = st.selectbox(
            "Month", sorted(available_months, reverse=True),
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
                    # Same category_color_map as "Spend by category" above -
                    # a category keeps the same color across every chart on
                    # this page, not just within one section.
                    fig = px.pie(
                        month_cat_df, names="Category", values="Total",
                        color="Category", color_discrete_map=category_color_map(month_cat_df["Category"]),
                    )
                    fig.update_layout(
                        showlegend=True,
                        legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
                        margin=dict(l=0, r=0, t=0, b=0),
                    )
                    st.plotly_chart(fig, use_container_width=True)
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

with st.expander(
    f"Budget vs. actual ({budget['month']})" if budget["month"] else "Budget vs. actual", expanded=False,
):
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
            style = f"background-color: #fef2f2; color: {STATUS_CRITICAL}" if row["Over budget"] == "⚠️ Yes" else ""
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

with st.expander("Anomalies", expanded=False):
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

with st.expander("Recurring charges", expanded=True):
    st.caption(f"{period_label} (scans this household's whole history, not just one month)")
    # Much wider than the function's own default (10%) - confirmed live
    # against a real export: gas/electricity bills from the same biller
    # ranged from $95.00 to $450.00 across a year (seasonal usage), so
    # even 50% still split one biller into two "different" groups. 100%
    # correctly merges all of a real household's utility bills under one
    # merchant - the tradeoff is a couple of noisier matches elsewhere
    # (generic payment-reference "merchants" like "CC PAYMENT" clustering
    # by coincidence), which is an acceptable cost for this view.
    recurring = find_recurring_charges(household_id, is_real_data=is_real_data, amount_tolerance_pct=100)
    if recurring:
        by_category_totals = {}
        for r in recurring:
            by_category_totals[r["category"]] = by_category_totals.get(r["category"], 0) + r["total_amount"]
        category_order = sorted(by_category_totals, key=by_category_totals.get, reverse=True)

        st.bar_chart(pd.Series(by_category_totals).reindex(category_order))

        # Grouped by category (highest total first), not one flat table -
        # "which category has recurring charges" is the actual question
        # ("utilities, subscriptions, insurance, health, everything else"),
        # not just a list of merchants.
        for cat in category_order:
            cat_rows = [r for r in recurring if r["category"] == cat]
            cat_total = by_category_totals[cat]
            st.markdown(f"**{cat.capitalize()}** - ${cat_total:,.2f} total")
            cat_df = pd.DataFrame([
                {
                    "Merchant": r["merchant"],
                    "Occurrences": len(r["occurrences"]),
                    "Avg amount": r["avg_amount"],
                    "Total": r["total_amount"],
                }
                for r in cat_rows
            ])
            st.dataframe(cat_df, hide_index=True)

        full_table = pd.DataFrame([
            {
                "Merchant": r["merchant"],
                "Category": r["category"],
                "Occurrences": len(r["occurrences"]),
                "Avg amount": r["avg_amount"],
                "Total": r["total_amount"],
            }
            for r in recurring
        ])
        st.download_button(
            "⬇ Export CSV", full_table.to_csv(index=False), file_name="recurring-charges.csv",
            mime="text/csv", key="export_recurring",
        )
    else:
        st.info("No recurring charges detected yet.")
