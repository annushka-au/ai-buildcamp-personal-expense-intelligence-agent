"""
Tests notifications.py in isolation - no real SMTP server, no real email
ever sent. smtplib.SMTP is replaced with a MagicMock in every test that
needs a "configured" state, and module-level config is monkeypatched
directly (notifications.py reads it once at import time, the same pattern
guardrails.py's ALLOWED_NETWORKS uses).
"""

from unittest.mock import MagicMock

import notifications


def _configure(monkeypatch, **overrides):
    defaults = {
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": 587,
        "SMTP_USER": "bot@example.com",
        "SMTP_PASSWORD": "hunter2",
        "EMAIL_TO": "me@example.com",
    }
    for key, value in {**defaults, **overrides}.items():
        monkeypatch.setattr(notifications, key, value)


def test_send_email_skipped_when_not_configured(monkeypatch):
    _configure(monkeypatch, SMTP_HOST=None)
    mock_smtp_class = MagicMock()
    monkeypatch.setattr(notifications.smtplib, "SMTP", mock_smtp_class)

    notifications.send_email("Subject", "Body")

    mock_smtp_class.assert_not_called()


def test_send_email_sends_when_configured(monkeypatch):
    _configure(monkeypatch)
    mock_server = MagicMock()
    mock_smtp_class = MagicMock()
    mock_smtp_class.return_value.__enter__.return_value = mock_server
    monkeypatch.setattr(notifications.smtplib, "SMTP", mock_smtp_class)

    notifications.send_email("Subject", "Body")

    mock_smtp_class.assert_called_once_with("smtp.example.com", 587)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("bot@example.com", "hunter2")
    mock_server.send_message.assert_called_once()
    sent_message = mock_server.send_message.call_args[0][0]
    assert sent_message["Subject"] == "Subject"
    assert sent_message["To"] == "me@example.com"


def test_send_email_failure_is_caught_not_raised(monkeypatch):
    _configure(monkeypatch)
    mock_smtp_class = MagicMock(side_effect=OSError("connection refused"))
    monkeypatch.setattr(notifications.smtplib, "SMTP", mock_smtp_class)

    notifications.send_email("Subject", "Body")  # must not raise


def test_send_email_skips_starttls_when_tls_disabled(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(notifications, "SMTP_USE_TLS", False)
    mock_server = MagicMock()
    mock_smtp_class = MagicMock()
    mock_smtp_class.return_value.__enter__.return_value = mock_server
    monkeypatch.setattr(notifications.smtplib, "SMTP", mock_smtp_class)

    notifications.send_email("Subject", "Body")

    mock_server.starttls.assert_not_called()
    mock_server.login.assert_called_once_with("bot@example.com", "hunter2")


def test_notify_file_arrived_mentions_file_and_household(monkeypatch):
    sent = {}
    monkeypatch.setattr(
        notifications, "send_email", lambda subject, body: sent.update(subject=subject, body=body)
    )

    notifications.notify_file_arrived("statement.csv", "bank_statement", "household-1")

    assert "statement.csv" in sent["subject"]
    assert "household-1" in sent["body"]
    assert "bank_statement" in sent["body"]


def test_notify_file_processed_mentions_result_and_notes(monkeypatch):
    sent = {}
    monkeypatch.setattr(
        notifications, "send_email", lambda subject, body: sent.update(subject=subject, body=body)
    )

    notifications.notify_file_processed(
        "statement.csv", "household-1", "success", "3 transaction(s): 3 written, 0 duplicate(s), 0 failed."
    )

    assert "success" in sent["subject"]
    assert "3 written" in sent["body"]
