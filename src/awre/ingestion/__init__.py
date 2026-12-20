"""Document ingestion package."""

from awre.ingestion.errors import IngestionError
from awre.ingestion.loader import (
    ExtractedPage,
    IngestionResult,
    evidence_for_quote,
    ingest_document,
)

__all__ = [
    "ExtractedPage",
    "IngestionError",
    "IngestionResult",
    "evidence_for_quote",
    "ingest_document",
]
