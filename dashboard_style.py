"""
Shared color tokens/helpers for every Dashboard-family page (Overview,
Subscriptions, Recurring, Budget, Anomalies, Transactions) - imported by
each so a category keeps the same color everywhere, not just within one
page. A fixed 8-hue order (never cycled/regenerated per render) matching
the "Household HQ" dark palette's amber accent family. A 9th+ distinct
category folds into "Other" for a pie specifically, rather than
reusing/generating a hue.
"""

import pandas as pd

CATEGORY_HUES = [
    "#4338ca", "#2563eb", "#16a34a", "#d97706",
    "#db2777", "#0d9488", "#7c3aed", "#dc2626",
]
STATUS_CRITICAL = "#c0392b"  # legible on white
OTHER_GRAY = "#9a9a9a"  # neutral - never a competing categorical hue


def category_color_map(categories):
    ordered = sorted(categories)[:len(CATEGORY_HUES)]
    return dict(zip(ordered, CATEGORY_HUES))


def fold_to_other(df, label_col, value_col):
    """Folds anything past the fixed 8-hue ceiling into one "Other" row -
    for a PIE chart only (dataviz skill: never cram more series than the
    token ceiling into one pie). Returns (folded_df, color_map) with
    "Other" forced to OTHER_GRAY."""
    df = df[[label_col, value_col]].copy()
    if len(df) > len(CATEGORY_HUES):
        head = df.iloc[: len(CATEGORY_HUES) - 1]
        other_total = df.iloc[len(CATEGORY_HUES) - 1 :][value_col].sum()
        df = pd.concat(
            [head, pd.DataFrame([{label_col: "Other", value_col: other_total}])],
            ignore_index=True,
        )
    color_map = category_color_map([c for c in df[label_col] if c != "Other"])
    if "Other" in df[label_col].values:
        color_map["Other"] = OTHER_GRAY
    return df, color_map


def render_pie(st, px, df, label_col, value_col):
    """One pie chart with a fixed color map and a legend pinned below it
    (not Plotly's default right-side legend, which clips in a half-width
    column) - the same layout on every pie across every Dashboard-family
    page. Takes `st`/`px` as args rather than importing them here, so
    this stays a plain helper module with no Streamlit-session coupling."""
    folded, color_map = fold_to_other(df, label_col, value_col)
    fig = px.pie(folded, names=label_col, values=value_col, color=label_col, color_discrete_map=color_map)
    fig.update_layout(
        showlegend=True,
        legend=dict(orientation="h", yanchor="top", y=-0.05, xanchor="center", x=0.5),
        margin=dict(l=0, r=0, t=0, b=0),
    )
    st.plotly_chart(fig, use_container_width=True)
