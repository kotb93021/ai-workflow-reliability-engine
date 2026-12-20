"""Deduplication and idempotency result models (REQ-019 to REQ-021).

All results are in-memory only. Registering an invoice records that a verified
invoice identity was *seen*. It is never acceptance, financial approval, or a
payment action.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from awre.business.models import EvidenceReference, InputFinding
from awre.schemas.types import NonEmptyStr, Sha256Hex

DEDUP_POLICY_VERSION = "dedup-policy-v1"
REQUEST_FINGERPRINT_SCHEMA = "awre-dedup-request-v1"

_IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")


class InvalidIdempotencyKeyError(ValueError):
    """Raised before any registry access when an idempotency key is not acceptable."""


def validate_idempotency_key(key: object) -> str:
    """Return ``key`` unchanged if valid. Never trims, coerces, or repairs a key."""

    if not isinstance(key, str) or _IDEMPOTENCY_KEY_PATTERN.fullmatch(key) is None:
        raise InvalidIdempotencyKeyError(
            "idempotency key must be 1 to 128 characters from A-Z a-z 0-9 . _ : -"
        )
    return key


class DuplicateClassification(str, Enum):
    NEW_INVOICE = "NEW_INVOICE"
    EXACT_FILE_DUPLICATE = "EXACT_FILE_DUPLICATE"
    BUSINESS_DUPLICATE = "BUSINESS_DUPLICATE"
    CONFLICTING_DUPLICATE = "CONFLICTING_DUPLICATE"
    VERIFICATION_REQUIRED = "VERIFICATION_REQUIRED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    DEDUPLICATION_FAILED = "DEDUPLICATION_FAILED"


# Results that are stored under the idempotency key and replayed.
TERMINAL_CLASSIFICATIONS = frozenset(
    {
        DuplicateClassification.NEW_INVOICE,
        DuplicateClassification.EXACT_FILE_DUPLICATE,
        DuplicateClassification.BUSINESS_DUPLICATE,
        DuplicateClassification.CONFLICTING_DUPLICATE,
    }
)


class IdempotencyOutcome(str, Enum):
    FIRST_EXECUTION = "FIRST_EXECUTION"
    REPLAYED = "REPLAYED"
    KEY_CONFLICT = "KEY_CONFLICT"
    NOT_RECORDED = "NOT_RECORDED"


def request_fingerprint(
    *, document_sha256: str, policy_version: str = DEDUP_POLICY_VERSION
) -> str:
    """Canonical request fingerprint derived from ingested bytes only (never AI output)."""

    canonical = json.dumps(
        {
            "schema": REQUEST_FINGERPRINT_SCHEMA,
            "document_sha256": document_sha256,
            "policy_version": policy_version,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def identity_digest(vendor_key: str, invoice_key: str) -> str:
    canonical = json.dumps(
        ["awre-business-identity-v1", vendor_key, invoice_key],
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class BusinessIdentity(BaseModel):
    """Normalized (vendor, invoice identifier) pair. The amount is deliberately excluded."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    vendor_key: NonEmptyStr
    invoice_key: NonEmptyStr
    digest: Sha256Hex

    @model_validator(mode="after")
    def _digest_matches_keys(self) -> BusinessIdentity:
        if self.digest != identity_digest(self.vendor_key, self.invoice_key):
            raise ValueError("business identity digest does not match its keys")
        return self

    @classmethod
    def from_keys(cls, vendor_key: str, invoice_key: str) -> BusinessIdentity:
        return cls(
            vendor_key=vendor_key,
            invoice_key=invoice_key,
            digest=identity_digest(vendor_key, invoice_key),
        )


class VerifiedInvoiceFacts(BaseModel):
    """Independently verified invoice values (never AI-claimed values)."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    vendor_name: NonEmptyStr
    invoice_id: NonEmptyStr
    contract_reference: NonEmptyStr
    currency: NonEmptyStr
    total_amount: Decimal
    invoice_date: NonEmptyStr


class FieldConflict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    field_name: NonEmptyStr
    existing_value: NonEmptyStr
    candidate_value: NonEmptyStr


class InvoiceRecord(BaseModel):
    """A registered, verified invoice. Records are immutable and never overwritten."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    record_id: NonEmptyStr
    content_sha256: Sha256Hex
    document_id: NonEmptyStr
    identity: BusinessIdentity
    facts: VerifiedInvoiceFacts
    verification_run_id: NonEmptyStr
    registered_by_execution_id: NonEmptyStr
    registered_with_idempotency_key: NonEmptyStr
    evidence: tuple[EvidenceReference, ...]


class DeduplicationReport(BaseModel):
    """Traceable result of one deduplication execution."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    execution_id: NonEmptyStr
    policy_version: NonEmptyStr
    idempotency_key: NonEmptyStr
    request_fingerprint: Sha256Hex | None = None
    idempotency_outcome: IdempotencyOutcome
    original_execution_id: NonEmptyStr | None = None
    classification: DuplicateClassification
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    explanation: NonEmptyStr
    document_id: NonEmptyStr | None = None
    content_sha256: Sha256Hex | None = None
    business_identity: BusinessIdentity | None = None
    candidate_facts: VerifiedInvoiceFacts | None = None
    existing_record_id: NonEmptyStr | None = None
    existing_document_id: NonEmptyStr | None = None
    registered_record_id: NonEmptyStr | None = None
    conflicts: tuple[FieldConflict, ...] = ()
    input_findings: tuple[InputFinding, ...] = ()
    verification_run_id: NonEmptyStr | None = None
    evidence: tuple[EvidenceReference, ...] = ()
    registered: bool
    registry_size_after: int | None = Field(default=None, ge=0)
    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False

    @model_validator(mode="after")
    def _consistent(self) -> DeduplicationReport:
        cls = self.classification
        outcome = self.idempotency_outcome
        if self.registered and not (
            cls is DuplicateClassification.NEW_INVOICE
            and outcome is IdempotencyOutcome.FIRST_EXECUTION
            and self.registered_record_id is not None
        ):
            raise ValueError(
                "only a first-execution NEW_INVOICE can mutate the registry"
            )
        if (
            cls is DuplicateClassification.NEW_INVOICE
            and outcome is IdempotencyOutcome.FIRST_EXECUTION
            and not self.registered
        ):
            raise ValueError("a first-execution NEW_INVOICE must be registered")
        if cls in (
            DuplicateClassification.EXACT_FILE_DUPLICATE,
            DuplicateClassification.BUSINESS_DUPLICATE,
            DuplicateClassification.CONFLICTING_DUPLICATE,
        ):
            if self.existing_record_id is None:
                raise ValueError(
                    "a duplicate classification must reference the existing record"
                )
        if cls is DuplicateClassification.BUSINESS_DUPLICATE and self.conflicts:
            raise ValueError("a business duplicate cannot carry conflicts")
        if cls is DuplicateClassification.CONFLICTING_DUPLICATE:
            if (
                not self.conflicts
                and "IDENTICAL_FILE_DIFFERENT_VERIFIED_IDENTITY"
                not in self.reason_codes
            ):
                raise ValueError("a conflicting duplicate must name its conflicts")
        if cls is DuplicateClassification.VERIFICATION_REQUIRED:
            if not self.input_findings:
                raise ValueError("VERIFICATION_REQUIRED must name its findings")
            if outcome is not IdempotencyOutcome.NOT_RECORDED:
                raise ValueError(
                    "VERIFICATION_REQUIRED never consumes the idempotency key"
                )
        if cls is DuplicateClassification.DEDUPLICATION_FAILED:
            if (
                outcome is not IdempotencyOutcome.NOT_RECORDED
                or self.registry_size_after is not None
            ):
                raise ValueError(
                    "DEDUPLICATION_FAILED records nothing and reports no registry size"
                )
        if cls is DuplicateClassification.IDEMPOTENCY_CONFLICT:
            if (
                outcome is not IdempotencyOutcome.KEY_CONFLICT
                or self.original_execution_id is None
            ):
                raise ValueError(
                    "IDEMPOTENCY_CONFLICT must be a KEY_CONFLICT that names the original execution"
                )
        elif outcome is IdempotencyOutcome.KEY_CONFLICT:
            raise ValueError("KEY_CONFLICT is only valid for IDEMPOTENCY_CONFLICT")
        if (
            outcome is IdempotencyOutcome.REPLAYED
            and self.original_execution_id is None
        ):
            raise ValueError("a replay must name the original execution")
        return self

    @property
    def may_continue_workflow(self) -> bool:
        """True only for a new invoice or a replay of a new invoice. Not an approval."""

        return self.classification is DuplicateClassification.NEW_INVOICE

    @property
    def human_review_required(self) -> bool:
        return self.classification in (
            DuplicateClassification.CONFLICTING_DUPLICATE,
            DuplicateClassification.VERIFICATION_REQUIRED,
            DuplicateClassification.IDEMPOTENCY_CONFLICT,
            DuplicateClassification.DEDUPLICATION_FAILED,
        )


class StoredExecution(BaseModel):
    """Terminal result stored under an idempotency key."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    idempotency_key: NonEmptyStr
    request_fingerprint: Sha256Hex
    report: DeduplicationReport
