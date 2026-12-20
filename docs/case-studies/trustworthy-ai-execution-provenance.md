# Case study: trustworthy AI execution provenance

This note uses synthetic offline executions only. No live Gemini request was made. The extraction provider in the API checks was the labeled offline simulation, or the persistence harness provider `mock-switchable`. Neither is a live model result.

## Identical output does not establish identical provenance

A stored workflow can show the same routing outcome after a replay and after a fresh execution. The replay is a stored result. The fresh execution is a new extraction. Those are different events even when the business fields match.

REL-021 submitted the same synthetic contract and invoice twice with one idempotency key. The second response was `IDEMPOTENT_REPLAY`, the provenance object equalled the first response, and the database still held one workflow row. The provenance named provider `offline-demo-simulated` and execution mode `mock`. The matching output did not create a second execution record.

## Current configuration is not historical evidence

The submission response reports `provider_mode` and `simulated` for the server that answered. That is the current mode. It is not a reconstruction of an older execution.

REL-022 stored a result while the test server mode was `offline`. The same database was then opened with current mode `gemini` and a provider that raises if `generate` is called. The health response reported mode `gemini` and `simulated` false. The replay returned current `provider_mode` `gemini`, and the stored provenance stayed `offline-demo-simulated` / `mock`. The provider was not called. No Gemini request was made. The mode label was changed only inside that test process.

A separate check deleted the provenance rows and removed the provenance fields from the stored JSON, which is the shape of a row written before schema version 3. Reopening the database left `extraction_provenance` empty. The detail response returned `NOT_RECORDED` for both documents. The current offline server mode was not written into those historical fields.

## Simulated and live results stay separate

The offline simulation is labeled. In REL-016 the contract and invoice provenance both recorded `simulated` true, `execution_mode` `mock`, and `successful_live_execution` false. The configured model, response model and token usage were `NOT_RECORDED`, because the offline provider did not report them.

A failed extraction in REL-020 recorded `successful_live_execution` false and extraction outcome `failed`. That attempt stored no workflow row and no provenance row. A failure was not saved as a successful live execution.

Live provenance was not observed in this task.

## Provenance has to survive a restart

The offline demo restarted AWRE and then listed 6 stored workflows and 5 review items from SQLite. That shows the workflow rows survive a process restart. Provenance is stored in the same database, in `extraction_provenance`, keyed by workflow execution id and document role. A later read uses those rows. It does not ask the provider again.

The demo itself checked routing, replay, restart counts and approval flags. It did not print the provenance object. The provenance persistence checks are the REL tests and the independent SQL reads.

## Replay must keep the original provenance

REL-026 submitted one request through the real n8n webhook and repeated it. The replay was labeled `STORED_RESULT_REPLAY`. Its `execution_provenance` equalled the first response, and the AWRE detail response returned the same object. Contract and invoice provenance were stored separately: the two extraction execution ids differed, and the content hashes were the hashes of the two sample files.

## Atomic transactions protect the evidence

REL-025 armed a fault before commit. The routing outcome was `RETRYABLE_FAILURE`. Independent SQL counted 0 workflow rows and 0 provenance rows.

An independent repeat of that fault observed the same counts: outcome `RETRYABLE_FAILURE`, 0 workflow rows, 0 provenance rows, 0 invoice records. A successful harness run then stored 1 workflow row and two provenance rows, contract and invoice, both with provider `mock-switchable`, mode `mock`, simulated `true`, and `successful_live_execution` 0.

Mutation D wrote provenance after the finalization rollback. REL-025 then failed with `extraction_provenance` count `2 == 0`. The failing assertion output did not reprint the workflow-row count from that run. The provenance rows were present after a rollback that the test expected to leave none.

## What this does not show

These observations do not measure extraction accuracy, and they do not show a live model execution. They show that a stored synthetic result can carry the provider evidence that produced it, and that a missing historical record stays unknown.
