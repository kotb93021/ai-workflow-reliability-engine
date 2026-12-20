# Day 001 Task 003 verification

Date of execution: 2026-12-20. Host clock reported `Sun Dec 20 03:00:58 AM UTC 2026`, which is 5:00 AM Africa/Cairo (UTC+2).

This record contains commands and results that were actually run. It does not claim live Gemini success, Windows verification, or Task 004 semantic/business validation.

Status labels used below: **IMPLEMENTED**, **OFFLINE VERIFIED**, **LIVE VERIFIED**, **NOT IMPLEMENTED**.

## Continuity

| Check | Actual result |
| --- | --- |
| cwd | `/workspace` |
| OS | Linux `6.12.120+` x86_64 |
| shell | bash; PowerShell absent |
| Python | 3.12.3 |
| branch | `cursor/day-001-task-001-setup-3a9d` |
| start commit | `98b4aa4de2a9489498849f23014ea2f33b0e6ca0` |
| working tree at start | clean |
| Task 002 commit | present |

## Baseline

Command: `/workspace/.venv/bin/python3 -m pytest -v --tb=short`  
Exit code: `0`  
Collected: 67  
Result: `67 passed in 0.19s`

## Official documentation consulted

- https://ai.google.dev/gemini-api/docs
- https://ai.google.dev/gemini-api/docs/structured-output
- https://ai.google.dev/gemini-api/docs/api-key
- https://ai.google.dev/gemini-api/docs/pricing
- https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash
- https://ai.google.dev/gemini-api/docs/libraries
- https://googleapis.github.io/python-genai/

Observed:

- Official library is `google-genai`. Legacy `google-generativeai` is not used.
- Installed and pinned version: `google-genai==3.12.0`
- Installed `GenerateContentConfig` includes `response_mime_type` and `response_json_schema`, and does not include `response_format`.
- Official SDK docs show `client.models.generate_content` with `gemini-3.8-flash` and JSON schema config.
- Official model page lists `gemini-3.8-flash` as stable with structured outputs supported.
- Official pricing page lists a free tier for `gemini-3.8-flash`. Billing was not enabled.

Live Gemini requests: **not executed**.

## Implementation status

| Component | Status |
| --- | --- |
| Provider interface and DI | IMPLEMENTED, OFFLINE VERIFIED |
| Mock provider | IMPLEMENTED, OFFLINE VERIFIED |
| Gemini adapter with fake SDK client | IMPLEMENTED, OFFLINE VERIFIED |
| Live Gemini request | NOT IMPLEMENTED as a verified run; smoke test PREPARED — LIVE VERIFICATION PENDING |
| Independent semantic verification | NOT IMPLEMENTED |
| Business validation | NOT IMPLEMENTED |
| Persistent audit store | NOT IMPLEMENTED |

## Intermediate failures

After the first extraction implementation, the suite collected 95 items and reported `3 failed, 92 passed`. The failures were EXT-023, EXT-024, and EXT-026. Cause: `_parse_sdk_response` treated a missing `finish_reason` as `None` and then evaluated `"SAFETY" in finish_reason`. The parser was corrected to use an empty string. The suite then passed.

## Mutations

Baseline for mutation tests:

```bash
/workspace/.venv/bin/python3 -m pytest -v --tb=short tests/integration/test_extraction.py::test_ext_008_malformed_money_rejected tests/integration/test_extraction.py::test_ext_009_timeout_explicit
```

Exit code: `0`. Result: `2 passed`.

### Mutation A

Exact change: `src/awre/extraction/money.py` was temporarily replaced so `parse_provider_money` converted `"twelve hundred"` to `Decimal("1200.00")` and otherwise used `Decimal(str(value))`.

Command:

```bash
/workspace/.venv/bin/python3 -m pytest -v --tb=short tests/integration/test_extraction.py::test_ext_008_malformed_money_rejected tests/integration/test_extraction.py::test_ext_007_decimal_precision
```

Exit code: `1`. Result: `1 failed, 1 passed`.

Detected by EXT-008: status became `succeeded` instead of `failed`.

### Mutation B

First attempt converted the `ExtractionError` handler into a succeeded result without a payload. Fail-safe tests failed with `ValidationError: succeeded invoice extraction requires an invoice payload`. That detected the mutation, but it did not produce the intended false-success symptom.

A second mutation converted provider failure into a successful extraction by substituting a mock success payload. EXT-009 and EXT-027 then failed because status was `succeeded` instead of `failed`. Exit code: `1`. Result: `2 failed`.

Restoration: original `money.py` and `service.py` were copied back from `/tmp` backups. `cmp` reported both files identical to the backups. Restored mutation tests: `2 passed`. Full suite after restoration: exit `0`. Mutations were not committed.

## Final regression

Command: `/workspace/.venv/bin/python3 -m pytest -v --tb=short`  
Exit code: `0`  
Observed summary: `95 passed in 0.48s`

Collected:

- `tests/integration/test_extraction.py`: 27
- `tests/integration/test_ingestion.py`: 18
- `tests/unit/test_config.py`: 3
- `tests/unit/test_contract_and_invoice.py`: 5
- `tests/unit/test_document_metadata.py`: 6
- `tests/unit/test_evidence.py`: 6
- `tests/unit/test_fields_and_money.py`: 10
- `tests/unit/test_fixtures.py`: 8
- `tests/unit/test_repository_safety.py`: 3
- `tests/unit/test_status_and_extraction_result.py`: 9
- Total: 95

Versions: Python 3.12.3, pydantic 2.14.4, pypdf 7.4.2, google-genai 3.12.0, pytest 9.2.0.

## Offline demo and smoke-test guards

```bash
/workspace/.venv/bin/python3 scripts/offline_extract_demo.py
```

Exit code: `0`. Observed mock success for invoice `INV-2001`, amount `1250.00`, `factual_accuracy_verified: False`.

```bash
/workspace/.venv/bin/python3 scripts/gemini_smoke_test.py
```

Exit code: `2`. Output: `refusing to run: pass --live to opt in`

```bash
/workspace/.venv/bin/python3 scripts/gemini_smoke_test.py --live
```

Exit code: `2`. Output: `refusing to run: AWRE_ENABLE_LIVE_LLM is not true`

The live smoke test itself was not executed.

## Security

- `.env` was absent at the start of the task.
- Ordinary tests used mock providers or injected fake SDK clients.
- No Gemini API key was requested, accessed, printed, or committed.
- Smoke-test guards refused to run without opt-in.

## Limitations

- No live Gemini verification
- No independent semantic validation
- No business validation
- Prompts are not a complete prompt-injection defense
- Structured output does not prove factual correctness
- No autonomous financial actions
- No production security claims
- Windows verification pending
- Free-tier availability depends on the owner's account and was not tested
