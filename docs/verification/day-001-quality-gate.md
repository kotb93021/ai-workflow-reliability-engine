# Day 001 quality gate

Date of execution: 2026-12-20. Host clock reported `Sun Dec 20 03:22:44 AM UTC 2026`, which is 5:22 AM Africa/Cairo (UTC+2).

Status values: **PASS**, **FAIL**, **PENDING**, **NOT APPLICABLE**.

The offline foundation gate is separate from the live integration gate.

## Offline foundation gate

| ID | Check | Status | Evidence |
| --- | --- | --- | --- |
| GATE-001 | Full offline regression passes | PASS | `/workspace/.venv/bin/python3 -m pytest -v --tb=short` exit `0`, `150 passed in 0.59s` |
| GATE-002 | Traceability current | PASS | `docs/requirements/requirements.md` includes E2E-001–E2E-014, VER-028, EXT-028 |
| GATE-003 | Supported e2e offline flow works | PASS | E2E-001, E2E-002, E2E-003 passed |
| GATE-004 | Provider failures fail-safe | PASS | E2E-005, E2E-006, EXT-028 passed |
| GATE-005 | Missing or contradictory evidence cannot fully verify | PASS | E2E-007–E2E-010, VER-028 passed |
| GATE-006 | No secrets tracked | PASS | `.env` absent; `.env` not tracked; ignore rules present; no live key found in tracked files |
| GATE-007 | Offline demo reproducible | PASS | `/workspace/.venv/bin/python3 scripts/offline_foundation_demo.py` exit `0` |
| GATE-008 | Live Gemini adapter prepared | PASS | Adapter exists; smoke test refuses without opt-in; orchestration verified offline with an injected fake client |

## Live integration gate

| ID | Check | Status | Evidence |
| --- | --- | --- | --- |
| GATE-009 | Real Gemini smoke test passes | PASS | Executed 2026-12-20 on Windows with `gemini-3.8-flash`: exit 0, outcome `VERIFIED_WITHIN_SUPPORTED_SCOPE`, all six fields `VERIFIED`. See `day-001-windows-setup.md` |
| GATE-010 | Windows verification passes | PASS | Windows 10.0.26300, PowerShell, CPython 3.12.10: 180 offline tests passed, offline demo ran, smoke-test guards refused without opt-in. See `day-001-windows-setup.md` |

Scope of GATE-009: one synthetic invoice, one live run. Five of six extracted values were directly observed and matched the independent fixture; the `invoice_date` value was not printed in that run and is supported only by its `VERIFIED_AGAINST_SOURCE` status. It is not evidence of production readiness, general model accuracy, or cost.
