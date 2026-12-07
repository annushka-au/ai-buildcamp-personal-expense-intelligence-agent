"""
Real ingestion pipeline: wires stage_scanner.py (what's waiting),
receipt_extraction.py (extract + reconcile a receipt image), and
bank_statement.py (parse a bank CSV) into the expenses/staged_files
tables - the "scan the stage folders" step README.md describes as not
automated yet. No long-running watcher; run_ingestion() is one on-demand
pass over both stage folders.

staged_files is one row per FILE (db/staging.sql). A receipt file maps to
exactly one expense - a clean 1:1. A bank-statement CSV maps to many
transactions, which the schema doesn't track per-row; rather than
redesigning staged_files under time pressure, this records one summary row
per CSV (counts in `notes`, `expense_id` only set when exactly one
transaction was written).
"""

import json
import logging
import uuid
from datetime import datetime

from dotenv import load_dotenv

load_dotenv(override=True)

from agent import check_duplicate_expense, db_connection, openai_client, write_expense_record
from bank_statement import parse_bank_statement_csv
from notifications import notify_file_arrived, notify_file_processed
from receipt_extraction import extract_and_validate_receipt
from stage_scanner import scan_all_stage_folders

logger = logging.getLogger(__name__)

CATEGORIES = [
    "groceries", "utilities", "transport", "dining",
    "household", "health", "subscriptions",
]

MERCHANT_CATEGORY_SCHEMA = {
    "type": "object",
    "properties": {
        "merchant": {"type": "string"},
        "category": {"type": "string", "enum": CATEGORIES},
    },
    "required": ["merchant", "category"],
    "additionalProperties": False,
}

# Bank CSV dates arrive "exactly as written" (bank_statement.py doesn't
# normalize them). Australian-household data defaults to day-first, so
# DD/MM/YYYY is tried before the US MM/DD/YYYY form.
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y"]


def normalize_date(raw):
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: {raw!r}")


def infer_merchant_and_category(raw_description):
    """Turns a raw bank narrative (e.g. "EFTPOS WOOLWORTHS 2103 SYDNEY AU")
    into a clean merchant name and a best-guess category - lower confidence
    than a receipt's own itemized detail, since there's no receipt to check
    against (see source_type_dictionary in db/schema.sql)."""
    response = openai_client.responses.create(
        model="gpt-4o-mini",
        input=[
            {
                "role": "system",
                "content": (
                    "Extract a clean merchant name and a category from a raw "
                    "bank/card statement line. Strip transaction codes, store "
                    "numbers, and city/state codes from the merchant name."
                ),
            },
            {"role": "user", "content": raw_description},
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": "merchant_category",
                "schema": MERCHANT_CATEGORY_SCHEMA,
                "strict": True,
            }
        },
    )
    return json.loads(response.output_text)


def _already_staged(household_id, file_name):
    """Scoped to (household_id, file_name), not file_name alone - the
    physical stage folder is shared, so the same file name can legitimately
    be processed once per household across separate ingestion runs."""
    with db_connection.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM staged_files WHERE household_id = %s AND file_name = %s",
            (household_id, file_name),
        )
        return cur.fetchone() is not None


def _stage_file(household_id, file_name, source_type):
    with db_connection.cursor() as cur:
        cur.execute(
            """
            INSERT INTO staged_files
                (household_id, file_name, source_type, arrival_source, status, processing_started_at)
            VALUES (%s, %s, %s, 'manual_copy', 'in_progress', now())
            RETURNING id
            """,
            (household_id, file_name, source_type),
        )
        return cur.fetchone()[0]


def _finish_staging(staged_id, result, expense_id=None, notes=None):
    with db_connection.cursor() as cur:
        cur.execute(
            """
            UPDATE staged_files
            SET status = 'processed', processing_ended_at = now(),
                result = %s, expense_id = %s, notes = %s
            WHERE id = %s
            """,
            (result, expense_id, notes, staged_id),
        )


def process_receipt(household_id, path):
    file_name = path.name
    if _already_staged(household_id, file_name):
        logger.info("Skipping already-staged receipt: %s (%s)", file_name, household_id)
        return

    staged_id = _stage_file(household_id, file_name, "receipt")

    try:
        extracted = extract_and_validate_receipt(path)
    except Exception as exc:
        logger.exception("Receipt extraction failed for %s", file_name)
        _finish_staging(staged_id, "failed", notes=str(exc))
        return

    if extracted["needs_human_review"]:
        _finish_staging(
            staged_id,
            "needs_human_review",
            notes=f"Reconciliation failed: {extracted['validation']}",
        )
        return

    merchant = extracted["merchant"]
    date = extracted["date"]
    total = extracted["grand_total"]
    category = extracted["category_guess"]
    description = f"{merchant} receipt - {len(extracted['line_items'])} item(s)"

    dup = check_duplicate_expense(household_id, merchant, date, total)
    if dup["is_duplicate"]:
        _finish_staging(
            staged_id,
            "duplicate",
            expense_id=dup["existing_record"]["id"],
            notes="Matches an existing expense record.",
        )
        return

    expense_id = f"receipt-{uuid.uuid4().hex[:8]}"
    write_expense_record(
        household_id, expense_id, date, merchant, category, description, total,
        source_type="receipt",
    )
    _finish_staging(staged_id, "success", expense_id=expense_id)


def process_bank_statement(household_id, path):
    file_name = path.name
    if _already_staged(household_id, file_name):
        logger.info("Skipping already-staged bank statement: %s (%s)", file_name, household_id)
        return

    staged_id = _stage_file(household_id, file_name, "bank_statement")
    notify_file_arrived(file_name, "bank_statement", household_id)

    try:
        transactions = parse_bank_statement_csv(path)
    except ValueError as exc:
        _finish_staging(staged_id, "failed", notes=str(exc))
        notify_file_processed(file_name, household_id, "failed", str(exc))
        return

    written, duplicates, failed = 0, 0, 0
    last_expense_id = None

    for txn in transactions:
        try:
            date = normalize_date(txn["date"])
            inferred = infer_merchant_and_category(txn["description"])
        except Exception:
            logger.exception("Could not process a transaction from %s", file_name)
            failed += 1
            continue

        merchant = inferred["merchant"]
        category = inferred["category"]

        dup = check_duplicate_expense(household_id, merchant, date, txn["amount"])
        if dup["is_duplicate"]:
            duplicates += 1
            continue

        expense_id = f"bank-{uuid.uuid4().hex[:8]}"
        write_expense_record(
            household_id, expense_id, date, merchant, category, txn["description"], txn["amount"],
            source_type="bank_statement",
        )
        written += 1
        last_expense_id = expense_id

    if written:
        result = "success"
    elif duplicates and not failed:
        result = "duplicate"
    elif failed:
        result = "needs_human_review"
    else:
        result = "success"  # empty file - nothing to spend, nothing wrong

    notes = (
        f"{len(transactions)} transaction(s): {written} written, "
        f"{duplicates} duplicate(s), {failed} failed."
    )
    _finish_staging(
        staged_id,
        result,
        expense_id=last_expense_id if written == 1 else None,
        notes=notes,
    )
    notify_file_processed(file_name, household_id, result, notes)


def run_ingestion(household_id):
    """One on-demand pass over both stage folders, processing every
    waiting file for `household_id`. The physical stage folder is shared,
    not split per household - run once per household when you have files
    from more than one waiting (see README's "Ingestion staging")."""
    staged = scan_all_stage_folders()
    for path in staged["receipt"]:
        process_receipt(household_id, path)
    for path in staged["bank_statement"]:
        process_bank_statement(household_id, path)


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) != 2:
        sys.exit("Usage: python ingest.py <household_id>")
    run_ingestion(sys.argv[1])
