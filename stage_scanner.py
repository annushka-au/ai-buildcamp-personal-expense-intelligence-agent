"""
Lists files waiting to be processed in the stage folders.

Bank statements and receipts/invoices are kept in two separate folders -
never mixed - so which folder a file is found in is itself the source_type
signal, rather than something inferred afterward from the file extension
(that's what classify.py did when everything landed in one shared folder).

Both bank statements and receipts are further split into real/ and
synthetic/ subfolders - same reasoning, one level down: which subfolder a
file lands in is the signal for whether it holds a real household's real
data (must never reach a paid cloud LLM) or made-up-but-realistic test
data (fine to send anywhere) - see ingest.py's
infer_merchant_and_category/extract_and_validate_receipt(is_real_data).
"""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
BANK_STAGE_DIR = Path(os.getenv("STAGE_BANK_DIR", BASE_DIR / "data" / "stage" / "bank_statements"))
BANK_REAL_STAGE_DIR = Path(os.getenv("STAGE_BANK_REAL_DIR", BANK_STAGE_DIR / "real"))
BANK_SYNTHETIC_STAGE_DIR = Path(os.getenv("STAGE_BANK_SYNTHETIC_DIR", BANK_STAGE_DIR / "synthetic"))
RECEIPTS_STAGE_DIR = Path(os.getenv("STAGE_RECEIPTS_DIR", BASE_DIR / "data" / "stage" / "receipts"))
RECEIPTS_REAL_STAGE_DIR = Path(os.getenv("STAGE_RECEIPTS_REAL_DIR", RECEIPTS_STAGE_DIR / "real"))
RECEIPTS_SYNTHETIC_STAGE_DIR = Path(
    os.getenv("STAGE_RECEIPTS_SYNTHETIC_DIR", RECEIPTS_STAGE_DIR / "synthetic")
)


def scan_stage_folder(folder) -> list[Path]:
    """Returns the files currently sitting in a stage folder.

    Logs an info message when the folder is empty, so a scan that finds
    nothing to process is visible - e.g. if this ends up called on a
    schedule and genuinely has no work to do, that should show up in
    logs rather than pass silently. Any dotfile (.gitkeep, macOS's
    .DS_Store, ...) doesn't count as a file to process - confirmed live
    that watch_ingestion.py's poll loop otherwise picks up .DS_Store and
    fails trying to parse it as a bank statement CSV.
    """
    files = [
        f for f in Path(folder).iterdir()
        if f.is_file() and not f.name.startswith(".")
    ]
    if not files:
        logger.info("No files to process in %s", folder)
    return files


def scan_all_stage_folders() -> dict[str, list[Path]]:
    """Scans all stage folders, returning files grouped by source_type and
    by real/synthetic - determined by which folder they're in, not their
    extension or content."""
    return {
        "bank_statement_real": scan_stage_folder(BANK_REAL_STAGE_DIR),
        "bank_statement_synthetic": scan_stage_folder(BANK_SYNTHETIC_STAGE_DIR),
        "receipt_real": scan_stage_folder(RECEIPTS_REAL_STAGE_DIR),
        "receipt_synthetic": scan_stage_folder(RECEIPTS_SYNTHETIC_STAGE_DIR),
    }
