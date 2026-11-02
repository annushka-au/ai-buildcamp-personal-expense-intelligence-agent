import pytest

from classify import classify_source_type


@pytest.mark.parametrize("filename,expected", [
    ("bank_export_2026-09.csv", "bank_statement"),
    ("bank_export.ofx", "bank_statement"),
    ("bank_export.qif", "bank_statement"),
    ("receipt_woolworths.pdf", "receipt"),
    ("receipt_photo.jpg", "receipt"),
    ("receipt_photo.heic", "receipt"),
    ("upload-001.txt", "receipt"),
])
def test_classify_source_type(tmp_path, filename, expected):
    # Content never matters here - classify_source_type only reads the
    # extension - so the file is created fresh per test, nothing committed.
    file_path = tmp_path / filename
    file_path.touch()

    assert classify_source_type(file_path) == expected
