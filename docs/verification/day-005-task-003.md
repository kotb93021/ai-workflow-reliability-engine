# Day 005 Task 003 verification: final portfolio and project release

Environment: Windows 10.0.26300, PowerShell, CPython 3.12.10. Owner repository: `c:\Users\omar\ai-workflow-reliability-engine`. Release-candidate tree: `C:\Users\omar\AppData\Local\Temp\awre-d5t3-rc`. Every number below was observed in this task. Where a check was aborted or not finished, it says so. Documents are synthetic. The owner's `.env` was not read. No live Gemini request was made.

## Baseline

| Item | Observed |
| --- | --- |
| Starting commit | `ed21c3107701c15a7af7f967879de3f4c9117381`. Local `HEAD` and `origin/main` were equal. |
| Working tree at start | Clean |
| Default suite before documentation changes | `1080 passed, 120 deselected`, exit code 0, 92.74 s |
| Dashboard browser suite from Day 005 Task 002 | `15 passed`. Historical until release-candidate re-run |
| Latest full n8n runtime suite before this task | `105 passed` from Day 004 Task 003. Historical until release-candidate re-run |
| Combined coverage before this task | `91.39%` from Day 005 Task 002 |
| Published CI at start | Run [`50881638706`](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50881638706) for `ed21c31`, conclusion `success` |
| Owner stack at start | AWRE `127.0.0.1:8000` and n8n `127.0.0.1:5678` responding. Health: offline, simulated true, provider `offline-demo-simulated`, schema 3, `live_provider_called` false |
| Owner database fingerprint before release checks | SHA-256 `841a855a3ea37305f30a5436cef0658d9c241c70a0def20d8d6d6e7c75fb7c52`, size 262144; registry 1, workflows 4, reviews 1, decisions 0, provenance 4; `integrity_check` ok |
| License | No `LICENSE` file. GitHub `license` null. Not selected or changed |
| Tags and releases at start | No Git tags. GitHub Releases count `0` |

## Repository inventory (calculated from the repository)

| Item | Count |
| --- | --- |
| `src/**/*.py` | 97 |
| `tests/**/*.py` | 56 |
| Architecture decisions (`docs/decisions/ADR-*.md`) | 28 |
| Engineering case studies | 10 |
| Verification notes before this task | 21 |
| Scripts under `scripts/` | 19 tracked files plus `.gitkeep` |
| Screenshots under `docs/screenshots/` | 18 |
| Sample files under `samples/` | 40 document files; 44 paths when counting all sample tree entries |
| Dashboard static assets | 12 |
| REST API endpoints | 9 (`GET /health`, `POST/GET /api/v1/workflows`, `GET /api/v1/workflows/{id}`, `GET /api/v1/invoices`, `GET /api/v1/reviews`, `GET /api/v1/reviews/{id}`, `POST /api/v1/reviews/{id}/decision`, `GET /api/v1/metrics`) plus dashboard routes and Swagger |

## Documentation delivered

- Rewritten landing-page [`README.md`](../../README.md)
- Detailed operating notes moved to [`docs/operations/setup-and-development.md`](../operations/setup-and-development.md)
- Architecture diagrams [`docs/architecture/diagrams.md`](../architecture/diagrams.md)
- Portfolio materials under [`docs/portfolio/`](../portfolio/)
- `CHANGELOG.md` and [`docs/portfolio/release-notes-v0.1.0.md`](../portfolio/release-notes-v0.1.0.md)

## Fresh-checkout and release-candidate checks

Isolated tree: `C:\Users\omar\AppData\Local\Temp\awre-d5t3-rc`. No `.env` was present. Clean install: `pip install -e ".[api,dev,quality,browser]"`, exit 0. No `GEMINI_API_KEY` in the process environment.

| Check | Observed |
| --- | --- |
| Dashboard-only start on port 8020 | Exit 0. Health offline, simulated true, schema 3, `live_provider_called` false. Dashboard and `/docs` HTTP 200 |
| Matching submission | `READY_FOR_HUMAN_REVIEW` |
| Overbilling submission | `BUSINESS_EXCEPTION`, RULE-004 expected `1250.00`, observed `1400.00`, discrepancy `150.00` |
| Review persistence | `ACKNOWLEDGE` persisted; refresh showed history length 1; actor `UNAUTHENTICATED_LOCAL_REQUEST`; financial approval false |
| Same-key replay | `IDEMPOTENT_REPLAY`; stored workflow count remained 2 |
| Safe stop of RC dashboard | Exit 0; port 8020 stopped responding; owner health remained ok |
| Product demo | Exit 0. Scenarios A–G and webhook matched documented outcomes. Overbilling discrepancy `150.00`. SQLite after seed: registry 2, workflows 6, reviews 4, decisions 1; integrity ok. Owner DB fingerprints unchanged |
| External webhook | Isolated webhook returned `DUPLICATE_CONFLICT` for a conflicting invoice under a fresh key |
| Browser navigation | Real Chromium session opened Overview, overbilling inspector (`RULE-004:AMOUNT_OVERBILLED`), Review center, Invoice registry (2 rows), and System. Simulated provenance labeled as simulated |
| Wheel build | `awre-0.1.0-py3-none-any.whl`, 197541 bytes, 113 files. Expected package modules and dashboard static assets present. No `.env`, `.db`, `runtime/`, or credential paths inside the wheel |

Pinned n8n for the RC product demo used a directory junction to the already-installed owner `runtime\n8n\app` after a partial copy and a timed-out fresh `install_local_n8n.ps1` attempt. The demo still used a separate demo database and ports 8010/5688. Owner stack data directories were not copied into the RC tree.

## Automated suites on the release candidate

| Check | Command | Observed |
| --- | --- | --- |
| Default offline suite | `python -m pytest` in RC | `1080 passed, 120 deselected`, exit 0, 147.50 s |
| Dashboard browser suite | `python -m pytest tests/browser/test_dashboard_browser.py -m dashboard_browser` in RC | `15 passed`, exit 0, 104.55 s |
| Coverage | `python -m pytest --cov=awre --cov-branch --cov-report=term-missing --cov-fail-under=90` in RC | `1080 passed, 120 deselected`; total coverage `91.39%`; threshold 90; exit 0, 186.43 s. An earlier aborted coverage attempt is not counted as passing |
| Full n8n runtime suite | Detached `python -m pytest -m n8n_runtime --tb=line` after stopping the owner stack | `105 passed, 1095 deselected`, exit 0, 863.61 s. Earlier harness-aborted attempts are not counted as passing |

## Static analysis and security gates on the release candidate

| Check | Command | Observed |
| --- | --- | --- |
| Ruff lint | `python -m ruff check src tests scripts integrations` | `All checks passed!`, exit 0 |
| Ruff format | `python -m ruff format --check src tests scripts integrations` | `173 files already formatted`, exit 0 |
| Mypy | `python -m mypy --config-file pyproject.toml` | `Success: no issues found in 97 source files`, exit 0 |
| Bandit | `python -m bandit -c pyproject.toml -r src/awre -ll` | No medium or high issues. Low findings remain unsuppressed. Exit 0 |
| Dependency audit | `python -m pip_audit --progress-spinner off` | `No known vulnerabilities found`. Package `awre` skipped because it is not on PyPI. Exit 0 |

## Live Gemini

NOT RUN. Historical Day 001 and Day 004 evidence remains the live record. This task did not execute paid live experiments.

## Owner-data preservation during RC product demo

Owner database SHA-256 remained `841a855a3ea37305f30a5436cef0658d9c241c70a0def20d8d6d6e7c75fb7c52` after the RC dashboard-only checks and after the product demo reported unchanged owner fingerprints. Counts remained registry 1, workflows 4, reviews 1, decisions 0, provenance 4 before the owner stack was stopped for the n8n runtime suite.

## Final n8n runtime suite and owner restore

| Item | Observed |
| --- | --- |
| Full n8n runtime suite | `105 passed, 1095 deselected`, exit 0, 863.61 s |
| Owner stack restore | Restarted with `scripts\start_local_stack.ps1`. Health offline/simulated/schema 3; dashboard and n8n HTTP 200 |
| Owner database after restore | SHA-256 unchanged `841a855a3ea37305f30a5436cef0658d9c241c70a0def20d8d6d6e7c75fb7c52`; registry 1, workflows 4, reviews 1, decisions 0, provenance 4 |
| Local release commits | Portfolio docs `82bf8c9874eb51ecd62c81f80407618e5756ab44`; tip `3f50a700a20e83bd27b30bb09b860117016efbba`. Author `kotb93021 <291901485+kotb93021@users.noreply.github.com>` |
| Push to `origin/main` | PASS. `ed21c31..3f50a70`. Local and remote `main` match `3f50a70` |
| CI for published tip | PASS. Run [`50921043675`](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50921043675) for `3f50a70`, conclusion `success`. Jobs: Static quality gates, Default suite (ubuntu-latest) including coverage, Default suite (windows-latest) |
| `v0.1.0` tag | PASS. Annotated tag on `3f50a70`, pushed to origin |
| GitHub Release | PASS. Verified at https://github.com/kotb93021/ai-workflow-reliability-engine/releases/tag/v0.1.0 |

## Remaining limitations

- Unauthenticated loopback API, dashboard and webhook
- Documented synthetic layouts and demonstration business policy only
- Source document bytes are not stored
- No software license selected
- Production readiness is not claimed
- Live Gemini validation is historical
- Distributed exactly-once execution is not claimed
