#!/usr/bin/env python3
"""Prepared live Gemini smoke test.

Status: PREPARED — LIVE VERIFICATION PENDING.

This script performs at most one generation request. It never falls back to
the mock provider, never prints credentials, and never activates billing.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from awre.config import load_settings
from awre.extraction.providers.gemini import GeminiExtractionProvider
from awre.extraction.service import ExtractionService
from awre.ingestion.loader import ingest_document
from awre.schemas.document import DocumentKind
from awre.schemas.status import ProcessingState

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_ignored_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line == "" or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live Gemini smoke test")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Required opt-in for a live Gemini request",
    )
    args = parser.parse_args(argv)
    if not args.live:
        print("refusing to run: pass --live to opt in", file=sys.stderr)
        return 2

    _load_ignored_dotenv(REPO_ROOT / ".env")
    settings = load_settings()
    if not settings.enable_live_llm:
        print("refusing to run: AWRE_ENABLE_LIVE_LLM is not true", file=sys.stderr)
        return 2
    if settings.gemini_api_key is None:
        print("refusing to run: GEMINI_API_KEY is not configured", file=sys.stderr)
        return 2
    if settings.gemini_model is None:
        print("refusing to run: GEMINI_MODEL is not configured", file=sys.stderr)
        return 2

    ingested = ingest_document(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    provider = GeminiExtractionProvider(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
        enable_live=True,
    )
    outcome = ExtractionService(provider).extract(ingested, kind=DocumentKind.INVOICE)
    print("provider:", outcome.evidence.provider_name)
    print("model:", outcome.evidence.model)
    print("mode:", outcome.evidence.mode)
    print("status:", outcome.result.status.state.value)
    if outcome.evidence.token_usage is not None:
        print("prompt_tokens:", outcome.evidence.token_usage.prompt_tokens)
        print("output_tokens:", outcome.evidence.token_usage.output_tokens)
        print("total_tokens:", outcome.evidence.token_usage.total_tokens)
    if outcome.result.invoice is not None:
        invoice = outcome.result.invoice
        print("invoice_id:", invoice.invoice_id.value)
        print("vendor_name:", invoice.vendor_name.value)
        print("currency:", invoice.currency.value)
        print("total_amount:", invoice.total_amount.value)
        print("contract_reference:", invoice.contract_reference.value)
    if outcome.result.status.state is not ProcessingState.SUCCEEDED:
        print("error_category:", outcome.evidence.error_category)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
