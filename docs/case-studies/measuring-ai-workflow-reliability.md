# Measuring AI workflow reliability

A passing test count is a useful start and a weak finish. Day 004 Task 001 ended with 1049 default tests and 105 n8n runtime tests. That total said nothing about unused imports, type inconsistencies, untested SQL guards, or how long a simulated workflow takes on this machine.

## What static analysis discovered

The first Ruff run reported 67 findings, mostly unused imports and import order, plus `zip` without `strict=` and one FastAPI `Depends` default. Those were fixed without blanket suppressions.

The first Mypy run reported 131 errors in 18 files. Many were unpacked dictionaries and loosely typed payloads at the business gate, deduplication reports, workflow result assembly and API response conversion. The fixes added explicit types. Strict mode was not enabled and is not claimed.

Bandit initially flagged string-built SQL. Review showed the values were bound parameters, but the queries were rewritten anyway so the SQL text is literal. Remaining Bandit findings are low-severity false positives or local asserts.

## What coverage does and does not establish

After the Task 002 tests, line coverage of `awre` was 93.96% and branch coverage was 81.38%. Persistence branch coverage was 67.3%. Those numbers show which lines and branches the default suite executed. They do not show that a live model is accurate, that the webhook is authenticated, or that an untested serialization failure is handled.

## Mutation experiments

A defective router that returned `READY_FOR_HUMAN_REVIEW` for an overbilled invoice was stopped by the result-model invariants. The workflow outcome became `PROCESSING_FAILED`. Removing only the invariants let a forged ready result be constructed, while the intact router still returned `BUSINESS_EXCEPTION`. Removing both safeguards let the overbilled workflow finish as `READY_FOR_HUMAN_REVIEW`. An end-to-end assertion on that outcome detects the combined failure.

For reviews, the domain version check, the SQL `UPDATE ... AND version = ?`, and `UNIQUE (review_item_id, version)` are separate guards. With the SQL version predicate removed, an intervening version bump allowed a decision to be recorded.

## Security classification

Findings were labeled confirmed, potential, false positive, or accepted local-prototype limitation. The unauthenticated webhook and API are not the same control as the n8n editor owner sign-in. pip-audit reported no known vulnerabilities in the installed environment. That is not a security proof.

## Performance

The offline benchmark used 3 warm-ups and 25 samples, a monotonic clock, and nearest-rank P95. New workflow processing had a median of 14.137 ms on this host. Replay had a median of 3.030 ms and made no provider call. Those figures are simulated-provider measurements.

## What CI guarantees

The CI workflow installs pinned dependencies and runs lint, format, types, the default offline suite, coverage and static security checks on Windows and Linux. It does not need a Gemini key, `.env`, or the owner's runtime database. The published run for `1055f46` concluded `success`. Ubuntu reported `1050 passed, 6 skipped, 105 deselected`. Windows reported `1056 passed, 105 deselected`.

## Outside the verified scope

Live Gemini, production authentication, public deployment, payment, a dashboard, and n8n JavaScript coverage remain outside this measurement. The n8n runtime suite was not rerun in this task.
