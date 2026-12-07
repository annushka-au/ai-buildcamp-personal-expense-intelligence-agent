"""
Extracts structured data from a photographed/scanned receipt or invoice
using a vision-capable LLM, then reconciles the extracted numbers against
the receipt's own stated grand total before anything gets trusted.

A receipt isn't just "items + one total" - the printed breakdown varies:
some show a GST-exclusive subtotal plus tax plus a discount line (e.g. a
repair invoice where item prices are tax-inclusive but Subtotal is backed
out tax-exclusive), others show a flat list of items that already sum
straight to the total with tax just noted as "included" (e.g. a grocery
receipt). This module does not assume one fixed structure - it extracts
whatever fields are actually printed, then checks that they reconcile, so
a misread digit gets caught instead of silently stored. A receipt that
fails to reconcile is flagged needs_human_review, reusing the same outcome
already defined in db/staging.sql's result_dictionary.

Built and verified against two real receipts (not included in this repo -
see SESSION_LOG.md, which is itself gitignored): a repair invoice with a
subtotal/tax/discount breakdown, and a grocery receipt that initially
exposed two real extraction bugs - a misread line-item price, and the
model mistaking an informational "Total Savings" footer for an actual
discount line - both of which the reconciliation check correctly caught.
"""

import base64
import json
import mimetypes
import os
from pathlib import Path

import httpx

from agent import openai_client

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
# A vision-capable local model - qwen3 (agent.py's LOCAL_CHAT_MODEL) is
# text-only, so receipt images need a separate local model. Confirmed
# live: qwen2.5vl:7b correctly extracts a synthetic test receipt via
# Ollama's native /api/chat + a `format` JSON schema in ~14s.
LOCAL_VISION_MODEL = os.getenv("OLLAMA_VISION_MODEL", "qwen2.5vl:7b")

RECONCILE_TOLERANCE = 0.02  # cents of rounding slack

EXTRACTION_INSTRUCTIONS = """
You extract structured data from a photo of a receipt, bill, or invoice.

Read every line item exactly as printed, with its exact price. Also read
whatever summary fields are printed (subtotal, tax, discount, grand total) -
not every receipt has all of them; use null for any that aren't printed.

A single item's description sometimes wraps across two (or more) printed
lines when it's long, with only ONE price printed for the whole item - not
one price per printed line. Count the PRICES on the receipt, not the lines
of text: if you see one price next to a wrapped description, that is ONE
line item with ONE amount. Never create two line items with the same price
for what is actually one wrapped description - merge the wrapped text into
a single description for that one item.

discount should be negative if it reduces the total (e.g. -10.00), or null
if there is no discount line. Only use an actual discount LINE that is part
of the bill's own total breakdown (e.g. printed alongside Subtotal/Tax/
Total). Do NOT use a "Total Savings" or "You Saved" footer - that just
summarizes promotional savings already reflected in the item prices shown,
it is informational and must not be treated as a separate discount.

grand_total is the final amount actually charged - prefer a line like
"Grand Total", "Total Paid", or the plain "Total" over a subtotal.

category_guess should be your best single-word guess at one of: groceries,
utilities, transport, dining, household, health, subscriptions, electronics,
other - based on the merchant and items.
""".strip()

RECEIPT_EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "merchant": {"type": "string"},
        "date": {"type": "string", "description": "YYYY-MM-DD"},
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "amount": {"type": "number"},
                },
                "required": ["description", "amount"],
                "additionalProperties": False,
            },
        },
        "subtotal": {"type": ["number", "null"]},
        "tax": {"type": ["number", "null"]},
        "discount": {"type": ["number", "null"]},
        "grand_total": {"type": "number"},
        "category_guess": {"type": "string"},
    },
    "required": [
        "merchant", "date", "line_items", "subtotal", "tax",
        "discount", "grand_total", "category_guess",
    ],
    "additionalProperties": False,
}


RETRY_PROMPT_TEMPLATE = """
Extract this receipt's data.

Your previous attempt did not reconcile: the line items summed to
{item_sum} plus a discount of {discount}, giving {computed_total} - but the
receipt's own stated total is {stated_total} (discrepancy: {discrepancy}).
Your previous extraction was:
{previous_json}

Look at the image again, very carefully, line by line. Find the specific
line item, tax, discount, or total you misread, and correct it. Do not
guess a number to force a match - only change something you can actually
see was misread. Return the corrected extraction in the same format.
""".strip()


def extract_receipt(image_path, is_real_data, model="gpt-4o-mini", retry_context=None):
    """Sends the receipt image to a vision-capable model and returns the
    raw extracted fields - no reconciliation yet.

    retry_context, if given, is a (previous_extracted, validation) tuple -
    used to ask the model to re-examine the same image after a failed
    reconciliation, instead of a fresh blind read.

    is_real_data is required, never defaulted - same guardrail pattern as
    ingest.py's infer_merchant_and_category: a real household's receipt
    image must never reach a paid cloud vision model, so which branch
    runs is a hard-coded fact about which stage subfolder the file came
    from (see stage_scanner.py), not an option left unset.
    """
    image_path = Path(image_path)
    mime_type = mimetypes.guess_type(image_path.name)[0] or "image/jpeg"
    b64_image = base64.b64encode(image_path.read_bytes()).decode("utf-8")

    if retry_context is not None:
        previous_extracted, validation = retry_context
        prompt_text = RETRY_PROMPT_TEMPLATE.format(
            item_sum=validation["item_sum"],
            discount=validation["discount"],
            computed_total=validation["computed_total"],
            stated_total=validation["stated_total"],
            discrepancy=validation["discrepancy"],
            previous_json=json.dumps(previous_extracted),
        )
    else:
        prompt_text = "Extract this receipt's data."

    if is_real_data:
        return _extract_via_local_model(prompt_text, b64_image)
    return _extract_via_cloud(prompt_text, mime_type, b64_image, model)


def _extract_via_cloud(prompt_text, mime_type, b64_image, model):
    response = openai_client.responses.create(
        model=model,
        input=[
            {"role": "system", "content": EXTRACTION_INSTRUCTIONS},
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt_text},
                    {
                        "type": "input_image",
                        "image_url": f"data:{mime_type};base64,{b64_image}",
                        "detail": "high",
                    },
                ],
            },
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": "receipt_extraction",
                "schema": RECEIPT_EXTRACTION_SCHEMA,
                "strict": True,
            }
        },
    )

    return json.loads(response.output_text)


def _extract_via_local_model(prompt_text, b64_image):
    """Ollama's native /api/chat (not the OpenAI-compatible /v1/ shim) -
    same reasoning as ingest.py's _infer_via_local_model: the native
    endpoint's `format` param reliably produces structured JSON output
    for a local model. This call never leaves localhost. Confirmed live
    against a synthetic test receipt: qwen2.5vl:7b extracts correctly in
    ~14s."""
    response = httpx.post(
        f"{OLLAMA_BASE_URL}/api/chat",
        json={
            "model": LOCAL_VISION_MODEL,
            "stream": False,
            "messages": [
                {"role": "system", "content": EXTRACTION_INSTRUCTIONS},
                {"role": "user", "content": prompt_text, "images": [b64_image]},
            ],
            "format": RECEIPT_EXTRACTION_SCHEMA,
        },
        timeout=120,
    )
    response.raise_for_status()
    return json.loads(response.json()["message"]["content"])


def find_likely_duplicate_amounts(line_items):
    """Flags adjacent line items that share the exact same amount, as a
    diagnostic hint - not an automatic fix.

    A long item description sometimes wraps across two printed lines and
    gets misread as two separate line items with the same price (a real
    failure mode seen from a local vision model). But two genuinely
    separate items CAN legitimately cost the same (e.g. two drinks at the
    same price each) - merging automatically risks silently corrupting a
    correct extraction, so this only surfaces the suspects for a human
    reviewer to resolve in seconds, rather than guessing on their behalf.
    """
    suspects = []
    for i in range(len(line_items) - 1):
        a, b = line_items[i], line_items[i + 1]
        if a["amount"] == b["amount"]:
            suspects.append({
                "descriptions": [a["description"], b["description"]],
                "amount": a["amount"],
                "hint": (
                    "Adjacent line items with identical amounts - may be one "
                    "item whose wrapped description was split into two "
                    "entries, or may genuinely be two separate items at the "
                    "same price. Needs a human to check the image."
                ),
            })
    return suspects


def reconcile_totals(extracted, tolerance=RECONCILE_TOLERANCE):
    """Checks that the extracted line items actually add up to the
    receipt's own stated grand total, within rounding slack.

    Primary check: sum(line_items) + discount == grand_total. This holds
    regardless of whether item prices are tax-inclusive or tax-exclusive,
    since it never needs to know - it only compares what was itemized
    against what was actually charged.

    Secondary check (only if both fields were printed): subtotal + tax +
    discount == grand_total, as a cross-check on the breakdown itself.
    """
    line_items = extracted["line_items"]
    item_sum = round(sum(item["amount"] for item in line_items), 2)
    discount = extracted.get("discount") or 0
    grand_total = extracted["grand_total"]

    computed_total = round(item_sum + discount, 2)
    reconciles = abs(computed_total - grand_total) <= tolerance

    result = {
        "item_sum": item_sum,
        "discount": discount,
        "computed_total": computed_total,
        "stated_total": grand_total,
        "discrepancy": round(computed_total - grand_total, 2),
        "reconciles": reconciles,
    }

    subtotal = extracted.get("subtotal")
    tax = extracted.get("tax")
    if subtotal is not None and tax is not None:
        breakdown_total = round(subtotal + tax + discount, 2)
        result["breakdown_total"] = breakdown_total
        result["breakdown_reconciles"] = abs(breakdown_total - grand_total) <= tolerance

    if not reconciles:
        result["likely_causes"] = find_likely_duplicate_amounts(line_items)

    return result


def extract_and_validate_receipt(image_path, is_real_data, model="gpt-4o-mini", max_attempts=2):
    """Extracts a receipt and reconciles it - the function other code (the
    extraction agent, ingest.py's process_receipt) should actually use.

    If the first reconciliation fails, this doesn't give up immediately: it
    shows the model its own discrepancy and the image again, and asks it to
    find the misread field itself (self-correction), up to max_attempts
    total. needs_human_review is only True if it still doesn't reconcile
    after every attempt - a human should only see what the model couldn't
    resolve on its own.

    is_real_data is required, never defaulted - see extract_receipt."""
    extracted = extract_receipt(image_path, is_real_data, model=model)
    validation = reconcile_totals(extracted)
    attempts = [{"extracted": extracted, "validation": validation}]

    attempt = 1
    while not validation["reconciles"] and attempt < max_attempts:
        extracted = extract_receipt(
            image_path, is_real_data, model=model, retry_context=(extracted, validation)
        )
        validation = reconcile_totals(extracted)
        attempts.append({"extracted": extracted, "validation": validation})
        attempt += 1

    return {
        **extracted,
        "validation": validation,
        "needs_human_review": not validation["reconciles"],
        "attempts": attempts,
    }
