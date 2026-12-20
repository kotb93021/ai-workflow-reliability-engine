# ADR-008: Structured output and trust boundaries

- Status: Accepted
- Date: 2026-12-20
- Task: Day 001 Task 003

## Context

A provider can return JSON that matches a schema and still be factually wrong, incomplete, or supported by fabricated quotes. Model output is untrusted. Document text is also untrusted.

## Decision

Keep these layers separate:

1. Provider execution success
2. Response parsing
3. Schema validity
4. Extraction completeness
5. Source evidence candidates
6. Semantic correctness
7. Business validation
8. Human approval

Additional trust rules:

- The application assigns document IDs, hashes, execution metadata, and statuses.
- Provider money values are decimal strings and become `Decimal` only after local validation.
- Missing required values stay missing or require review. Placeholder financial values are not invented.
- The model may return candidate quotes and page references. Those quotes are not verified merely because the model supplied them.
- Model-generated offsets are not trusted.
- Schema validity is not factual accuracy and is not business approval.
- Prompts separate application instructions from untrusted document text. Prompts are not a complete prompt-injection defense.
- Tools, browsing, function execution, grounding, and autonomous actions are not enabled.

Structured output method used by the Gemini adapter:

- SDK: official `google-genai==3.12.0`
- Call: `client.models.generate_content`
- Config: `response_mime_type="application/json"` and `response_json_schema=...`

This method is documented in the official Google GenAI Python SDK documentation and is present on `GenerateContentConfig` in the installed SDK. The public structured-output page also shows an Interactions API form. Task 003 uses the generate-content JSON-schema method because that is the method available and documented for the installed SDK.

Official docs list `gemini-3.8-flash` as a stable model with structured-output support. Account availability is not assumed. The model name remains configurable.

## Consequences

- Passing extraction tests does not mean an invoice is accurate or approved.
- Task 004 must add independent semantic verification and business validation.
- Live Gemini behavior remains unverified until a later opt-in smoke test.

## Alternatives considered

- Trusting structured output as verified extraction: rejected because schema compliance is not evidence.
- Letting the model assign document identity: rejected because identity comes from ingestion.
