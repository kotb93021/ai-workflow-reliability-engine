# Day 004 Task 002 verification: engineering quality, CI and performance

Environment: Windows 10.0.26300, PowerShell, CPython 3.12.10, virtual environment `.venv`. Every number below was observed in this task. Where a check was not run, it says so. Documents are synthetic. Extraction is the labeled offline simulation. No live Gemini request was made. The owner's `.env` was not read. Services stayed bound to `127.0.0.1`.

## Baseline

| Item | Observed |
| --- | --- |
| Starting commit | `2fef089482d5461757ee2354df6bf837692e6b17`. Local `HEAD` and `origin/main` were equal. |
| Default suite before Day 004 Task 002 implementation | `1049 passed, 105 deselected`, exit code 0, 77.35 s |
| Day 004 Task 001 runtime suite | Historical evidence in `docs/verification/day-004-task-001.md`: `105 passed`. This task did not rerun that suite. |
| Local stack at the start and during this continuation | AWRE listened on `127.0.0.1:8000` (pid 38544). n8n listened on `127.0.0.1:5678` and `127.0.0.1:5679` (pid 34400). The owner stack was not stopped. |

The four earlier aborted Day 004 Task 001 commands remain non-results. An earlier fresh-copy default suite that omitted `.git` printed `2 failed, 1053 passed, 1 skipped, 105 deselected` and exit code 1. The failures were `fatal: not a git repository`. That copy is not the fresh-checkout result.

## Quality tools

Install command: `.\.venv\Scripts\python.exe -m pip install -e ".[api,dev,quality]"`. Runtime pins in `pyproject.toml` were not changed.

| Tool | Version |
| --- | --- |
| Ruff | 0.17.8 |
| Mypy | 2.5.0 |
| coverage | 7.18.0 |
| pytest-cov | 7.1.0 |
| Bandit | 1.9.4 |
| pip-audit | 2.10.1 |

## Final local gates

| Gate | Command | Observed | Status |
| --- | --- | --- | --- |
| Ruff lint | `.\.venv\Scripts\python.exe -m ruff check src tests scripts integrations` | `All checks passed!`, exit 0 | PASS |
| Ruff format | `.\.venv\Scripts\python.exe -m ruff format --check src tests scripts integrations` | `161 files already formatted`, exit 0 | PASS |
| Mypy | `.\.venv\Scripts\python.exe -m mypy --config-file pyproject.toml` | `Success: no issues found in 93 source files`, exit 0 | PASS |
| Default suite with coverage | `.\.venv\Scripts\python.exe -m pytest --cov=awre --cov-branch --cov-report=term-missing --cov-fail-under=90` | `1056 passed, 105 deselected`, 105.37 s, combined coverage 91.44%, exit 0 | PASS |
| Bandit `-ll` | `.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r src/awre -ll` | `No issues identified.`, exit 0 | PASS |
| Bandit default | `.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r src/awre` | 7 low findings, exit 1 | PASS as a recorded scan; the low findings were not suppressed |
| pip-audit | `.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off` | `No known vulnerabilities found`, exit 0. `awre` 0.1.0 skipped because it is not on PyPI. | PASS |
| Offline benchmark | `.\.venv\Scripts\python.exe scripts\benchmark_workflows.py --warmup 3 --samples 25 --output docs\verification\evidence\day-004-benchmark.json` | `error_count` 0, exit 0 | PASS |
| n8n runtime suite | `.\.venv\Scripts\python.exe -m pytest -m n8n_runtime --tb=line` | Not executed. The suite binds port 8000, and the owner stack was left running. n8n Python changes in this task were formatting. The API read SQL rewrite is covered by the default suite. | NOT RUN |
| Linux suite on this host | Default suite on Linux | Not executed on this Windows host. | NOT RUN |
| GitHub Actions | `https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50684860029` | Run status `completed`, conclusion `success` for commit `1055f460168503ab3bb038a2045d6712d7445367`. | PASS |

Initial Ruff: 67 findings, exit code 1. Classification: unused imports and import order (maintainability), `E402` module import placement, `B905` `zip` without `strict=`, missing final newlines, and one `B008` `Depends` default. Final lint and format checks passed. No blanket exclusions or global `noqa` directives were added.

Initial Mypy: `Found 131 errors in 18 files (checked 92 source files)`, exit code 1. Final Mypy passed. Strict mode was not enabled. Remaining ignores are listed in `docs/reliability/quality-gates.md`.

## Coverage

Line coverage: 93.96% (5501 statements, 332 missed). Branch coverage: 81.38% (1380 branches, 257 missed). Combined: 91.44%. The configured threshold is `fail_under = 90`.

| Package | Line % | Branch % |
| --- | --- | --- |
| ingestion | 92.7 | 78.9 |
| extraction | 95.1 | 80.8 |
| validation | 90.3 | 75.0 |
| business | 95.7 | 90.0 |
| deduplication | 97.9 | 86.3 |
| workflows | 97.6 | 88.2 |
| persistence | 87.2 | 67.3 |
| api | 97.2 | 89.7 |
| reviews | 98.8 | 94.4 |

Remaining high-risk gaps include live Gemini adapter branches, persistence serialization load failures, and the mixed or unrecorded provider-mode branches in `awre.observability`. Coverage does not prove correctness. Seven targeted tests were added in `tests/unit/test_quality_gates.py`.

## Security

The assessment is in `docs/reliability/security-assessment.md`. pip-audit on 2026-12-20 reported no known vulnerabilities in the installed environment. That is not a security proof. Bandit reported 7 low findings: one `B105` enum value, two `B106` provenance sentinels, and four `B101` asserts. No `# nosec` comments were added. The unauthenticated API and webhook remain distinct from the n8n editor owner sign-in. Gateway upload limits were not rerun in this task.

## Mutations

Evidence: `docs/verification/evidence/day-004-quality-mutations.json`. Mutations were applied to a temporary copy of `src`. Working-tree SHA-256 values were unchanged after the run.

| Experiment | Observed |
| --- | --- |
| Control | Router and workflow `BUSINESS_EXCEPTION`. Forged `READY_FOR_HUMAN_REVIEW` rejected. Decision after an intervening version bump was `stale`. State `OPEN` / 1. Decision count 0. |
| Routing mutation | Router `READY_FOR_HUMAN_REVIEW`. Workflow `PROCESSING_FAILED`. Invariant still rejected the forged ready result. |
| Invariant mutation | Router and workflow `BUSINESS_EXCEPTION`. Forged ready result accepted. |
| SQL `UPDATE` mutation | Decision after the intervening bump was recorded. State `ACKNOWLEDGED` / 2. Decision count 1. |
| Combined routing and invariant mutation | Router and workflow `READY_FOR_HUMAN_REVIEW`. Forged ready result accepted. |

The `UNIQUE (review_item_id, version)` constraint was exercised independently in the default suite against SQLite. Ingestion and API upload limits were exercised with bounded synthetic requests.

## Fresh checkout

A copy of the working tree that included `.git` and excluded `.env`, `.venv` and `runtime` was installed with a new virtual environment.

| Step | Observed |
| --- | --- |
| Install `.[api,dev,quality]` | exit 0 |
| Default suite | `1056 passed, 105 deselected`, 79.99 s, exit 0 |
| Ruff, format, Mypy | exit 0 |
| Coverage | `1056 passed, 105 deselected`, combined 91.44%, exit 0 |
| `pip wheel . -w dist --no-deps` | `awre-0.1.0-py3-none-any.whl`, SHA-256 `e416249f06bedce2cd0b5da0a18d828d394a3f2c0e5b177c8ed5994188d5d739`, exit 0 |
| Wheel inspection | 97 entries, all under `awre/` or `awre-0.1.0.dist-info/`. No `.env`, database or runtime path. |
| `scripts\offline_foundation_demo.py` | exit 0. Output labeled simulated. `financial_approval` and `payment_action` false. |

## Performance

The final benchmark run is recorded in `docs/reliability/performance-baseline.md` and `docs/verification/evidence/day-004-benchmark.json`. Document ingestion, verification and transaction finalization were not timed as separate stages. Timing is not a unit-test assertion. Simulated-provider latency is not live Gemini latency.

## Repository checks

- `git check-ignore -v .env` matched `.gitignore:2:.env`.
- `git ls-files .env` reported that the path is untracked.
- `.env` was not read.
- Mutation-target checksums matched the recorded before and after values.
- No live Gemini request was made.

## Remaining limits

- The webhook and the AWRE API remain unauthenticated and loopback-only.
- The n8n runtime suite was not rerun.
- Linux execution was not observed on this host.
- Live Gemini was not run.
- Stored metrics still exclude unrecorded failures and replays.

## GitHub Actions

Run: `https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50684860029`

| Job | Observed |
| --- | --- |
| Static quality gates | success. Ruff lint `All checks passed!`. Format `161 files already formatted`. Mypy `Success: no issues found in 93 source files`. Bandit `-ll` `No issues identified.` pip-audit `No known vulnerabilities found`. |
| Default suite (`windows-latest`) | success. `1056 passed, 105 deselected in 61.38s`. Coverage step skipped by workflow condition. |
| Default suite (`ubuntu-latest`) | success. `1050 passed, 6 skipped, 105 deselected in 16.47s`. Coverage run: `1050 passed, 6 skipped, 105 deselected`, combined coverage 91.44%, fail-under 90 reached. |

The six Ubuntu skips match the six tests in `tests/unit/test_stack_lifecycle.py`. Quiet pytest output did not print the skip reasons. The manual n8n runtime workflow was not dispatched.
