import logging

import stage_scanner
from stage_scanner import scan_stage_folder, scan_all_stage_folders


def test_empty_folder_logs_a_message(tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        result = scan_stage_folder(tmp_path)

    assert result == []
    assert "No files to process" in caplog.text


def test_folder_with_files_returns_them_without_logging(tmp_path, caplog):
    (tmp_path / "a.csv").touch()
    (tmp_path / "b.pdf").touch()

    with caplog.at_level(logging.INFO):
        result = scan_stage_folder(tmp_path)

    assert len(result) == 2
    assert "No files to process" not in caplog.text


def test_gitkeep_placeholder_does_not_count_as_a_file(tmp_path, caplog):
    (tmp_path / ".gitkeep").touch()

    with caplog.at_level(logging.INFO):
        result = scan_stage_folder(tmp_path)

    assert result == []
    assert "No files to process" in caplog.text


def test_ds_store_does_not_count_as_a_file(tmp_path):
    """Confirmed live: watch_ingestion.py's poll loop otherwise picks up
    macOS's .DS_Store and fails trying to parse it as a bank statement
    CSV - any dotfile is excluded, not just .gitkeep specifically."""
    (tmp_path / ".DS_Store").touch()
    (tmp_path / "real.csv").touch()

    result = scan_stage_folder(tmp_path)

    assert [f.name for f in result] == ["real.csv"]


def test_scan_all_stage_folders_groups_by_source_type(tmp_path, monkeypatch):
    bank_real_dir = tmp_path / "bank_statements" / "real"
    bank_synthetic_dir = tmp_path / "bank_statements" / "synthetic"
    receipts_real_dir = tmp_path / "receipts" / "real"
    receipts_synthetic_dir = tmp_path / "receipts" / "synthetic"
    bank_real_dir.mkdir(parents=True)
    bank_synthetic_dir.mkdir(parents=True)
    receipts_real_dir.mkdir(parents=True)
    receipts_synthetic_dir.mkdir(parents=True)
    (bank_real_dir / "export.csv").touch()
    (bank_synthetic_dir / "demo.csv").touch()
    (receipts_real_dir / "receipt.jpg").touch()
    (receipts_synthetic_dir / "receipt2.pdf").touch()

    monkeypatch.setattr(stage_scanner, "BANK_REAL_STAGE_DIR", bank_real_dir)
    monkeypatch.setattr(stage_scanner, "BANK_SYNTHETIC_STAGE_DIR", bank_synthetic_dir)
    monkeypatch.setattr(stage_scanner, "RECEIPTS_REAL_STAGE_DIR", receipts_real_dir)
    monkeypatch.setattr(stage_scanner, "RECEIPTS_SYNTHETIC_STAGE_DIR", receipts_synthetic_dir)

    result = scan_all_stage_folders()

    assert [f.name for f in result["bank_statement_real"]] == ["export.csv"]
    assert [f.name for f in result["bank_statement_synthetic"]] == ["demo.csv"]
    assert [f.name for f in result["receipt_real"]] == ["receipt.jpg"]
    assert [f.name for f in result["receipt_synthetic"]] == ["receipt2.pdf"]
