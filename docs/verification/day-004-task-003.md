# Day 004 Task 003 verification: live AI end-to-end validation

Environment: Windows 10.0.26300, PowerShell, CPython 3.12.10, virtual environment `.venv`. Every number below was observed in this task. Where a check was not run, it says so. Documents are synthetic. The owner's `.env` was not printed. The key was not copied into commands or evidence.

## Baseline

| Item | Observed |
| --- | --- |
| Starting commit | `d0f606fafbe3f309b07f00a6d3cc76f9fbc9b5fa`. Local `HEAD` and `origin/main` were equal. |
| Default suite before Task 003 implementation | `1056 passed, 105 deselected`, exit code 0, 119.77 s |
| Published CI for that commit | Run `50686804361`, conclusion `success` |
| Owner stack at the start of the live experiment | AWRE `127.0.0.1:8000` offline, simulated true, schema 3, `live_provider_called` false. n8n editor `127.0.0.1:5678` responded. |

## Isolated live environment

The live experiment used `127.0.0.1:18080` for AWRE and `127.0.0.1:18678` for n8n, with database and n8n state under `runtime/n8n/live-d4t3`. The owner's stack was left running. The live API process set Gemini mode, live execution and `gemini-3.8-flash`. n8n received no Gemini key.

Command:

```powershell
.\.venv\Scripts\python.exe scripts\live_end_to_end_demo.py --live --evidence docs\verification\evidence\day-004-live-e2e.json
```

Observed harness stdout: `generation_attempts` 4. Exit code 0. Duration 150374 ms. Running this command may consume paid API usage.

A first default-suite run after implementation reported `1 failed, 1065 passed, 105 deselected` because `tests/fixtures/expected/live-end-to-end-expectations.json` contained CRLF. The fixture was rewritten with LF. That failed run is not a passing suite.

## Live results

| Check | Observed |
| --- | --- |
| Model metadata | `models/gemini-3.8-flash`, actions include `generateContent`. Not a generation request. |
| Live health | mode `gemini`, simulated false, provider `gemini`, schema 3 |
| Generation attempts | 4 |
| Experiment A | `READY_FOR_HUMAN_REVIEW`, automation `HUMAN_REVIEW_REQUIRED`, 12425.156 ms, 2 attempts |
| Experiment B | `BUSINESS_EXCEPTION`, automation `BUSINESS_EXCEPTION_REVIEW_REQUIRED`, RULE-004 discrepancy `150.00`, 8937.64 ms, 2 attempts |
| Identical replay | `IDEMPOTENT_REPLAY`, attempts unchanged at 4 |
| Conflicting replay | HTTP 409, attempts unchanged at 4 |
| Offline restart replay | current mode `offline`, stored provenance still live Gemini, attempts unchanged at 4 |
| Database | integrity `ok`, foreign keys clean, counts unchanged after replay, review states `OPEN` |
| Financial flags | false / 0 |

Extracted values matched the independent expectations for both experiments. Details are in the case study and the evidence file.

Workflow event `elapsed_ms` is cumulative. Separate per-document extraction durations were not available.

## Offline safety tests

`tests/unit/test_live_harness.py` covers live opt-in refusal, generation-budget refusal, missing configuration, absence of a mock provider on the harness module, evidence sanitization, cleanup refusal for owner state, independent expectations, and the absence of the live harness from CI and pytest defaults. The focused run of that file plus the repository line-ending test passed. Pytest was not used to make a live request.

## Final local gates

| Gate | Command | Observed | Status |
| --- | --- | --- | --- |
| Default suite | `.\.venv\Scripts\python.exe -m pytest` | `1066 passed, 105 deselected`, 118.21 s, exit 0 | PASS |
| Coverage | `.\.venv\Scripts\python.exe -m pytest --cov=awre --cov-branch --cov-report=term-missing --cov-fail-under=90` | `1066 passed, 105 deselected`, combined 91.33%, line 93.84%, branch 81.27%, exit 0 | PASS |
| Ruff lint | `.\.venv\Scripts\python.exe -m ruff check src tests scripts integrations` | `All checks passed!`, exit 0 | PASS |
| Ruff format | `.\.venv\Scripts\python.exe -m ruff format --check src tests scripts integrations` | `164 files already formatted`, exit 0 | PASS |
| Mypy | `.\.venv\Scripts\python.exe -m mypy --config-file pyproject.toml` | `Success: no issues found in 94 source files`, exit 0 | PASS |
| Bandit `-ll` | `.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r src/awre -ll` | `No issues identified.`, exit 0 | PASS |
| Bandit default | `.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r src/awre` | 7 low findings, exit 1 | PASS as a recorded scan; the low findings were not suppressed |
| pip-audit | `.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off` | `No known vulnerabilities found`, exit 0. `awre` 0.1.0 skipped because it is not on PyPI. | PASS |
| n8n runtime suite, first attempt | `.\.venv\Scripts\python.exe -m pytest -m n8n_runtime --tb=line` | Aborted after 900775 ms. Quiet output had printed 5 dots. | NOT RUN as a suite result |
| n8n runtime suite, second attempt | same command | Aborted after 499 ms with no test output. | NOT RUN as a suite result |
| n8n runtime suite | same command | `105 passed, 1066 deselected`, 881.48 s, exit 0 | PASS |

The n8n suite required the owner stack to be stopped because that suite binds port 8000. Only the launcher-recorded processes were stopped. The stack was restored afterwards. Restored health was offline, simulated true, schema 3. n8n editor health returned 200. The owner n8n data directory remained present. The owner's email was not read.

## Cleanup

After the live harness, isolated ports 18080, 18678 and 18679 were free. `runtime/n8n/live-d4t3` was absent. The owner stack remained offline. `.env` matched `.gitignore`. `.env` was untracked.

## Remaining limits

- Two live synthetic workflows do not establish general extraction accuracy.
- Cost was not estimated.
- A P95 was not calculated from two live samples.
- The webhook and API remain unauthenticated and loopback-only.
## GitHub Actions

Run: `https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50699162302`

| Job | Observed |
| --- | --- |
| Static quality gates | success. Ruff `All checks passed!`. Format `164 files already formatted`. Mypy `Success: no issues found in 94 source files`. Bandit `No issues identified.` pip-audit `No known vulnerabilities found`. |
| Default suite (`windows-latest`) | success. `1066 passed, 105 deselected in 84.06s`. Coverage step skipped by workflow condition. |
| Default suite (`ubuntu-latest`) | success. `1060 passed, 6 skipped, 105 deselected in 22.66s`. Coverage: `1060 passed, 6 skipped, 105 deselected`, combined coverage 91.33%. |

The n8n runtime workflow was not dispatched. Local `HEAD` and `origin/main` were `2342d24a9948157f1fe9b79f1c5d41cf139e00a2` after the Task 003 push.
