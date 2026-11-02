import logging

from stage_scanner import scan_stage_folder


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
