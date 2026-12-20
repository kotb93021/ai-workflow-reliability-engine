#!/usr/bin/env python3
"""Prepared live Gemini foundation smoke test.

Status: LIVE SMOKE TEST PREPARED / LIVE EXECUTION PENDING.

This script performs at most one generation request. It never falls back to
the mock provider, never prints credentials, and never activates billing.
A successful API response alone does not pass if semantic verification fails.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from awre.config import load_settings
from awre.extraction.providers.gemini import GeminiExtractionProvider
from awre.pipeline.models import FoundationOutcome
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[1]
SMOKE_FIXTURE = REPO_ROOT / "samples/invoices/matching-invoice-001.txt"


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
    parser = argparse.ArgumentParser(description="Live Gemini foundation smoke test")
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

    provider = GeminiExtractionProvider(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
        enable_live=True,
    )
    result = FoundationPipeline(provider).run(SMOKE_FIXTURE, kind=DocumentKind.INVOICE)
    evidence = result.evidence
    print("provider:", evidence.provider_name)
    print("configured_model:", settings.gemini_model)
    extraction_evidence = result.extraction_evidence
    response_model_version = (
        None if extraction_evidence is None else extraction_evidence.response_model_version
    )
    print("response_model_version:", response_model_version)
    print("mode:", evidence.mode)
    print("document_id:", evidence.document_id)
    print("content_sha256:", evidence.content_sha256)
    print("duration_ms:", evidence.duration_ms)
    print("outcome:", result.outcome.value)
    print("financial_approval:", evidence.financial_approval)
    print("payment_action:", evidence.payment_action)
    if extraction_evidence is not None and extraction_evidence.token_usage is not None:
        usage = extraction_evidence.token_usage
        print("prompt_tokens:", usage.prompt_tokens)
        print("output_tokens:", usage.output_tokens)
        print("total_tokens:", usage.total_tokens)
    if result.extraction is not None:
        print("extraction_status:", result.extraction.status.state.value)
        invoice = result.extraction.invoice
        if invoice is not None:
            print("invoice_id:", invoice.invoice_id.value)
            print("vendor_name:", invoice.vendor_name.value)
            print("currency:", invoice.currency.value)
            print("total_amount:", invoice.total_amount.value)
            print("contract_reference:", invoice.contract_reference.value)
    if result.verification is not None:
        print("verification_outcome:", result.verification.outcome.value)
        for item in result.verification.field_results:
            print(
                "field:",
                item.field_name,
                "status:",
                item.status.value,
                "reason:",
                item.reason_code,
            )
    if result.review_reasons:
        print("review_reasons:", ", ".join(result.review_reasons))
    if evidence.error_category is not None:
        print("error_category:", evidence.error_category)
    if result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
