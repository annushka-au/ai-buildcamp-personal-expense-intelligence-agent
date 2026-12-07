"""
Real ingestion pipeline: wires stage_scanner.py (what's waiting),
receipt_extraction.py (extract + reconcile a receipt image), and
bank_statement.py (parse a bank CSV) into the expenses/staged_files
tables. run_ingestion() itself is one on-demand pass over all stage
folders - watch_ingestion.py calls it repeatedly on a poll loop for
automatic processing, rather than this module running its own loop.

staged_files is one row per FILE (db/staging.sql). A receipt file maps to
exactly one expense - a clean 1:1. A bank-statement CSV maps to many
transactions, which the schema doesn't track per-row; rather than
redesigning staged_files under time pressure, this records one summary row
per CSV (counts in `notes`, `expense_id` only set when exactly one
transaction was written).
"""

import csv
import json
import logging
import os
import uuid
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv
from openai import OpenAI
from psycopg.rows import dict_row

load_dotenv(override=True)

from agent import check_duplicate_expense, db_connection, write_expense_record
from bank_statement import parse_bank_statement_csv
from embeddings import embed_text, embed_text_local
from notifications import notify_batch_processed, notify_file_arrived, notify_file_processed
from receipt_extraction import extract_and_validate_receipt
from stage_scanner import scan_all_stage_folders

BASE_DIR = Path(__file__).resolve().parent
# Deliberately NOT one of stage_scanner.py's scanned folders - a failed-
# transactions CSV written here must never be picked up as a new file to
# ingest on the next run.
FAILED_DIR = Path(os.getenv("STAGE_FAILED_DIR", BASE_DIR / "data" / "stage" / "failed"))
# A large real export (e.g. 1700+ transactions) processed one-by-one with
# no feedback until the very end gives no progress visibility and, if
# interrupted, no record of which already-attempted transactions failed.
INGEST_BATCH_SIZE = int(os.getenv("INGEST_BATCH_SIZE", "300"))
# RAG step in infer_merchant_and_category: how many already-categorized
# past transactions (same household) to retrieve as grounding examples.
SIMILAR_EXAMPLES_LIMIT = int(os.getenv("SIMILAR_EXAMPLES_LIMIT", "3"))

logger = logging.getLogger(__name__)

# Categories are discovered, not enumerated (see agent.py's
# write_expense_record, which registers a new one in db/schema.sql's
# category_dictionary the moment a transaction doesn't fit any existing
# one) - the model is shown category_dictionary's live contents
# (_category_descriptions_block) rather than a fixed list baked in here.
# No `enum` on the schema below, on purpose - an enum would force every
# transaction into the nearest wrong category instead of letting a
# genuinely new one through.
MERCHANT_CATEGORY_SCHEMA = {
    "type": "object",
    "properties": {
        "merchant": {"type": "string"},
        "category": {"type": "string"},
    },
    "required": ["merchant", "category"],
    "additionalProperties": False,
}

# Bank CSV dates arrive "exactly as written" (bank_statement.py doesn't
# normalize them). Australian-household data defaults to day-first, so
# DD/MM/YYYY is tried before the US MM/DD/YYYY form.
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y"]

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")

# Any paid/cloud LLM that speaks the OpenAI chat-completions shape works
# here (OpenAI itself, Azure OpenAI, Groq, Together, OpenRouter, ...) -
# swap providers by editing .env, no code change needed. Defaults to
# plain OpenAI (reads OPENAI_API_KEY) when the overrides are unset.
CLOUD_LLM_MODEL = os.getenv("CLOUD_LLM_MODEL", "gpt-4o-mini")
_cloud_client_kwargs = {}
if os.getenv("CLOUD_LLM_BASE_URL"):
    _cloud_client_kwargs["base_url"] = os.getenv("CLOUD_LLM_BASE_URL")
if os.getenv("CLOUD_LLM_API_KEY"):
    _cloud_client_kwargs["api_key"] = os.getenv("CLOUD_LLM_API_KEY")
cloud_client = OpenAI(**_cloud_client_kwargs)

def _category_descriptions_block():
    """Pulls category_dictionary's own descriptions in, instead of just a
    bare list of codes - "dining" alone reads as "anything food/shop
    related" to a model with no other grounding, which is exactly how a
    hobby store or a variety store ended up miscategorized as dining in
    practice. Queried fresh each call (not cached) so a category
    discovered earlier in the same run shows up with its description for
    the rest of it, too."""
    with db_connection.cursor() as cur:
        cur.execute("SELECT code, description FROM category_dictionary ORDER BY sort_order")
        rows = cur.fetchall()
    return "\n".join(f"- {code}: {description}" for code, description in rows)


def _find_similar_examples(raw_description, household_id, is_real_data):
    """RAG step: retrieves up to SIMILAR_EXAMPLES_LIMIT already-categorized
    transactions for this household whose text is closest (pgvector
    cosine distance) to this raw bank line, so the model has concrete
    local precedent - e.g. a general-merchandise store that reads like
    "a variety store" can be nudged toward "household" by seeing that a
    similar store was already categorized that way, instead of guessing
    from the bare category list alone. Household-scoped, same isolation
    guarantee as every other tool in this project. Returns "" on a cold
    start (table empty) or an embedding failure - this is a grounding
    nudge, not a hard dependency, so a failure here must never block
    categorization itself."""
    table = "real_expenses" if is_real_data else "expenses"
    try:
        embedding = embed_text_local(raw_description) if is_real_data else embed_text(cloud_client, raw_description)
    except Exception:
        logger.exception("Could not embed %r for similar-example retrieval - skipping", raw_description)
        return ""

    with db_connection.cursor() as cur:
        cur.execute(
            f"""
            SELECT merchant, category, description
            FROM {table}
            WHERE household_id = %s AND embedding IS NOT NULL
            ORDER BY embedding <=> %s::vector
            LIMIT %s
            """,
            (household_id, embedding, SIMILAR_EXAMPLES_LIMIT),
        )
        rows = cur.fetchall()

    if not rows:
        return ""

    examples = "\n".join(
        f'- "{description}" -> merchant: "{merchant}", category: {category}'
        for merchant, category, description in rows
    )
    return (
        "\n\nSimilar transactions this household has already categorized "
        "(for reference, not a strict rule) - if one of these is clearly "
        "the same underlying business as the new line (e.g. the same "
        "utility provider billed through a different payment reference "
        "each month), reuse its EXACT merchant name rather than a new "
        "spelling or variant, so repeat bills from the same business "
        f"group together instead of looking like different merchants "
        f"each time:\n{examples}"
    )


def _merchant_category_instructions(similar_examples):
    return (
        "Extract a clean merchant name and a category from a raw bank/card "
        "statement line. Strip transaction codes, store numbers, and "
        "city/state codes from the merchant name. Prefer one of these "
        "existing categories if it genuinely fits (not just loosely "
        f"related - read each description):\n{_category_descriptions_block()}\n\n"
        "If none of them genuinely fit, invent a short, clear, lowercase "
        "category name instead of forcing a bad fit - a new category is "
        "fine and will be added automatically."
        f"{similar_examples}"
    )


def normalize_date(raw):
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: {raw!r}")


def infer_merchant_and_category(raw_description, household_id, is_real_data):
    """Turns a raw bank narrative (e.g. "EFTPOS WOOLWORTHS 2103 SYDNEY AU")
    into a clean merchant name and a best-guess category - lower confidence
    than a receipt's own itemized detail, since there's no receipt to check
    against (see source_type_dictionary in db/schema.sql).

    Two grounding steps run before the actual categorization call:
    category descriptions (not just bare codes) and a RAG retrieval of
    this household's own similar already-categorized transactions - see
    _merchant_category_instructions/_find_similar_examples.

    is_real_data is required, never defaulted - same guardrail pattern as
    household_id elsewhere in this project: a real household's real bank
    data must never reach a paid cloud LLM, so which branch runs is a
    hard-coded fact about the caller (which stage subfolder a file came
    from - see stage_scanner.py), not an option that could be left unset
    and silently fall through to the cloud."""
    similar_examples = _find_similar_examples(raw_description, household_id, is_real_data)
    instructions = _merchant_category_instructions(similar_examples)
    if is_real_data:
        return _infer_via_local_model(raw_description, instructions)
    return _infer_via_cloud(raw_description, instructions)


def _infer_via_cloud(raw_description, instructions):
    response = cloud_client.chat.completions.create(
        model=CLOUD_LLM_MODEL,
        messages=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": raw_description},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "merchant_category",
                "schema": MERCHANT_CATEGORY_SCHEMA,
                "strict": True,
            },
        },
    )
    return json.loads(response.choices[0].message.content)


def _infer_via_local_model(raw_description, instructions):
    """Ollama's OpenAI-compatible /v1 endpoint doesn't expose a way to
    disable qwen3's reasoning, which makes it minutes-per-transaction on a
    real bank statement (confirmed live: ~58s/transaction with reasoning
    on, vs <1s with it off). Its native /api/chat endpoint takes
    think=False directly, so that's used here instead of the OpenAI SDK -
    this call never leaves localhost."""
    response = httpx.post(
        f"{OLLAMA_BASE_URL}/api/chat",
        json={
            "model": OLLAMA_MODEL,
            "think": False,
            "stream": False,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": raw_description},
            ],
            "format": MERCHANT_CATEGORY_SCHEMA,
        },
        timeout=60,
    )
    response.raise_for_status()
    return json.loads(response.json()["message"]["content"])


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


def _finish_staging(
    staged_id, result, destination_table=None, expense_id=None, real_expense_id=None, notes=None,
):
    """destination_table is set whenever a destination is known (even on
    failure/duplicate, so "which table would this have gone to" is always
    answerable) - expense_id/real_expense_id are separate nullable FK
    columns (one into `expenses`, one into `real_expenses` - a single
    column can't reference two different tables) and are only set when
    exactly one row was written, so destination_table is the reliable
    "which table" answer for every file, not just single-transaction
    ones."""
    with db_connection.cursor() as cur:
        cur.execute(
            """
            UPDATE staged_files
            SET status = 'processed', processing_ended_at = now(),
                result = %s, destination_table = %s,
                expense_id = %s, real_expense_id = %s, notes = %s
            WHERE id = %s
            """,
            (result, destination_table, expense_id, real_expense_id, notes, staged_id),
        )


def process_receipt(household_id, path, is_real_data):
    """is_real_data (required, never defaulted - same pattern as
    process_bank_statement) picks extract_and_validate_receipt's local-
    vision-model vs cloud-vision-model branch, and which table
    (expenses/real_expenses) the resulting record is written to - see
    stage_scanner.py's receipts/real vs receipts/synthetic split."""
    file_name = path.name
    if _already_staged(household_id, file_name):
        logger.info("Skipping already-staged receipt: %s (%s)", file_name, household_id)
        return

    staged_id = _stage_file(household_id, file_name, "receipt")
    destination_table = "real_expenses" if is_real_data else "expenses"

    try:
        extracted = extract_and_validate_receipt(path, is_real_data)
    except Exception as exc:
        logger.exception("Receipt extraction failed for %s", file_name)
        _finish_staging(staged_id, "failed", destination_table=destination_table, notes=str(exc))
        return

    if extracted["needs_human_review"]:
        _finish_staging(
            staged_id,
            "needs_human_review",
            destination_table=destination_table,
            notes=f"Reconciliation failed: {extracted['validation']}",
        )
        return

    merchant = extracted["merchant"]
    date = extracted["date"]
    total = extracted["grand_total"]
    category = extracted["category_guess"]
    description = f"{merchant} receipt - {len(extracted['line_items'])} item(s)"

    dup = check_duplicate_expense(household_id, merchant, date, total, is_real_data=is_real_data)
    if dup["is_duplicate"]:
        _finish_staging(
            staged_id,
            "duplicate",
            destination_table=destination_table,
            real_expense_id=dup["existing_record"]["id"] if is_real_data else None,
            expense_id=dup["existing_record"]["id"] if not is_real_data else None,
            notes="Matches an existing expense record.",
        )
        return

    expense_id = f"receipt-{uuid.uuid4().hex[:8]}"
    write_expense_record(
        household_id, expense_id, date, merchant, category, description, total,
        source_type="receipt", is_real_data=is_real_data,
    )
    _finish_staging(
        staged_id,
        "success",
        destination_table=destination_table,
        real_expense_id=expense_id if is_real_data else None,
        expense_id=expense_id if not is_real_data else None,
    )


def _write_failed_transactions(file_name, failed_rows):
    """Appends failed transactions (with the error that stopped each one)
    to FAILED_DIR/<file_name>.failed.csv - a dedicated directory
    stage_scanner.py never scans, so this output is never mistaken for a
    new file to ingest. One file per original CSV, appended to (not
    overwritten), so re-running a file that still has some failures
    doesn't lose earlier ones."""
    if not failed_rows:
        return
    FAILED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = FAILED_DIR / f"{file_name}.failed.csv"
    write_header = not out_path.exists()
    with open(out_path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "description", "amount", "account", "error"])
        if write_header:
            writer.writeheader()
        writer.writerows(failed_rows)
    logger.warning("%d failed transaction(s) from %s written to %s", len(failed_rows), file_name, out_path)


def process_bank_statement(household_id, path, is_real_data):
    file_name = path.name
    if _already_staged(household_id, file_name):
        logger.info("Skipping already-staged bank statement: %s (%s)", file_name, household_id)
        return

    staged_id = _stage_file(household_id, file_name, "bank_statement")
    notify_file_arrived(file_name, "bank_statement", household_id)

    destination_table = "real_expenses" if is_real_data else "expenses"

    try:
        transactions = parse_bank_statement_csv(path)
    except ValueError as exc:
        _finish_staging(staged_id, "failed", destination_table=destination_table, notes=str(exc))
        notify_file_processed(file_name, household_id, "failed", str(exc))
        return

    written, duplicates, failed = 0, 0, 0
    last_expense_id = None
    failed_rows = []

    batches = [
        transactions[i:i + INGEST_BATCH_SIZE] for i in range(0, len(transactions), INGEST_BATCH_SIZE)
    ]
    total_batches = len(batches) or 1

    for batch_num, batch in enumerate(batches, start=1):
        batch_written = batch_duplicates = batch_failed = 0

        for txn in batch:
            try:
                date = normalize_date(txn["date"])
                if txn.get("is_transfer"):
                    # No LLM call for a transfer - it's excluded from every
                    # calculation regardless of what category/merchant it
                    # gets, so there's nothing to gain from guessing one
                    # (and real transfer narratives make poor, inconsistent
                    # merchant names - no point registering them as new
                    # categories either).
                    merchant = txn["description"][:100]
                    category = "transfer"
                else:
                    inferred = infer_merchant_and_category(txn["description"], household_id, is_real_data)
                    merchant = inferred["merchant"]
                    category = inferred["category"]

                dup = check_duplicate_expense(
                    household_id, merchant, date, txn["amount"], is_real_data=is_real_data,
                )
                if dup["is_duplicate"]:
                    duplicates += 1
                    batch_duplicates += 1
                    continue

                expense_id = f"bank-{uuid.uuid4().hex[:8]}"
                write_expense_record(
                    household_id, expense_id, date, merchant, category, txn["description"], txn["amount"],
                    source_type="bank_statement", is_real_data=is_real_data, account=txn.get("account"),
                    is_transfer=txn.get("is_transfer", False),
                )
                written += 1
                batch_written += 1
                last_expense_id = expense_id
            except Exception as exc:
                logger.exception("Could not process a transaction from %s", file_name)
                failed += 1
                batch_failed += 1
                failed_rows.append({
                    "date": txn.get("date"), "description": txn.get("description"),
                    "amount": txn.get("amount"), "account": txn.get("account"), "error": str(exc),
                })

        if len(batches) > 1:
            notify_batch_processed(
                file_name, household_id, batch_num, total_batches,
                batch_written, batch_duplicates, batch_failed,
            )

    _write_failed_transactions(file_name, failed_rows)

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
    single_id = last_expense_id if written == 1 else None
    _finish_staging(
        staged_id,
        result,
        destination_table=destination_table,
        expense_id=None if is_real_data else single_id,
        real_expense_id=single_id if is_real_data else None,
        notes=notes,
    )
    notify_file_processed(file_name, household_id, result, notes)


def list_staged_files(household_id, limit=100):
    """Ingestion audit trail for one household - pages/Ingestion.py's
    monitoring page, not an LLM tool. Most recently arrived first."""
    with db_connection.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT file_name, source_type, arrived_at, status, result,
                   processing_started_at, processing_ended_at,
                   destination_table, expense_id, real_expense_id, notes
            FROM staged_files
            WHERE household_id = %s
            ORDER BY arrived_at DESC
            LIMIT %s
            """,
            (household_id, limit),
        )
        return cur.fetchall()


def run_ingestion(household_id):
    """One on-demand pass over all stage folders, processing every waiting
    file for `household_id`. The physical stage folders are shared, not
    split per household - run once per household when you have files from
    more than one waiting (see README's "Ingestion staging").

    Files in .../real/ (bank_statements or receipts) are always processed
    via the local model; anything in .../synthetic/ always goes through
    the configured cloud LLM - which folder a file is in is the only
    thing that decides this, so it can't be gotten wrong by forgetting a
    flag somewhere."""
    staged = scan_all_stage_folders()
    for path in staged["receipt_real"]:
        process_receipt(household_id, path, is_real_data=True)
    for path in staged["receipt_synthetic"]:
        process_receipt(household_id, path, is_real_data=False)
    for path in staged["bank_statement_real"]:
        process_bank_statement(household_id, path, is_real_data=True)
    for path in staged["bank_statement_synthetic"]:
        process_bank_statement(household_id, path, is_real_data=False)


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) != 2:
        sys.exit("Usage: python ingest.py <household_id>")
    run_ingestion(sys.argv[1])
