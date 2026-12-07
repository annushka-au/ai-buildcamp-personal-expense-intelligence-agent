from bank_statement import parse_bank_statement_csv

# Fabricated rows written at test time, not a committed data file.
SAMPLE_CSV_CONTENT = """\
Date,Description,Amount
03/08/2026,EFTPOS WOOLWORTHS 2103 SYDNEY AU,-45.20
10/08/2026,UBER *TRIP HELP.UBER.COM,-18.50
15/08/2026,SALARY PAYMENT ACME CORP,2500.00
20/08/2026,BUNNINGS WAREHOUSE ALEXANDRIA,-120.00
"""


def _write_sample_csv(tmp_path):
    path = tmp_path / "sample_bank_statement.csv"
    path.write_text(SAMPLE_CSV_CONTENT)
    return path


def test_parses_spending_rows_only(tmp_path):
    transactions = parse_bank_statement_csv(_write_sample_csv(tmp_path))

    # the salary deposit (positive amount) must be excluded - only spending
    assert len(transactions) == 3
    assert all(t["amount"] > 0 for t in transactions)
    assert not any("SALARY" in t["description"] for t in transactions)


def test_preserves_raw_description_and_date(tmp_path):
    transactions = parse_bank_statement_csv(_write_sample_csv(tmp_path))
    woolworths = next(t for t in transactions if "WOOLWORTHS" in t["description"])

    assert woolworths["date"] == "03/08/2026"
    assert woolworths["description"] == "EFTPOS WOOLWORTHS 2103 SYDNEY AU"
    assert woolworths["amount"] == 45.20


def test_account_is_none_when_the_export_has_no_account_column(tmp_path):
    transactions = parse_bank_statement_csv(_write_sample_csv(tmp_path))

    assert all(t["account"] is None for t in transactions)


def test_flags_internal_transfers_not_real_spending(tmp_path):
    """Confirmed live against a real export: a handful of TFR rows (to a
    term deposit and other own accounts) totalled far more than a normal
    month's spending and inflated the reported total dramatically - these
    must be flagged, not counted as ordinary spending."""
    path = tmp_path / "transfers.csv"
    path.write_text(
        "Date,Description,Debit Amount\n"
        "04/12/2026,WITHDRAWAL ONLINE 100201 TFR Savings Account,5000.00\n"
        "02/12/2026,WITHDRAWAL ONLINE 100202 BPAY Council Rates,350.00\n"
    )

    transactions = parse_bank_statement_csv(path)

    by_desc = {t["description"]: t["is_transfer"] for t in transactions}
    assert by_desc["WITHDRAWAL ONLINE 100201 TFR Savings Account"] is True
    assert by_desc["WITHDRAWAL ONLINE 100202 BPAY Council Rates"] is False


def test_captures_account_column_when_present(tmp_path):
    path = tmp_path / "multi_account.csv"
    path.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount\n"
        "Everyday Account,03/08/2026,EFTPOS WOOLWORTHS 2103 SYDNEY AU,45.20,\n"
        "Credit Card,04/08/2026,UBER *TRIP HELP.UBER.COM,18.50,\n"
    )

    transactions = parse_bank_statement_csv(path)

    accounts = {t["description"]: t["account"] for t in transactions}
    assert accounts["EFTPOS WOOLWORTHS 2103 SYDNEY AU"] == "Everyday Account"
    assert accounts["UBER *TRIP HELP.UBER.COM"] == "Credit Card"
