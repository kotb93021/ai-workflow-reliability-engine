# Security assessment

Date: 2026-12-20. Scope: the local AWRE prototype and its isolated n8n integration. This is a scoped review, not a penetration test and not a claim that the system is secure.

Tools: Bandit 1.9.4 on `src/awre`; pip-audit 2.10.1 against the installed environment, using public advisory data available to that tool on this date. The owner's `.env` was not read. No live Gemini request was made. No third-party system was probed.

## Classification

| ID | Class | Area | Observation |
| --- | --- | --- | --- |
| S-001 | Accepted local-prototype limitation | Authentication | The AWRE API and the n8n webhook are unauthenticated. They stayed bound to `127.0.0.1` in the running local stack observed at the start of this task. |
| S-002 | Accepted local-prototype limitation | n8n editor | The editor owner sign-in is a separate n8n account control. It does not authenticate the webhook or the AWRE API. This task did not open the owner's n8n database. |
| S-003 | Accepted local-prototype limitation | Secrets | `.env` is git-ignored. `git ls-files .env` printed nothing. Child stack processes receive a minimal environment. This task did not read `.env`. |
| S-004 | Potential | Prompt injection | Prompts mark document text as untrusted and tell the model not to follow document instructions. That is not a complete prompt-injection defense. Extraction output is still independently verified. |
| S-005 | Confirmed, mitigated | Untrusted documents | Ingestion treats files as data. Upload names are sanitized for display and are not used as storage paths. |
| S-006 | Confirmed, mitigated | Upload limits | Ingestion rejected an 8-byte limit on a larger synthetic file. The API returned HTTP 413 `FILE_TOO_LARGE` and `REQUEST_TOO_LARGE` for bounded synthetic uploads, and stored 0 workflow rows. Gateway limits remain an n8n runtime responsibility; this task did not rerun the n8n runtime suite. |
| S-007 | False positive | Bandit B105 | `RuleStatus.PASS = "PASS"` is an enum value, not a password. |
| S-008 | False positive | Bandit B106 | `NOT_RECORDED` is a provenance sentinel, not a password. |
| S-009 | Accepted local-prototype limitation | Bandit B101 | Four `assert` statements encode internal invariants. They are not a security boundary. Optimized `-O` bytecode is not a supported runtime for this prototype. |
| S-010 | False positive, rewritten | Bandit B608 | Earlier string-built `IN` clauses and f-string SQL used only `?` placeholders. The read queries were rewritten to literal SQL and `json_each(?)`. Bandit `-ll` then reported no medium or high issues. |
| S-011 | Confirmed, mitigated | API errors | Unexpected failures return a generic internal error. Logs record the exception type, not the document or a secret. |
| S-012 | Confirmed, mitigated | Loopback | `python -m awre.api` refuses a non-loopback host unless the operator passes the explicit acknowledgement flag. |
| S-013 | Confirmed, mitigated | Process identity | Day 004 Task 001 added creation-time and command-line checks before stop. This task did not re-stop the owner stack. |
| S-014 | Confirmed, mitigated | Workflow export | The export sanitizer allowlists fields and refuses credentials. |
| S-015 | Accepted local-prototype limitation | Runtime backups | Local n8n backups can contain account state. They are git-ignored and were not staged. |
| S-016 | Potential | Dependency audit | pip-audit reported `No known vulnerabilities found`. The local `awre` package was skipped because it is not on PyPI. Absence of reported advisories is not a security proof. |

No confirmed high-risk issue was found that could be fixed without expanding product scope. Production authentication, public deployment and financial actions were not added.

## Audit record

- Date: 2026-12-20
- Tool: pip-audit 2.10.1
- Scope: packages installed in `.venv`, including runtime, API, test and quality extras
- Command: `.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off`
- Exit code: 0
- Result: `No known vulnerabilities found`
- Skip: `awre` 0.1.0, not found on PyPI

Bandit default scan after the SQL rewrite: exit code 1 because 7 low-severity findings remain. Bandit `-ll`: exit code 0, no medium or high issues. The low findings were not suppressed with `# nosec`.
