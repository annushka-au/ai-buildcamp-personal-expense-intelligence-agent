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
    # not just a list of merchants. Every category - large or small -
    # packs 2-up into a grid: a 4-column table (Merchant/Occurrences/
    # Avg amount/Total) stretched across the full page width is mostly
    # empty padding around a few numbers, confirmed live on a real
    # household's "Home_goods" table (10+ rows, but 3 of its 4 columns
    # are single short numbers) - two side by side uses that width
    # instead of wasting it, and a large category's table still scrolls
    # internally at its own height either way.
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
        # width="content" (not the default "stretch") - a 1-2 row table
        # stretched to fill its half-width column is mostly empty padding,
        # confirmed live (a single-merchant category's table filling the
        # same width as a 10-row one) - shrink to the actual content
        # instead.
        st.dataframe(cat_df, hide_index=True, width="content")

    COLS_PER_ROW = 2
    for i in range(0, len(category_order), COLS_PER_ROW):
        row_cats = category_order[i : i + COLS_PER_ROW]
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
