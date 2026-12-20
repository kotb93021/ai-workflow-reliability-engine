"""Duplicate detection and idempotency (Day 002 Task 002).

Exact-file and business-level duplicate detection over independently verified
invoices, with explicit idempotency keys. In-memory only: no persistence, no
distributed coordination. Registering an invoice is not approval.
"""

from awre.deduplication.identity import (
    COMPARED_FIELDS,
    DEFAULT_DEDUP_POLICY,
    IDENTITY_FIELDS,
    REQUIRED_VERIFIED_FIELDS,
    DeduplicationPolicy,
    business_identity,
    compare_facts,
    facts_from_verified_values,
)
from awre.deduplication.models import (
    DEDUP_POLICY_VERSION,
    BusinessIdentity,
    DeduplicationReport,
    DuplicateClassification,
    FieldConflict,
    IdempotencyOutcome,
    InvalidIdempotencyKeyError,
    InvoiceRecord,
    StoredExecution,
    VerifiedInvoiceFacts,
    request_fingerprint,
    validate_idempotency_key,
)
from awre.deduplication.registry import (
    DeduplicationRegistry,
    IdempotencyKeyExistsError,
    InMemoryRegistry,
    RecordExistsError,
    RegistryError,
    RegistryTransaction,
)
from awre.deduplication.service import DeduplicationService

__all__ = [
    "COMPARED_FIELDS",
    "DEDUP_POLICY_VERSION",
    "DEFAULT_DEDUP_POLICY",
    "IDENTITY_FIELDS",
    "REQUIRED_VERIFIED_FIELDS",
    "BusinessIdentity",
    "DeduplicationPolicy",
    "DeduplicationRegistry",
    "DeduplicationReport",
    "DeduplicationService",
    "DuplicateClassification",
    "FieldConflict",
    "IdempotencyKeyExistsError",
    "IdempotencyOutcome",
    "InMemoryRegistry",
    "InvalidIdempotencyKeyError",
    "InvoiceRecord",
    "RecordExistsError",
    "RegistryError",
    "RegistryTransaction",
    "StoredExecution",
    "VerifiedInvoiceFacts",
    "business_identity",
    "compare_facts",
    "facts_from_verified_values",
    "request_fingerprint",
    "validate_idempotency_key",
]
