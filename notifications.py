"""
Email notifications for the ingestion pipeline (see ingest.py): one email
when a file is confirmed new and staging starts, a second when it's been
processed - so you don't have to poll `staged_files` to know what happened
to a file you dropped in a stage folder.

Configured via SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD/EMAIL_TO in
.env. If any of these are unset, send_email() logs and returns instead of
raising - a missing/wrong email config must never take down the actual
ingestion work (reading files, writing expenses).
"""

import logging
import os
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

load_dotenv(override=True)

logger = logging.getLogger(__name__)

SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
EMAIL_TO = os.getenv("EMAIL_TO")
# Real providers (Gmail etc.) require STARTTLS - local catchers like the
# Mailpit container in docker-compose.yml don't speak TLS at all, so this
# is the one escape hatch for local testing.
SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").lower() != "false"


def _is_configured():
    return all([SMTP_HOST, SMTP_USER, SMTP_PASSWORD, EMAIL_TO])


def send_email(subject, body):
    """Sends a plain-text email over SMTP (STARTTLS). Never raises - logs
    and returns on missing config or a send failure, since notification
    delivery is a side effect of ingestion, not a precondition for it."""
    if not _is_configured():
        logger.info(
            "Email not configured (SMTP_HOST/SMTP_USER/SMTP_PASSWORD/EMAIL_TO) "
            "- skipping notification: %s",
            subject,
        )
        return

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = SMTP_USER
    message["To"] = EMAIL_TO
    message.set_content(body)

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            if SMTP_USE_TLS:
                server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(message)
        logger.info("Sent notification email: %s", subject)
    except Exception:
        logger.exception("Failed to send notification email: %s", subject)


def notify_file_arrived(file_name, source_type, household_id):
    send_email(
        f"[Expense Agent] New file staged: {file_name}",
        f"A new {source_type} file arrived for household '{household_id}':\n\n"
        f"  {file_name}\n\n"
        "Processing has started.",
    )


def notify_file_processed(file_name, household_id, result, notes):
    send_email(
        f"[Expense Agent] Processed: {file_name} ({result})",
        f"File: {file_name}\n"
        f"Household: {household_id}\n"
        f"Result: {result}\n\n"
        f"{notes or '(no further detail)'}",
    )


def notify_batch_processed(file_name, household_id, batch_num, total_batches, written, duplicates, failed):
    """Progress update for a large bank-statement CSV (see ingest.py's
    INGEST_BATCH_SIZE) - one per batch, so a long run (e.g. 1700+
    transactions) gives visibility along the way instead of one email
    at the very end."""
    send_email(
        f"[Expense Agent] {file_name}: batch {batch_num}/{total_batches} done",
        f"File: {file_name}\n"
        f"Household: {household_id}\n"
        f"Batch {batch_num} of {total_batches}: "
        f"{written} written, {duplicates} duplicate(s), {failed} failed.",
    )
