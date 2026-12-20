# Day 002 Task 001 verification: business rules and cross-document validation

Date: 2026-12-20. Host: Windows 10.0.26300, PowerShell, CPython 3.12.10 (`.venv`).

This record contains only results that were observed in this session. Items that were not run are labeled.

## Scope

Implemented:

- `src/awre/business/` (`models`, `gate`, `rules`, `service`) with policy `business-policy-v1`, rules RULE-001 to RULE-005, and four document outcomes.
- `src/awre/extraction/providers/scripted.py`, an offline scripted provider used only by tests and the demo.
- Synthetic scenarios A to M with independent expected results.
- Tests BUS-001 to BUS-024.
- `scripts/offline_business_validation_demo.py`.

Requirements: REQ-016, REQ-017, REQ-018 (new), and updates to REQ-007, REQ-009, REQ-010, REQ-011, REQ-014. Decision record: `docs/decisions/ADR-012-business-validation-policy.md`.

Not implemented (explicitly out of scope for this task): duplicate detection, persistent storage, n8n, dashboard, autonomous agents, financial approval, payment handling, tolerances, taxes, installments, partial payments, amendments, currency conversion.

No live API request was made in this task. `.env` was not modified.

## Part 1: Day 001 closure

Separate commit `7f6a226` ("Close Day 001: shared .env loading, Windows LF fixtures, live smoke evidence"). Ten files: `.gitattributes`, `README.md`, `docs/requirements/requirements.md`, `docs/verification/day-001-quality-gate.md`, `docs/verification/day-001-windows-setup.md`, `scripts/gemini_smoke_test.py`, `src/awre/config.py`, `tests/conftest.py`, `tests/unit/test_config.py`, `tests/unit/test_repository_safety.py`.

Baseline observations:

- A clean checkout of `main` initially failed 12 tests. Cause: Windows `core.autocrlf=true` converted fixtures to CRLF, which changes content hashes and breaks PDF parsing. Fix: `.gitattributes` pins LF; `samples/` and `tests/fixtures/` were restored from Git.
- After the fix and the closure changes, the offline suite reported **181 passed**.
- Live smoke values: five of six extracted invoice values were directly observed and equal the independent fixture. The live `invoice_date` value was **not** printed by the script at the time, so it was **not directly observed**. This is documented in `day-001-windows-setup.md`; no extra live request was made to close the gap. The smoke script now prints `invoice_date` (CFG-017, offline).
- Token usage as reported by the provider: prompt 314, output 238, total 1054. The difference is unexplained by the recorded evidence and no explanation is given.

## Part 2: Automated test results

Final full offline regression (observed): `264 passed`, exit code `0`. This is 181 baseline tests plus 83 new business tests (55 in `tests/integration/test_business_validation.py`, 28 in `tests/unit/test_business_rules.py`).

All tests run real ingestion, extraction orchestration, schema validation, semantic verification, and business validation. Only the provider boundary is replaced by `ScriptedMockProvider`. No network request is made.

Test independence:

- Source documents: `samples/`.
- Expected per-document values: `tests/fixtures/expected/<document>.json`.
- Expected business results per scenario: `tests/fixtures/expected/business-scenarios.json`.

The scenario expectations are written as literal values. They are not produced by the code under test.

### Business test identifiers

See the table in `docs/requirements/requirements.md` (BUS-001 to BUS-024). Notable coverage:

- Every rule has pass and fail cases, including a one cent overbilling (scenario B) and underbilling (scenario C).
- Near-match vendor (`Northwind Demo Supplies, LLC`) fails RULE-002 (scenario L). A thousands-separated source amount `1,250.00` still equals the contract (scenario M).
- Currency mismatch blocks RULE-004 with no conversion (BUS-020).
- The gate rejects failed ingestion, failed extraction, malformed responses, contradicted, ambiguous, missing, and unverified fields, wrong document type, inconsistent identity, the same document in both roles, and tampered flags or evidence (BUS-007 to BUS-010, BUS-016, BUS-017, BUS-022).
- Reports cannot carry `financial_approval=True` or `payment_action=True` (BUS-015, BUS-023).
- The business package imports no provider SDK, parsing, storage, dashboard, or workflow code (BUS-021, an AST scan).
- The demo is offline, labeled simulated, and shows the extraction-error versus business-exception distinction (BUS-024).

## Part 3: Scenario results

Observed from `scripts/offline_business_validation_demo.py --all` (exit code `0`). The same outcomes are asserted against the independent expectations by the scenario tests.

| ID | Scenario | Outcome |
| --- | --- | --- |
| A | Matching contract and invoice | `BUSINESS_RULES_PASSED` |
| B | Overbilled by one cent (`+0.01`) | `BUSINESS_EXCEPTION` (RULE-004 `AMOUNT_OVERBILLED`) |
| C | Underbilled (`-150.00`) | `BUSINESS_EXCEPTION` (RULE-004 `AMOUNT_UNDERBILLED`) |
| D | Currency mismatch | `BUSINESS_EXCEPTION` (RULE-003 `CURRENCY_MISMATCH`) |
| E | Vendor mismatch | `BUSINESS_EXCEPTION` (RULE-002 `VENDOR_MISMATCH`) |
| F | Incorrect contract reference | `BUSINESS_EXCEPTION` (RULE-001 `CONTRACT_REFERENCE_MISMATCH`) |
| G | Missing invoice total | `SOURCE_VERIFICATION_REQUIRED` |
| H | Schema-valid but wrong AI amount (`9999.00`) | `SOURCE_VERIFICATION_REQUIRED` |
| I | Verified invoice, genuine overbilling (`+150.00`) | `BUSINESS_EXCEPTION` (RULE-004 `AMOUNT_OVERBILLED`) |
| J | Verified invoice, unverified (ambiguous) contract | `SOURCE_VERIFICATION_REQUIRED` |
| K | Multiple simultaneous violations | `BUSINESS_EXCEPTION` (RULE-001, RULE-002, RULE-004 all `FAIL`) |
| L | Near-match vendor | `BUSINESS_EXCEPTION` (RULE-002 `VENDOR_MISMATCH`) |
| M | `1,250.00` formatted source amount | `BUSINESS_RULES_PASSED` |

## Part 4: Controlled mutation evidence

Baseline checksums (SHA-256) were recorded before mutating: `rules.py` `DCB72ACD58955111C07E5C34F51DA2426BD9D99C00631AD3D02A0AF2718E52F5`, `gate.py` `C1E2EB1A4379D0D5D1C8D6D7C8618E72CD6FF48C38C4100098D7CEE1E5CBE978`.

### Mutation A: amount rule always passes

Change: in `rules.py` the condition `if invoice_amount == contract_amount:` was temporarily forced true.

Observed: `10 failed, 252 passed`, exit code `1` (before BUS-024 existed, total 262). Failing tests included scenarios B, C, I, and K, BUS-002, BUS-003, BUS-009, BUS-011, BUS-012, and `test_bus_019_discrepancy_is_exact_and_signed`.

Restored. Checksums were identical to baseline. Full suite after restoration: `262 passed`.

### Mutation B: gate reports no findings

Change: in `gate.py` the collected findings were temporarily discarded, so a document with contradicted, missing, or unverified fields could not be reported as such.

Observed: `22 failed, 240 passed`, exit code `1`. Failing tests included scenarios G, H, and J, BUS-007, BUS-008 (contradicted, ambiguous, failed_extraction, malformed_response variants), BUS-009, BUS-010, BUS-014 (scenario H), the BUS-016 precedence test, eight BUS-017 tampering tests, and BUS-022 (scenarios H and G).

Honest nuances:

- The failed-ingestion case was not affected, because that early-return path was not part of the mutation.
- Direct inspection of scenarios H, J, and G under this mutation showed they crashed with `KeyError`; they did not silently pass. The rules take their values only from `VERIFIED` fields, so a missing view fails loudly. This is defense in depth, but it means these tests were caught by an exception, not by a business outcome assertion. Across the 22 failures there was a mix of `KeyError`, the fail-safe `RuntimeError` raised by the service when the gate yields neither findings nor views, and `AssertionError`.

Restored. Checksums were identical to baseline. Full suite after restoration: `262 passed`. A search for the mutation marker in `src` found nothing.

## Part 5: Offline demo

`.\.venv\Scripts\python.exe scripts\offline_business_validation_demo.py` exited `0`.

- Scenario 1 (wrong AI amount): AI claimed `9999.00`, source `1250.00`, field `CONTRADICTED` (`VALUE_CONTRADICTED`), business outcome `SOURCE_VERIFICATION_REQUIRED`, rules `BLOCKED`.
- Scenario 2 (correct AI, invoice violates contract): AI claimed `1400.00`, source `1400.00`, field `VERIFIED`, business outcome `BUSINESS_EXCEPTION`, RULE-004 `AMOUNT_OVERBILLED`, discrepancy `150.00`.
- Both print `financial_approval: False | payment_action: False`, and label provider output as simulated (`mock-scripted`).

Case study: `docs/case-studies/ai-error-versus-business-discrepancy.md`.

## Part 6: Security verification

Observed in this session:

- `.env` is ignored (`git check-ignore -v .env` matched `.gitignore:2:.env`, exit `0`).
- `.env` is not tracked (`git ls-files .env` returned no entry) and no commit in any ref touched it (`git log --all -- .env` returned 0 commits).
- No files were staged before the commits.
- A pattern scan for the Google API key shape (`AIza` followed by 35 key characters) over 185 tracked and untracked-but-not-ignored files found no match (exit `1`), and a scan of the full patch history of all refs found 0 matching lines.
- No `.env`, virtual environment, database, `.pem`, or `.key` file is tracked.

Limitations of this check: it is pattern-based. It would not detect a secret with a different shape. The key value itself was deliberately not read or compared, to avoid handling the credential. An attempt to compare the literal key value was blocked by the environment's auto-review and was not run.

## Known limitations

- Demonstration policy only. Exact amount equality, no tolerance, taxes, installments, partial payments, duplicates, purchase orders, or amendments.
- The gate and verifier support only the documented labeled synthetic layouts.
- Reports exist in memory only. No persistence, review UI, or workflow routing.
- The simulated AI errors are scripted. They are not evidence about real model behavior.
- The only live provider evidence is one Gemini smoke run on one synthetic invoice (Day 001). The live `invoice_date` value was not directly observed.
- A passing result is not financial approval. No payment capability exists.

## Addendum (Day 002 Task 002)

- The 262 run in the mutation phase preceded the two BUS-024 demo tests (`-k bus_024` collects 2), which explains 262 versus the final 264. No test was removed or skipped.
- Mutation B above was detected partly through `KeyError` crashes. A crash alone is not evidence of a correct fail-safe, so Task 002 added BUS-025 (23 tests): an incomplete verified view now yields an explicit `BLOCKED` outcome with finding `VERIFIED_VIEW_INCOMPLETE`. Against the Task 001 service code those tests fail 19 of 23; with the hardened code they pass. See `docs/verification/day-002-task-002.md`.
