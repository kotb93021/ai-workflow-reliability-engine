# Reliability risk register

Date: 2026-12-21. Scope: Day 004 Task 001 inspection of the local AWRE and n8n stack, updated after the Day 004 Task 002 security assessment and the Day 004 Task 003 live validation. Findings below come from the code and from observations recorded in `docs/verification/day-004-task-001.md`. A confirmed defect is something the earlier implementation did, or that this task observed. A potential risk is a remaining weakness that was not shown to fail in this task.

Severity: **high** can destroy local state or mislead a caller about a stored or retryable outcome. **medium** can leave the stack inconsistent or hide a failure. **low** is a bounded local limitation.

## Confirmed defects

| ID | Severity | Area | Finding | Status |
| --- | --- | --- | --- | --- |
| R-001 | high | Destructive runtime updates | Day 003 `prepare_workflow()` deleted the isolated n8n data directory with `shutil.rmtree` when the workflow hash changed. That removed the local owner account and other n8n state. | Fixed. Updates now import, unpublish and publish in place. A temporary-instance mutation that restored the delete removed the synthetic owner row and the unrelated workflow. |
| R-002 | high | Incorrect error classification | A body that passed n8n and then exceeded AWRE's total limit could close the connection before n8n received AWRE's 413. The workflow reported `BACKEND_UNAVAILABLE` and a retry. Nothing was stored, but repeating the same oversized body cannot succeed. Observed again in this task: two 1 MiB files with a 20,000-character filename produced a 2,117,388-byte body and HTTP 503 `BACKEND_UNAVAILABLE`. | Fixed for requests the gateway can confirm from received file bytes and recorded filenames. The gateway now returns HTTP 413 `REQUEST_TOO_LARGE` and `retry: null`. |
| R-003 | medium | Historical provider provenance | Stored workflows did not keep the provider mode that produced the extracted data. The n8n response reported historical mode as `NOT_RECORDED`. | Fixed for new executions. Schema version 3 stores separate contract and invoice provenance. Rows without that evidence still return `NOT_RECORDED`. |
| R-004 | high | Unsafe process lifecycle | The Day 003 launcher recorded bare process ids. A stale pid file, or a reused pid, was not checked against process creation time and command line before `taskkill`. | Fixed. Stop verifies the recorded identity. REL-008 showed a mismatched creation time left the unrelated process running. |
| R-005 | medium | Invalid runtime configuration | The launcher accepted an alternate AWRE port, while the exported workflow called `http://127.0.0.1:8000/api/v1/workflows`. | Fixed. Only the imported local copy is rewritten, and only to `127.0.0.1`. Unsupported ports are rejected. |
| R-006 | medium | Execution evidence | The workflow hash marker could be treated as success before the published webhook was serving the new workflow. Day 003 also observed that re-importing an id did not refresh the published version. | Fixed. The marker is written only after n8n starts and the webhook is registered. Publication is checked with `export:workflow --published`. |
| R-007 | medium | Secret handling | The earlier destructive update was the path that threatened local account state. Child processes already received a minimal environment, and the launcher did not read `.env`. | The update path no longer deletes the data directory. `.env` stayed ignored and unread in this task. |

## Potential risks and remaining limits

| ID | Severity | Area | Finding | Why it is not closed |
| --- | --- | --- | --- | --- |
| R-101 | medium | Port probe | `port_in_use()` decides by `connect_ex`. A connect probe can fill a listen backlog, and Windows can return a non-zero result for a socket that is still listening. | REL-009 checks that the listener stays open. The launcher still uses the connect probe. |
| R-102 | medium | Process identity | If the CIM query returns nothing, stop treats the process as gone and drops the pid record without killing it. | Not observed in this task. A failed identity query could leave a launcher-owned process running. |
| R-103 | low | Legacy pid records | An old integer pid record is accepted when the live command line contains `awre.api` or `n8n`, without a recorded creation time. | New starts write creation time and command line. An old record is weaker against pid reuse. |
| R-104 | medium | Upload parser | n8n 2.50.16 sets formidable `maxTotalFileSize` to `maxFileSize`. `N8N_FORMDATA_FILE_SIZE_MAX=2` is therefore both the per-file and the total file-byte bound. Two 1.5 MB files were refused by n8n with its own HTTP 413, not with the automation envelope. | Documented. The response is still a non-retryable 413. |
| R-105 | medium | Transport | A request whose `Content-Length` was 12, with a larger body, reset the connection. The client received no HTTP response. | Observed. The cause is not classified as a size rejection, because no automation response was returned. |
| R-106 | medium | Gateway bound | The workflow lower bound uses received file bytes, the multipart boundary, and `fileName` when n8n recorded it. A body can still exceed AWRE's total limit if the extra framing is not visible in those fields. | Not observed after the fix for the long-filename case. AWRE still counts every received byte. |
| R-107 | low | Alternate file limit | The gateway constants match AWRE's default 1 MiB file limit and 16 KiB framing allowance. Changing `AWRE_MAX_FILE_BYTES` does not rewrite those constants. | Documented. The committed workflow and the default launcher use the default limit. |
| R-108 | medium | Local backups | Before an update, the launcher copies the n8n data directory under `runtime/n8n/.../backups`. That copy can contain the local account database and encryption state. | The directory is git-ignored. Backups are not committed. They remain on the local disk. |
| R-109 | high | Exposure | The webhook and the AWRE API have no authentication and no TLS. The n8n editor owner sign-in is a separate control and does not authenticate those endpoints. | Unchanged. At the start of Day 004 Task 002 both listeners were on `127.0.0.1`. |
| R-110 | medium | Package support | n8n 2.50.16 prints that the npm package is deprecated since v3 and that 2.x receives security fixes only. Official docs say n8n 3 is not published to npm. | Recorded. This task did not upgrade n8n. |
| R-111 | low | Status command | `status` does not take the launcher lock. | Start and stop take the lock. Status only reads. |
| R-112 | medium | Live provider | Day 004 Task 003 observed live Gemini provenance on two synthetic workflows. | Two samples do not establish general extraction accuracy. A live verification-failure path was not observed. |
| R-113 | medium | Coverage gaps | Persistence branch coverage was 67.3% after the Task 002 suite. Some stored-data failure branches remain untested. | Coverage does not prove those branches are correct. |
| R-114 | low | Bandit asserts | Four internal `assert` statements remain. | Accepted for this prototype. They were not suppressed. |
| R-115 | medium | CI evidence | A workflow file is not a passing run. | The published run `50686804361` for `d0f606f` completed with conclusion `success`. The Task 003 commit needs its own run. |
| R-116 | medium | Live budget | An unbounded live harness could spend paid API usage or retry generation. | The Task 003 harness requires `--live`, counts attempts, and stops at four. Normal defaults remain offline. |

## Not findings

The inspection did not find a committed API key, a tracked `.env`, or a tracked runtime database. Those checks are recorded in the verification note. Absence of a match is not a claim that every secret-handling path was exhaustively reviewed.
