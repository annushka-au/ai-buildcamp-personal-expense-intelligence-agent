"""
Recurring charges - transactions grouped by merchant across months and
flagged for repeating at a similar amount, across every category (not
just subscriptions - catches utilities, insurance, etc. too). Its own
page rather than a section buried under Overview.
"""

import pandas as pd
import streamlit as st

from agent import find_recurring_charges, query_expenses

st.title("Recurring charges")

household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

by_month = query_expenses(household_id, group_by="month", aggregate="sum", is_real_data=is_real_data)
all_months = sorted(m["group"] for m in by_month)
period_label = f"Period: {all_months[0]} to {all_months[-1]}" if all_months else "No data yet"

st.caption(f"{period_label} (scans this household's whole history, not just one month)")
# Much wider than the function's own default (10%) - confirmed live
# against a real export: gas/electricity bills from the same biller
# ranged from $95.00 to $450.00 across a year (seasonal usage), so even
# 50% still split one biller into two "different" groups. 100% correctly
# merges all of a real household's utility bills under one merchant -
# the tradeoff is a couple of noisier matches elsewhere (generic
# payment-reference "merchants" like "CC PAYMENT" clustering by
# coincidence), which is an acceptable cost for this view.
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
    # not just a list of merchants. Size/form adapts to each category's
    # own row count rather than a fixed layout: a category with many
    # recurring merchants (groceries, dining, ...) gets the full row
    # width to itself; small categories (1-6 merchants - most of them,
    # in practice) pack 3-up into a compact grid instead of each eating
    # a full-width row for a couple of lines.
    LARGE_CATEGORY_ROWS = 7
    rows_by_category = {cat: [r for r in recurring if r["category"] == cat] for cat in category_order}

    def _category_table(cat):
        cat_rows = rows_by_category[cat]
        st.markdown(f"**{cat.capitalize()}** - ${by_category_totals[cat]:,.2f}")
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

    large_cats = [c for c in category_order if len(rows_by_category[c]) > LARGE_CATEGORY_ROWS]
    small_cats = [c for c in category_order if len(rows_by_category[c]) <= LARGE_CATEGORY_ROWS]

    for cat in large_cats:
        _category_table(cat)

    COLS_PER_ROW = 3
    for i in range(0, len(small_cats), COLS_PER_ROW):
        row_cats = small_cats[i : i + COLS_PER_ROW]
        for col, cat in zip(st.columns(COLS_PER_ROW), row_cats):
            with col:
                _category_table(cat)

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
