"""
Tests ingest.py's own orchestration (staging bookkeeping, dedup, writing)
for bank-statement CSV ingestion - this version has no document/receipt
upload pipeline.

Runs against the real expense_agent database (nothing mocked at the DB
layer) - each test uses a unique merchant/file name and the cleanup_staged
fixture deletes everything it created afterward.
"""

import uuid

import pytest

import agent
import ingest
from agent import check_duplicate_expense, db_connection, write_expense_record

HOUSEHOLD = "household-1"


def _batch_mock(per_description):
    """Wraps a per-description `desc -> {merchant, category}` callable into
    infer_merchant_and_category_batch's actual signature/return shape (one
    call covering every description in a chunk, returning a dict keyed by
    description - not one call/result per description, which is what
    process_bank_statement now actually calls since the batching change)."""
    def _mock(descriptions, household_id, is_real_data, **_):
        return {d: per_description(d) for d in descriptions}
    return _mock


@pytest.fixture
def cleanup_staged():
    file_names = []
    yield file_names
    with db_connection.cursor() as cur:
        for file_name in file_names:
            cur.execute(
                "DELETE FROM staged_files WHERE file_name = %s RETURNING expense_id, real_expense_id",
                (file_name,),
            )
            for (expense_id, real_expense_id) in cur.fetchall():
                if expense_id:
                    cur.execute("DELETE FROM expenses WHERE id = %s", (expense_id,))
                if real_expense_id:
                    cur.execute("DELETE FROM real_expenses WHERE id = %s", (real_expense_id,))


def test_bank_statement_sends_arrival_and_processed_notifications(
    tmp_path, monkeypatch, cleanup_staged
):
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text(
        "Date,Description,Amount\n"
        "01/11/2026,EFTPOS TEST MERCHANT SYDNEY AU,-42.50\n"
    )

    merchant_name = f"Test Merchant {uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(
        ingest, "infer_merchant_and_category_batch",
        _batch_mock(lambda desc: {"merchant": merchant_name, "category": "groceries"}),
    )

    notifications = []
    monkeypatch.setattr(
        ingest, "notify_file_arrived",
        lambda file_name, source_type, household_id: notifications.append(
            ("arrived", file_name, source_type, household_id)
        ),
    )
    monkeypatch.setattr(
        ingest, "notify_file_processed",
        lambda file_name, household_id, result, notes: notifications.append(
            ("processed", file_name, household_id, result, notes)
        ),
    )

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=False)

    assert notifications[0] == ("arrived", file_name, "bank_statement", HOUSEHOLD)
    assert notifications[1][:4] == ("processed", file_name, HOUSEHOLD, "success")
    assert "1 written" in notifications[1][4]

    with db_connection.cursor() as cur:
        cur.execute("SELECT result FROM staged_files WHERE file_name = %s", (file_name,))
        assert cur.fetchone()[0] == "success"

        cur.execute("SELECT count(*) FROM expenses WHERE merchant = %s", (merchant_name,))
        assert cur.fetchone()[0] == 1


def test_an_interrupted_run_resumes_instead_of_being_skipped_forever(
    tmp_path, monkeypatch, cleanup_staged
):
    """A prior run that never finished (container killed, crash) leaves a
    staged_files row at status='in_progress' with no result - found live
    via a `docker compose down` mid-ingestion. Before the fix,
    _already_staged() treated ANY row (regardless of status) as "done",
    so that file was silently skipped on every future run, forever.
    _stage_file() must reuse that same row (not insert a second one for
    the same file) and process the file for real this time."""
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text(
        "Date,Description,Amount\n"
        "01/11/2026,EFTPOS TEST MERCHANT SYDNEY AU,-42.50\n"
    )

    # Simulate a prior, interrupted attempt - a real row left dangling at
    # in_progress, same shape _stage_file() itself would have written.
    with db_connection.cursor() as cur:
        cur.execute(
            """
            INSERT INTO staged_files
                (household_id, file_name, source_type, arrival_source, status, processing_started_at)
            VALUES (%s, %s, 'bank_statement', 'manual_copy', 'in_progress', now() - interval '1 hour')
            RETURNING id
            """,
            (HOUSEHOLD, file_name),
        )
        stale_id = cur.fetchone()[0]

    merchant_name = f"Test Merchant {uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(
        ingest, "infer_merchant_and_category_batch",
        _batch_mock(lambda desc: {"merchant": merchant_name, "category": "groceries"}),
    )

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=False)

    with db_connection.cursor() as cur:
        cur.execute("SELECT id, status, result FROM staged_files WHERE file_name = %s", (file_name,))
        rows = cur.fetchall()
        assert len(rows) == 1, "retry must reuse the existing row, not insert a second one"
        assert rows[0] == (stale_id, "processed", "success")

        cur.execute("SELECT count(*) FROM expenses WHERE merchant = %s", (merchant_name,))
        assert cur.fetchone()[0] == 1


def test_destination_table_is_set_even_with_multiple_transactions(
    tmp_path, monkeypatch, cleanup_staged
):
    """expense_id/real_expense_id are only set when exactly one
    transaction was written - destination_table must still reliably say
    which table a multi-transaction file's data went into, which is what
    pages/Ingestion.py's monitor page relies on."""
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text(
        "Date,Description,Amount\n"
        "01/11/2026,EFTPOS MERCHANT A SYDNEY AU,-10.00\n"
        "02/11/2026,EFTPOS MERCHANT B SYDNEY AU,-20.00\n"
    )

    merchant_names = [f"Test Merchant {uuid.uuid4().hex[:8]}" for _ in range(2)]
    name_by_description = {}

    def _per_description(desc):
        # Assigns a stable, distinct merchant name per unique description
        # the first time it's seen - order-independent (a batch call gets
        # every description in the chunk at once, not one at a time), but
        # each of the 2 descriptions here still ends up with its own name.
        if desc not in name_by_description:
            name_by_description[desc] = merchant_names[len(name_by_description)]
        return {"merchant": name_by_description[desc], "category": "groceries"}

    monkeypatch.setattr(ingest, "infer_merchant_and_category_batch", _batch_mock(_per_description))
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.1] * 768)

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=True)

    try:
        with db_connection.cursor() as cur:
            cur.execute(
                "SELECT result, destination_table, expense_id, real_expense_id "
                "FROM staged_files WHERE file_name = %s",
                (file_name,),
            )
            result, destination_table, expense_id, real_expense_id = cur.fetchone()
            assert result == "success"
            assert destination_table == "real_expenses"
            assert expense_id is None
            assert real_expense_id is None  # 2 written -> FK not set, by design

            cur.execute(
                "SELECT count(*) FROM real_expenses WHERE merchant = ANY(%s)", (merchant_names,),
            )
            assert cur.fetchone()[0] == 2
    finally:
        with db_connection.cursor() as cur:
            cur.execute("DELETE FROM real_expenses WHERE merchant = ANY(%s)", (merchant_names,))


def test_account_column_is_captured_and_written(tmp_path, monkeypatch, cleanup_staged):
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text(
        "Bank Account,Date,Narrative,Debit Amount\n"
        "Everyday Account,01/11/2026,EFTPOS TEST MERCHANT SYDNEY AU,42.50\n"
    )
    merchant_name = f"Test Merchant {uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(
        ingest, "infer_merchant_and_category_batch",
        _batch_mock(lambda desc: {"merchant": merchant_name, "category": "groceries"}),
    )

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=False)

    with db_connection.cursor() as cur:
        cur.execute("SELECT account FROM expenses WHERE merchant = %s", (merchant_name,))
        assert cur.fetchone()[0] == "Everyday Account"


def test_large_file_is_processed_in_batches_with_progress_notifications(
    tmp_path, monkeypatch, cleanup_staged
):
    """INGEST_BATCH_SIZE (lowered here for a fast test) splits one file's
    transactions into multiple notify_batch_processed calls, so a long
    real-data run gives progress visibility instead of silence until the
    very end."""
    monkeypatch.setattr(ingest, "INGEST_BATCH_SIZE", 2)

    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    merchant_names = [f"Batch Test Merchant {uuid.uuid4().hex[:8]}" for _ in range(5)]
    rows = "\n".join(
        f"{i + 1:02d}/11/2026,EFTPOS MERCHANT{i} SYDNEY AU,-{10 + i}.00" for i in range(5)
    )
    path.write_text("Date,Description,Amount\n" + rows + "\n")

    name_by_description = {}

    def _per_description(desc):
        if desc not in name_by_description:
            name_by_description[desc] = merchant_names[len(name_by_description)]
        return {"merchant": name_by_description[desc], "category": "groceries"}

    monkeypatch.setattr(ingest, "infer_merchant_and_category_batch", _batch_mock(_per_description))
    batch_calls = []
    monkeypatch.setattr(
        ingest, "notify_batch_processed",
        lambda *args: batch_calls.append(args),
    )

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=False)

    try:
        # 5 transactions / batch size 2 -> 3 batches (2, 2, 1)
        assert len(batch_calls) == 3
        assert [c[2] for c in batch_calls] == [1, 2, 3]  # batch_num
        assert [c[3] for c in batch_calls] == [3, 3, 3]  # total_batches
        assert [c[4] for c in batch_calls] == [2, 2, 1]  # written per batch
    finally:
        with db_connection.cursor() as cur:
            cur.execute("DELETE FROM expenses WHERE merchant = ANY(%s)", (merchant_names,))


def test_failed_transactions_are_written_to_a_csv_not_scanned_for_ingestion(
    tmp_path, monkeypatch, cleanup_staged
):
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text(
        "Date,Description,Amount\n"
        "01/11/2026,EFTPOS FAILTEST MERCHANT SYDNEY AU,-99.00\n"
    )
    def _raise(descriptions, household_id, is_real_data, **_):
        raise RuntimeError("boom")

    monkeypatch.setattr(ingest, "infer_merchant_and_category_batch", _raise)
    failed_dir = tmp_path / "failed"
    monkeypatch.setattr(ingest, "FAILED_DIR", failed_dir)

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=False)

    out_path = failed_dir / f"{file_name}.failed.csv"
    assert out_path.exists()
    content = out_path.read_text()
    assert "FAILTEST MERCHANT" in content
    assert "boom" in content

    with db_connection.cursor() as cur:
        cur.execute("SELECT result FROM staged_files WHERE file_name = %s", (file_name,))
        assert cur.fetchone()[0] == "needs_human_review"


def test_list_staged_files_returns_most_recent_first(tmp_path, monkeypatch, cleanup_staged):
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text(
        "Date,Description,Amount\n"
        "01/11/2026,EFTPOS TEST MERCHANT SYDNEY AU,-42.50\n"
    )
    monkeypatch.setattr(
        ingest, "infer_merchant_and_category_batch",
        _batch_mock(lambda desc: {"merchant": "List Test Merchant", "category": "groceries"}),
    )

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=False)

    rows = ingest.list_staged_files(HOUSEHOLD, limit=5)
    assert rows[0]["file_name"] == file_name
    assert rows[0]["destination_table"] == "expenses"
    assert rows[0]["result"] == "success"


def test_list_staged_files_only_shows_the_matching_destination_table(cleanup_staged):
    # Found live: the Imports page showed real-data rows while Demo was
    # selected, because list_staged_files never filtered by is_real_data
    # at all - every row for the household came back regardless.
    demo_file = f"test-filter-demo-{uuid.uuid4().hex[:8]}.csv"
    real_file = f"test-filter-real-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(demo_file)
    cleanup_staged.append(real_file)

    demo_staged_id = ingest._stage_file(HOUSEHOLD, demo_file, "bank_statement")
    ingest._finish_staging(demo_staged_id, "success", destination_table="expenses")
    real_staged_id = ingest._stage_file(HOUSEHOLD, real_file, "bank_statement")
    ingest._finish_staging(real_staged_id, "success", destination_table="real_expenses")

    demo_rows = ingest.list_staged_files(HOUSEHOLD, is_real_data=False)
    real_rows = ingest.list_staged_files(HOUSEHOLD, is_real_data=True)

    assert demo_file in [r["file_name"] for r in demo_rows]
    assert real_file not in [r["file_name"] for r in demo_rows]
    assert real_file in [r["file_name"] for r in real_rows]
    assert demo_file not in [r["file_name"] for r in real_rows]


def test_list_staged_files_defaults_to_demo_when_is_real_data_is_omitted(cleanup_staged):
    real_only_file = f"test-default-real-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(real_only_file)
    staged_id = ingest._stage_file(HOUSEHOLD, real_only_file, "bank_statement")
    ingest._finish_staging(staged_id, "success", destination_table="real_expenses")

    rows = ingest.list_staged_files(HOUSEHOLD)  # is_real_data omitted entirely

    assert real_only_file not in [r["file_name"] for r in rows]


def test_real_bank_statement_same_file_reprocessed_does_not_duplicate(
    tmp_path, monkeypatch, cleanup_staged
):
    """Re-running ingestion over the same already-staged real-data file
    (e.g. a second `uv run python ingest.py` pass, or clicking "Run
    ingestion now" twice) must never double-count a real household's
    spending - _already_staged() is the guard, checked before this test
    even looks at real_expenses."""
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text(
        "Date,Description,Amount\n"
        "01/11/2026,EFTPOS REAL MERCHANT SYDNEY AU,-30.00\n"
    )
    merchant = f"Real Dup Test {uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(
        ingest, "infer_merchant_and_category_batch",
        _batch_mock(lambda desc: {"merchant": merchant, "category": "groceries"}),
    )
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.1] * 768)

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=True)
    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=True)  # same file again

    with db_connection.cursor() as cur:
        cur.execute("SELECT count(*) FROM staged_files WHERE file_name = %s", (file_name,))
        assert cur.fetchone()[0] == 1  # not a second row, not reprocessed at all

        cur.execute("SELECT count(*) FROM real_expenses WHERE merchant = %s", (merchant,))
        assert cur.fetchone()[0] == 1  # not double-written

    # cleanup_staged's teardown deletes this row via staged_files.real_expense_id


def test_real_bank_statement_same_transaction_in_a_different_file_is_marked_duplicate(
    tmp_path, monkeypatch, cleanup_staged
):
    """A real household's bank exports can legitimately overlap in date
    range (e.g. two monthly exports with a shared day) - the same
    transaction arriving under a different file name must still be
    caught as a duplicate against real_expenses, not written a second
    time just because the file name differs from _already_staged()'s
    point of view."""
    merchant = f"Real Dup Test {uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(
        ingest, "infer_merchant_and_category_batch",
        _batch_mock(lambda desc: {"merchant": merchant, "category": "groceries"}),
    )
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.1] * 768)

    csv_text = (
        "Date,Description,Amount\n"
        "01/11/2026,EFTPOS REAL MERCHANT SYDNEY AU,-30.00\n"
    )
    file_a = f"test-statement-{uuid.uuid4().hex[:8]}-a.csv"
    file_b = f"test-statement-{uuid.uuid4().hex[:8]}-b.csv"
    cleanup_staged.append(file_a)
    cleanup_staged.append(file_b)
    path_a = tmp_path / file_a
    path_b = tmp_path / file_b
    path_a.write_text(csv_text)
    path_b.write_text(csv_text)  # different file name, identical transaction

    ingest.process_bank_statement(HOUSEHOLD, path_a, is_real_data=True)
    ingest.process_bank_statement(HOUSEHOLD, path_b, is_real_data=True)

    with db_connection.cursor() as cur:
        cur.execute("SELECT result FROM staged_files WHERE file_name = %s", (file_b,))
        assert cur.fetchone()[0] == "duplicate"

        cur.execute("SELECT count(*) FROM real_expenses WHERE merchant = %s", (merchant,))
        assert cur.fetchone()[0] == 1  # written once, not twice

    # cleanup_staged's teardown deletes this row via file_a's staged_files.real_expense_id


def test_is_real_data_routes_to_local_model_never_cloud(monkeypatch):
    """is_real_data=True must never reach _infer_via_cloud, no matter what
    - this is the actual privacy guarantee (real bank data never touches
    a paid LLM), so it's asserted directly rather than trusting that
    nobody changes the if/else later. _find_similar_examples is stubbed
    out here too - it's a RAG lookup, not part of what this test is
    about, and would otherwise make a real embedding call."""
    cloud_calls = []
    local_calls = []
    monkeypatch.setattr(ingest, "_find_similar_examples", lambda *args, **kwargs: "")
    monkeypatch.setattr(ingest, "_infer_via_cloud", lambda d, instructions: cloud_calls.append(d) or {})
    monkeypatch.setattr(ingest, "_infer_via_local_model", lambda d, instructions: local_calls.append(d) or {})

    ingest.infer_merchant_and_category("real bank line", HOUSEHOLD, is_real_data=True)
    ingest.infer_merchant_and_category("synthetic bank line", HOUSEHOLD, is_real_data=False)

    assert local_calls == ["real bank line"]
    assert cloud_calls == ["synthetic bank line"]


def test_is_real_data_writes_to_real_expenses_with_local_embedding(monkeypatch):
    """A real household's real data must land in real_expenses, embedded
    via the local model (vector(768)) - never in expenses (vector(1536),
    the synthetic/demo table). embed_text_local is mocked here purely for
    test speed/determinism (no live Ollama dependency in the normal test
    run); test_notifications.py-style tests already prove the Ollama HTTP
    call shape elsewhere."""
    monkeypatch.setattr(agent, "embed_text_local", lambda text: [0.0] * 768)

    merchant = f"Real Test Merchant {uuid.uuid4().hex[:8]}"
    expense_id = f"test-real-{uuid.uuid4().hex[:8]}"
    write_expense_record(
        HOUSEHOLD, expense_id, "2026-12-01", merchant, "groceries", "test", 10.0,
        source_type="bank_statement", is_real_data=True,
    )
    try:
        with db_connection.cursor() as cur:
            cur.execute(
                "SELECT vector_dims(embedding) FROM real_expenses WHERE id = %s", (expense_id,),
            )
            assert cur.fetchone()[0] == 768

            cur.execute("SELECT count(*) FROM expenses WHERE id = %s", (expense_id,))
            assert cur.fetchone()[0] == 0

        dup = check_duplicate_expense(HOUSEHOLD, merchant, "2026-12-01", 10.0, is_real_data=True)
        assert dup["is_duplicate"] is True

        not_real = check_duplicate_expense(HOUSEHOLD, merchant, "2026-12-01", 10.0, is_real_data=False)
        assert not_real["is_duplicate"] is False
    finally:
        with db_connection.cursor() as cur:
            cur.execute("DELETE FROM real_expenses WHERE id = %s", (expense_id,))


def test_bank_statement_parse_failure_still_sends_both_notifications(
    tmp_path, monkeypatch, cleanup_staged
):
    file_name = f"test-statement-{uuid.uuid4().hex[:8]}.csv"
    cleanup_staged.append(file_name)
    path = tmp_path / file_name
    path.write_text("not,a,recognizable,bank,export\n1,2,3,4,5\n")

    notifications = []
    monkeypatch.setattr(
        ingest, "notify_file_arrived",
        lambda file_name, source_type, household_id: notifications.append("arrived"),
    )
    monkeypatch.setattr(
        ingest, "notify_file_processed",
        lambda file_name, household_id, result, notes: notifications.append(("processed", result)),
    )

    ingest.process_bank_statement(HOUSEHOLD, path, is_real_data=False)

    assert notifications[0] == "arrived"
    assert notifications[1] == ("processed", "failed")

    with db_connection.cursor() as cur:
        cur.execute("SELECT result FROM staged_files WHERE file_name = %s", (file_name,))
        assert cur.fetchone()[0] == "failed"
