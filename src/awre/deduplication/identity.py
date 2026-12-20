"""Business identity and comparison policy (REQ-019, ADR-013).

Identity is built only from independently verified values supplied by the
business input gate. Normalization reuses the documented business policy:
vendor names are compared after Unicode NFC, whitespace collapse, and case
folding; invoice identifiers after trimming and whitespace collapse (case
sensitive). There is no fuzzy matching.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from awre.business import normalize_reference, normalize_vendor
from awre.deduplication.models import (
    DEDUP_POLICY_VERSION,
    BusinessIdentity,
    FieldConflict,
    VerifiedInvoiceFacts,
)

IDENTITY_FIELDS = ("vendor_name", "invoice_id")
COMPARED_FIELDS = ("contract_reference", "currency", "total_amount", "invoice_date")
REQUIRED_VERIFIED_FIELDS = (
    "vendor_name",
    "invoice_id",
    "contract_reference",
    "currency",
    "total_amount",
    "invoice_date",
)


@dataclass(frozen=True)
class DeduplicationPolicy:
    version: str = DEDUP_POLICY_VERSION
    required_fields: tuple[str, ...] = REQUIRED_VERIFIED_FIELDS


DEFAULT_DEDUP_POLICY = DeduplicationPolicy()


def facts_from_verified_values(
    values: Mapping[str, str | Decimal],
) -> VerifiedInvoiceFacts:
    """Build typed facts from the gate's verified view. Missing values raise ``KeyError``.

    The caller must only pass values taken from a view that passed the gate.
    """

    amount = values["total_amount"]
    if not isinstance(amount, Decimal):
        raise TypeError("verified total_amount must be a Decimal")
    return VerifiedInvoiceFacts(
        vendor_name=str(values["vendor_name"]),
        invoice_id=str(values["invoice_id"]),
        contract_reference=str(values["contract_reference"]),
        currency=str(values["currency"]),
        total_amount=amount,
        invoice_date=str(values["invoice_date"]),
    )


def business_identity(facts: VerifiedInvoiceFacts) -> BusinessIdentity:
    """Documented invoice identity: normalized vendor plus normalized invoice identifier."""

    return BusinessIdentity.from_keys(
        normalize_vendor(facts.vendor_name),
        normalize_reference(facts.invoice_id),
    )


def _amount_text(value: Decimal) -> str:
    return format(value, "f")


def compare_facts(
    existing: VerifiedInvoiceFacts, candidate: VerifiedInvoiceFacts
) -> list[FieldConflict]:
    """Compare the non-identity values of two invoices that share a business identity.

    Amounts compare as exact ``Decimal`` values, so ``1250.00`` equals ``1250.0``
    but ``1250.00`` differs from ``1250.01``.
    """

    conflicts: list[FieldConflict] = []
    if normalize_reference(existing.contract_reference) != normalize_reference(
        candidate.contract_reference
    ):
        conflicts.append(
            FieldConflict(
                field_name="contract_reference",
                existing_value=existing.contract_reference,
                candidate_value=candidate.contract_reference,
            )
        )
    if existing.currency != candidate.currency:
        conflicts.append(
            FieldConflict(
                field_name="currency",
                existing_value=existing.currency,
                candidate_value=candidate.currency,
            )
        )
    if existing.total_amount != candidate.total_amount:
        conflicts.append(
            FieldConflict(
                field_name="total_amount",
                existing_value=_amount_text(existing.total_amount),
                candidate_value=_amount_text(candidate.total_amount),
            )
        )
    if existing.invoice_date != candidate.invoice_date:
        conflicts.append(
            FieldConflict(
                field_name="invoice_date",
                existing_value=existing.invoice_date,
                candidate_value=candidate.invoice_date,
            )
        )
    return conflicts
