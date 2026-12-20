"""Persistence unit tests: schema, lifecycle, constraints, stored-data validation (PER-001 to PER-011,
PER-028, PER-038 to PER-040).

Real SQLite files in temporary directories. Expected values are literals written here, and every
database observation uses an independent plain-SQL connection, not the classes under test.
"""

from __future__ import annotations

import ast
import sqlite3
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from awre.deduplication.registry import (
    IdempotencyKeyExistsError,
    RecordExistsError,
    RegistryError,
)
from awre.persistence import (
    Database,
    NotAnAwreDatabaseError,
    SchemaVersionError,
    StoredDataError,
    open_stores,
)
from awre.persistence.errors import DatabaseOperationError, IntegrityViolationError
from awre.persistence.migrations import Migration, apply_migrations
from awre.workflows.ledger import LedgerError
from tests.persistence_helpers import (
    build_persistent_harness,
    count,
    make_execution,
    make_record,
    query,
    raw_reader,
)
from tests.workflow_helpers import CONFLICT_AMOUNT, OVERBILLED

REPO_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_TABLES = {
    "schema_migrations",
    "invoice_records",
    "deduplication_executions",
    "workflow_executions",
    "workflow_events",
    "review_items",
    # Schema version 2 (Day 003 Task 002, REQ-046)
    "review_states",
    "review_decisions",
    # Schema version 3 (Day 004 Task 001, REQ-066)
    "extraction_provenance",
}
EXPECTED_INDEXES = {
    "idx_review_states_state",
    "idx_review_decisions_item",
    "idx_dedup_registered_record",
    "idx_dedup_existing_record",
    "idx_workflow_dedup_execution",
    "idx_workflow_outcome",
    "idx_review_existing_record",
}


def tables(path: Path) -> set[str]:
    rows = query(
        path,
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
    )
    return {row[0] for row in rows}


def rw(path: Path) -> sqlite3.Connection:
    """A plain read-write connection, foreign keys OFF, used to tamper with or probe the file."""

    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


# ------------------------------------------------------------------ PER-001 to PER-003


def test_per_001_new_database_has_the_documented_tables_indexes_and_version(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    assert not path.exists()
    assert Database(path).initialize() == 3

    assert tables(path) == EXPECTED_TABLES
    indexes = {
        row[0]
        for row in query(
            path,
            "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'",
        )
    }
    assert indexes == EXPECTED_INDEXES
    rows = query(path, "SELECT version, name FROM schema_migrations")
    assert [tuple(row) for row in rows] == [
        (1, "initial persistence schema"),
        (2, "review state and decision history"),
        (3, "extraction provenance"),
    ]
    # WAL mode is persistent in the file, so an independent connection sees it.
    assert query(path, "PRAGMA journal_mode")[0][0] == "wal"


def test_per_002_repeated_initialization_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    Database(path).initialize()
    stores = open_stores(path)
    stores.registry.transaction  # noqa: B018 - the store exists
    record = make_record(1)
    with stores.registry.transaction() as tx:
        tx.add_record(record)
        tx.store_execution(make_execution(record))
    stores.close()

    schema_before = [
        tuple(r)
        for r in query(path, "SELECT type, name, sql FROM sqlite_master ORDER BY name")
    ]
    applied_before = [tuple(r) for r in query(path, "SELECT * FROM schema_migrations")]
    for _ in range(3):
        assert Database(path).initialize() == 3
    assert [
        tuple(r)
        for r in query(path, "SELECT type, name, sql FROM sqlite_master ORDER BY name")
    ] == schema_before
    assert [
        tuple(r) for r in query(path, "SELECT * FROM schema_migrations")
    ] == applied_before
    assert count(path, "invoice_records") == 1
    assert Database(path).schema_version() == 3


def test_per_003_newer_schema_is_rejected_without_modification(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    Database(path).initialize()
    conn = rw(path)
    conn.execute(
        "INSERT INTO schema_migrations VALUES (4, 'future', ?, '2030-01-01T00:00:00+00:00')",
        ("b" * 64,),
    )
    conn.close()
    before = [
        tuple(r)
        for r in query(path, "SELECT * FROM schema_migrations ORDER BY version")
    ]

    with pytest.raises(SchemaVersionError, match="newer"):
        Database(path).initialize()
    assert [
        tuple(r)
        for r in query(path, "SELECT * FROM schema_migrations ORDER BY version")
    ] == before
    assert tables(path) == EXPECTED_TABLES


def test_per_003_tampered_migration_record_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    Database(path).initialize()
    conn = rw(path)
    conn.execute(
        "UPDATE schema_migrations SET checksum = ? WHERE version = 1", ("c" * 64,)
    )
    conn.close()

    with pytest.raises(SchemaVersionError, match="checksum"):
        Database(path).initialize()
    assert (
        query(path, "SELECT checksum FROM schema_migrations")[0][0] == "c" * 64
    )  # untouched, not "repaired"


def test_per_003_foreign_database_is_rejected_and_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "other.db"
    conn = rw(path)
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
    conn.execute("INSERT INTO notes (body) VALUES ('keep me')")
    conn.close()

    with pytest.raises(NotAnAwreDatabaseError):
        Database(path).initialize()
    assert tables(path) == {"notes"}
    assert [tuple(r) for r in query(path, "SELECT body FROM notes")] == [("keep me",)]


def test_per_003_a_file_that_is_not_a_database_is_rejected_and_not_overwritten(
    tmp_path: Path,
) -> None:
    path = tmp_path / "not-a-db.db"
    payload = b"this is plainly not a sqlite database file " * 10
    path.write_bytes(payload)

    with pytest.raises(StoredDataError):
        Database(path).initialize()
    assert path.read_bytes() == payload


def test_per_003_a_failing_migration_rolls_back_completely(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    broken = (
        Migration(
            1, "broken", ("CREATE TABLE first_table (x INTEGER)", "THIS IS NOT SQL")
        ),
    )
    conn = Database(path).connect()
    try:
        with pytest.raises(DatabaseOperationError, match="rolled back"):
            apply_migrations(conn, broken)
    finally:
        conn.close()
    assert tables(path) == set()


def test_database_rejects_memory_and_empty_paths() -> None:
    for bad in (":memory:", "", "file:shared?mode=memory&cache=shared"):
        with pytest.raises(ValueError):
            Database(bad)
    with pytest.raises(ValueError):
        Database("x.db", busy_timeout_ms=-1)


# ------------------------------------------------------------------ PER-004, PER-008


def test_per_004_a_registered_invoice_survives_close_and_reopen(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    record = make_record(1, amount=Decimal("1250.00"))
    stores = open_stores(path)
    with stores.registry.transaction() as tx:
        tx.add_record(record)
        tx.store_execution(make_execution(record))
    stores.close()

    reopened = open_stores(path)
    try:
        with reopened.registry.transaction() as tx:
            loaded = tx.find_record_by_identity(record.identity.digest)
            by_hash = tx.find_record_by_content_hash(record.content_sha256)
            assert tx.record_count() == 1
        assert loaded == record
        assert by_hash == record
        assert loaded is not None
        assert loaded.facts.total_amount == Decimal("1250.00")
        assert loaded.evidence[0].original_quote == "Total: 1250.00 USD"
        assert loaded.registered_with_idempotency_key == "key-1"
    finally:
        reopened.close()

    rows = query(
        path,
        "SELECT record_id, invoice_id, currency, total_amount FROM invoice_records",
    )
    assert [tuple(r) for r in rows] == [("rec-1", "INV-1", "USD", "1250.00")]


@pytest.mark.parametrize(
    "text",
    [
        "1250.00",
        "1250.0",
        "1250",
        "0.10",
        "1250.123456",
        "0.000001",
        "99999999999999999999.99",
    ],
)
def test_per_008_decimal_values_round_trip_exactly(tmp_path: Path, text: str) -> None:
    path = tmp_path / "awre.db"
    record = make_record(1, amount=Decimal(text))
    stores = open_stores(path)
    with stores.registry.transaction() as tx:
        tx.add_record(record)
        tx.store_execution(make_execution(record))
    stores.close()

    # The stored text is the exact decimal text, not a float rendering.
    row = query(path, "SELECT total_amount, typeof(total_amount) FROM invoice_records")[
        0
    ]
    assert (row[0], row[1]) == (text, "text")
    reopened = open_stores(path)
    try:
        with reopened.registry.transaction() as tx:
            loaded = tx.find_record_by_identity(record.identity.digest)
    finally:
        reopened.close()
    assert loaded is not None
    assert str(loaded.facts.total_amount) == text
    assert loaded.facts.total_amount == Decimal(text)


def test_per_008_the_database_rejects_a_blob_or_null_amount(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    Database(path).initialize()
    conn = Database(path).connect()
    try:
        for bad in (b"1250.00", None):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO invoice_records VALUES ('r', ?, ?, 'd', 'v', 'i', 'n', 'i', 'c', 'USD', ?, "
                    "'2026-02-01', 'vr', 'e', 'k', '[]')",
                    ("1" * 64, "2" * 64, bad),
                )
    finally:
        conn.close()
    assert count(path, "invoice_records") == 0


def test_per_008_the_serializer_only_ever_binds_exact_decimal_text() -> None:
    # SQLite's TEXT affinity would silently turn a bound float into text, so the database cannot
    # catch a float. The protection is that the serializer binds a str, never a float or int.
    from awre.persistence.serialization import invoice_record_to_row

    row = invoice_record_to_row(make_record(1, amount=Decimal("1250.10")))
    assert "1250.10" in row
    assert not any(isinstance(item, float) for item in row)
    assert [item for item in row if item == "1250.10"] == ["1250.10"]


def test_per_008_money_text_in_exponent_form_is_refused_on_write() -> None:
    from awre.persistence.serialization import decimal_to_text

    with pytest.raises(StoredDataError):
        decimal_to_text(Decimal("1E+3"))
    with pytest.raises(StoredDataError):
        decimal_to_text(Decimal("NaN"))
    assert decimal_to_text(Decimal("-0.50")) == "-0.50"


# ------------------------------------------------------------------ PER-009 to PER-011


def test_per_009_foreign_keys_are_enforced_on_every_connection(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    database = Database(path)
    database.initialize()
    for _ in range(2):
        conn = database.connect()
        try:
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                conn.execute(
                    "INSERT INTO workflow_events VALUES ('missing', 1, 'INGESTION', NULL, 'RECEIVED', "
                    "'RECEIVED', 'PASSED', '[]', NULL, 0)"
                )
        finally:
            conn.close()
    assert count(path, "workflow_events") == 0


def test_per_009_a_deferred_foreign_key_is_checked_at_commit(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    database = Database(path)
    database.initialize()
    conn = database.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        # The referenced deduplication execution does not exist. Deferred: accepted now, refused at COMMIT.
        conn.execute(
            "INSERT INTO invoice_records VALUES ('r', ?, ?, 'd', 'v', 'i', 'n', 'i', 'c', 'USD', '1.00', "
            "'2026-02-01', 'vr', 'missing-exec', 'k', '[]')",
            ("1" * 64, "2" * 64),
        )
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conn.execute("COMMIT")
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    assert count(path, "invoice_records") == 0


def test_per_010_the_database_rejects_a_second_record_with_the_same_business_identity(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    stores = open_stores(path)
    first = make_record(1)
    with stores.registry.transaction() as tx:
        tx.add_record(first)
        tx.store_execution(make_execution(first))
    # Same identity, different content hash. The service normally prevents this, so go around it.
    clash = make_record(2).model_copy(update={"identity": first.identity})
    # The clash is otherwise complete (its dedup result is stored too), so no foreign key can
    # refuse it: only the UNIQUE constraint on the identity digest can.
    with pytest.raises(RecordExistsError):
        with stores.registry.transaction() as tx:
            tx.add_record(clash)
            tx.store_execution(make_execution(clash))
    stores.close()
    assert count(path, "invoice_records") == 1
    assert count(path, "deduplication_executions") == 1
    assert query(path, "SELECT record_id FROM invoice_records")[0][0] == "rec-1"

    conn = Database(path).connect()
    try:
        conn.execute(
            "BEGIN"
        )  # inside a transaction the deferred foreign key cannot interfere
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(
                "INSERT INTO invoice_records VALUES ('r2', ?, ?, 'd', 'v', 'i', 'n', 'i', 'c', 'USD', '1.00', "
                "'2026-02-01', 'vr', 'e', 'k', '[]')",
                ("9" * 64, first.identity.digest),
            )
        conn.execute("ROLLBACK")
    finally:
        conn.close()


def test_per_011_the_database_rejects_a_second_record_with_the_same_content_hash(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    stores = open_stores(path)
    first = make_record(1)
    with stores.registry.transaction() as tx:
        tx.add_record(first)
        tx.store_execution(make_execution(first))
    clash = make_record(2).model_copy(update={"content_sha256": first.content_sha256})
    with pytest.raises(RecordExistsError):
        with stores.registry.transaction() as tx:
            tx.add_record(clash)
            tx.store_execution(make_execution(clash))
    stores.close()
    assert count(path, "invoice_records") == 1
    assert count(path, "deduplication_executions") == 1

    conn = Database(path).connect()
    try:
        conn.execute("BEGIN")
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(
                "INSERT INTO invoice_records VALUES ('r2', ?, ?, 'd', 'v', 'i', 'n', 'i', 'c', 'USD', '1.00', "
                "'2026-02-01', 'vr', 'e', 'k', '[]')",
                (first.content_sha256, "8" * 64),
            )
        conn.execute("ROLLBACK")
    finally:
        conn.close()


def test_a_second_result_under_one_invoice_level_key_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    stores = open_stores(path)
    first = make_record(1)
    with stores.registry.transaction() as tx:
        tx.add_record(first)
        tx.store_execution(make_execution(first))
    second = make_record(2)
    with pytest.raises(IdempotencyKeyExistsError):
        with stores.registry.transaction() as tx:
            tx.store_execution(make_execution(second, key="key-1"))
    stores.close()
    assert count(path, "deduplication_executions") == 1


def test_registry_transaction_rolls_back_everything_on_an_exception(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    stores = open_stores(path)
    record = make_record(1)
    with pytest.raises(RuntimeError, match="boom"):
        with stores.registry.transaction() as tx:
            tx.add_record(record)
            tx.store_execution(make_execution(record))
            raise RuntimeError("boom")
    assert stores.registry.record_count() == 0
    stores.close()
    assert count(path, "invoice_records") == 0
    assert count(path, "deduplication_executions") == 0


def test_the_database_rejects_a_dedup_result_that_contradicts_its_classification(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    Database(path).initialize()
    conn = Database(path).connect()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            # NEW_INVOICE without a registered record is contradictory.
            conn.execute(
                "INSERT INTO deduplication_executions VALUES ('e', 'k', ?, 'p', 'NEW_INVOICE', 'd', ?, NULL, NULL, '{}')",
                ("a" * 64, "b" * 64),
            )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            # A non-terminal classification is never stored.
            conn.execute(
                "INSERT INTO deduplication_executions VALUES ('e', 'k', ?, 'p', 'DEDUPLICATION_FAILED', 'd', ?, "
                "NULL, NULL, '{}')",
                ("a" * 64, "b" * 64),
            )
    finally:
        conn.close()


# ------------------------------------------------------------------ PER-028 tampering


def _populated(tmp_path: Path) -> Path:
    """A database holding a conflict (with a review item) and a business exception."""

    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    h.run(key="first")
    h.run(invoice=CONFLICT_AMOUNT, key="second")
    h.run(invoice=OVERBILLED, key="third")
    stores.close()
    return path


TAMPERS = [
    (
        "invoice total is not a number",
        "UPDATE invoice_records SET total_amount = 'not-a-number'",
        "registry",
    ),
    (
        "invoice evidence is not JSON",
        "UPDATE invoice_records SET evidence_json = '{broken'",
        "registry",
    ),
    (
        "invoice identity digest disagrees with its keys",
        "UPDATE invoice_records SET identity_digest = '"
        + "f" * 64
        + "' WHERE rowid = (SELECT MIN(rowid) FROM invoice_records)",
        "registry",
    ),
    (
        "invoice exponent notation",
        "UPDATE invoice_records SET total_amount = '1.25E+3'",
        "registry",
    ),
    (
        "dedup report is empty",
        "UPDATE deduplication_executions SET report_json = '{}'",
        "registry-exec",
    ),
    (
        "workflow result is not JSON",
        "UPDATE workflow_executions SET result_json = 'not json'",
        "ledger",
    ),
    (
        "workflow outcome column disagrees with its result",
        "UPDATE workflow_executions SET routing_outcome = 'BUSINESS_EXCEPTION' WHERE routing_outcome = 'READY_FOR_HUMAN_REVIEW'",
        "ledger",
    ),
    (
        "workflow fingerprint column disagrees with its result",
        "UPDATE workflow_executions SET request_fingerprint = '" + "0" * 64 + "'",
        "ledger",
    ),
    (
        "workflow event sequence has a gap",
        "UPDATE workflow_events SET sequence = 99 WHERE sequence = 9",
        "ledger",
    ),
    (
        "a workflow event is missing",
        "DELETE FROM workflow_events WHERE sequence = 3",
        "ledger",
    ),
    (
        "review item is not JSON",
        "UPDATE review_items SET item_json = '[1, 2'",
        "review",
    ),
    (
        "review item disagrees with its column",
        "UPDATE review_items SET exception_category = 'MISSING_INFORMATION' WHERE exception_category IS NULL OR exception_category <> 'MISSING_INFORMATION'",
        "review",
    ),
]


@pytest.mark.parametrize(
    ("label", "sql", "where"), TAMPERS, ids=[t[0] for t in TAMPERS]
)
def test_per_028_malformed_or_inconsistent_stored_data_is_rejected_on_load(
    tmp_path: Path, label: str, sql: str, where: str
) -> None:
    path = _populated(tmp_path)
    conn = rw(path)  # foreign keys off, so only the loader's validation can notice
    try:
        changed = conn.execute(sql).rowcount
    except sqlite3.IntegrityError:
        pytest.fail(
            f"the tamper itself was blocked by a constraint, so it does not test loading: {label}"
        )
    finally:
        conn.close()
    assert changed >= 1

    stores = open_stores(path)
    try:
        if where == "registry":
            with pytest.raises(RegistryError):
                with stores.registry.transaction() as tx:
                    first = query(
                        path,
                        "SELECT content_sha256 FROM invoice_records ORDER BY rowid",
                    )[0][0]
                    tx.find_record_by_content_hash(first)
        elif where == "registry-exec":
            with pytest.raises(RegistryError):
                with stores.registry.transaction() as tx:
                    key = query(
                        path,
                        "SELECT idempotency_key FROM deduplication_executions ORDER BY rowid",
                    )[0][0]
                    tx.get_execution(key)
        elif where == "ledger":
            with pytest.raises(LedgerError):
                stores.ledger.get("first")
        else:
            with pytest.raises(LedgerError):
                stores.ledger.review_items()
    finally:
        stores.close()


def test_per_028_a_tampered_row_is_not_treated_as_a_replay(tmp_path: Path) -> None:
    path = _populated(tmp_path)
    conn = rw(path)
    conn.execute(
        "UPDATE workflow_executions SET result_json = 'not json' WHERE idempotency_key = 'first'"
    )
    conn.close()
    h, stores = build_persistent_harness(path)
    try:
        result = h.run(key="first")
    finally:
        stores.close()
    assert result.routing_outcome.value == "RETRYABLE_FAILURE"
    assert result.reason_codes[0] == "LEDGER_FAILURE"
    assert h.provider.call_count == 0  # fail closed before any provider call


def test_the_database_rejects_a_workflow_row_that_claims_approval_or_payment(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    h.run(key="first")
    stores.close()
    conn = Database(path).connect()
    try:
        for column in ("financial_approval", "payment_action", "retry_eligible"):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                conn.execute(f"UPDATE workflow_executions SET {column} = 1")  # noqa: S608 - fixed names
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            conn.execute("UPDATE review_items SET financial_approval = 1")
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            conn.execute("UPDATE review_items SET recommendation_only = 0")
    finally:
        conn.close()
    assert query(
        path, "SELECT financial_approval, payment_action FROM workflow_executions"
    )[0][:] == (0, 0)


# ------------------------------------------------------------------ PER-038


HOSTILE = "Robert'); DROP TABLE invoice_records;--"
QUOTE = 'He said "pay now"\nline two \u00e9\u4e2d\u6587 \\ backslash; -- comment /* x */ %s ?'


def test_per_038_hostile_text_is_stored_and_returned_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    record = make_record(
        1, vendor=HOSTILE, invoice_id="INV'; DELETE FROM review_items; --", quote=QUOTE
    )
    stores = open_stores(path)
    with stores.registry.transaction() as tx:
        tx.add_record(record)
        tx.store_execution(make_execution(record))
    stores.close()

    assert tables(path) == EXPECTED_TABLES  # nothing was dropped
    row = query(path, "SELECT vendor_name, invoice_id FROM invoice_records")[0]
    assert (row[0], row[1]) == (HOSTILE, "INV'; DELETE FROM review_items; --")
    reopened = open_stores(path)
    try:
        with reopened.registry.transaction() as tx:
            loaded = tx.find_record_by_identity(record.identity.digest)
    finally:
        reopened.close()
    assert loaded == record
    assert loaded is not None
    assert loaded.evidence[0].original_quote == QUOTE


def test_per_038_hostile_idempotency_keys_are_bound_parameters(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    stores = open_stores(path)
    try:
        assert stores.ledger.get("x' OR '1'='1") is None
        assert stores.ledger.get("'; DROP TABLE workflow_executions; --") is None
        with stores.registry.transaction() as tx:
            assert tx.get_execution("x' OR '1'='1") is None
    finally:
        stores.close()
    assert tables(path) == EXPECTED_TABLES


# ------------------------------------------------------------------ PER-039, PER-040


def test_per_039_database_files_journals_and_wal_files_are_ignored_by_git() -> None:
    lines = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    for pattern in (
        "*.db",
        "*.sqlite",
        "*.sqlite3",
        "*.db-journal",
        "*.db-wal",
        "*.db-shm",
    ):
        assert pattern in lines, pattern
    if (REPO_ROOT / ".git").exists():
        names = [
            "awre.db",
            "awre.db-wal",
            "awre.db-shm",
            "awre.db-journal",
            "x.sqlite",
            "x.sqlite3-wal",
        ]
        done = subprocess.run(
            ["git", "check-ignore", "--no-index", *names],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        assert set(done.stdout.split()) == set(names)


def test_per_039_no_database_artifact_is_tracked_by_git() -> None:
    if not (REPO_ROOT / ".git").exists():
        pytest.skip(
            "not a git checkout"
        )  # pragma: no cover - environment gate, not a weakened assertion
    done = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    suffixes = (".db", ".sqlite", ".sqlite3", "-wal", "-shm", "-journal")
    assert [name for name in done.stdout.splitlines() if name.endswith(suffixes)] == []


DOMAIN_PACKAGES = (
    "business",
    "deduplication",
    "extraction",
    "ingestion",
    "pipeline",
    "schemas",
    "validation",
    "workflows",
)


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            found.add(node.module)
    return found


def test_per_040_domain_routing_and_workflow_modules_do_not_import_sqlite() -> None:
    offenders = []
    scanned = 0
    for package in DOMAIN_PACKAGES:
        for path in (REPO_ROOT / "src" / "awre" / package).rglob("*.py"):
            scanned += 1
            for name in _imports(path):
                if name == "sqlite3" or name.startswith(
                    ("sqlite3.", "awre.persistence")
                ):
                    offenders.append((path.name, name))
    assert scanned > 30
    assert offenders == []


def test_per_040_only_the_persistence_package_imports_sqlite() -> None:
    importers = {
        path.relative_to(REPO_ROOT / "src").as_posix()
        for path in (REPO_ROOT / "src").rglob("*.py")
        if "sqlite3" in _imports(path)
    }
    assert importers <= {
        "awre/persistence/database.py",
        "awre/persistence/errors.py",
        "awre/persistence/ledger.py",
        "awre/persistence/migrations.py",
        "awre/persistence/reads.py",
        "awre/persistence/registry.py",
        "awre/persistence/reviews.py",
        "awre/persistence/serialization.py",
        "awre/persistence/unit_of_work.py",
    }
    assert "awre/persistence/database.py" in importers


def test_integrity_violation_error_is_a_persistence_error_not_a_success() -> None:
    assert issubclass(IntegrityViolationError, Exception)
    with pytest.raises(IntegrityViolationError):
        raise IntegrityViolationError("x")


def test_raw_reader_is_really_read_only(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    Database(path).initialize()
    with raw_reader(path) as conn:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM schema_migrations")
