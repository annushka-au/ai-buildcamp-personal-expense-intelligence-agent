"""
Tests dashboard_style.py's color helpers - shared across every
Dashboard-family page (Overview, Subscriptions, Recurring, Anomalies,
Transactions) so a category keeps the same color everywhere, and a
9th+ category folds into "Other" rather than reusing/generating a hue
(found live: a real household had 26 discovered categories, which
crammed into one pie as unreadable sub-1% slivers before this existed).
Pure functions, no DB/Streamlit dependency.
"""

import pandas as pd

from dashboard_style import CATEGORY_HUES, OTHER_GRAY, category_color_map, fold_to_other


def test_category_color_map_assigns_one_hue_per_category():
    result = category_color_map(["groceries", "dining", "health"])

    assert len(result) == 3
    assert set(result.values()) <= set(CATEGORY_HUES)
    assert len(set(result.values())) == 3  # no two categories share a hue


def test_category_color_map_is_deterministic_across_calls():
    # Same category set, any call order in - the color a category gets
    # must never depend on render order, or it would visibly change
    # color between reruns.
    first = category_color_map(["utilities", "groceries", "dining"])
    second = category_color_map(["dining", "utilities", "groceries"])

    assert first == second


def test_category_color_map_caps_at_eight_categories():
    categories = [f"cat_{i:02d}" for i in range(12)]

    result = category_color_map(categories)

    assert len(result) == len(CATEGORY_HUES)


def test_fold_to_other_leaves_eight_or_fewer_categories_unchanged():
    df = pd.DataFrame({"Category": [f"cat_{i}" for i in range(8)], "Total": list(range(8, 0, -1))})

    folded, color_map = fold_to_other(df, "Category", "Total")

    assert len(folded) == 8
    assert "Other" not in folded["Category"].values
    assert OTHER_GRAY not in color_map.values()


def test_fold_to_other_merges_the_tail_into_other_past_eight():
    # 10 categories, pre-sorted descending by value (fold_to_other splits
    # positionally - it trusts the caller's sort, same as every
    # Dashboard-family page's actual usage).
    df = pd.DataFrame({
        "Category": [f"cat_{i}" for i in range(10)],
        "Total": [100, 90, 80, 70, 60, 50, 40, 30, 20, 10],
    })

    folded, color_map = fold_to_other(df, "Category", "Total")

    assert len(folded) == len(CATEGORY_HUES)  # 7 real + 1 "Other"
    assert folded.iloc[-1]["Category"] == "Other"
    # Only the top 7 (not 8) are kept as themselves - the 8th slot is
    # reserved for "Other" itself, so the three smallest
    # (cat_7=30, cat_8=20, cat_9=10) fold together, not just the two.
    assert folded.iloc[-1]["Total"] == 60


def test_fold_to_other_forces_other_to_the_neutral_gray():
    df = pd.DataFrame({"Category": [f"cat_{i}" for i in range(9)], "Total": list(range(9, 0, -1))})

    _, color_map = fold_to_other(df, "Category", "Total")

    assert color_map["Other"] == OTHER_GRAY
