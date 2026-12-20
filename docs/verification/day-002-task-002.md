# Day 002 Task 002 verification: duplicate detection and idempotency

Date: 2026-12-20. Host: Windows 10.0.26300, PowerShell, CPython 3.12.10 (`.venv`).

This record contains only results that were observed in this session. Items that were not run are labeled. All AI extraction output used in tests and demos is **simulated** by an offline scripted provider.

## Scope

Implemented:

- `src/awre/deduplication/` (`models`, `identity`, `registry`, `service`) with policy `dedup-policy-v1`, an injectable registry interface, and an in-memory registry.
- Exact-file duplicate detection (reuses the ingestion SHA-256), business-identity duplicate detection (verified vendor + verified invoice ID), conflicting-duplicate detection, idempotency keys, replay, and idempotency conflicts.
- Hardening of the Task 001 business service (explicit blocked outcome instead of `KeyError`/`RuntimeError`), tests BUS-025.
- Tests DUP-001 to DUP-029 (see the requirements document), parametrized edge cases, nine new synthetic fixtures, and `scripts/offline_deduplication_demo.py`.

Requirements: REQ-008 (revised), REQ-019, REQ-020, REQ-021, and updates to REQ-009, REQ-010, REQ-011, REQ-014, REQ-018. Decision records: `docs/decisions/ADR-013-business-identity-and-deduplication.md`, `docs/decisions/ADR-014-idempotency-and-replay-policy.md`.

Not implemented: persistent storage, distributed idempotency, n8n, dashboard, fuzzy vendor matching, corrected-invoice supersession, payment or financial approval. No live API request was made and `.env` was not modified.

## Part 1: GitHub email privacy fix

Before the fix, both unpublished commits carried the owner's private email address from the global Git configuration, and GitHub rejected the push (GH007). The private address is not reproduced here.

- Identity verified through the authenticated GitHub CLI: login `kotb93021`, numeric id `291901485`. The noreply address `291901485+kotb93021@users.noreply.github.com` matches the id-based format.
- Repository-local `user.name` and `user.email` were set. Global Git configuration was not changed. GitHub email privacy was not disabled.
- Preconditions checked: clean working tree, exactly two unpublished commits, local `main` not behind `origin/main`, both commits authored by the owner.
- Only author and committer email metadata of the two unpublished commits were rewritten. Published history (`2b0b14f` and earlier) was not touched.

| Commit | Original | Rewritten |
| --- | --- | --- |
| Day 001 closure | `7f6a226` | `b1291fc` |
| Day 002 Task 001 | `64e569c` | `78f8c61` |

- HEAD tree hash before and after: `d7409c33c895ae68c7553b34e1dc86612f9ae4e6` (identical, so file contents are unchanged).
- Push: normal fast-forward `2b0b14f..78f8c61` to `main`. No force. `origin/main` equals local `main` (`78f8c61`) after the push.
- The current `git log` author and committer for both commits is the noreply identity.

## Part 2: Baseline and evidence review

Baseline before any Task 002 code: `264 passed`.

### Why 262 in the mutation phase and 264 in the final regression

The record: the 262 run (181 baseline + 81 business tests) was taken before the offline demo was written. The demo test BUS-024 was added afterwards. Collecting with `-k bus_024` observes exactly **2** tests (`test_bus_024_demo_is_offline_labeled_simulated_and_shows_the_distinction` and `test_bus_024_demo_all_scenarios_table_matches_independent_expectations`). 262 + 2 = 264. The Task 001 mutation experiments therefore ran against the suite without the demo tests, and the post-restoration run at that time also reported 262. No test was removed or skipped.

### Mutation B review and hardening (BUS-025)

Finding: under Task 001 Mutation B (source-verification findings discarded), scenarios G, H and J failed because of `KeyError` crashes. A crash is not evidence of correct fail-safe behavior: a different fault could leave the same hole.

Hardening in `src/awre/business/service.py` (plus one code added to `rules.py`): a verified view that is incomplete (missing value, missing evidence, or missing view while no findings exist) now yields an explicit `BLOCKED` outcome with finding `VERIFIED_VIEW_INCOMPLETE`. The service no longer raises `RuntimeError` or `KeyError` for this condition.

Tests: `tests/integration/test_business_fail_safe.py`, 23 tests (BUS-025). They assert the specific outcome, the reason code, that all rules are `BLOCKED`, and that both approval flags are `False`. Defects are injected by corrupting the gate's output, not by editing the code under test.

Observed proof that the tests detect the defect class:

- With the Task 001 `service.py` and `rules.py` restored from `HEAD`: **19 failed, 4 passed** (17 `KeyError`, 1 `RuntimeError`, 1 `AssertionError`), exit 1.
- With the hardened files: **23 passed**.
- The hardened files were restored from a copy and their checksums were verified identical to the pre-experiment checksums.

## Part 3: Automated test results

Final full offline regression (observed after all test changes): `445 passed`, exit code `0`.

Composition: 264 baseline + 23 (`tests/integration/test_business_fail_safe.py`) + 92 (`tests/integration/test_deduplication.py`) + 66 (`tests/unit/test_deduplication_units.py`) = 445.
Test independence:

- Expected classifications live in `tests/fixtures/expected/*.json` and in the test source, separate from the sample documents.
- `tests/dedup_helpers.py` builds the expected SHA-256 and the expected request fingerprint with `hashlib` and hand-written canonical JSON, not by calling `request_fingerprint` or `identity_digest`.
- Fault injection uses a proxy registry (`HookedRegistry`) around the real in-memory registry; the service under test is not edited.
- Concurrency tests (16, 16 and 12 threads) assert exactly one `NEW_INVOICE` and registry size 1 for equivalent concurrent submissions.
- Test code does not import the provider SDK, and no network request is made.

Lint: `ruff` and `mypy` are not installed in this environment and were **not run**. No lint or type-check result is claimed.

## Part 4: Mutation experiments (final tree)

Procedure: a driver script copied `src/awre/deduplication/service.py`, applied exactly one controlled single-line mutation, ran the full suite, restored the original, and compared SHA-256. These runs used the final 445-test suite. The driver and its output are temporary files and are not committed; mutated code was not committed.

Baseline `service.py` SHA-256: `777A99CFE920C8D67CCD3417ED0D81925ED198D0E0AC962223A9C5A1BCB2D3FC`.

| Mutation | Change | Result | Failure types |
| --- | --- | --- | --- |
| A | Hash-only matching: the business-identity lookup is replaced by `None` | 15 failed, 430 passed, exit 1 | 15 `AssertionError` |
| B | Idempotency key reuse accepted even when the request fingerprint differs | 6 failed, 439 passed, exit 1 | 6 `AssertionError` |
| C | Unverified (AI-claimed) fields are used to register identity | 26 failed, 419 passed, exit 1 | 13 `KeyError`, 13 `AssertionError` |
| D (supplementary) | The damaged-verified-view guard is removed | 8 failed, 437 passed, exit 1 | 8 `KeyError` |

After every restoration the checksum matched the baseline (`identical=True`), no `MUTATION` marker remained in `src`, and the post-restore run reported `445 passed` (exit 0).

Notes, stated honestly:

- Mutation C is detected partly by `KeyError` crashes (13 of 26 failures). The 12 DUP-010 damaged-view tests and the remaining assertion failures assert explicit outcomes, so the detection does not rely on crashes alone, but the crashes are not counted as fail-safe evidence.
- Mutation D produces only `KeyError` failures, and they are the point: the test asserts an explicit `VERIFICATION_REQUIRED` outcome, so a crash fails the test.
- A first attempt at Mutation D produced a `SyntaxError` because the marker comment swallowed the rest of the line; that run was invalid, was discarded, and the mutation was corrected and rerun. Only the corrected run is reported.
- Under Mutation A the registry's uniqueness constraint turns business duplicates and conflicts into `DEDUPLICATION_FAILED`, so no second record is created but the diagnosis is wrong. A hash-only variant with a registry that has **no** uniqueness constraint was **not** run, so what such a registry would do was not observed here.

## Part 5: Offline demonstration

`python scripts/offline_deduplication_demo.py` (observed). The output labels all extraction as SIMULATED and states that the registry is in memory only and registration does not mean approval. Registry size after each step:

| Step | Scenario | Classification | Idempotency | Registry size |
| --- | --- | --- | --- | --- |
| 1 | First submission | `NEW_INVOICE` | `FIRST_EXECUTION` | 1 |
| 2 | Identical file, new key | `EXACT_FILE_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 3 | Same bytes, new filename | `EXACT_FILE_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 4 | Same invoice as PDF (different bytes) | `BUSINESS_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 5 | Same identity, different amount | `CONFLICTING_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 6 | Same key, same request | `NEW_INVOICE` (replayed) | `REPLAYED` | 1 |
| 7 | Same key, different request | `IDEMPOTENCY_CONFLICT` | `KEY_CONFLICT` | 1 |
| 8 | Different invoice, same vendor | `NEW_INVOICE` | `FIRST_EXECUTION` | 2 |

The summary line reports that every step matched the independently written expectations (`yes`). The demo was also run under Mutation A: steps 4 and 5 became `DEDUPLICATION_FAILED` and the summary reported `NO` (exit non-zero). See `docs/case-studies/beyond-file-hash-duplicate-detection.md`.

## Part 6: Security and safety checks

- Approval flags: `financial_approval` and `payment_action` are `Literal[False]` on `DeduplicationReport`; DUP-020 checks every report class and every classification.
- Verified-only identity: DUP-009, DUP-010 and DUP-028 show that missing or unverified fields yield `VERIFICATION_REQUIRED`, no fingerprint is derived from AI claims, and nothing is registered.
- No raw document text in reports or logs: DUP-024 and a no-`print` source check. Reports hold hashes, normalized identity keys, and the required evidence locators only.
- Registry failures yield `DEDUPLICATION_FAILED`, leave no partial state, and allow retry without consuming the key (DUP-017, DUP-025). Non-registry exceptions propagate and roll back the transaction.
- Import independence: DUP-019 scans the imports of every module in the package with `ast` and rejects provider SDKs, HTTP and socket libraries, database clients, `n8n`, `logging`, and the `awre.extraction`, `awre.ingestion`, `awre.persistence`, `awre.workflows` and `awre.pipeline.service` packages.
- `.env`, secrets, and email privacy checks for the outgoing commit are recorded in the final report of this task (see the commit and push section below).

## Known limitations

- **In-memory only.** State is discarded when the process exits. No persistence across restarts.
- **No distributed idempotency.** The registry uses a single process-wide lock. Not exactly-once across processes or hosts.
- **Replay returns a stored decision**, not a re-execution of the pipeline; a different execution ID is issued with `original_execution_id` set.
- **Not production-grade vendor identity matching.** Vendor identity is Unicode form + whitespace + case only. `Northwind Demo Supplies, LLC` and `Northwind Demo Supplies LLC` are different identities by design (no fuzzy matching).
- **Invoice IDs are case-sensitive**, normalized only by trimming and whitespace collapse.
- **No supersession rule** for corrected or reissued invoices; they appear as conflicts or duplicates for human review.
- **Demonstration policy only.** `dedup-policy-v1` is not an accounting or legal duplicate policy. The amount is deliberately excluded from identity.
- **No payment or financial approval** capability exists. Registration means "seen", not "approved".
- **No lint** (`ruff`, `mypy`) was run.
- **Live Gemini was not used** in Day 002 Task 002.
