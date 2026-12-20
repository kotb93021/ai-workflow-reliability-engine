"""Extraction result schema."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from awre.schemas.contract import ContractExtraction
from awre.schemas.document import DocumentKind, DocumentMetadata
from awre.schemas.invoice import InvoiceExtraction
from awre.schemas.status import ProcessingState, ProcessingStatus


class ExtractionResult(BaseModel):
    """Outcome of an extraction attempt for one document.

    Schema validity is not treated as proof of factual accuracy.
    """

    model_config = ConfigDict(strict=True, extra="forbid")

    document: DocumentMetadata
    status: ProcessingStatus
    contract: ContractExtraction | None = None
    invoice: InvoiceExtraction | None = None
    errors: list[str] = Field(default_factory=list)
    factual_accuracy_verified: bool = False
    evidence_verified: bool = False

    @model_validator(mode="after")
    def validate_result_consistency(self) -> ExtractionResult:
        if any(error.strip() == "" for error in self.errors):
            raise ValueError("errors must not contain empty strings")

        if self.document.kind is DocumentKind.CONTRACT and self.invoice is not None:
            raise ValueError("contract documents cannot carry an invoice payload")
        if self.document.kind is DocumentKind.INVOICE and self.contract is not None:
            raise ValueError("invoice documents cannot carry a contract payload")

        if self.status.state is ProcessingState.SUCCEEDED:
            if self.errors:
                raise ValueError("succeeded extraction cannot carry errors")
            if self.document.kind is DocumentKind.CONTRACT and self.contract is None:
                raise ValueError(
                    "succeeded contract extraction requires a contract payload"
                )
            if self.document.kind is DocumentKind.INVOICE and self.invoice is None:
                raise ValueError(
                    "succeeded invoice extraction requires an invoice payload"
                )
            if self.document.kind is DocumentKind.UNKNOWN:
                raise ValueError("unknown documents cannot succeed extraction")
        elif self.status.state is ProcessingState.FAILED:
            if self.contract is not None or self.invoice is not None:
                raise ValueError(
                    "failed extraction cannot present a structured payload as success"
                )
        return self
