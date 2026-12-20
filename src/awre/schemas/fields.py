"""Explicit extracted-field wrapper for present, missing, or uncertain values."""

from __future__ import annotations

from enum import Enum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from awre.schemas.evidence import SourceEvidenceReference

T = TypeVar("T")


class FieldPresence(str, Enum):
    PRESENT = "present"
    MISSING = "missing"
    UNCERTAIN = "uncertain"


class ExtractedField(BaseModel, Generic[T]):
    """A single extracted field with explicit presence and optional evidence."""

    model_config = ConfigDict(strict=True, extra="forbid")

    presence: FieldPresence
    value: T | None = None
    evidence: list[SourceEvidenceReference] = Field(default_factory=list)
    uncertainty_reason: str | None = None

    @model_validator(mode="after")
    def validate_presence(self) -> ExtractedField[T]:
        if self.presence is FieldPresence.MISSING:
            if self.value is not None:
                raise ValueError("missing fields must have value=None")
            if self.uncertainty_reason is not None:
                raise ValueError("missing fields must not carry an uncertainty_reason")
        elif self.presence is FieldPresence.PRESENT:
            if self.value is None:
                raise ValueError("present fields must have a value")
            if self.uncertainty_reason is not None:
                raise ValueError("present fields must not carry an uncertainty_reason")
        elif self.presence is FieldPresence.UNCERTAIN:
            if self.uncertainty_reason is None or self.uncertainty_reason.strip() == "":
                raise ValueError(
                    "uncertain fields require a non-empty uncertainty_reason"
                )
        return self
