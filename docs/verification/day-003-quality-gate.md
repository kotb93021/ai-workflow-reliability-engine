# Day 003 quality gate

Date of execution: 2026-12-20. Host: Windows 10.0.26300, PowerShell 5.1, CPython 3.12.10 (`.venv`).

Status values: **PASS**, **FAIL**, **PENDING**, **NOT RUN**, **NOT IMPLEMENTED**. A status is **PASS** only where the evidence column names a result that was observed. Day 003 covers durable persistence and atomic finalization (Task 001), the local API and review management (Task 002), and the local n8n integration (Task 003). Details are in `day-003-task-001.md`, `day-003-task-002.md` and `day-003-task-003.md`.

Live Gemini verification and static analysis are not marked passed.

## Offline Day 003 gate

| ID | Check | Status | Evidence |
| --- | --- | --- | --- |
| D3-001 | Database integrity | PASS | The Day 003 Task 001 and Task 002 suites remain in the default run. The final default suite reported `1035 passed`, exit code 0. The n8n demo read the SQLite file independently and matched the literal counts 2 invoices, 6 workflows and 5 review items. |
| D3-002 | Atomic finalization | PASS | Covered by the default suite carried forward from Task 001. This task did not add a new finalization path. The n8n workflow calls the existing API and does not write the database itself (N8N-023: the database picture through n8n matched the direct AWRE picture). |
| D3-003 | Durable idempotency | PASS | N8N-012 and demo scenario 6: the same key and the same bytes returned `IDEMPOTENT_REPLAY` and changed no row counts. Mutation B, which replaced the key, was detected and produced two stored keys. |
| D3-004 | Restart recovery | PASS | Demo scenario 10 restarted AWRE and read 6 stored workflows and 5 review items. Task 001 restart tests remain in the default suite. |
| D3-005 | API availability | PASS | The runtime suite and the demo called a real AWRE process on `127.0.0.1:8000`. Demo scenario 8 stopped that process and observed `BACKEND_UNAVAILABLE`; scenario 9 started it again and completed the same-key retry. |
| D3-006 | Upload validation | PASS | N8N-017: a file one byte over AWRE's per-file limit was refused with `FILE_TOO_LARGE`. A 5 MiB part was refused by n8n with its own HTTP 413. The oversized-total-body case stored nothing. The connection-close variant of that case is a documented limitation, not a bypass. |
| D3-007 | HTTP and domain separation | PASS | N8N-008: HTTP 200 `BUSINESS_EXCEPTION` was routed to `BUSINESS_EXCEPTION`, not to the normal branch. Mutation A, which sent every HTTP 200 to `HUMAN_REVIEW`, was detected. |
| D3-008 | Review state management | PASS | Demo scenario 10: every review item remained `OPEN` and the decision count was 0. N8N-026 observed the same. The automation does not call a review endpoint. |
| D3-009 | Optimistic concurrency | PASS | Carried forward from Task 002. The default suite that includes those tests reported `1035 passed`. This task did not change review decision handling. |
| D3-010 | Migration | PASS | Carried forward from Task 002. Schema version 2 and the migration tests remain in the default suite, which passed. |
| D3-011 | Importable n8n workflow | PASS | The sanitized export imported into n8n 2.50.16. N8N-028 checked that the imported file's SHA-256 matched the artifact and that n8n listed `AWRE Document Processing`. |
| D3-012 | Actual n8n execution | PASS | `pytest -m n8n_runtime`: `99 passed`, exit code 0, 385.60 s. The demo recorded 9 n8n executions, all `success`, read from n8n's own database. |
| D3-013 | Binary forwarding | PASS | N8N-005: every byte value survived the hop, and the hashes stored by AWRE matched the bytes that were sent. |
| D3-014 | Routing | PASS | N8N-007 through N8N-012 and demo scenarios 1 through 7. Mutation A was detected. An unknown outcome fails closed (N8N-021); mutation C was detected. |
| D3-015 | Safe retry | PASS | N8N-018 through N8N-020 and demo scenarios 8 and 9. The workflow does not retry by itself. The instruction requires the same key and the same bytes. |
| D3-016 | End-to-end demo | PASS | `scripts/offline_n8n_demo.py` exit code 0, 78 checks passed, 0 failed. Output saved in `docs/verification/evidence/n8n-offline-demo-output.txt`. |
| D3-017 | Full offline regression | PASS | Default suite: `1035 passed, 99 deselected`, exit code 0, 54.19 s. Repeated after the documentation edits: `1035 passed, 99 deselected`, exit code 0, 53.75 s. Runtime suite run separately: `99 passed`, exit code 0, 385.60 s. |
| D3-018 | Repository hygiene | PASS | `git check-ignore -v .env` matched `.gitignore:2:.env`. `git ls-files .env`, `git ls-files runtime` and `git ls-files "*.db" "*.sqlite" "*.log"` printed nothing. The `.env` file was not read. A scan of the change set found no `AIza` string and no private email address. The only email-shaped string was the test fixture `owner@example.invalid`. |
| D3-019 | No approval or payment | PASS | N8N-026 and every demo response: `financial_approval` and `payment_action` false. No payment or notification node is in the workflow. |
| D3-020 | Publication | PASS | Closed during Day 004 Task 001. After `git fetch origin`, `git rev-parse HEAD` and `git rev-parse origin/main` both printed `842c1bc300afe667a1c86cd3c87ebd4e11585432`. Original pending text, preserved: "The commit and push happen after this file is written. The resulting commit hash, and whether local `main` equals `origin/main`, are reported in the final report." Day 003 Task 003 also recorded: "The commit and publication result is reported in the final report of the task, because it happens after this file is written." |
| D3-021 | Static analysis (`ruff`, `mypy`) | NOT RUN | Neither tool is installed. No lint or type-check result is claimed. |
| D3-022 | Live Gemini through n8n or the API | NOT RUN | The stack runs the offline simulated provider. No live request was made in this task. |

## Out of scope

| ID | Check | Status | Evidence |
| --- | --- | --- | --- |
| D3-L01 | Production authentication, TLS, public exposure | NOT IMPLEMENTED | The webhook is unauthenticated and bound to loopback. |
| D3-L02 | Dashboard, notifications, approval interface, payment | NOT IMPLEMENTED | Not part of this task. |
| D3-L03 | Exactly-once or distributed execution | NOT IMPLEMENTED | Unchanged from earlier tasks. A retry is safe because AWRE is idempotent for the same key and the same bytes. |
