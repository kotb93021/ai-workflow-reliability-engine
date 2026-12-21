# Day 005 Task 002 verification: product demonstration and integration

Environment: Windows 10.0.26300, PowerShell, CPython 3.12.10, virtual environment `.venv`. Every number below was observed in this task. Where a check was not run, it says so. Documents are synthetic. The owner's `.env` was not read. No live Gemini request was made.

## Baseline

| Item | Observed |
| --- | --- |
| Starting commit | `09b7eafce885b100a93eb7df0be4c844c93d19eb`. Local `HEAD` and `origin/main` were equal. |
| Working tree at start | Clean, apart from later Task 002 edits |
| Default suite before implementation | `1072 passed, 119 deselected`, exit code 0, 89.42 s |
| Dashboard browser suite from Day 005 Task 001 | `14 passed`. Not re-run at the start of this task |
| Latest n8n runtime suite | `105 passed` from Day 004 Task 003. Not re-run at the start of this task |
| Combined coverage before this task | `91.39%` from Day 005 Task 001 |
| GitHub Actions at start | Latest published runs for the dashboard commits were success |
| Owner stack at the start | AWRE `127.0.0.1:8000` and n8n `127.0.0.1:5678` responding. Health: offline, simulated true, provider `offline-demo-simulated`, schema 3, `live_provider_called` false. `/dashboard` HTTP 200 |

An earlier aborted Playwright Chromium install from Day 005 Task 001 is not counted as a passing test.

## Implemented behavior

- The launcher prints the dashboard URL, supports `-AwreOnly`, reports a repeated start of a recorded healthy stack, and still refuses an occupied port without stopping an unrelated process.
- `scripts/product_demo.py` starts an isolated simulated demo on `127.0.0.1:8010` and `127.0.0.1:5688` with database `runtime/n8n/product-demo/awre-demo.db`.
- The dashboard names the synthetic samples and states that dashboard submissions call FastAPI directly.

## Observed demonstration results

Command: `.\.venv\Scripts\python.exe scripts\product_demo.py`, exit code 0.

| Scenario | Observed |
| --- | --- |
| A matching | `READY_FOR_HUMAN_REVIEW` |
| B overbilling | `BUSINESS_EXCEPTION`, stored discrepancy `150.00` |
| C misread | `SOURCE_VERIFICATION_REQUIRED` |
| D duplicate | `DUPLICATE_BLOCKED` |
| E replay | `IDEMPOTENT_REPLAY`, persisted counts unchanged |
| F review | `ACKNOWLEDGE` persisted, state `ACKNOWLEDGED` |
| G recovery | stopped demo AWRE produced `ConnectError`; retry with the same key stored one row and returned `DUPLICATE_BLOCKED` |
| Webhook | `DUPLICATE_CONFLICT` on the isolated webhook; the stored key `product-demo-webhook` was visible through the API and the dashboard inspector |
| SQLite after seed | registry 2, workflows 6, reviews 4, decisions 1; `integrity_check` `ok`; `foreign_key_check` empty |
| Owner database | counts remained registry 1, workflows 4, reviews 1, decisions 0 |
| Repeated demo start | exit code 0; seed skipped because stored workflows already existed |
| Repeated owner start | exit code 0; AWRE and n8n reported already running; recorded pids unchanged |

After the browser journey the demo database held registry 2, workflows 7, reviews 4, decisions 2. The extra workflow was the browser `DUPLICATE_BLOCKED` submission. The extra decision was the browser `ACKNOWLEDGE`.

## Browser observations

A real Chromium session opened the isolated demo dashboard and visited Overview, Submit documents, Workflow history, the overbilling inspector, Review center, Invoice registry and System. Swagger UI loaded at `/docs`. The isolated n8n editor asked for a local owner account; that account was not created. The owner n8n editor showed the existing sign-in form, so the owner account remained in place.

The browser journey submitted the matching samples and observed `DUPLICATE_BLOCKED`. It opened the overbilling inspector, confirmed discrepancy `150.00`, recorded a review decision, refreshed, and confirmed the persisted history. Invoice registry showed `INV-2001` / `1250.00` and `INV-2002` / `1400.00`.

Dashboard browser suite after the change: `15 passed`, exit code 0, 64.53 s. Command: `python -m pytest tests/browser/test_dashboard_browser.py -m dashboard_browser`.

## Final quality checks

| Check | Command | Observed |
| --- | --- | --- |
| Default suite | `python -m pytest` | `1080 passed, 120 deselected`, exit code 0, 90.43 s |
| Dashboard browser suite | `python -m pytest tests/browser/test_dashboard_browser.py -m dashboard_browser` | `15 passed`, exit code 0, 64.53 s |
| Full n8n runtime suite | `python -m pytest -m n8n_runtime` | NOT RUN. Integration contract of the committed workflow was not changed. Targeted isolated webhook verification was run instead |
| Ruff lint | `python -m ruff check src tests scripts integrations` | `All checks passed!`, exit code 0 |
| Ruff format | `python -m ruff format --check src tests scripts integrations` | `173 files already formatted`, exit code 0 |
| Mypy | `python -m mypy --config-file pyproject.toml` | `Success: no issues found in 97 source files`, exit code 0 |
| Coverage | `python -m pytest --cov=awre --cov-branch --cov-report=term-missing --cov-fail-under=90` | `1080 passed, 120 deselected`; total coverage `91.39%`; threshold 90; exit code 0 |
| GitHub Actions | run `50880995466` for commit `62acf8e32e4a7b58944827cbfe1c510766c48e47` | `success`. Jobs: Static quality gates, Default suite (ubuntu-latest) including coverage, Default suite (windows-latest) |

## Screenshots

Historical Day 005 Task 001 screenshots were left in place. New real Chromium screenshots from the isolated demo:

- `docs/screenshots/day-005-task-002-overview-desktop.png`
- `docs/screenshots/day-005-task-002-submit-desktop.png`
- `docs/screenshots/day-005-task-002-inspector-overbilling-desktop.png`
- `docs/screenshots/day-005-task-002-business-evidence-desktop.png`
- `docs/screenshots/day-005-task-002-inspector-business-viewport-desktop.png`
- `docs/screenshots/day-005-task-002-provenance-desktop.png`
- `docs/screenshots/day-005-task-002-review-detail-desktop.png`
- `docs/screenshots/day-005-task-002-webhook-inspector-desktop.png`

No n8n editor workflow screenshot was captured. The isolated editor requires a local owner account, and the owner editor requires sign-in. The imported workflow was verified by the launcher publication check and by the live webhook execution.

## Remaining limitations

- The dashboard, API and n8n webhook remain unauthenticated loopback prototypes.
- Source document bytes are not stored.
- The system page does not probe n8n health.
- The isolated demo n8n editor asks for a local owner account.
- Production authentication, public deployment, financial approval and payment execution are not implemented.
- The local demo uses simulated extraction. It is not a live Gemini run.
