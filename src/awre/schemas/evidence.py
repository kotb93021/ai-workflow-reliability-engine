"""Source evidence references for extracted information."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from awre.schemas.types import NonEmptyStr


class SourceEvidenceReference(BaseModel):
    """Pointer to source text that supports an extracted value."""

    model_config = ConfigDict(strict=True, extra="forbid")

    document_id: NonEmptyStr
    quote: str | None = None
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)
    locator: str | None = None

    @model_validator(mode="after")
    def validate_span_and_locator(self) -> SourceEvidenceReference:
        if (self.start_offset is None) ^ (self.end_offset is None):
            raise ValueError("start_offset and end_offset must be provided together")
        if (
            self.start_offset is not None
            and self.end_offset is not None
            and self.end_offset < self.start_offset
        ):
            raise ValueError("end_offset must be greater than or equal to start_offset")
        has_quote = self.quote is not None and self.quote.strip() != ""
        has_span = self.start_offset is not None
        has_locator = self.locator is not None and self.locator.strip() != ""
        if not (has_quote or has_span or has_locator):
            raise ValueError(
                "evidence reference requires a quote, a character span, or a locator"
            )
        if self.quote is not None and self.quote.strip() == "":
            raise ValueError("quote must be a non-empty string when provided")
        if self.locator is not None and self.locator.strip() == "":
            raise ValueError("locator must be a non-empty string when provided")
        return self
