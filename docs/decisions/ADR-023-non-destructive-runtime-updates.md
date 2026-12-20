# ADR-023: Non-destructive local runtime updates

- Status: Accepted (local prototype)
- Date: 2026-12-20
- Task: Day 004 Task 001
- Requirements: REQ-060, REQ-061, REQ-062
- Related: ADR-021, ADR-022

## Context

The Day 003 launcher recreated the isolated n8n data directory when the exported workflow hash changed. That preserved a simple publish path, and it deleted the local owner account, the n8n database and any unrelated workflow. The owner already had a local account. Deleting that directory is not an acceptable update.

Official n8n Server CLI documentation for this generation describes `import:workflow`, `publish:workflow` and `unpublish:workflow`. Import overwrites a workflow with the same id and, by default, deactivates it. `publish:workflow` publishes the current draft. If `N8N_USE_WORKFLOW_PUBLICATION_SERVICE` is false, publishing an already published workflow is refused until it is unpublished. `export:workflow --published` exports the published version rather than the draft. `update:workflow` is deprecated from n8n 2.0.

## Decision

A workflow update keeps the existing n8n data directory.

1. Stop is not required for the owner's editor session beyond the launcher's own stop, but the CLI and the server still share one SQLite file, so import runs while this launcher's n8n process is stopped.
2. Before changing an existing database, copy the data directory to a local backup under the git-ignored runtime directory.
3. Import the materialized workflow, unpublish that workflow, then publish the current draft.
4. Export the published workflow and require its AWRE URL to be the trusted loopback URL for the configured port.
5. Start n8n and wait until the production webhook is registered.
6. Only then write `imported-workflow.sha256`.
7. If import or publication fails, restore the backup when one exists, and leave the hash marker unchanged.
8. If a previous update flag is still present, restore the latest backup before retrying.

The committed export keeps port 8000. An alternate AWRE port is written only into the local import copy, and only for `127.0.0.1`. A webhook caller cannot choose the destination.

The launcher stops a process only when the recorded pid, creation time and command line still match. An occupied port is an error. The launcher does not stop the listener.

## Consequences

A changed workflow no longer requires the owner to create the local account again. Failed publication observed in a temporary instance left the previous published workflow serving requests, and the synthetic owner row remained.

The backup is a local copy of account state. It must stay out of git.

n8n 2.50.16 remains the pinned version. The npm deprecation warning is recorded and is not treated as a reason to upgrade during this task.

## Rejected alternatives

- Recreating the data directory: destroys local account state.
- Editing the n8n SQLite file directly: bypasses the supported publish path and can desynchronize the published version.
- Asking for the owner's password: unnecessary, and this repository does not store it.
