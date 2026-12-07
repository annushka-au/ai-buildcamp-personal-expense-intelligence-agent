"""
Parses a bank/card statement CSV export into raw transaction dicts.

Bank CSV exports vary in column naming (Date vs Transaction Date,
Description vs Narrative, a single signed Amount column vs separate
Debit/Credit columns), so this normalizes common variants rather than
assuming one fixed bank's exact format.

Deliberately raw: a CSV's "Description" column is usually a messy bank
narrative (e.g. "EFTPOS WOOLWORTHS 2103 SYDNEY AU"), not a clean merchant
name, and there is no category column at all - this is just step one
(get real rows out of the file). Turning a raw description into a
merchant name and a category is a separate step downstream.

Known assumption (adjust once we have a real bank export to check against):
for a single signed Amount column, negative = money out = spending; only
spending rows are returned, incoming payments/deposits are skipped.
"""

import csv
import re
from pathlib import Path

DATE_COLUMNS = {"date", "transaction date", "posted date"}
DESCRIPTION_COLUMNS = {"description", "narrative", "details", "transaction details"}
AMOUNT_COLUMNS = {"amount", "value"}
DEBIT_COLUMNS = {"debit", "debit amount", "withdrawal"}
CREDIT_COLUMNS = {"credit", "credit amount", "deposit"}
# Optional - which account/card a row came from, for households with more
# than one account/card feeding into the same export or the same stage
# folder. None (not an error) if the export doesn't have one.
ACCOUNT_COLUMNS = {"bank account", "account", "account number", "account name", "card"}

# Moving money between a household's own accounts (e.g. "WITHDRAWAL ONLINE
# 100201 TFR Savings Account", "WITHDRAWAL MOBILE 100202 TFR Term Deposit")
# is not spending - confirmed live against a real export: a handful of
# such rows totalled far more than a normal month's spending and inflated
# the reported total dramatically before this was caught. "TFR" (the
# bank's own abbreviation for "transfer") as a whole word is the signal;
# TRANSFER is also matched for exports that spell it out.
TRANSFER_PATTERN = re.compile(r"\b(tfr|transfer)\b", re.IGNORECASE)


def _find_column(headers: dict[str, str], candidates: set[str]) -> str | None:
    return next((headers[c] for c in candidates if c in headers), None)


def parse_bank_statement_csv(file_path) -> list[dict]:
    """Parse a bank statement CSV into raw spending transactions.

    Each returned dict has: date (str, exactly as written in the file),
    description (str, raw bank narrative), amount (float, positive),
    account (str or None - whichever account/card column the export has,
    if any), is_transfer (bool - a transfer between this household's own
    accounts, e.g. to a savings account or term deposit, not real
    spending - see TRANSFER_PATTERN).

    Raises ValueError if the date/description columns can't be found -
    fails loudly rather than silently returning nothing, since that
    usually means an unrecognised export format, not an empty statement.
    """
    path = Path(file_path)

    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = {h.strip().lower(): h for h in reader.fieldnames or []}

        date_col = _find_column(headers, DATE_COLUMNS)
        desc_col = _find_column(headers, DESCRIPTION_COLUMNS)
        amount_col = _find_column(headers, AMOUNT_COLUMNS)
        debit_col = _find_column(headers, DEBIT_COLUMNS)
        credit_col = _find_column(headers, CREDIT_COLUMNS)
        account_col = _find_column(headers, ACCOUNT_COLUMNS)

        if not date_col or not desc_col:
            raise ValueError(
                f"Could not find date/description columns in {path.name}; "
                f"found columns: {reader.fieldnames}"
            )

        transactions = []
        for row in reader:
            amount, is_spend = _extract_amount(row, amount_col, debit_col, credit_col)
            if amount is None or not is_spend:
                continue

            description = row[desc_col].strip()
            transactions.append({
                "date": row[date_col].strip(),
                "description": description,
                "amount": amount,
                "account": row[account_col].strip() if account_col else None,
                "is_transfer": bool(TRANSFER_PATTERN.search(description)),
            })

    return transactions


def _extract_amount(
    row: dict, amount_col: str | None, debit_col: str | None, credit_col: str | None
) -> tuple[float | None, bool]:
    """Returns (amount, is_spend). amount is None if the row has no usable value."""
    if amount_col:
        raw = row.get(amount_col, "").replace(",", "").strip()
        if not raw:
            return None, False
        value = float(raw)
        return abs(value), value < 0

    if debit_col and row.get(debit_col, "").strip():
        return abs(float(row[debit_col].replace(",", ""))), True

    if credit_col and row.get(credit_col, "").strip():
        return abs(float(row[credit_col].replace(",", ""))), False

    return None, False
