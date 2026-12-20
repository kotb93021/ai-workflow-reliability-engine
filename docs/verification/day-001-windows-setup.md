# Day 001 Windows setup and configuration verification

Date: 2026-12-20. Host: Windows 10.0.26300, PowerShell, CPython 3.12.10, Git 2.54.0.windows.1.

This record contains only results observed in that session. The live Gemini smoke test was **not run**.

## Repository state

- Repository already present locally; `origin` is `https://github.com/kotb93021/ai-workflow-reliability-engine.git`.
- `git checkout main` and `git pull origin main`: already up to date at `2b0b14f`.
- Virtual environment created with `py -3.12 -m venv .venv`; `pip install -e ".[dev]"` exited 0 and installed the pinned packages (`pydantic 2.14.4`, `pypdf 7.4.2`, `google-genai 3.12.0`, `pytest 9.2.0`).

## Defect found: CRLF fixtures on Windows

- Baseline `pytest` on unmodified `main`: **12 failed, 138 passed**.
- Cause: system `core.autocrlf=true` checked fixtures out with CRLF (`git ls-files --eol` showed `i/lf w/crlf`). This changed content hashes and broke PDF byte offsets (`Broken xref table`).
- Fix: added `.gitattributes` (`* text=auto eol=lf`, `*.pdf binary`) and re-created the working-tree files under `samples/` and `tests/fixtures/` from the index. `git ls-files --eol` then showed `i/lf w/lf`.
- After the fix and before any code change: **150 passed**.
- `scripts/` was not re-created and may still contain CRLF working-tree line endings on this host. Python runs them unaffected; no test inspects them.

## Defect found: `.env` was not loaded by the application

- `awre.config.load_settings` read only `os.environ`. Only the smoke script had a private `.env` parser, which did not strip quotes or BOM, treated an empty process variable as authoritative over `.env`, and silently skipped malformed lines.
- Fix (REQ-015): one shared loader in `awre/config.py`, used by the application and the smoke script. Behavior is specified in `docs/requirements/requirements.md` (CFG-001–CFG-016).

## Test changes

- Added `tests/conftest.py` (clears configuration variables and points `AWRE_ENV_FILE` at a nonexistent file for every test, so a local `.env` cannot affect or enable live mode in the suite).
- Extended `tests/unit/test_config.py` with CFG-001–CFG-016. The three existing tests keep the same assertions; only the monkeypatch typing and the now-redundant `delenv` calls changed.
- Replaced `test_dotenv_file_is_not_present_in_workspace` (asserted `.env` does not exist) because REQ-015 permits a local `.env`. The replacement asserts the stronger Git-level properties: `.env` is ignored, not tracked, and absent from all history. It also adds `.env.example` trackability, `.gitattributes`, and no-CRLF-in-fixtures checks.
- Added CFG-017 during Day 001 closure (offline smoke-script output check, including `invoice_date`).
- Result: **180 passed** with and without a local `.env` present; **181 passed** after CFG-017 was added.

## `.env` handling

- `.env` was created in the project root with the five offline values requested; `GEMINI_API_KEY` is empty.
- `git check-ignore -v .env` → `.gitignore:2:.env`. `git ls-files --error-unmatch .env` → not tracked. `git log --all -- .env` → no history.
- `load_settings()` against the real file: provider `mock`, live disabled, key unset, model `gemini-3.8-flash`, timeout 30.
- `scripts/gemini_smoke_test.py` without `--live` → exit 2; with `--live` and `AWRE_ENABLE_LIVE_LLM=false` → exit 2. No network request was made.

## Live Gemini smoke test (executed after the owner added the key to `.env`)

- Model availability: `models.get("gemini-3.8-flash")` succeeded; name `models/gemini-3.8-flash`; supported actions included `generateContent`. This was a metadata lookup, not a generation request.
- Opt-in: `AWRE_ENABLE_LIVE_LLM=true` was set for that single PowerShell process only and removed afterwards; `.env` kept `AWRE_ENABLE_LIVE_LLM=false`.
- Command: `scripts/gemini_smoke_test.py --live` → exit 0. One generation request, no retries, no mock fallback.
- Fixture: `samples/invoices/matching-invoice-001.txt` (synthetic).
- Reported: provider `gemini`, mode `live`, `response_model_version` `gemini-3.8-flash`, duration 6862 ms, extraction `succeeded`.
- Tokens as reported by the provider: prompt 314, output 238, total 1054. The total is larger than prompt plus output. The adapter records only prompt (`prompt_token_count`), output (`candidates_token_count`), and total (`total_token_count`); no other usage category was captured in this run, so the 502-token difference is **unexplained by the recorded evidence**. No cost is claimed.
- Comparison with the independently written `tests/fixtures/expected/matching-invoice-001.json`, by evidence level:

| Field | Expected (fixture) | Live value printed in the run | Verification status in the run |
| --- | --- | --- | --- |
| `invoice_id` | `INV-2001` | `INV-2001` (observed, equal) | `VERIFIED` |
| `vendor_name` | `Northwind Demo Supplies LLC` | `Northwind Demo Supplies LLC` (observed, equal) | `VERIFIED` |
| `invoice_date` | `2026-02-01` | **not printed** by the script at the time of the run | `VERIFIED` / `VERIFIED_AGAINST_SOURCE` |
| `currency` | `USD` | `USD` (observed, equal) | `VERIFIED` |
| `total_amount` | `1250.00` | `1250.00` (observed, equal) | `VERIFIED` |
| `contract_reference` | `CTR-1001` | `CTR-1001` (observed, equal) | `VERIFIED` |

  Five of six live values were directly observed and equal the fixture. The live `invoice_date` value was **not directly observed**, because the script printed only its verification status. The `VERIFIED` status means the independent verifier found the extracted date equal to the source `Invoice Date` label, and the source file contains `Invoice Date: 2026-02-01`, which equals the fixture. That is an inference from the verifier's logic, not an observed output line. No additional live request was made to close this gap. `scripts/gemini_smoke_test.py` now prints `invoice_date` (CFG-017, offline), so a future live run will show it.
- Semantic verification: outcome `VERIFIED_WITHIN_SUPPORTED_SCOPE`; `invoice_id`, `vendor_name`, `invoice_date`, `currency`, `total_amount`, `contract_reference` all `VERIFIED` / `VERIFIED_AGAINST_SOURCE`. `financial_approval` False, `payment_action` False.
- After the run: session variable cleared, effective settings `provider='mock'`, `enable_live_llm=False`, key `set` (redacted); 180 offline tests passed.
- Limits: one run on one synthetic invoice. Not evidence of general accuracy, repeatability, pricing, or production readiness.

## Not verified

- Linux/bash flow was not re-run in this session.
- Repeatability of the live result (one run only).
