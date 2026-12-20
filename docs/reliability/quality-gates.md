# Engineering quality gates

Date: 2026-12-20. Scope: Day 004 Task 002. These gates are local and CI checks for the prototype. Passing them is not production readiness.

## Toolchain

Install:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev,quality]"
```

Observed versions after that install:

| Tool | Version |
| --- | --- |
| Ruff | 0.17.8 |
| Mypy | 2.5.0 |
| coverage | 7.18.0 |
| pytest-cov | 7.1.0 |
| Bandit | 1.9.4 |
| pip-audit | 2.10.1 |

Runtime pins in `pyproject.toml` were not changed.

## Commands

```powershell
.\.venv\Scripts\python.exe -m ruff check src tests scripts integrations
.\.venv\Scripts\python.exe -m ruff format --check src tests scripts integrations
.\.venv\Scripts\python.exe -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -m pytest --cov=awre --cov-branch --cov-report=term-missing
.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r src/awre
.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m pytest -m n8n_runtime --tb=line
.\.venv\Scripts\python.exe scripts\benchmark_workflows.py
```

## Ruff

Configuration: target `py312`, select `E4`, `E7`, `E9`, `F`, `W`, `B`, `I`. This task did not add blanket exclusions, per-file ignores, or global `noqa` directives. Existing narrow `noqa` comments from earlier tasks remain where they already named a specific rule.

Initial run: 67 findings, exit code 1. Safe `--fix` removed import and unused-import findings. Remaining findings were fixed by exporting re-exported provenance names, replacing a `Depends` default with `Annotated`, adding `zip(..., strict=True)`, and formatting. Final `ruff check` printed `All checks passed!`, exit code 0. Final `ruff format --check` printed `161 files already formatted`, exit code 0.

## Mypy

Scope: `src/awre`. Enabled: `check_untyped_defs`, `warn_unused_ignores`, `warn_redundant_casts`, `warn_return_any`, `no_implicit_optional`. Strict mode is not enabled.

Initial run: `Found 131 errors in 18 files (checked 92 source files)`, exit code 1. Final run: `Success: no issues found in 93 source files`, exit code 0.

Justified remaining ignores, each already present and still used:

- `src/awre/api/app.py`: FastAPI `openapi` method assignment
- `src/awre/api/dependencies.py`: request state runtime is untyped Starlette state
- `src/awre/api/settings.py`: mode is validated before assignment
- `src/awre/persistence/serialization.py`: two narrow ignores around stored JSON and execute helpers

`Any` appears at the FastAPI OpenAPI `responses` boundary and in review finding JSON already defined as `list[dict[str, Any]]`. Domain types were not replaced with `Any` to silence diagnostics. `ignore_missing_imports` is not enabled.

## Coverage

Default suite with branch coverage, `source = awre`. Generated code was not excluded. n8n JavaScript is outside this measurement.

Observed after the Task 002 tests: 1056 passed, 105 deselected. Combined coverage reported by coverage.py: 91.44%. Line coverage: 93.96% (5501 statements, 332 missed). Branch coverage: 81.38% (1380 branches, 257 missed).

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

The configured threshold is `fail_under = 90`, the integer floor of the observed 91.44% combined baseline. Coverage does not prove correctness.

High-risk gaps that remain: live Gemini adapter branches, several persistence serialization load failures, and some migration error paths. Targeted tests were added for routing versus invariants, the review SQL version guard, the review-decision uniqueness constraint, corrupt stored review state, and independent ingestion and API upload limits.

## CI

`.github/workflows/ci.yml` runs on push to `main`, pull requests, and manual dispatch. Permissions are `contents: read`. It does not use `pull_request_target` and does not read repository secrets. The n8n runtime suite is a separate manual workflow. A YAML file is not evidence that a run passed. The published run for `1055f46` is `https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50684860029` and concluded `success`. Ubuntu skipped 6 tests.
