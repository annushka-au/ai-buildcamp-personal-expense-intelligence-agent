"""
Classifies a file arriving in data/stage/ as a receipt (needs extraction)
or a bank/card statement export (tabular, no items to extract) - purely
from its file extension.

No naming convention to remember: a bank export is naturally a .csv/.ofx/
.qif file, a receipt is naturally an image, PDF, or plain text - the file
format itself already carries the answer.
"""

from pathlib import Path

BANK_STATEMENT_EXTENSIONS = {".csv", ".ofx", ".qif"}


def classify_source_type(file_path: str | Path) -> str:
    """Return 'bank_statement' or 'receipt' for a file in data/stage/.

    Defaults to 'receipt' for anything not recognised as a statement
    export - the safer assumption, since a misclassified bank file just
    fails extraction loudly, while a misclassified receipt would silently
    skip extraction it actually needed.
    """
    if Path(file_path).suffix.lower() in BANK_STATEMENT_EXTENSIONS:
        return "bank_statement"
    return "receipt"
