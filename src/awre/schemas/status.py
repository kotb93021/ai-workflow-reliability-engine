"""Processing status schema."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, model_validator

from awre.schemas.types import NonEmptyStr


class ProcessingState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


class ProcessingStatus(BaseModel):
    """Traceable status for one processing run.

    Failed and review-needed states cannot be reported as success.
    """

    model_config = ConfigDict(strict=True, extra="forbid")

    run_id: NonEmptyStr
    state: ProcessingState
    review_required: bool
    error_code: str | None = None
    error_message: str | None = None

    @model_validator(mode="after")
    def validate_fail_safe_state(self) -> ProcessingStatus:
        if self.error_code is not None and self.error_code.strip() == "":
            raise ValueError("error_code must be a non-empty string when provided")
        if self.error_message is not None and self.error_message.strip() == "":
            raise ValueError("error_message must be a non-empty string when provided")

        if self.state is ProcessingState.SUCCEEDED:
            if self.review_required:
                raise ValueError("succeeded status cannot require review")
            if self.error_code is not None or self.error_message is not None:
                raise ValueError("succeeded status cannot carry error details")
        elif self.state is ProcessingState.FAILED:
            if not self.review_required:
                raise ValueError("failed status requires human review")
            if self.error_code is None:
                raise ValueError("failed status requires an error_code")
        elif self.state is ProcessingState.NEEDS_REVIEW:
            if not self.review_required:
                raise ValueError("needs_review status requires human review")
        return self
