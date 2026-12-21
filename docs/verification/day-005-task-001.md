# Day 005 Task 001 verification: professional operations dashboard

Environment: Windows 10.0.26300, PowerShell, CPython 3.12.10, virtual environment `.venv`. Every number below was observed in this task. Where a check was not run, it says so. Documents are synthetic. The owner's `.env` was not read. No live Gemini request was made.

## Baseline

| Item | Observed |
| --- | --- |
| Starting commit | `b93edb678e9c403b9bf26fcfdca44c69ad5141dc`. Local `HEAD` and `origin/main` were equal. |
| Default suite before implementation | `1066 passed, 105 deselected`, exit code 0, 79.27 s |
| Owner stack at the start | AWRE `127.0.0.1:8000` offline, simulated true, provider `offline-demo-simulated`, schema 3, `live_provider_called` false |

## Implemented interface

The dashboard is served by the existing FastAPI application at `/dashboard`. It uses the existing health, metrics, workflow, review and invoice endpoints. It does not invent frontend-only business rules.

Implemented pages: Overview, Document submission, Workflow history, Workflow inspector, Review center, Invoice registry, System.

## Observed checks

| Check | Observed |
| --- | --- |
| Default suite after implementation | `1072 passed, 119 deselected`, exit code 0, 83.64 s |
| Dashboard browser suite | `14 passed`, exit code 0, 68.34 s. Command: `python -m pytest tests/browser/test_dashboard_browser.py -m dashboard_browser` |
| Ruff lint and format | `All checks passed!` and `171 files already formatted` before the later API-unit edit; the later edit was formatted |
| Mypy | `Success: no issues found in 97 source files` |
| Coverage | `1072 passed, 119 deselected`; total coverage `91.39%`; threshold 90 |
| Bandit | no issues identified at `-ll` |
| pip-audit | `No known vulnerabilities found` |
| Isolated visual run | matching `READY_FOR_HUMAN_REVIEW`, overbilling `BUSINESS_EXCEPTION`, misread `SOURCE_VERIFICATION_REQUIRED`, duplicate `DUPLICATE_BLOCKED`. Console errors: none. Failed assets: none. |
| Wheel assets | `tests/integration/test_dashboard.py::test_dash_027_wheel_includes_dashboard_static_assets` passed in the default suite |

The first default suite after implementation was `2 failed, 1070 passed, 119 deselected`. The failures were API-047 and API-052, which still assumed that only `awre.api` served HTTP. Those tests were updated to allow the dashboard presentation package and the `/dashboard/static` mount. They were not weakened to hide an approval or payment route.

## Screenshots

Captured from a real Chromium session against an isolated temporary database. The owner's review cases were not modified.

- `docs/screenshots/day-005-overview-desktop.png`
- `docs/screenshots/day-005-submit-desktop.png`
- `docs/screenshots/day-005-inspector-desktop.png`
- `docs/screenshots/day-005-reviews-desktop.png`
- `docs/screenshots/day-005-review-detail-desktop.png`
- `docs/screenshots/day-005-invoices-desktop.png`
- `docs/screenshots/day-005-system-desktop.png`
- `docs/screenshots/day-005-overview-tablet.png`
- `docs/screenshots/day-005-overview-mobile.png`
- `docs/screenshots/day-005-inspector-mobile.png`

## Browser and startup commands

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev,browser]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest tests\browser\test_dashboard_browser.py -m dashboard_browser
.\.venv\Scripts\python.exe -m awre.api
```

Then open `http://127.0.0.1:8000/dashboard`.

## Limitations

- The dashboard is an unauthenticated loopback prototype.
- HTTP 200 is not business success and not financial approval.
- Replay results link to the original stored execution. Replay attempts are not stored history rows.
- Event `elapsed_ms` values are cumulative.
- Source documents are not retained, so the inspector cannot show a full document preview.
- The system page does not check n8n health.
- n8n runtime regression was not re-run. The integration contract did not change.
- GitHub Actions run `50870130444` for commit `8657083a2c95785a9d36a1458bf7ae3b3c560da8` completed with conclusion `success`. Jobs: static quality gates, default suite on Ubuntu, default suite on Windows.
- After publication the owner's local stack was restarted in offline mode. `GET /health` returned mode `offline`, simulated true, schema 3. `GET /dashboard` returned HTTP 200.
