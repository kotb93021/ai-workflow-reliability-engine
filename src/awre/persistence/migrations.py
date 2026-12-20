"""Schema migrations (REQ-036, ADR-017).

The ``schema_migrations`` table is the source of truth for the schema version. Each
applied migration stores a checksum of its SQL, so an edited historical migration is
detected. Initialization is deterministic and repeatable:

* a new, empty database gets every migration, in one transaction;
* an existing AWRE database at the current version is left untouched;
* a database with a newer version, an unknown or tampered migration record, or foreign
  tables and no AWRE history is rejected, and nothing is modified or recreated.

Migration SQL is constant text. No value from outside this module is ever interpolated
into it.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from awre.persistence.errors import (
    DatabaseOperationError,
    NotAnAwreDatabaseError,
    SchemaVersionError,
)

STORED_WORKFLOW_OUTCOMES = (
    "READY_FOR_HUMAN_REVIEW",
    "SOURCE_VERIFICATION_REQUIRED",
    "BUSINESS_EXCEPTION",
    "DUPLICATE_BLOCKED",
    "DUPLICATE_CONFLICT",
)
REVIEW_ITEM_OUTCOMES_SQL = (
    "READY_FOR_HUMAN_REVIEW",
    "SOURCE_VERIFICATION_REQUIRED",
    "BUSINESS_EXCEPTION",
    "DUPLICATE_CONFLICT",
)
STORED_DEDUP_CLASSIFICATIONS = (
    "NEW_INVOICE",
    "EXACT_FILE_DUPLICATE",
    "BUSINESS_DUPLICATE",
    "CONFLICTING_DUPLICATE",
)


def _in_list(values: tuple[str, ...]) -> str:
    return ", ".join("'" + value + "'" for value in values)


_V1_STATEMENTS: tuple[str, ...] = (
    # Invoice identity. Money is exact decimal text: the CHECK rejects a REAL or INTEGER.
    """
    CREATE TABLE invoice_records (
        record_id TEXT NOT NULL PRIMARY KEY CHECK (length(record_id) > 0),
        content_sha256 TEXT NOT NULL UNIQUE CHECK (length(content_sha256) = 64),
        identity_digest TEXT NOT NULL UNIQUE CHECK (length(identity_digest) = 64),
        document_id TEXT NOT NULL CHECK (length(document_id) > 0),
        vendor_key TEXT NOT NULL CHECK (length(vendor_key) > 0),
        invoice_key TEXT NOT NULL CHECK (length(invoice_key) > 0),
        vendor_name TEXT NOT NULL,
        invoice_id TEXT NOT NULL,
        contract_reference TEXT NOT NULL,
        currency TEXT NOT NULL,
        total_amount TEXT NOT NULL CHECK (typeof(total_amount) = 'text' AND length(total_amount) > 0),
        invoice_date TEXT NOT NULL,
        verification_run_id TEXT NOT NULL,
        registered_by_execution_id TEXT NOT NULL
            REFERENCES deduplication_executions (execution_id) DEFERRABLE INITIALLY DEFERRED,
        registered_with_idempotency_key TEXT NOT NULL,
        evidence_json TEXT NOT NULL
    )
    """,
    # Invoice-level deduplication results, under the invoice-level idempotency key namespace.
    f"""
    CREATE TABLE deduplication_executions (
        execution_id TEXT NOT NULL PRIMARY KEY CHECK (length(execution_id) > 0),
        idempotency_key TEXT NOT NULL UNIQUE CHECK (length(idempotency_key) > 0),
        request_fingerprint TEXT NOT NULL CHECK (length(request_fingerprint) = 64),
        policy_version TEXT NOT NULL,
        classification TEXT NOT NULL CHECK (classification IN ({_in_list(STORED_DEDUP_CLASSIFICATIONS)})),
        document_id TEXT NOT NULL,
        content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64),
        registered_record_id TEXT REFERENCES invoice_records (record_id),
        existing_record_id TEXT REFERENCES invoice_records (record_id),
        report_json TEXT NOT NULL,
        CHECK ((classification = 'NEW_INVOICE') = (registered_record_id IS NOT NULL)),
        CHECK ((classification = 'NEW_INVOICE') = (existing_record_id IS NULL))
    )
    """,
    # Terminal workflow results, under the workflow-level idempotency key namespace.
    f"""
    CREATE TABLE workflow_executions (
        workflow_execution_id TEXT NOT NULL PRIMARY KEY CHECK (length(workflow_execution_id) > 0),
        idempotency_key TEXT NOT NULL UNIQUE CHECK (length(idempotency_key) > 0),
        request_fingerprint TEXT NOT NULL CHECK (length(request_fingerprint) = 64),
        routing_outcome TEXT NOT NULL CHECK (routing_outcome IN ({_in_list(STORED_WORKFLOW_OUTCOMES)})),
        final_state TEXT NOT NULL CHECK (final_state = 'ROUTED'),
        workflow_policy_version TEXT NOT NULL,
        business_policy_version TEXT NOT NULL,
        dedup_policy_version TEXT NOT NULL,
        contract_sha256 TEXT NOT NULL CHECK (length(contract_sha256) = 64),
        invoice_sha256 TEXT NOT NULL CHECK (length(invoice_sha256) = 64),
        contract_document_id TEXT NOT NULL,
        invoice_document_id TEXT NOT NULL,
        deduplication_execution_id TEXT REFERENCES deduplication_executions (execution_id),
        review_item_id TEXT REFERENCES review_items (review_item_id) DEFERRABLE INITIALLY DEFERRED,
        retry_eligible INTEGER NOT NULL CHECK (retry_eligible = 0),
        requires_intervention INTEGER NOT NULL CHECK (requires_intervention IN (0, 1)),
        duration_ms INTEGER NOT NULL CHECK (duration_ms >= 0),
        financial_approval INTEGER NOT NULL CHECK (financial_approval = 0),
        payment_action INTEGER NOT NULL CHECK (payment_action = 0),
        result_json TEXT NOT NULL,
        CHECK ((routing_outcome IN ({_in_list(REVIEW_ITEM_OUTCOMES_SQL)})) = (review_item_id IS NOT NULL))
    )
    """,
    # Ordered execution events. The table is authoritative for events; result_json omits them.
    """
    CREATE TABLE workflow_events (
        workflow_execution_id TEXT NOT NULL REFERENCES workflow_executions (workflow_execution_id),
        sequence INTEGER NOT NULL CHECK (sequence >= 1),
        stage TEXT NOT NULL,
        subject TEXT,
        previous_state TEXT NOT NULL,
        next_state TEXT NOT NULL,
        outcome TEXT NOT NULL,
        reason_codes_json TEXT NOT NULL,
        related_execution_id TEXT,
        elapsed_ms INTEGER NOT NULL CHECK (elapsed_ms >= 0),
        PRIMARY KEY (workflow_execution_id, sequence)
    )
    """,
    f"""
    CREATE TABLE review_items (
        review_item_id TEXT NOT NULL PRIMARY KEY CHECK (length(review_item_id) > 0),
        workflow_execution_id TEXT NOT NULL UNIQUE
            REFERENCES workflow_executions (workflow_execution_id),
        routing_outcome TEXT NOT NULL CHECK (routing_outcome IN ({_in_list(REVIEW_ITEM_OUTCOMES_SQL)})),
        exception_category TEXT,
        duplicate_classification TEXT,
        existing_record_id TEXT REFERENCES invoice_records (record_id),
        recommendation_only INTEGER NOT NULL CHECK (recommendation_only = 1),
        financial_approval INTEGER NOT NULL CHECK (financial_approval = 0),
        payment_action INTEGER NOT NULL CHECK (payment_action = 0),
        item_json TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_dedup_registered_record ON deduplication_executions (registered_record_id)",
    "CREATE INDEX idx_dedup_existing_record ON deduplication_executions (existing_record_id)",
    "CREATE INDEX idx_workflow_dedup_execution ON workflow_executions (deduplication_execution_id)",
    "CREATE INDEX idx_workflow_outcome ON workflow_executions (routing_outcome)",
    "CREATE INDEX idx_review_existing_record ON review_items (existing_record_id)",
)


REVIEW_STATES_SQL = ("OPEN", "ACKNOWLEDGED", "CORRECTION_REQUESTED", "CLOSED")
REVIEW_DISPOSITIONS_SQL = ("ACKNOWLEDGE", "REQUEST_CORRECTION", "CLOSE_CASE")

# Version 2 (Day 003 Task 002, REQ-045, REQ-046, ADR-020): review state and decision history.
# Nothing in version 1 is altered. ``review_items`` (the original, immutable recommendation)
# keeps its shape. The current state is a separate row per review item and every decision is
# an appended event.
_V2_STATEMENTS: tuple[str, ...] = (
    f"""
    CREATE TABLE review_states (
        review_item_id TEXT NOT NULL PRIMARY KEY REFERENCES review_items (review_item_id),
        state TEXT NOT NULL CHECK (state IN ({_in_list(REVIEW_STATES_SQL)})),
        version INTEGER NOT NULL CHECK (version >= 1),
        updated_at TEXT NOT NULL CHECK (length(updated_at) > 0)
    )
    """,
    f"""
    CREATE TABLE review_decisions (
        decision_id TEXT NOT NULL PRIMARY KEY CHECK (length(decision_id) > 0),
        review_item_id TEXT NOT NULL REFERENCES review_items (review_item_id),
        version INTEGER NOT NULL CHECK (version >= 2),
        disposition TEXT NOT NULL CHECK (disposition IN ({_in_list(REVIEW_DISPOSITIONS_SQL)})),
        previous_state TEXT NOT NULL CHECK (previous_state IN ({_in_list(REVIEW_STATES_SQL)})),
        new_state TEXT NOT NULL CHECK (new_state IN ({_in_list(REVIEW_STATES_SQL)})),
        reviewer_note TEXT CHECK (reviewer_note IS NULL OR (length(reviewer_note) >= 1 AND length(reviewer_note) <= 500)),
        decided_at TEXT NOT NULL CHECK (length(decided_at) > 0),
        actor TEXT NOT NULL CHECK (actor = 'UNAUTHENTICATED_LOCAL_REQUEST'),
        financial_approval INTEGER NOT NULL CHECK (financial_approval = 0),
        payment_action INTEGER NOT NULL CHECK (payment_action = 0),
        CHECK (previous_state <> new_state),
        UNIQUE (review_item_id, version)
    )
    """,
    "CREATE INDEX idx_review_states_state ON review_states (state)",
    "CREATE INDEX idx_review_decisions_item ON review_decisions (review_item_id, version)",
    # The decision history is append-only. The database itself refuses to change or remove it.
    """
    CREATE TRIGGER review_decisions_no_update BEFORE UPDATE ON review_decisions
    BEGIN SELECT RAISE(ABORT, 'review decisions are append-only'); END
    """,
    """
    CREATE TRIGGER review_decisions_no_delete BEFORE DELETE ON review_decisions
    BEGIN SELECT RAISE(ABORT, 'review decisions are append-only'); END
    """,
    # Every review item that exists now gets OPEN at version 1 ...
    """
    INSERT INTO review_states (review_item_id, state, version, updated_at)
    SELECT review_item_id, 'OPEN', 1, strftime('%Y-%m-%dT%H:%M:%f', 'now') || '+00:00'
    FROM review_items ORDER BY rowid
    """,
    # ... and every review item inserted later gets it in the same transaction as the insert, so
    # the ledger needs no change and a rolled back finalization rolls the state row back with it.
    """
    CREATE TRIGGER review_items_initial_state AFTER INSERT ON review_items
    BEGIN
        INSERT INTO review_states (review_item_id, state, version, updated_at)
        VALUES (NEW.review_item_id, 'OPEN', 1, strftime('%Y-%m-%dT%H:%M:%f', 'now') || '+00:00');
    END
    """,
)


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]

    @property
    def checksum(self) -> str:
        joined = "\n;\n".join(
            " ".join(statement.split()) for statement in self.statements
        )
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()


# Version 3 (Day 004 Task 001, REQ-066, ADR-024): extraction provenance per stored workflow.
# Additive only. Historical workflow rows are not rewritten. A missing provenance row means
# the execution predates this table, and readers return NOT_RECORDED.
_V3_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE extraction_provenance (
        workflow_execution_id TEXT NOT NULL
            REFERENCES workflow_executions (workflow_execution_id),
        role TEXT NOT NULL CHECK (role IN ('contract', 'invoice')),
        record_status TEXT NOT NULL CHECK (record_status IN ('RECORDED', 'NOT_RECORDED')),
        document_id TEXT NOT NULL CHECK (length(document_id) > 0),
        content_sha256 TEXT NOT NULL CHECK (length(content_sha256) > 0),
        extraction_execution_id TEXT NOT NULL CHECK (length(extraction_execution_id) > 0),
        provider_name TEXT NOT NULL CHECK (length(provider_name) > 0),
        execution_mode TEXT NOT NULL CHECK (length(execution_mode) > 0),
        simulated TEXT NOT NULL CHECK (simulated IN ('true', 'false', 'NOT_RECORDED')),
        configured_model TEXT NOT NULL CHECK (length(configured_model) > 0),
        response_model TEXT NOT NULL CHECK (length(response_model) > 0),
        prompt_version TEXT NOT NULL CHECK (length(prompt_version) > 0),
        token_usage_status TEXT NOT NULL CHECK (token_usage_status IN ('RECORDED', 'NOT_RECORDED')),
        prompt_tokens INTEGER,
        output_tokens INTEGER,
        total_tokens INTEGER,
        extraction_outcome TEXT NOT NULL CHECK (length(extraction_outcome) > 0),
        successful_live_execution INTEGER NOT NULL CHECK (successful_live_execution IN (0, 1)),
        PRIMARY KEY (workflow_execution_id, role),
        CHECK (successful_live_execution = 0 OR (execution_mode = 'live' AND simulated = 'false'))
    )
    """,
)


MIGRATION_V1 = Migration(1, "initial persistence schema", _V1_STATEMENTS)
MIGRATION_V2 = Migration(2, "review state and decision history", _V2_STATEMENTS)
MIGRATION_V3 = Migration(3, "extraction provenance", _V3_STATEMENTS)

#: The published version 1 checksum. A test pins this literal (REV-009): editing the version 1
#: statements would change it, and every database already migrated to version 1 would then be
#: rejected as tampered.
MIGRATIONS: tuple[Migration, ...] = (MIGRATION_V1, MIGRATION_V2, MIGRATION_V3)
LATEST_SCHEMA_VERSION = MIGRATIONS[-1].version

EXPECTED_TABLES = frozenset(
    {
        "schema_migrations",
        "invoice_records",
        "deduplication_executions",
        "workflow_executions",
        "workflow_events",
        "review_items",
        "review_states",
        "review_decisions",
        "extraction_provenance",
    }
)

_CREATE_MIGRATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER NOT NULL PRIMARY KEY CHECK (version >= 1),
    name TEXT NOT NULL,
    checksum TEXT NOT NULL CHECK (length(checksum) = 64),
    applied_at TEXT NOT NULL
)
"""


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {row[0] for row in rows}


def read_schema_version(conn: sqlite3.Connection) -> int:
    """Return the highest applied migration version, or 0 for a database without history."""

    if "schema_migrations" not in _table_names(conn):
        return 0
    row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    return int(row[0]) if row is not None and row[0] is not None else 0


def _check_history(
    conn: sqlite3.Connection, known: dict[int, Migration], latest: int
) -> dict[int, str]:
    """Validate the recorded history and return ``{version: checksum}``. Never writes."""

    tables = _table_names(conn)
    if "schema_migrations" not in tables:
        if tables:
            raise NotAnAwreDatabaseError(
                "the database contains tables but no AWRE migration history; it was not modified"
            )
        return {}
    applied = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT version, checksum FROM schema_migrations"
        ).fetchall()
    }
    newest = max(applied, default=0)
    if newest > latest:
        raise SchemaVersionError(
            f"the database schema version {newest} is newer than the supported version {latest}"
        )
    for version, checksum in applied.items():
        migration = known.get(version)
        if migration is None or migration.checksum != checksum:
            raise SchemaVersionError(
                f"the recorded migration {version} is unknown or does not match its checksum"
            )
    if sorted(applied) != list(range(1, newest + 1)):
        raise SchemaVersionError("the recorded migration history has a gap")
    return applied


def apply_migrations(
    conn: sqlite3.Connection, migrations: tuple[Migration, ...] = MIGRATIONS
) -> int:
    """Bring the database to the latest version. Returns the resulting version.

    Raises ``SchemaVersionError`` (or ``NotAnAwreDatabaseError``) without modifying the
    database when the schema is unsupported. The work is one ``BEGIN IMMEDIATE``
    transaction, so a failing migration leaves the database as it was.
    """

    latest = migrations[-1].version
    known = {migration.version: migration for migration in migrations}

    # Fast path: verify an up-to-date database in a read transaction, taking no write lock, so
    # merely opening the database never contends with writers.
    try:
        conn.execute("BEGIN")
    except sqlite3.Error as error:
        raise DatabaseOperationError(
            f"cannot start the schema check: {error}"
        ) from error
    try:
        up_to_date = set(_check_history(conn, known, latest)) == set(known)
    except BaseException as error:
        _rollback_quietly(conn)
        if isinstance(error, sqlite3.Error):
            raise DatabaseOperationError(f"the schema check failed: {error}") from error
        raise
    _rollback_quietly(conn)
    if up_to_date:
        return latest

    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.Error as error:
        raise DatabaseOperationError(
            f"cannot start the migration transaction: {error}"
        ) from error
    try:
        # Checked again under the write lock: another process may have migrated in between.
        applied = _check_history(conn, known, latest)
        conn.execute(_CREATE_MIGRATIONS_TABLE)
        for migration in migrations:
            if migration.version in applied:
                continue
            for statement in migration.statements:
                conn.execute(statement)
            if migration.version == 3:
                _backfill_provenance_already_in_result_json(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                (
                    migration.version,
                    migration.name,
                    migration.checksum,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
        conn.execute("COMMIT")
    except BaseException as error:
        _rollback_quietly(conn)
        if isinstance(error, sqlite3.Error):
            raise DatabaseOperationError(
                f"migration failed and was rolled back: {error}"
            ) from error
        raise
    return latest


def _backfill_provenance_already_in_result_json(conn: sqlite3.Connection) -> None:
    """Copy provenance that a result already stored. Do not invent missing history.

    A version 1 or 2 ``result_json`` has no provenance fields. Those rows stay without a
    provenance record, and readers return ``NOT_RECORDED``. A result that already contains
    validated provenance (written after this code existed, including migration fixtures)
    is copied into the new table so the row and the JSON stay consistent.
    """

    import json

    from awre.workflows.provenance import DocumentExecutionProvenance

    rows = conn.execute(
        "SELECT workflow_execution_id, result_json FROM workflow_executions"
    ).fetchall()
    for execution_id, result_json in rows:
        try:
            payload = json.loads(result_json)
        except (TypeError, ValueError) as error:
            raise SchemaVersionError(
                "a stored workflow result is not valid JSON"
            ) from error
        if not isinstance(payload, dict):
            raise SchemaVersionError("a stored workflow result is not a JSON object")
        if "contract_provenance" not in payload and "invoice_provenance" not in payload:
            continue
        try:
            contract = DocumentExecutionProvenance.model_validate(
                payload["contract_provenance"]
            )
            invoice = DocumentExecutionProvenance.model_validate(
                payload["invoice_provenance"]
            )
        except (KeyError, ValueError) as error:
            raise SchemaVersionError(
                "stored provenance in a workflow result failed validation"
            ) from error
        for role, provenance in (("contract", contract), ("invoice", invoice)):
            simulated = provenance.simulated
            if simulated is True:
                simulated_text = "true"
            elif simulated is False:
                simulated_text = "false"
            else:
                simulated_text = "NOT_RECORDED"
            conn.execute(
                "INSERT INTO extraction_provenance (workflow_execution_id, role, record_status, document_id, "
                "content_sha256, extraction_execution_id, provider_name, execution_mode, simulated, "
                "configured_model, response_model, prompt_version, token_usage_status, prompt_tokens, "
                "output_tokens, total_tokens, extraction_outcome, successful_live_execution) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    execution_id,
                    role,
                    provenance.record_status,
                    provenance.document_id,
                    provenance.content_sha256,
                    provenance.extraction_execution_id,
                    provenance.provider_name,
                    provenance.execution_mode,
                    simulated_text,
                    provenance.configured_model,
                    provenance.response_model,
                    provenance.prompt_version,
                    provenance.token_usage_status,
                    provenance.prompt_tokens,
                    provenance.output_tokens,
                    provenance.total_tokens,
                    provenance.extraction_outcome,
                    int(provenance.successful_live_execution),
                ),
            )


def _rollback_quietly(conn: sqlite3.Connection) -> None:
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass
