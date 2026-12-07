"""
Lists files waiting to be processed in the stage folders.

This version only ingests bank-statement CSVs. They're split into real/
and synthetic/ subfolders - which subfolder a file lands in is the
signal for whether it holds a real household's real data (must never
reach a paid cloud LLM) or made-up-but-realistic test data (fine to send
anywhere) - see ingest.py's infer_merchant_and_category(is_real_data).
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


def scan_stage_folder(folder) -> list[Path]:
    """Returns the files currently sitting in a stage folder.

    Logs an info message when the folder is empty, so a scan that finds
    nothing to process is visible - e.g. if this ends up called on a
    schedule and genuinely has no work to do, that should show up in
    logs rather than pass silently. Any dotfile (.gitkeep, macOS's
    .DS_Store, ...) doesn't count as a file to process - confirmed live
    that watch_ingestion.py's poll loop otherwise picks up .DS_Store and
    fails trying to parse it as a bank statement CSV.

    Sorted smallest-first (by byte size), not directory order -
    `Path.iterdir()` returns files in arbitrary OS/filesystem order, not
    sorted. `ingest.py`'s run_ingestion() processes one file fully,
    start to finish, before moving to the next, so if a large file (many
    transactions, each needing its own LLM call) happened to come first
    in that arbitrary order, every smaller file waiting behind it would
    be invisible - no staged_files row at all - until the large one
    finally finished, possibly many minutes later. Confirmed live: a
    ~2KB and a ~25KB file sat completely unprocessed behind a ~106KB file
    that landed first in iterdir() order.
    """
    files = [
        f for f in Path(folder).iterdir()
        if f.is_file() and not f.name.startswith(".")
    ]
    files.sort(key=lambda f: f.stat().st_size)
    if not files:
        logger.info("No files to process in %s", folder)
    return files


def scan_all_stage_folders() -> dict[str, list[Path]]:
    """Scans both bank-statement stage folders, returning files grouped by
    real/synthetic - determined by which folder they're in, not their
    extension or content."""
    return {
        "bank_statement_real": scan_stage_folder(BANK_REAL_STAGE_DIR),
        "bank_statement_synthetic": scan_stage_folder(BANK_SYNTHETIC_STAGE_DIR),
    }
