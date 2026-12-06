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


def test_scan_all_stage_folders_groups_by_source_type(tmp_path, monkeypatch):
    bank_dir = tmp_path / "bank_statements"
    receipts_dir = tmp_path / "receipts"
    bank_dir.mkdir()
    receipts_dir.mkdir()
    (bank_dir / "export.csv").touch()
    (receipts_dir / "receipt.jpg").touch()
    (receipts_dir / "receipt2.pdf").touch()

    monkeypatch.setattr(stage_scanner, "BANK_STAGE_DIR", bank_dir)
    monkeypatch.setattr(stage_scanner, "RECEIPTS_STAGE_DIR", receipts_dir)

    result = scan_all_stage_folders()

    assert [f.name for f in result["bank_statement"]] == ["export.csv"]
    assert sorted(f.name for f in result["receipt"]) == ["receipt.jpg", "receipt2.pdf"]
