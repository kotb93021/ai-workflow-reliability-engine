"""Unit tests for the deduplication package (REQ-019 to REQ-021).

DUP-011 (registry), DUP-019 (imports), DUP-022, DUP-023, DUP-024 (fingerprint),
DUP-026, DUP-027. Expected values are literal.
"""

from __future__ import annotations

import ast
import threading
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from awre.business import FindingCategory, InputFinding
from awre.business.models import DocumentRole
from awre.deduplication import (
    BusinessIdentity,
    DeduplicationReport,
    DuplicateClassification,
    FieldConflict,
    IdempotencyKeyExistsError,
    IdempotencyOutcome,
    InMemoryRegistry,
    InvoiceRecord,
    RecordExistsError,
    StoredExecution,
    VerifiedInvoiceFacts,
    business_identity,
    compare_facts,
    request_fingerprint,
)
from tests.dedup_helpers import independent_request_fingerprint

REPO_ROOT = Path(__file__).resolve().parents[2]
SHA_A = "a" * 64
SHA_B = "b" * 64

C = DuplicateClassification
I = IdempotencyOutcome  # noqa: E741


def _facts(**overrides: object) -> VerifiedInvoiceFacts:
    values: dict[str, object] = {
        "vendor_name": "Northwind Demo Supplies LLC",
        "invoice_id": "INV-2001",
        "contract_reference": "CTR-1001",
        "currency": "USD",
        "total_amount": Decimal("1250.00"),
        "invoice_date": "2026-02-01",
    }
    values.update(overrides)
    return VerifiedInvoiceFacts(**values)  # type: ignore[arg-type]


# --- DUP-022: normalization, no fuzzy matching --------------------------------------


@pytest.mark.parametrize(
    ("vendor_a", "vendor_b", "same"),
    [
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies LLC", True),
        ("Northwind Demo Supplies LLC", "NORTHWIND DEMO SUPPLIES LLC", True),
        ("Northwind Demo Supplies LLC", "  Northwind   Demo  Supplies LLC  ", True),
        ("Caf\u00e9 Supplies", "Cafe\u0301 Supplies", True),  # NFC
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies, LLC", False),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies LLC.", False),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies", False),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supply LLC", False),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies Ltd", False),
    ],
)
def test_dup_022_vendor_normalization_is_explicit_and_never_fuzzy(
    vendor_a: str, vendor_b: str, same: bool
) -> None:
    identity_a = business_identity(_facts(vendor_name=vendor_a))
    identity_b = business_identity(_facts(vendor_name=vendor_b))
    assert (identity_a == identity_b) is same
    assert (identity_a.digest == identity_b.digest) is same


@pytest.mark.parametrize(
    ("invoice_a", "invoice_b", "same"),
    [
        ("INV-2001", "INV-2001", True),
        ("INV-2001", "  INV-2001  ", True),
        ("INV-2001", "INV-2001 ", True),
        ("INV 2001", "INV  2001", True),
        ("INV-2001", "inv-2001", False),  # case-sensitive by policy
        ("INV-2001", "INV2001", False),
        ("INV-2001", "INV-02001", False),
        ("INV-2001", "INV-2001-A", False),
    ],
)
def test_dup_022_invoice_identifier_normalization_is_trim_and_whitespace_only(
    invoice_a: str, invoice_b: str, same: bool
) -> None:
    assert (
        business_identity(_facts(invoice_id=invoice_a))
        == business_identity(_facts(invoice_id=invoice_b))
    ) is same


def test_dup_022_amount_and_other_values_are_not_part_of_the_identity() -> None:
    base = business_identity(_facts())
    for changed in (
        _facts(total_amount=Decimal("9999.99")),
        _facts(currency="EUR"),
        _facts(contract_reference="CTR-0000"),
        _facts(invoice_date="2030-01-01"),
    ):
        assert business_identity(changed) == base


def test_dup_022_identity_digest_is_unambiguous_across_key_boundaries() -> None:
    assert (
        BusinessIdentity.from_keys("a|b", "c").digest
        != BusinessIdentity.from_keys("a", "b|c").digest
    )
    assert (
        BusinessIdentity.from_keys("ab", "c").digest
        != BusinessIdentity.from_keys("a", "bc").digest
    )
    assert (
        BusinessIdentity.from_keys("northwind", "INV-1").digest
        == BusinessIdentity.from_keys("northwind", "INV-1").digest
    )


def test_dup_026_identity_rejects_a_digest_that_does_not_match_its_keys() -> None:
    with pytest.raises(ValidationError):
        BusinessIdentity(vendor_key="northwind", invoice_key="INV-1", digest=SHA_A)


# --- DUP-023: comparison -------------------------------------------------------------


@pytest.mark.parametrize(
    ("existing", "candidate", "expected"),
    [
        (_facts(), _facts(), []),
        (
            _facts(total_amount=Decimal("1250.00")),
            _facts(total_amount=Decimal("1250.0")),
            [],
        ),
        (
            _facts(total_amount=Decimal("1250.00")),
            _facts(total_amount=Decimal("1250.000")),
            [],
        ),
        (
            _facts(total_amount=Decimal("1250.00")),
            _facts(total_amount=Decimal("1250.01")),
            [("total_amount", "1250.00", "1250.01")],
        ),
        (_facts(), _facts(currency="EUR"), [("currency", "USD", "EUR")]),
        (
            _facts(),
            _facts(invoice_date="2026-02-02"),
            [("invoice_date", "2026-02-01", "2026-02-02")],
        ),
        (
            _facts(),
            _facts(contract_reference="CTR-1002"),
            [("contract_reference", "CTR-1001", "CTR-1002")],
        ),
        (
            _facts(),
            _facts(contract_reference="  CTR-1001 "),
            [],
        ),  # reference normalization
        (
            _facts(),
            _facts(contract_reference="ctr-1001"),
            [("contract_reference", "CTR-1001", "ctr-1001")],
        ),
        (
            _facts(),
            _facts(currency="usd"),
            [("currency", "USD", "usd")],
        ),  # currency is exact
        (
            _facts(),
            _facts(
                currency="EUR",
                total_amount=Decimal("1300.00"),
                invoice_date="2026-03-01",
            ),
            [
                ("currency", "USD", "EUR"),
                ("total_amount", "1250.00", "1300.00"),
                ("invoice_date", "2026-02-01", "2026-03-01"),
            ],
        ),
    ],
)
def test_dup_023_compare_facts_reports_every_difference_with_exact_values(
    existing: VerifiedInvoiceFacts,
    candidate: VerifiedInvoiceFacts,
    expected: list[tuple[str, str, str]],
) -> None:
    assert [
        (c.field_name, c.existing_value, c.candidate_value)
        for c in compare_facts(existing, candidate)
    ] == expected


# --- fingerprint (supports DUP-013, DUP-014) ----------------------------------------


def test_fingerprint_matches_an_independently_written_canonical_form() -> None:
    assert request_fingerprint(
        document_sha256=SHA_A
    ) == independent_request_fingerprint(SHA_A)
    assert request_fingerprint(
        document_sha256=SHA_B
    ) == independent_request_fingerprint(SHA_B)


def test_fingerprint_depends_on_the_document_hash_and_policy_version_only() -> None:
    base = request_fingerprint(document_sha256=SHA_A)
    assert request_fingerprint(document_sha256=SHA_A) == base
    assert request_fingerprint(document_sha256=SHA_B) != base
    assert (
        request_fingerprint(document_sha256=SHA_A, policy_version="dedup-policy-v2")
        != base
    )
    assert len(base) == 64 and base == base.lower()


# --- DUP-026: report invariants ------------------------------------------------------


def _report(**overrides: object) -> DeduplicationReport:
    values: dict[str, object] = {
        "execution_id": "exec-1",
        "policy_version": "dedup-policy-v1",
        "idempotency_key": "key-1",
        "idempotency_outcome": I.FIRST_EXECUTION,
        "classification": C.NEW_INVOICE,
        "reason_codes": ("NEW_BUSINESS_IDENTITY",),
        "explanation": "explained",
        "registered": True,
        "registered_record_id": "record-1",
        "registry_size_after": 1,
    }
    values.update(overrides)
    return DeduplicationReport(**values)  # type: ignore[arg-type]


_FINDING = InputFinding(
    category=FindingCategory.SOURCE_VERIFICATION,
    document_role=DocumentRole.INVOICE,
    field_name="invoice_id",
    reason_code="REQUIRED_FIELD_MISSING",
    explanation="missing",
)
_CONFLICT = FieldConflict(
    field_name="total_amount", existing_value="1.00", candidate_value="2.00"
)


def test_dup_026_valid_reports_of_every_classification_can_be_built() -> None:
    _report()
    _report(
        classification=C.EXACT_FILE_DUPLICATE,
        registered=False,
        registered_record_id=None,
        existing_record_id="r",
    )
    _report(
        classification=C.BUSINESS_DUPLICATE,
        registered=False,
        registered_record_id=None,
        existing_record_id="r",
    )
    _report(
        classification=C.CONFLICTING_DUPLICATE,
        registered=False,
        registered_record_id=None,
        existing_record_id="r",
        conflicts=(_CONFLICT,),
    )
    _report(
        classification=C.VERIFICATION_REQUIRED,
        idempotency_outcome=I.NOT_RECORDED,
        registered=False,
        registered_record_id=None,
        input_findings=(_FINDING,),
    )
    _report(
        classification=C.IDEMPOTENCY_CONFLICT,
        idempotency_outcome=I.KEY_CONFLICT,
        original_execution_id="exec-0",
        registered=False,
        registered_record_id=None,
    )
    _report(
        classification=C.DEDUPLICATION_FAILED,
        idempotency_outcome=I.NOT_RECORDED,
        registered=False,
        registered_record_id=None,
        registry_size_after=None,
    )
    _report(
        idempotency_outcome=I.REPLAYED, original_execution_id="exec-0", registered=False
    )


_NOT_REGISTERED = {"registered": False, "registered_record_id": None}


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "classification": C.EXACT_FILE_DUPLICATE,
            "existing_record_id": "r",
        },  # registered=True on a duplicate
        {"registered": False},  # first-execution NEW_INVOICE must be registered
        {"registered_record_id": None},  # registered without a record id
        {
            "idempotency_outcome": I.REPLAYED,
            "original_execution_id": "x",
        },  # a replay cannot mutate
        {
            **_NOT_REGISTERED,
            "classification": C.EXACT_FILE_DUPLICATE,
        },  # no existing record
        {**_NOT_REGISTERED, "classification": C.BUSINESS_DUPLICATE},
        {
            **_NOT_REGISTERED,
            "classification": C.CONFLICTING_DUPLICATE,
            "existing_record_id": "r",
        },  # no conflicts
        {
            **_NOT_REGISTERED,
            "classification": C.BUSINESS_DUPLICATE,
            "existing_record_id": "r",
            "conflicts": (_CONFLICT,),
        },
        {
            **_NOT_REGISTERED,
            "classification": C.VERIFICATION_REQUIRED,
            "idempotency_outcome": I.NOT_RECORDED,
        },  # no findings
        {
            **_NOT_REGISTERED,
            "classification": C.VERIFICATION_REQUIRED,
            "input_findings": (_FINDING,),
        },  # would consume the key
        {
            **_NOT_REGISTERED,
            "classification": C.DEDUPLICATION_FAILED,
            "idempotency_outcome": I.NOT_RECORDED,
            "registry_size_after": 1,
        },
        {
            **_NOT_REGISTERED,
            "classification": C.DEDUPLICATION_FAILED,
            "registry_size_after": None,
        },
        {
            **_NOT_REGISTERED,
            "classification": C.IDEMPOTENCY_CONFLICT,
            "idempotency_outcome": I.FIRST_EXECUTION,
            "original_execution_id": "x",
        },
        {
            **_NOT_REGISTERED,
            "classification": C.IDEMPOTENCY_CONFLICT,
            "idempotency_outcome": I.KEY_CONFLICT,
        },  # no original execution
        {
            **_NOT_REGISTERED,
            "idempotency_outcome": I.KEY_CONFLICT,
            "original_execution_id": "x",
        },
        {**_NOT_REGISTERED, "idempotency_outcome": I.REPLAYED},  # no original execution
        {"reason_codes": ()},
        {"financial_approval": True},
        {"payment_action": True},
        {"registry_size_after": -1},
        {"idempotency_key": ""},
        {"request_fingerprint": "not-a-hash"},
    ],
)
def test_dup_026_report_model_rejects_inconsistent_combinations(
    overrides: dict[str, object],
) -> None:
    _report()  # control: the default is valid
    with pytest.raises(ValidationError):
        _report(**overrides)


def test_dup_026_reports_and_records_are_immutable() -> None:
    report = _report()
    with pytest.raises((ValidationError, TypeError)):
        report.classification = C.EXACT_FILE_DUPLICATE  # type: ignore[misc]
    with pytest.raises((ValidationError, TypeError)):
        report.registered = False  # type: ignore[misc]


def test_dup_026_facts_amount_must_be_a_decimal() -> None:
    with pytest.raises(ValidationError):
        _facts(total_amount="1250.00")
    with pytest.raises(ValidationError):
        _facts(total_amount=1250.0)


# --- DUP-027: registry contract ------------------------------------------------------


def _record(index: int = 1, **overrides: object) -> InvoiceRecord:
    facts = _facts(invoice_id=f"INV-{index}")
    values: dict[str, object] = {
        "record_id": f"record-{index}",
        "content_sha256": f"{index:x}".rjust(64, "0"),
        "document_id": f"doc-{index}",
        "identity": business_identity(facts),
        "facts": facts,
        "verification_run_id": "verification-1",
        "registered_by_execution_id": "exec-1",
        "registered_with_idempotency_key": "key-1",
        "evidence": (),
    }
    values.update(overrides)
    return InvoiceRecord(**values)  # type: ignore[arg-type]


def _stored(key: str = "key-1", fingerprint: str = SHA_A) -> StoredExecution:
    return StoredExecution(
        idempotency_key=key, request_fingerprint=fingerprint, report=_report()
    )


def test_dup_027_clean_exit_commits_and_makes_records_visible() -> None:
    registry = InMemoryRegistry()
    record = _record(1)
    with registry.transaction() as tx:
        tx.add_record(record)
        assert (
            tx.record_count() == 1
        )  # staged writes are visible inside the transaction
        assert registry.__dict__["_by_identity"] == {}  # and not yet committed
    assert registry.record_count() == 1
    with registry.transaction() as tx:
        assert tx.find_record_by_identity(record.identity.digest) == record
        assert tx.find_record_by_content_hash(record.content_sha256) == record
        assert tx.find_record_by_identity("0" * 64) is None
        assert tx.find_record_by_content_hash("1" * 64) is None


def test_dup_027_an_exception_rolls_back_every_staged_write_and_releases_the_lock() -> (
    None
):
    registry = InMemoryRegistry()
    with pytest.raises(ValueError, match="boom"):
        with registry.transaction() as tx:
            tx.add_record(_record(1))
            tx.store_execution(_stored("key-1"))
            raise ValueError("boom")
    assert registry.record_count() == 0
    with registry.transaction() as tx:
        assert tx.get_execution("key-1") is None
        assert tx.record_count() == 0

    opened: list[bool] = []

    def reopen() -> None:
        with registry.transaction():
            opened.append(True)

    thread = threading.Thread(target=reopen)
    thread.start()
    thread.join(timeout=5)
    assert opened == [True], (
        "the registry lock was not released after the failed transaction"
    )


def test_dup_011_27_registry_never_overwrites_a_record() -> None:
    registry = InMemoryRegistry()
    original = _record(1)
    with registry.transaction() as tx:
        tx.add_record(original)

    clashes = [
        original.model_copy(
            update={"record_id": "other", "content_sha256": SHA_B}
        ),  # same identity
        original.model_copy(
            update={
                "record_id": "other",
                "identity": business_identity(_facts(invoice_id="INV-77")),
            }
        ),  # same content hash
        original,  # identical record
    ]
    for clash in clashes:
        with pytest.raises(RecordExistsError):
            with registry.transaction() as tx:
                tx.add_record(clash)
        assert registry.record_count() == 1
        with registry.transaction() as tx:
            assert tx.find_record_by_identity(original.identity.digest) == original


def test_dup_027_a_staged_record_blocks_a_second_staged_record_in_the_same_transaction() -> (
    None
):
    registry = InMemoryRegistry()
    with pytest.raises(RecordExistsError):
        with registry.transaction() as tx:
            tx.add_record(_record(1))
            tx.add_record(_record(1, record_id="again", content_sha256=SHA_B))
    assert registry.record_count() == 0


def test_dup_027_a_stored_result_is_never_overwritten() -> None:
    registry = InMemoryRegistry()
    first = _stored("key-1", SHA_A)
    with registry.transaction() as tx:
        tx.store_execution(first)
    with pytest.raises(IdempotencyKeyExistsError):
        with registry.transaction() as tx:
            tx.store_execution(_stored("key-1", SHA_B))
    with registry.transaction() as tx:
        assert tx.get_execution("key-1") == first


def test_dup_027_transactions_are_serialized() -> None:
    registry = InMemoryRegistry()
    order: list[str] = []
    first_inside = threading.Event()
    release_first = threading.Event()

    def first() -> None:
        with registry.transaction():
            order.append("first-enter")
            first_inside.set()
            release_first.wait(timeout=5)
            order.append("first-exit")

    def second() -> None:
        first_inside.wait(timeout=5)
        with registry.transaction():
            order.append("second-enter")

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    first_inside.wait(timeout=5)
    release_first.set()
    for thread in threads:
        thread.join(timeout=5)
    assert order == ["first-enter", "first-exit", "second-enter"]


# --- DUP-019: provider and storage independence -------------------------------------

FORBIDDEN_IMPORT_PREFIXES = (
    "google",
    "openai",
    "anthropic",
    "requests",
    "httpx",
    "urllib",
    "socket",
    "sqlite3",
    "sqlalchemy",
    "psycopg",
    "redis",
    "pymongo",
    "n8n",
    "logging",
    "awre.extraction",
    "awre.ingestion",
    "awre.persistence",
    "awre.workflows",
    "awre.pipeline.service",
)
ALLOWED_AWRE_PREFIXES = (
    "awre.deduplication",
    "awre.business",
    "awre.schemas",
    "awre.validation.models",
    "awre.pipeline.models",
)


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and node.level == 0
        ):
            found.append(node.module)
    return found


def test_dup_019_deduplication_package_has_no_provider_storage_network_or_logging_imports() -> (
    None
):
    files = sorted((REPO_ROOT / "src" / "awre" / "deduplication").glob("*.py"))
    assert {path.name for path in files} >= {
        "__init__.py",
        "models.py",
        "identity.py",
        "registry.py",
        "service.py",
    }
    for path in files:
        for module in _imports(path):
            assert not module.startswith(FORBIDDEN_IMPORT_PREFIXES), (
                f"{path.name} imports {module}"
            )
            if module.startswith("awre"):
                assert module.startswith(ALLOWED_AWRE_PREFIXES), (
                    f"{path.name} imports {module}"
                )


def test_dup_019_the_package_contains_no_print_calls_so_nothing_is_logged() -> None:
    for path in sorted((REPO_ROOT / "src" / "awre" / "deduplication").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "print", f"{path.name} calls print"
