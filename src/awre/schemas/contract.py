"""Contract extraction schema."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from awre.schemas.fields import ExtractedField
from awre.schemas.types import CurrencyCode, IsoDate, Money, NonEmptyStr


class ContractExtraction(BaseModel):
    """Structured contract fields. Missing information is explicit."""

    model_config = ConfigDict(strict=True, extra="forbid")

    contract_id: ExtractedField[NonEmptyStr]
    vendor_name: ExtractedField[NonEmptyStr]
    buyer_name: ExtractedField[NonEmptyStr]
    effective_date: ExtractedField[IsoDate]
    currency: ExtractedField[CurrencyCode]
    total_value: ExtractedField[Money]
    payment_terms: ExtractedField[NonEmptyStr]
