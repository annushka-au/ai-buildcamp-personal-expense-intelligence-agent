from PIL import Image, ImageDraw, ImageFont

from receipt_extraction import (
    extract_and_validate_receipt,
    find_likely_duplicate_amounts,
    reconcile_totals,
)


# ---------------------------------------------------------------------
# reconcile_totals: deterministic, no LLM call - fast and exact.
# ---------------------------------------------------------------------

def _extracted(line_items, subtotal=None, tax=None, discount=None, grand_total=None):
    return {
        "line_items": [{"description": d, "amount": a} for d, a in line_items],
        "subtotal": subtotal,
        "tax": tax,
        "discount": discount,
        "grand_total": grand_total,
    }


def test_reconciles_when_items_plus_discount_match_total():
    extracted = _extracted(
        [("Widget", 120.00), ("Gadget", 30.00)],
        subtotal=135.00, tax=15.00, discount=-10.00, grand_total=140.00,
    )

    result = reconcile_totals(extracted)

    assert result["reconciles"] is True
    assert result["breakdown_reconciles"] is True
    assert result["discrepancy"] == 0.0


def test_does_not_reconcile_when_a_line_item_was_misread():
    # Mirrors a real bug this module caught: a vision model misreading one
    # line item's price, which the reconciliation check correctly flagged.
    extracted = _extracted(
        [("A", 20.00), ("B", 5.00), ("C", 8.00)],
        subtotal=33.00, tax=1.00, discount=None, grand_total=35.00,
    )

    result = reconcile_totals(extracted)

    assert result["reconciles"] is False
    assert result["discrepancy"] != 0.0


def test_reconciles_within_rounding_tolerance():
    extracted = _extracted(
        [("A", 10.00), ("B", 5.01)],
        grand_total=15.00,  # off by 1 cent from 15.01
    )

    result = reconcile_totals(extracted)

    assert result["reconciles"] is True


def test_breakdown_check_skipped_when_subtotal_or_tax_missing():
    extracted = _extracted(
        [("A", 10.00), ("B", 5.00)],
        subtotal=None, tax=None, grand_total=15.00,
    )

    result = reconcile_totals(extracted)

    assert result["reconciles"] is True
    assert "breakdown_reconciles" not in result


def test_flags_adjacent_duplicate_amounts_as_a_likely_cause_when_it_fails():
    # Mirrors the real wrapped-line-split bug: one logical item got read
    # as two entries with the same price, so the items overcount the total.
    extracted = _extracted(
        [("Part A", 20.00), ("Part B", 20.00), ("Protector", 5.00)],
        grand_total=25.00,
    )

    result = reconcile_totals(extracted)

    assert result["reconciles"] is False
    assert len(result["likely_causes"]) == 1
    assert result["likely_causes"][0]["amount"] == 20.00
    assert result["likely_causes"][0]["descriptions"] == ["Part A", "Part B"]


def test_no_likely_causes_key_when_it_reconciles():
    extracted = _extracted(
        [("A", 10.00), ("B", 10.00)],  # legitimately same price, two items
        grand_total=20.00,
    )

    result = reconcile_totals(extracted)

    assert result["reconciles"] is True
    assert "likely_causes" not in result


def test_find_likely_duplicate_amounts_ignores_non_adjacent_matches():
    line_items = [
        {"description": "A", "amount": 10.00},
        {"description": "B", "amount": 5.00},
        {"description": "C", "amount": 10.00},
    ]

    assert find_likely_duplicate_amounts(line_items) == []


def test_no_discount_defaults_to_zero():
    extracted = _extracted(
        [("A", 13.50), ("B", 4.40)],
        discount=None, grand_total=17.90,
    )

    result = reconcile_totals(extracted)

    assert result["discount"] == 0
    assert result["reconciles"] is True


# ---------------------------------------------------------------------
# Live end-to-end test against a synthetic (not real-personal-data)
# receipt image, so the vision extraction + reconciliation pipeline gets
# exercised for real without any real receipt file in the repo.
# ---------------------------------------------------------------------

def _render_fake_receipt(path):
    img = Image.new("RGB", (500, 300), color="white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=22)

    lines = [
        "TEST STORE",
        "Date: 2026-01-15",
        "",
        "Widget A              10.00",
        "Widget B               5.00",
        "",
        "Subtotal               15.00",
        "Tax                     0.00",
        "Total                  15.00",
    ]
    y = 15
    for line in lines:
        draw.text((15, y), line, fill="black", font=font)
        y += 28

    img.save(path)


def test_extracts_and_reconciles_a_synthetic_receipt(tmp_path):
    image_path = tmp_path / "fake_receipt.png"
    _render_fake_receipt(image_path)

    result = extract_and_validate_receipt(str(image_path), is_real_data=False)

    assert result["grand_total"] == 15.0
    assert result["needs_human_review"] is False
    assert result["validation"]["reconciles"] is True


def test_extracts_and_reconciles_a_synthetic_receipt_via_the_local_model(tmp_path):
    """Same as above but is_real_data=True - confirms the local vision
    model (qwen2.5vl, via Ollama's native /api/chat) produces a correctly
    reconciling extraction too, not just the cloud model."""
    image_path = tmp_path / "fake_receipt.png"
    _render_fake_receipt(image_path)

    result = extract_and_validate_receipt(str(image_path), is_real_data=True)

    assert result["grand_total"] == 15.0
    assert result["needs_human_review"] is False
    assert result["validation"]["reconciles"] is True
