"""Provider-independent extraction package."""

from awre.extraction.factory import build_provider
from awre.extraction.service import ExtractionOutcome, ExtractionService

__all__ = ["ExtractionOutcome", "ExtractionService", "build_provider"]
