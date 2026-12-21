# Engineering mastery map

This is a Day 006 study map of the current AWRE codebase. It lists actual files, symbols and failure modes so the owner can later explain and exercise the system. It does not start a Day 006 assessment. No concept in this document is marked as personally mastered.

## 1. Python project structure and dependencies

- **Source files.** [`pyproject.toml`](../../pyproject.toml), [`src/awre/__init__.py`](../../src/awre/__init__.py), [`src/awre/config.py`](../../src/awre/config.py)
- **Important symbols.** `load_settings`, `Settings`, `ConfigError`, package extras `api`, `dev`, `quality`, `browser`
- **Responsibilities.** Pin runtime and optional dependencies; load configuration without leaking secrets; keep the core engine independent of FastAPI.
- **Data flow.** Process environment and optional ignored `.env` → `load_settings` → provider and API settings.
- **Failure modes.** Malformed `.env` lines, duplicate keys, missing live-mode variables.
- **Tests and case studies.** [`tests/unit/test_config.py`](../../tests/unit/test_config.py), [`tests/unit/test_repository_safety.py`](../../tests/unit/test_repository_safety.py), ADR-001
- **Explain.** Why API dependencies are an extra; why `.env` is ignored; why a blank environment variable falls back to `.env`.
- **Exercise.** Install `.[api,dev]` in a fresh virtual environment and explain which packages the core engine does not import.

## 2. Domain models and schema validation

- **Source files.** [`src/awre/schemas/`](../../src/awre/schemas/), [`src/awre/extraction/response_models.py`](../../src/awre/extraction/response_models.py)
- **Important symbols.** `ContractExtraction`, `InvoiceExtraction`, `DocumentKind`, field and money types
- **Responsibilities.** Represent extracted data with explicit typed schemas. Schema validity is not factual accuracy.
- **Data flow.** Provider payload → schema validation → extraction result.
- **Failure modes.** Missing required fields, invalid money, incomplete extraction.
- **Tests and case studies.** [`tests/unit/test_contract_and_invoice.py`](../../tests/unit/test_contract_and_invoice.py), [`tests/unit/test_fields_and_money.py`](../../tests/unit/test_fields_and_money.py), ADR-003, ADR-008
- **Explain.** Why a valid schema can still be a wrong invoice.
- **Exercise.** Take one expected-value fixture and one source sample and list which fields schema validation can accept even if the source disagrees.

## 3. Document ingestion

- **Source files.** [`src/awre/ingestion/loader.py`](../../src/awre/ingestion/loader.py), [`src/awre/ingestion/text_parser.py`](../../src/awre/ingestion/text_parser.py), [`src/awre/ingestion/pdf_parser.py`](../../src/awre/ingestion/pdf_parser.py), [`src/awre/ingestion/hashing.py`](../../src/awre/ingestion/hashing.py)
- **Important symbols.** `ingest_document`, `IngestionResult`, `evidence_for_quote`
- **Responsibilities.** Accept supported TXT and text-based PDF files, preserve content identity, extract readable text, treat documents as data.
- **Data flow.** File bytes → hash and page text → `IngestionResult`.
- **Failure modes.** Oversized files, malformed PDF, unsupported type, page-limit rejection.
- **Tests and case studies.** [`tests/integration/test_ingestion.py`](../../tests/integration/test_ingestion.py), ADR-005
- **Explain.** Why content hash is the document identity used later by uploads and duplicates.
- **Exercise.** Ingest `samples/contracts/valid-contract-001.txt` and `samples/contracts/valid-contract-001.pdf` and compare identity, text and failure behavior for `samples/pdf/malformed-001.pdf`.

## 4. LLM providers and structured extraction

- **Source files.** [`src/awre/extraction/provider.py`](../../src/awre/extraction/provider.py), [`src/awre/extraction/service.py`](../../src/awre/extraction/service.py), [`src/awre/extraction/factory.py`](../../src/awre/extraction/factory.py), [`src/awre/extraction/providers/offline_demo.py`](../../src/awre/extraction/providers/offline_demo.py), [`src/awre/extraction/providers/gemini.py`](../../src/awre/extraction/providers/gemini.py)
- **Important symbols.** `ExtractionService.extract`, `build_provider`, `GeminiExtractionProvider`, `PROVIDER_NAME = "offline-demo-simulated"`
- **Responsibilities.** Map source text to structured fields through a provider-independent interface. Default demonstration uses a closed simulated catalog.
- **Data flow.** Ingested text → provider request → provider response → schema-validated extraction.
- **Failure modes.** Provider timeout, unknown demo document, live mode missing configuration, schema-invalid payload.
- **Tests and case studies.** [`tests/integration/test_extraction.py`](../../tests/integration/test_extraction.py), ADR-002, ADR-007, ADR-011
- **Explain.** Why the offline provider is not an AI model, and why live Gemini is opt-in.
- **Exercise.** Submit an unsupported document to the offline API and explain `DEMO_DOCUMENT_NOT_SUPPORTED` without enabling live mode.

## 5. Independent semantic verification

- **Source files.** [`src/awre/validation/service.py`](../../src/awre/validation/service.py), [`src/awre/validation/semantic.py`](../../src/awre/validation/semantic.py), [`src/awre/validation/evidence.py`](../../src/awre/validation/evidence.py)
- **Important symbols.** `VerificationService.verify`, `verify_field`, `parse_labeled_values`, `layout_is_supported`
- **Responsibilities.** Relocate claimed quotes and decide whether the source supports the claimed field.
- **Data flow.** Ingestion result + extraction result → field verification report → document outcome.
- **Failure modes.** Contradicted amount, fabricated evidence, ambiguous money, unsupported layout.
- **Tests and case studies.** [`tests/integration/test_verification.py`](../../tests/integration/test_verification.py), [`docs/case-studies/valid-evidence-wrong-ai-claim.md`](../case-studies/valid-evidence-wrong-ai-claim.md), ADR-009, ADR-010
- **Explain.** Why evidence existence is not field support.
- **Exercise.** Walk VER-003 and VER-005 by reading the fixtures and stating the expected verification status before looking at the test assertion.

## 6. Business rules

- **Source files.** [`src/awre/business/gate.py`](../../src/awre/business/gate.py), [`src/awre/business/service.py`](../../src/awre/business/service.py), [`src/awre/business/rules.py`](../../src/awre/business/rules.py)
- **Important symbols.** `run_gate`, `BusinessValidationService.validate`, RULE-001 to RULE-005
- **Responsibilities.** Run business checks only on independently verified inputs and distinguish extraction problems from business exceptions.
- **Data flow.** Two foundation results → verified input gate → rule table → business outcome.
- **Failure modes.** Unverified input blocked; amount overbill; vendor or currency mismatch.
- **Tests and case studies.** [`tests/integration/test_business_validation.py`](../../tests/integration/test_business_validation.py), [`docs/case-studies/ai-error-versus-business-discrepancy.md`](../case-studies/ai-error-versus-business-discrepancy.md), ADR-012
- **Explain.** Why overbilling is not an extraction error when both amounts were verified.
- **Exercise.** Compare the misread sample and the overbilling sample and write the expected routing outcome for each from the source documents alone.

## 7. Duplicate detection and idempotency

- **Source files.** [`src/awre/deduplication/service.py`](../../src/awre/deduplication/service.py), [`src/awre/deduplication/identity.py`](../../src/awre/deduplication/identity.py), [`src/awre/deduplication/registry.py`](../../src/awre/deduplication/registry.py)
- **Important symbols.** `DeduplicationService.process`, business identity from verified vendor and invoice ID
- **Responsibilities.** Classify new invoices, exact-file duplicates, business duplicates and conflicting duplicates; honor idempotency keys.
- **Data flow.** Verified invoice result + idempotency key → registry lookup → classification.
- **Failure modes.** Conflicting identity, key reuse with a different request, registry failure.
- **Tests and case studies.** [`tests/integration/test_deduplication.py`](../../tests/integration/test_deduplication.py), [`docs/case-studies/beyond-file-hash-duplicate-detection.md`](../case-studies/beyond-file-hash-duplicate-detection.md), ADR-013, ADR-014
- **Explain.** Why a renamed identical file and a reissued invoice with the same business identity are different classifications.
- **Exercise.** Run `scripts/offline_deduplication_demo.py` and predict the registry size after each of the eight steps before reading the output.

## 8. State machines and workflow orchestration

- **Source files.** [`src/awre/workflows/service.py`](../../src/awre/workflows/service.py), [`src/awre/workflows/routing.py`](../../src/awre/workflows/routing.py), [`src/awre/workflows/states.py`](../../src/awre/workflows/states.py), [`src/awre/workflows/decisions.py`](../../src/awre/workflows/decisions.py), [`src/awre/pipeline/service.py`](../../src/awre/pipeline/service.py)
- **Important symbols.** `WorkflowService.run`, `routing.decide`, `RoutingOutcome`, `FoundationPipeline.run`
- **Responsibilities.** Sequence stages, reject invalid transitions, map outcomes by documented precedence, fail closed.
- **Data flow.** Two documents + key → pipeline → business → deduplication → routing → stored or replayed result.
- **Failure modes.** Provider timeout, verification stop, business exception, duplicate, idempotency conflict.
- **Tests and case studies.** [`tests/integration/test_workflows.py`](../../tests/integration/test_workflows.py), [`docs/case-studies/from-ai-extraction-to-safe-workflow-routing.md`](../case-studies/from-ai-extraction-to-safe-workflow-routing.md), ADR-015, ADR-016
- **Explain.** The routing precedence and why there is no default path to `READY_FOR_HUMAN_REVIEW`.
- **Exercise.** Read `routing.decide` and write the outcome for a verified overbill that is also an exact-file duplicate.

## 9. SQLite transactions and migrations

- **Source files.** [`src/awre/persistence/database.py`](../../src/awre/persistence/database.py), [`src/awre/persistence/migrations.py`](../../src/awre/persistence/migrations.py), [`src/awre/persistence/unit_of_work.py`](../../src/awre/persistence/unit_of_work.py), [`src/awre/workflows/finalization.py`](../../src/awre/workflows/finalization.py)
- **Important symbols.** `open_stores`, `apply_migrations`, `LATEST_SCHEMA_VERSION`, `SqliteFinalizationBoundary`, `FinalizationBoundary`
- **Responsibilities.** Persist registry, ledger, reviews, events and provenance; migrate schema versions 1 to 3; commit or roll back together.
- **Data flow.** Workflow result → finalization transaction → SQLite file.
- **Failure modes.** Busy database, injected fault before commit, uncertain commit after commit, newer schema version refused.
- **Tests and case studies.** [`tests/integration/test_persistence.py`](../../tests/integration/test_persistence.py), [`docs/case-studies/atomic-workflow-finalization.md`](../case-studies/atomic-workflow-finalization.md), ADR-017, ADR-018
- **Explain.** Why no provider call may occur inside the finalization transaction.
- **Exercise.** Run `scripts/offline_persistence_demo.py` and identify which steps must leave row counts unchanged.

## 10. FastAPI and REST contracts

- **Source files.** [`src/awre/api/app.py`](../../src/awre/api/app.py), [`src/awre/api/__main__.py`](../../src/awre/api/__main__.py), [`src/awre/api/routers/workflows.py`](../../src/awre/api/routers/workflows.py), [`src/awre/api/routers/reviews.py`](../../src/awre/api/routers/reviews.py), [`src/awre/api/outcomes.py`](../../src/awre/api/outcomes.py)
- **Important symbols.** `create_app`, `build_runtime`, `POST /api/v1/workflows`, `GET /health`
- **Responsibilities.** Expose local submission, history, invoices, reviews and metrics with explicit error envelopes.
- **Data flow.** Multipart upload + `Idempotency-Key` → workflow service → HTTP envelope whose `data.outcome` is the business result.
- **Failure modes.** Missing key, oversized upload, retryable 503, idempotency conflict 409.
- **Tests and case studies.** [`tests/integration/test_api_workflows.py`](../../tests/integration/test_api_workflows.py), [`docs/case-studies/reliable-ai-workflow-api-contracts.md`](../case-studies/reliable-ai-workflow-api-contracts.md), ADR-019
- **Explain.** Why HTTP 200 is not business success.
- **Exercise.** Submit the matching pair twice with the same key and record HTTP status, `outcome`, and stored row counts.

## 11. n8n integration

- **Source files.** [`integrations/n8n/workflows/awre-document-processing.json`](../../integrations/n8n/workflows/awre-document-processing.json), [`integrations/n8n/stack.py`](../../integrations/n8n/stack.py), [`scripts/start_local_stack.ps1`](../../scripts/start_local_stack.ps1), [`scripts/install_local_n8n.ps1`](../../scripts/install_local_n8n.ps1)
- **Important symbols.** `start_services`, `prepare_workflow`, webhook `POST /webhook/awre-submit`
- **Responsibilities.** Forward documents and the caller key to the trusted loopback API and route the reply without becoming a second decision engine.
- **Data flow.** External caller → n8n → FastAPI → AWRE → routed n8n response.
- **Failure modes.** Backend unavailable, oversized request, occupied port, workflow update that must not destroy n8n data.
- **Tests and case studies.** [`tests/integration/test_n8n_runtime.py`](../../tests/integration/test_n8n_runtime.py), [`docs/case-studies/reliable-external-automation-with-n8n.md`](../case-studies/reliable-external-automation-with-n8n.md), ADR-021, ADR-022, ADR-023
- **Explain.** Why dashboard submissions do not pass through n8n, and why a retry must reuse the original key.
- **Exercise.** Start the isolated demo and submit one webhook pair, then find the stored workflow in the demo dashboard.

## 12. Human review state management

- **Source files.** [`src/awre/reviews/models.py`](../../src/awre/reviews/models.py), [`src/awre/persistence/reviews.py`](../../src/awre/persistence/reviews.py), [`src/awre/api/routers/reviews.py`](../../src/awre/api/routers/reviews.py)
- **Important symbols.** `ReviewState`, `ReviewDisposition`, `plan_decision`, `SqliteReviewStore`
- **Responsibilities.** Persist review cases and append-only decisions with optimistic version checks.
- **Data flow.** Review item created at finalization → person submits disposition + `expected_version` → state and history update.
- **Failure modes.** Stale version 409, invalid transition, invalid note.
- **Tests and case studies.** [`tests/unit/test_review_domain.py`](../../tests/unit/test_review_domain.py), [`tests/integration/test_review_store.py`](../../tests/integration/test_review_store.py), ADR-020
- **Explain.** Why closing a case is not payment approval, and why the actor is `UNAUTHENTICATED_LOCAL_REQUEST`.
- **Exercise.** Record `ACKNOWLEDGE`, refresh, and confirm the history remains after process restart of the demo stack.

## 13. AI execution provenance

- **Source files.** [`src/awre/workflows/provenance.py`](../../src/awre/workflows/provenance.py), [`src/awre/persistence/migrations.py`](../../src/awre/persistence/migrations.py)
- **Important symbols.** `DocumentExecutionProvenance`, `provenance_from_pipeline`, schema v3 `extraction_provenance`
- **Responsibilities.** Store the provider evidence that actually ran, separately for contract and invoice.
- **Data flow.** Pipeline result → provenance row in the same finalization transaction → inspector display of original provenance.
- **Failure modes.** Historical row without provenance returns `NOT_RECORDED`; current server mode must not rewrite stored provenance.
- **Tests and case studies.** [`tests/integration/test_provenance.py`](../../tests/integration/test_provenance.py), [`docs/case-studies/trustworthy-ai-execution-provenance.md`](../case-studies/trustworthy-ai-execution-provenance.md), ADR-024
- **Explain.** Why a replay after switching back to offline mode still shows the original live record.
- **Exercise.** Open the demo inspector provenance panel and list every field that proves the demonstration was simulated.

## 14. Frontend and dashboard architecture

- **Source files.** [`src/awre/dashboard/routes.py`](../../src/awre/dashboard/routes.py), [`src/awre/dashboard/static/index.html`](../../src/awre/dashboard/static/index.html), [`src/awre/dashboard/static/js/app.js`](../../src/awre/dashboard/static/js/app.js), [`src/awre/dashboard/static/js/components.js`](../../src/awre/dashboard/static/js/components.js)
- **Important symbols.** `dashboard_index`, hash routes for overview, submission, history, inspector, reviews, invoices, system
- **Responsibilities.** Present the existing API. Do not add business rules, authentication, approval or payment.
- **Data flow.** Browser → same-origin FastAPI endpoints → rendered stored evidence.
- **Failure modes.** Stale render after hash change, treating HTTP 200 as invoice success, writing untrusted values as HTML.
- **Tests and case studies.** [`tests/integration/test_dashboard.py`](../../tests/integration/test_dashboard.py), [`tests/browser/test_dashboard_browser.py`](../../tests/browser/test_dashboard_browser.py), ADR-028
- **Explain.** Why untrusted values are written with `textContent`.
- **Exercise.** Submit documents from the dashboard and identify which displayed field is the workflow outcome.

## 15. Automated testing and mutation experiments

- **Source files.** [`tests/`](../../tests/), [`scripts/quality_mutation_experiments.py`](../../scripts/quality_mutation_experiments.py), [`scripts/n8n_mutation_experiments.py`](../../scripts/n8n_mutation_experiments.py)
- **Important symbols.** Default pytest markers excluding `n8n_runtime` and `dashboard_browser`; independent expected-value fixtures under `tests/fixtures/expected`
- **Responsibilities.** Check behavior with expectations that are not derived from the code under test.
- **Data flow.** Synthetic samples + independent expected values → tests → observed pass or fail.
- **Failure modes.** CRLF fixture drift, counting deselected or aborted suites as passes, deriving expected values from the implementation.
- **Tests and case studies.** [`docs/case-studies/measuring-ai-workflow-reliability.md`](../case-studies/measuring-ai-workflow-reliability.md), ADR-025
- **Explain.** Why expected values live in separate artifacts from source documents.
- **Exercise.** Pick one overbilling fixture and state the expected RULE-004 values without running the business service.

## 16. Security, observability and performance

- **Source files.** [`src/awre/observability.py`](../../src/awre/observability.py), [`src/awre/api/uploads.py`](../../src/awre/api/uploads.py), [`src/awre/api/security_headers.py`](../../src/awre/api/security_headers.py), [`scripts/benchmark_workflows.py`](../../scripts/benchmark_workflows.py)
- **Important symbols.** `log_workflow_result`, upload validation, Bandit and pip-audit commands
- **Responsibilities.** Keep logs free of document text and secrets; bound uploads; measure offline timings without claiming production throughput.
- **Data flow.** Request → validated upload → workflow → privacy-safe log line.
- **Failure modes.** Oversized request, unauthenticated exposure, treating a clean audit as a security proof.
- **Tests and case studies.** [`docs/reliability/security-assessment.md`](../reliability/security-assessment.md), [`docs/reliability/performance-baseline.md`](../reliability/performance-baseline.md), ADR-026
- **Explain.** The difference between an accepted local-prototype limitation and a confirmed mitigated finding.
- **Exercise.** Read the security assessment and classify S-001, S-007 and S-016 without adding new product features.

## 17. CI and release engineering

- **Source files.** [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), [`.github/workflows/n8n-runtime.yml`](../../.github/workflows/n8n-runtime.yml), [`docs/reliability/quality-gates.md`](../reliability/quality-gates.md), [`CHANGELOG.md`](../../CHANGELOG.md)
- **Important symbols.** Quality job, Ubuntu and Windows default-suite jobs, coverage floor 90, `workflow_dispatch` n8n runtime workflow
- **Responsibilities.** Publish observed CI results, keep secrets out of CI, and describe version `0.1.0` as a portfolio prototype.
- **Data flow.** Push to `main` → quality job and default suites → published Actions conclusion.
- **Failure modes.** Claiming a badge from YAML alone, counting an aborted command as passing, publishing without verifying the release exists.
- **Tests and case studies.** [`tests/unit/test_quality_gates.py`](../../tests/unit/test_quality_gates.py), [`docs/verification/final-quality-gate.md`](../verification/final-quality-gate.md)
- **Explain.** Why CI success is not production readiness, and why public visibility is not a license.
- **Exercise.** Open the latest successful Actions run for `main` and record the job names, conclusion and commit SHA from the run page.

## Suggested Day 006 study sequence

1. Project structure, configuration and ingestion.
2. Schemas, providers and extraction validation.
3. Independent verification and business rules.
4. Duplicates, idempotency and routing.
5. SQLite finalization and review.
6. API, dashboard and n8n.
7. Provenance, tests, security and CI.

This sequence is a recommendation for later study. Day 006 is not started by this map.
