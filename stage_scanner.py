"""
Lists files waiting to be processed in the stage folder (data/stage/).
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

STAGE_DIR = Path(__file__).resolve().parent / "data" / "stage"


def scan_stage_folder(folder=STAGE_DIR) -> list[Path]:
    """Returns the files currently sitting in the stage folder.

    Logs an info message when the folder is empty, so a scan that finds
    nothing to process is visible - e.g. if this ends up called on a
    schedule and genuinely has no work to do, that should show up in
    logs rather than pass silently.
    """
    files = [f for f in Path(folder).iterdir() if f.is_file()]
    if not files:
        logger.info("No files to process in %s", folder)
    return files
