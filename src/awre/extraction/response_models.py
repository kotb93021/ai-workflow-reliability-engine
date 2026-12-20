"""Provider-facing structured response models.

These models accept candidate values from a provider. Application identity,
hashes, statuses, and verified evidence are assigned later.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CandidateField(BaseModel):
    """One nullable candidate field with optional unverified source hints."""

    model_config = ConfigDict(strict=True, extra="forbid")

    value: str | None
    quote: str | None = None
    page: int | None = Field(default=None, ge=1)
    uncertain: bool = False
    uncertainty_reason: str | None = None

    @model_validator(mode="after")
    def validate_uncertainty(self) -> CandidateField:
        if self.quote is not None and self.quote.strip() == "":
            raise ValueError("quote must be a non-empty string when provided")
        if self.uncertain:
            if self.uncertainty_reason is None or self.uncertainty_reason.strip() == "":
                raise ValueError(
                    "uncertain fields require a non-empty uncertainty_reason"
                )
        elif self.uncertainty_reason is not None:
            raise ValueError(
                "uncertainty_reason is allowed only when uncertain is true"
            )
        return self


class ContractProviderResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    contract_id: CandidateField
    vendor_name: CandidateField
    buyer_name: CandidateField
    effective_date: CandidateField
    currency: CandidateField
    total_value: CandidateField
    payment_terms: CandidateField


class InvoiceProviderResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    invoice_id: CandidateField
    vendor_name: CandidateField
    invoice_date: CandidateField
    currency: CandidateField
    total_amount: CandidateField
    contract_reference: CandidateField
