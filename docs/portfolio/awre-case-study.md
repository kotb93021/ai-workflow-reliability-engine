# AWRE case study

Independent AI-assisted engineering portfolio project. Version `0.1.0`. This case study describes the repository as built. It does not claim employment, production ownership, customers, measured savings, or general model accuracy.

## 1. Project overview

AI Workflow Reliability Engine (AWRE) is a local Python system that processes synthetic contract and invoice documents. It extracts structured fields, validates the extraction against typed schemas, independently checks claimed values against the source text, applies a demonstration business policy, detects duplicates, stores the result atomically, and routes exceptions to a human review queue.

The public repository is <https://github.com/kotb93021/ai-workflow-reliability-engine>. Default execution is offline and requires no API key.

## 2. Problem and motivation

Automated invoice intake often treats a successful model response as a successful business outcome. That collapse hides two different failures:

- The extractor was wrong.
- The extractor was right, and the invoice still violates the contract.

AWRE was built to keep those failures distinct, to preserve evidence, and to stop the workflow before any approval or payment step. Financial approval and payment were never implemented.

## 3. Design principles

- Documents and model outputs are untrusted data.
- Schema validity is not factual accuracy.
- Evidence existence is not field support.
- Business rules run only on independently verified inputs.
- Duplicate detection uses verified values, not raw model text.
- HTTP 200 is a transport result. The workflow outcome is a separate field.
- A review decision is case bookkeeping. It is not approval.
- Failures are explicit. Missing information is not coerced into a valid invoice.
- Live model calls are opt-in. Default demonstration and CI stay offline.

These principles are recorded in the architecture decisions, especially ADR-003, ADR-004, ADR-008, ADR-009 and ADR-010.

## 4. System architecture

Two entry paths exist:

- Dashboard → FastAPI → AWRE
- External caller → n8n → FastAPI → AWRE

The engine then runs ingestion, provider abstraction, structured extraction validation, independent source verification, business validation, duplicate detection, workflow orchestration, atomic persistence, human review and execution provenance.

The default provider is `offline-demo-simulated`, a closed catalog of synthetic documents. Gemini is available only when the server is started in live mode. Persistence is SQLite schema version 3, one file on one machine.

See [`docs/architecture/diagrams.md`](../architecture/diagrams.md).

## 5. Key engineering challenges

The difficult parts were not the individual libraries. They were the boundaries:

- Keeping provider success, parse success, schema validity, verification, business validation and routing as separate layers.
- Making replay safe without re-running extraction.
- Committing registration, evidence, events, review and provenance together.
- Letting n8n automate transport without becoming a second decision engine.
- Showing historical provenance after the server has returned to offline mode.

## 6. Independent evidence verification

Extraction produces a claim plus a source quote. Verification then relocates that quote in the ingested document and checks that the quote supports the claimed field. A real quote that supports a different field is rejected. A schema-valid amount that disagrees with the source is not verified.

This is why AWRE can stop with `SOURCE_VERIFICATION_REQUIRED` even when the provider returned HTTP-successful, schema-valid JSON.

## 7. Business correctness versus AI correctness

A correct extraction can still describe an incorrect invoice. The live overbilling experiment is the clearest recorded example:

- Verified contract amount: `1250.00` USD
- Verified invoice amount: `1400.00` USD
- Discrepancy: `150.00` USD
- AI extraction: correct for that pair
- Business validation: `RULE-004` `FAIL`, `AMOUNT_OVERBILLED`
- Routing: `BUSINESS_EXCEPTION`
- Human review: required

The offline product demonstration can reproduce the same documented discrepancy with simulated extraction. That demonstration is not the live experiment. The live record is [`docs/case-studies/live-ai-end-to-end-workflow-validation.md`](../case-studies/live-ai-end-to-end-workflow-validation.md).

## 8. Reliable automation and human oversight

n8n receives the webhook, forwards the files and the caller's `Idempotency-Key`, and returns the AWRE outcome. It does not approve, pay, close a review, or choose a different backend. A valid matching invoice still routes to `READY_FOR_HUMAN_REVIEW`. A person can `ACKNOWLEDGE`, `REQUEST_CORRECTION` or `CLOSE_CASE`. Those dispositions do not approve payment. The recorded actor is `UNAUTHENTICATED_LOCAL_REQUEST`.

## 9. Atomic persistence and idempotency

A stored terminal execution writes the invoice registry row, deduplication evidence, workflow result, ordered events, review item and extraction provenance in one SQLite transaction. A same-key replay returns the original result. In the live experiment, replay of the matching workflow left generation attempts at `4` and made no additional Gemini call. After the isolated API was restarted in offline mode, stored provenance remained the original live Gemini record.

This is local durable idempotency. It is not distributed exactly-once execution. Concurrent identical submissions may still repeat provider calls before one transaction commits.

## 10. Live Gemini validation

Day 004 Task 003 ran two synthetic workflows through an isolated n8n webhook, FastAPI, verification, business rules, SQLite and review. Model: `gemini-3.8-flash`. Four generation attempts. The matching pair routed to `READY_FOR_HUMAN_REVIEW`. The overbilling pair routed to `BUSINESS_EXCEPTION`. Replay returned `IDEMPOTENT_REPLAY`. A reused key with a different invoice returned `IDEMPOTENCY_KEY_CONFLICT`.

That sample shows that the live path can be wired end to end. It does not measure general extraction accuracy. Day 005 Task 003 did not rerun the paid experiment.

## 11. Engineering quality results

Quality evidence is check-specific:

- Default offline suite, dashboard browser suite and n8n runtime suite are separate.
- Coverage has a floor of 90 and is not an accuracy metric.
- GitHub Actions runs static quality gates and the default suite on Ubuntu and Windows.
- Bandit, pip-audit, Ruff and Mypy are configured quality gates.

Latest published CI before this release: run `50881638706` on `ed21c31`, conclusion `success`. Exact release-candidate counts are recorded in [`docs/verification/day-005-task-003.md`](../verification/day-005-task-003.md) after those checks are executed. See also [`docs/portfolio/engineering-evidence.md`](engineering-evidence.md).

## 12. Trade-offs and limitations

- The API, dashboard and webhook are unauthenticated loopback prototypes.
- Verification covers documented synthetic layouts.
- Business policy is a demonstration policy.
- Source bytes are not stored.
- Review has no authenticated identity.
- SQLite is local and single-file.
- Failures and replays are not stored as history rows.
- No license has been selected.
- Production readiness is not claimed.

## 13. Future production-readiness considerations

A production system would still need authenticated access, secret handling beyond a local ignored file, a privacy-safe store, retention and deletion policy, operational monitoring, authenticated reviewer identity, deployment isolation, and an explicit financial-control design if payments were ever in scope. Those items are future work. They are not part of version `0.1.0`.
