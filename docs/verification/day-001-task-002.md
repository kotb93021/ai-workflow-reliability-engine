# Day 001 Task 002 verification

Date of execution: 2026-12-20. Host clock reported `Sun Dec 20 02:41:37 AM UTC 2026`, which is 4:41 AM Africa/Cairo (UTC+2).

This record contains commands and results that were actually run on the implementation host. It does not claim Windows, PowerShell, OCR, LLM extraction, or later-phase capabilities.

## Repository continuity

| Check | Command or observation | Actual result |
| --- | --- | --- |
| Working directory | `pwd` | `/workspace` |
| Operating system | `uname -a` | `Linux cursor 6.12.120+ #1 SMP PREEMPT_DYNAMIC Thu Dec 17 16:12:49 UTC 2026 x86_64 x86_64 x86_64 GNU/Linux` |
| Shell | `echo $SHELL` | `/bin/bash` |
| PowerShell | `command -v pwsh`; `command -v powershell` | both absent |
| Python | `python3 --version` | `Python 3.12.3` |
| Git | `git --version` | `git version 2.43.0` |
| Branch at start | `git branch --show-current` | `cursor/day-001-task-001-setup-3a9d` |
| Commit at start | `git rev-parse HEAD` | `dbcc48f306311be6d9960c264ededfc02c870daf` |
| Working tree at start | `git status` | clean |
| Task 001 commit available | `git cat-file -t dbcc48f306311be6d9960c264ededfc02c870daf` | `commit` |
| Replacement repository | not created | existing checkout reused |

The previous run was Linux `/workspace`, not Windows. This Task 002 host was also Linux with bash. Windows and PowerShell were not verified.

## Baseline tests before modification

Command:

```bash
/workspace/.venv/bin/python3 -m pytest -v --tb=short
```

Exit code: `0`

Observed summary:

```
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0
collected 49 items
============================== 49 passed in 0.13s ==============================
```

Failures: none.

## Dependency verification

`pypdf` was not installed at the start of Task 002. It was installed into the local `.venv` only:

```bash
/workspace/.venv/bin/python3 -m pip install pypdf
```

Verified versions after installation:

- Python `3.12.3`
- `pydantic 2.14.4`
- `pypdf 7.4.2`
- `pytest 9.2.0`

`pypdf==7.4.2` was then pinned in `pyproject.toml`. A probe confirmed that this version could create an encrypted PDF, reject a malformed PDF, extract text from a synthetic two-page PDF, and return empty text from a blank page.

Package installation contacted the Python package index. Document ingestion itself made no network requests.

## Implementation notes recorded after tests

- Supported formats: `.txt`, `.pdf`
- Default size limit: 1,048,576 bytes
- Default PDF page limit: 20
- TXT extraction applies no normalization
- PDF page text is joined with `\n\n`
- Page numbers start at 1; line numbers start at 1; offsets are 0-based indexes into stored extracted text
- Encrypted fixture password used only to generate the sample: `awre-fixture-password`. This is a documented fixture value, not a live credential.

## Intermediate test failure

After the first ingestion implementation, the suite collected 67 items and reported `1 failed, 66 passed`. The failing test was `tests/integration/test_ingestion.py::test_ing_004_missing_file`. The test expected the filename in the exception string, while the implementation stored the filename on `MissingFileError.filename` and kept the message free of extra path detail. The test was corrected to assert `filename == "does-not-exist.txt"`. The suite then passed.

## Controlled mutation

Baseline identity tests before mutation:

```bash
/workspace/.venv/bin/python3 -m pytest -v --tb=short tests/integration/test_ingestion.py::test_ing_010_deterministic_sha256_identity tests/integration/test_ingestion.py::test_ing_011_identical_bytes_with_different_filenames tests/integration/test_ingestion.py::test_ing_012_modified_file_content
```

Exit code: `0`. Result: `3 passed`.

Exact mutation, applied only in the working tree and not committed: `src/awre/ingestion/hashing.py` was temporarily changed so `document_identity_hash` hashed `filename.encode("utf-8")` and ignored document bytes.

First mutation run, before identity-relationship assertions were moved ahead of the independent hash check:

```bash
/workspace/.venv/bin/python3 -m pytest -v --tb=short tests/integration/test_ingestion.py::test_ing_010_deterministic_sha256_identity tests/integration/test_ingestion.py::test_ing_011_identical_bytes_with_different_filenames tests/integration/test_ingestion.py::test_ing_012_modified_file_content tests/integration/test_ingestion.py::test_ing_001_valid_txt_ingestion
```

Exit code: `1`. Result: `4 failed`.

Observed mutated hashes from a direct loader probe:

- original `valid-contract-001.txt`: `6c7664b879ed927471fc35ba7caf0fd3c6722c6e46500223cbc09d48cc1f43eb`
- identical bytes saved as `copied-contract-alias.txt`: `25da46e902afcab9cf22bab6ac1cd73c266a27633f7d85d40ad2785085eed83e`
- modified bytes saved as `valid-contract-001.txt`: `6c7664b879ed927471fc35ba7caf0fd3c6722c6e46500223cbc09d48cc1f43eb`

Those observations match the expected mutation symptoms: identical content under different filenames received different identities, and modified content under the same filename received the same identity.

ING-011 and ING-012 were then strengthened to assert those identity relationships before comparing against the independent `sha256sum` value. The mutation was reapplied. Strengthened tests failed as follows:

- ING-011: `assert '6c7664b879ed927471fc35ba7caf0fd3c6722c6e46500223cbc09d48cc1f43eb' == '25da46e902afcab9cf22bab6ac1cd73c266a27633f7d85d40ad2785085eed83e'`
- ING-012: modified and original hashes were both `6c7664b879ed927471fc35ba7caf0fd3c6722c6e46500223cbc09d48cc1f43eb`

Exit code: `1`. Result: `2 failed`.

Restoration: the original content-hashing `hashing.py` was copied back from `/tmp/awre-hashing.py.bak`. `cmp` reported the restored file identical to the backup. Restored identity tests: exit code `0`, `3 passed`. The mutation was not committed.

## Final regression

Command:

```bash
/workspace/.venv/bin/python3 -m pytest --collect-only -q
```

Exit code: `0`

Collected:

- `tests/integration/test_ingestion.py`: 18
- `tests/unit/test_config.py`: 2
- `tests/unit/test_contract_and_invoice.py`: 5
- `tests/unit/test_document_metadata.py`: 6
- `tests/unit/test_evidence.py`: 6
- `tests/unit/test_fields_and_money.py`: 10
- `tests/unit/test_fixtures.py`: 8
- `tests/unit/test_repository_safety.py`: 3
- `tests/unit/test_status_and_extraction_result.py`: 9
- Total collected: 67

Command:

```bash
/workspace/.venv/bin/python3 -m pytest -v --tb=short
```

Exit code: `0`

Observed summary:

```
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0
collected 67 items
============================== 67 passed in 0.18s ==============================
```

Failures: none.

`pip freeze` at final verification:

```
annotated-types==0.8.0
-e git+https://github.com/kotb93021/ai-workflow-reliability-engine@dbcc48f306311be6d9960c264ededfc02c870daf#egg=awre
iniconfig==2.3.1
packaging==26.4
pluggy==1.7.0
pydantic==2.14.4
pydantic_core==2.50.5
Pygments==2.21.0
pypdf==7.4.2
pytest==9.2.0
setuptools==84.2.1
typing-inspection==0.4.5
typing_extensions==4.16.0
wheel==0.48.0
```

The editable freeze line still referenced the Task 001 commit because Task 002 was not yet committed when freeze ran.

## Security checks

- `.env` was absent.
- `.gitignore` still excludes `.env`, `.venv/`, runtime artifacts, and local databases.
- No API credentials were requested or accessed.
- Ingestion tests loaded local files only.
- Prompt-injection text remained readable source text.
- Error messages do not include document contents.
- This prototype is not a complete sandbox for hostile documents.

## Known limitations

- No OCR
- No production malware scanning
- No general-purpose table extraction
- No LLM extraction yet
- No business-level duplicate detection yet
- Windows verification pending
- No persistent audit store
- Encrypted PDFs that require a password are rejected; password entry is not implemented

## What was not verified

- Windows
- PowerShell
- Live Gemini, OpenAI, or Ollama providers
- OCR
- Business-level duplicate detection
- Human-review interface
