"""Invoice extraction schema."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from awre.schemas.fields import ExtractedField
from awre.schemas.types import CurrencyCode, IsoDate, Money, NonEmptyStr


class InvoiceExtraction(BaseModel):
    """Structured invoice fields. Missing information is explicit."""

    model_config = ConfigDict(strict=True, extra="forbid")

    invoice_id: ExtractedField[NonEmptyStr]
    vendor_name: ExtractedField[NonEmptyStr]
    invoice_date: ExtractedField[IsoDate]
    currency: ExtractedField[CurrencyCode]
    total_amount: ExtractedField[Money]
    contract_reference: ExtractedField[NonEmptyStr]
