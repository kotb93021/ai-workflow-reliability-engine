"""Documented verification rules for synthetic layouts.

These rules cover only labeled synthetic invoices and contracts. They are
not a general document-understanding policy.
"""

from __future__ import annotations

from dataclasses import dataclass

from awre.schemas.document import DocumentKind

RULES_VERSION = "verification-rules-v1"

INVOICE_REQUIRED_FIELDS = (
    "invoice_id",
    "vendor_name",
    "contract_reference",
    "currency",
    "total_amount",
)

CONTRACT_REQUIRED_FIELDS = (
    "contract_id",
    "vendor_name",
    "currency",
    "total_value",
)

INVOICE_FIELD_LABELS = {
    "invoice_id": ("Invoice ID",),
    "vendor_name": ("Vendor",),
    "invoice_date": ("Invoice Date",),
    "currency": ("Currency",),
    "total_amount": ("Total Amount", "Invoice Total"),
    "contract_reference": ("Contract Reference",),
}

CONTRACT_FIELD_LABELS = {
    "contract_id": ("Contract ID",),
    "vendor_name": ("Vendor",),
    "buyer_name": ("Buyer",),
    "effective_date": ("Effective Date",),
    "currency": ("Currency",),
    "total_value": ("Total Contract Value", "Agreed Amount"),
    "payment_terms": ("Payment Terms",),
}

AMOUNT_FIELD_NAMES = frozenset({"total_amount", "total_value"})

NON_TOTAL_AMOUNT_LABELS = (
    "Subtotal",
    "Tax",
    "Fees",
    "Discount",
    "Historical Payment",
    "Amount Due",
    "Shipping",
)

CONFLICTING_TOTAL_LABELS = ("Total", "Grand Total", "Amount Total")

SUPPORTED_LAYOUT_LABELS = frozenset(
    label
    for labels in (
        *INVOICE_FIELD_LABELS.values(),
        *CONTRACT_FIELD_LABELS.values(),
    )
    for label in labels
)


@dataclass(frozen=True)
class VerificationRules:
    version: str = RULES_VERSION
    invoice_required_fields: tuple[str, ...] = INVOICE_REQUIRED_FIELDS
    contract_required_fields: tuple[str, ...] = CONTRACT_REQUIRED_FIELDS

    def required_fields(self, kind: DocumentKind) -> tuple[str, ...]:
        if kind is DocumentKind.INVOICE:
            return self.invoice_required_fields
        if kind is DocumentKind.CONTRACT:
            return self.contract_required_fields
        return ()

    def field_labels(self, kind: DocumentKind) -> dict[str, tuple[str, ...]]:
        if kind is DocumentKind.INVOICE:
            return INVOICE_FIELD_LABELS
        if kind is DocumentKind.CONTRACT:
            return CONTRACT_FIELD_LABELS
        return {}


DEFAULT_RULES = VerificationRules()
