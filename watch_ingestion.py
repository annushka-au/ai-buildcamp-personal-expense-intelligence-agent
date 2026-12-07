"""
Long-running automatic file watcher for data/stage/ - closes the gap
ARCHITECTURE.md used to note ("today, ingest.py is an on-demand pass,
not a watcher"). Polls every WATCH_INTERVAL_SECONDS and calls
run_ingestion for one household each time, so dropping a file into
data/stage/bank_statements/{real,synthetic}/ or data/stage/receipts/
gets picked up and processed automatically - no manual `uv run python
ingest.py` or clicking "Run ingestion now" needed.

Polling, not filesystem events (inotify/FSEvents via the `watchdog`
package) - simpler, no new dependency, and run_ingestion() is already
idempotent (scan_all_stage_folders + _already_staged skip anything
already processed), so calling it repeatedly costs nothing extra beyond
the scan itself when there's nothing new.

Usage:
    uv run python watch_ingestion.py household-1
Stop with Ctrl+C.
"""

import logging
import os
import sys
import time

from dotenv import load_dotenv

load_dotenv(override=True)

from ingest import run_ingestion

WATCH_INTERVAL_SECONDS = int(os.getenv("WATCH_INTERVAL_SECONDS", "10"))

logger = logging.getLogger(__name__)


def watch(household_id):
    logger.info(
        "Watching data/stage/ for %s every %ss - Ctrl+C to stop",
        household_id, WATCH_INTERVAL_SECONDS,
    )
    while True:
        run_ingestion(household_id)
        time.sleep(WATCH_INTERVAL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) != 2:
        sys.exit("Usage: python watch_ingestion.py <household_id>")
    try:
        watch(sys.argv[1])
    except KeyboardInterrupt:
        logger.info("Stopped.")
