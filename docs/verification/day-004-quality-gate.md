# Day 004 quality gate

Date: 2026-12-21. Status values are PASS, FAIL, PENDING, NOT RUN, or INCOMPLETE. An aborted command is not a PASS. System reliability and model extraction correctness are separate.

| Gate | Status | Evidence |
| --- | --- | --- |
| System hardening | PASS | Day 004 Task 001 verification. Non-destructive updates, process identity, oversized-upload rejection and schema v3 provenance. |
| Owner account preservation | PASS | Live experiment left the owner stack running. After the n8n suite the owner n8n data directory remained and the editor responded. The owner's email was not read. |
| Non-destructive n8n updates | PASS | Day 004 Task 001. This task did not re-run the destructive mutation. |
| Persistent AI provenance | PASS | Live rows recorded provider `gemini`, mode `live`, simulated false, model `gemini-3.8-flash`. Offline restart did not replace that provenance. |
| Database atomicity | PASS | Live workflows stored invoice, deduplication, workflow, events, review and provenance together. Integrity check `ok`. Foreign-key check empty. |
| Default offline regression | PASS | Final suite: `1066 passed, 105 deselected`, exit 0. An earlier run failed on CRLF in the new expectations fixture and is not this PASS. |
| Real n8n runtime regression | PASS | Final suite: `105 passed, 1066 deselected`, 881.48 s, exit 0. Two earlier aborted commands are not this PASS. |
| Ruff linting and formatting | PASS | Lint `All checks passed!`. Format `164 files already formatted`. |
| Configured Mypy | PASS | `Success: no issues found in 94 source files`. |
| Coverage threshold | PASS | Combined coverage 91.33%. Threshold 90. Line 93.84%. Branch 81.27%. |
| Security assessment | PASS | Bandit `-ll` reported no issues. Default Bandit reported 7 low findings, not suppressed. This is a scoped scan, not a security proof. |
| Dependency audit | PASS | pip-audit: `No known vulnerabilities found`. Local package `awre` was skipped. |
| Performance baseline | NOT RUN | The Day 004 Task 002 offline benchmark was not rerun. Live latencies were recorded separately and are not a P95. |
| Windows and Ubuntu CI | PASS | Published run `50699162302` for `2342d24` concluded `success`. Windows: `1066 passed, 105 deselected`. Ubuntu: `1060 passed, 6 skipped, 105 deselected`, coverage 91.33%. |
| Live API integration | PASS | Isolated API health was Gemini mode. Both live submissions reached FastAPI through n8n and stored results. |
| Live n8n integration | PASS | Both live submissions used the isolated n8n webhook. Experiment A automation status `HUMAN_REVIEW_REQUIRED`. Experiment B `BUSINESS_EXCEPTION_REVIEW_REQUIRED`. |
| Independent live source verification | PASS | Business-rule evidence recorded the compared extracted fields as `VERIFIED` against the source quotes. This is the observed result for these two synthetic pairs only. |
| Live business validation | PASS | Experiment A RULE-004 `AMOUNT_MATCHES`. Experiment B RULE-004 `AMOUNT_OVERBILLED`, discrepancy `150.00`, after verified extraction of `1400.00` against contract `1250.00`. |
| Durable live-result replay | PASS | Identical replay returned `IDEMPOTENT_REPLAY`. Conflicting replay returned HTTP 409. Restart replay preserved the original execution reference. |
| Zero additional generation on replay | PASS | Generation attempts remained 4 through identical replay, conflict and offline restart. |
| Financial safety invariants | PASS | Live responses, review items and stored rows kept financial approval and payment action false or 0. |
| Repository security | PASS | `.env` ignored and untracked. Live evidence contained no key-shaped secret. Isolated runtime artifacts were removed. |
| Publication | PASS | Local `HEAD` and `origin/main` are `2342d24a9948157f1fe9b79f1c5d41cf139e00a2`. |
| Model extraction correctness on this sample | PASS | Both live pairs extracted the independently expected field values. This is not a general accuracy claim. |
| System reliability if extraction had failed | NOT RUN | Extraction succeeded on this sample, so a live verification-rejection path was not observed. |

The matching and overbilling outcomes are the observed live routes. They were not rewritten after the fact.
