"""
Lists files waiting to be processed in the stage folders.

Bank statements and receipts/invoices are kept in two separate folders -
never mixed - so which folder a file is found in is itself the source_type
signal, rather than something inferred afterward from the file extension
(that's what classify.py did when everything landed in one shared folder).
"""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
BANK_STAGE_DIR = Path(os.getenv("STAGE_BANK_DIR", BASE_DIR / "data" / "stage" / "bank_statements"))
RECEIPTS_STAGE_DIR = Path(os.getenv("STAGE_RECEIPTS_DIR", BASE_DIR / "data" / "stage" / "receipts"))


def scan_stage_folder(folder) -> list[Path]:
    """Returns the files currently sitting in a stage folder.

    Logs an info message when the folder is empty, so a scan that finds
    nothing to process is visible - e.g. if this ends up called on a
    schedule and genuinely has no work to do, that should show up in
    logs rather than pass silently. .gitkeep placeholders don't count as
    files to process.
    """
    files = [
        f for f in Path(folder).iterdir()
        if f.is_file() and f.name != ".gitkeep"
    ]
    if not files:
        logger.info("No files to process in %s", folder)
    return files


def scan_all_stage_folders() -> dict[str, list[Path]]:
    """Scans both stage folders, returning files grouped by source_type -
    determined by which folder they're in, not their extension."""
    return {
        "bank_statement": scan_stage_folder(BANK_STAGE_DIR),
        "receipt": scan_stage_folder(RECEIPTS_STAGE_DIR),
    }
