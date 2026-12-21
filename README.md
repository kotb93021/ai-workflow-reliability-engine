# AI Workflow Reliability Engine (AWRE)

[![CI](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/workflows/ci.yml)

AWRE is a local reliability layer for synthetic contract and invoice processing. It treats language-model extraction as an untrusted claim, independently checks that claim against the source documents, and routes genuine business exceptions to a person. HTTP 200 is not business success. A review decision is not financial approval. No payment capability exists.

This is an independent AI-assisted engineering portfolio prototype, version `0.1.0`. It is not a production deployment, not a customer system, and not evidence of general extraction accuracy.

Repository: <https://github.com/kotb93021/ai-workflow-reliability-engine>

![AWRE operations dashboard overview from the isolated offline demonstration](docs/screenshots/day-005-task-002-overview-desktop.png)

*Synthetic offline demonstration evidence. Counts are stored rows from a seeded demo database. Extraction in this screenshot is simulated, not live Gemini.*

## The business problem

Invoice automation fails in two different ways that operators must not confuse:

1. The model misreads a document.
2. The model reads the document correctly, and the invoice still disagrees with the contract.

A schema-valid extraction is not proof that the invoice is payable. AWRE keeps those layers separate, stores the evidence, and refuses to treat a successful API call as approval.

## A verified example

On 21 December 2026 a bounded live Gemini experiment submitted two synthetic workflow pairs through an isolated n8n webhook, FastAPI, SQLite and the review path. Documents were synthetic. The sample is two submissions. It is not general accuracy.

Live overbilling experiment B, recorded in [`docs/case-studies/live-ai-end-to-end-workflow-validation.md`](docs/case-studies/live-ai-end-to-end-workflow-validation.md) and [`docs/verification/evidence/day-004-live-e2e.json`](docs/verification/evidence/day-004-live-e2e.json):

| Fact | Observed |
| --- | --- |
| Verified contract amount | `1250.00` USD, independently matched to `Total Contract Value: 1250.00` |
| Verified invoice amount | `1400.00` USD, independently matched to `Total Amount: 1400.00` |
| Discrepancy | `150.00` USD (`RULE-004`, `AMOUNT_OVERBILLED`) |
| AI extraction | Correct for this pair |
| Business validation | Detected the exception: `BUSINESS_EXCEPTION` |
| Human review | Required; review item `OPEN` |
| Approval or payment | `financial_approval` false, `payment_action` false |

A later same-key replay returned `IDEMPOTENT_REPLAY`. Generation attempts remained `4`. Replay did not call Gemini again.

This live experiment is not the isolated product demonstration. The product demonstration uses the labeled offline provider `offline-demo-simulated`. Its overbilling scenario produces the same documented business discrepancy from synthetic source documents, with simulated provenance.

## Quick start

No Gemini API key is required. Default execution is offline.

Verified host for the current startup paths: Windows 10.0.26300, PowerShell, CPython 3.12.10. GitHub Actions also runs the default offline suite on `ubuntu-latest` and `windows-latest`. The bash install flow was verified on earlier Day 001 Linux hosts and was not re-run for this release. n8n install and stack start are Windows PowerShell scripts.

Python 3.12 or later is required. Create a virtual environment, then install the API and test extras:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
```

### A. Dashboard and API only

n8n is not required for this path.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -AwreOnly
```

Equivalent direct start:

```powershell
.\.venv\Scripts\python.exe -m awre.api
```

- Dashboard: <http://127.0.0.1:8000/dashboard>
- Swagger UI: <http://127.0.0.1:8000/docs>
- Health: <http://127.0.0.1:8000/health>

Stop:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -Action stop
```

If you started the API with `python -m awre.api`, stop it with `Ctrl+C`.

### B. Full local stack with n8n

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_local_n8n.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
```

- Dashboard: <http://127.0.0.1:8000/dashboard>
- n8n editor: <http://127.0.0.1:5678>
- Webhook: `POST http://127.0.0.1:5678/webhook/awre-submit`

Dashboard submissions call FastAPI directly. External webhook submissions pass through n8n, then FastAPI. n8n is an integration layer, not a second decision engine.

### C. Isolated seeded product demonstration

This path uses separate loopback ports and a separate database. It does not open the owner database.

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py
```

- Demo dashboard: <http://127.0.0.1:8010/dashboard>
- Demo webhook: `POST http://127.0.0.1:5688/webhook/awre-submit`

Stop or reset only the demonstration environment:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py --stop
.\.venv\Scripts\python.exe scripts\product_demo.py --reset
```

`--reset` deletes only `runtime\n8n\product-demo`. It never deletes the owner database.

Example documents:

| Role | File |
| --- | --- |
| Contract | `samples\contracts\valid-contract-001.txt` |
| Matching invoice | `samples\invoices\matching-invoice-001.txt` |
| Overbilling invoice | `samples\invoices\amount-discrepancy-invoice-001.txt` |
| Misread invoice | `samples\invoices\api-demo-misread-total-001.txt` |

Detailed install, configuration, API, live-opt-in and troubleshooting notes are in [`docs/operations/setup-and-development.md`](docs/operations/setup-and-development.md) and [`docs/demo/product-demonstration.md`](docs/demo/product-demonstration.md).

## Core capabilities

| Capability | Current status |
| --- | --- |
| TXT and text-based PDF ingestion with content identity | Implemented, offline verified |
| Provider-independent extraction; default labeled simulation | Implemented. Live Gemini is explicit opt-in |
| Schema validation | Implemented, offline verified |
| Independent source verification | Implemented for documented synthetic layouts |
| Business validation `business-policy-v1` | Demonstration policy, offline verified |
| Duplicate detection and durable idempotency | Implemented for one local SQLite file |
| Workflow routing `workflow-policy-v1` | Implemented, fail-closed |
| Atomic finalization and schema v3 migrations | Implemented, offline verified |
| Local FastAPI API and operations dashboard | Implemented, loopback, unauthenticated |
| Local n8n webhook integration | Implemented with pinned n8n 2.50.16 |
| Human review case history | Implemented. A decision is not approval |
| Persistent extraction provenance | Implemented for new stored executions |
| Financial approval, payment, production authentication | Not implemented |

## System architecture

```text
Dashboard  -> FastAPI -> AWRE
External caller -> n8n -> FastAPI -> AWRE
```

Both paths share the same engine: ingestion, provider abstraction, structured extraction validation, independent source verification, business validation, duplicate detection, workflow orchestration, atomic persistence, human review, and execution provenance.

Diagrams: [`docs/architecture/diagrams.md`](docs/architecture/diagrams.md). Component status: [`docs/architecture/overview.md`](docs/architecture/overview.md).

## Engineering quality evidence

Evidence is recorded per check. These figures are not an accuracy or reliability score.

| Check | Latest observed result | Record |
| --- | --- | --- |
| Default offline suite | `1080 passed, 120 deselected` on the release candidate | [`docs/verification/day-005-task-003.md`](docs/verification/day-005-task-003.md) |
| Combined coverage | `91.39%`; gate `fail_under = 90` | [`docs/verification/day-005-task-003.md`](docs/verification/day-005-task-003.md) |
| Published CI on `3f50a70` (`v0.1.0`) | Run [`50921043675`](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50921043675), conclusion `success` | GitHub Actions |
| Dashboard browser suite | `15 passed` on the release candidate | [`docs/verification/day-005-task-003.md`](docs/verification/day-005-task-003.md) |
| n8n runtime suite | `105 passed, 1095 deselected` on the release candidate | [`docs/verification/day-005-task-003.md`](docs/verification/day-005-task-003.md) |
| Schema | Version `3` | `awre.persistence.migrations` |

## Live AI validation evidence

Two live records exist. Neither is a general accuracy claim.

1. Day 001: one live Gemini smoke test on one synthetic invoice. See [`docs/verification/day-001-windows-setup.md`](docs/verification/day-001-windows-setup.md).
2. Day 004 Task 003: two live synthetic n8n workflows, four generation attempts, matching pair `READY_FOR_HUMAN_REVIEW`, overbilling pair `BUSINESS_EXCEPTION` with discrepancy `150.00`, and a zero-additional-generation replay. See [`docs/verification/day-004-task-003.md`](docs/verification/day-004-task-003.md).

Normal execution remains offline. This release did not rerun paid live experiments.

## Documentation and case-study index

- Requirements and traceability: [`docs/requirements/requirements.md`](docs/requirements/requirements.md)
- Architecture overview and diagrams: [`docs/architecture/overview.md`](docs/architecture/overview.md), [`docs/architecture/diagrams.md`](docs/architecture/diagrams.md)
- Engineering evidence: [`docs/portfolio/engineering-evidence.md`](docs/portfolio/engineering-evidence.md)
- Portfolio case study: [`docs/portfolio/awre-case-study.md`](docs/portfolio/awre-case-study.md)
- Presentation scripts: [`docs/portfolio/presentation-script.md`](docs/portfolio/presentation-script.md)
- Engineering mastery map: [`docs/portfolio/engineering-mastery-map.md`](docs/portfolio/engineering-mastery-map.md)
- Screenshot gallery: [`docs/portfolio/screenshot-gallery.md`](docs/portfolio/screenshot-gallery.md)
- Product demonstration: [`docs/demo/product-demonstration.md`](docs/demo/product-demonstration.md)
- Release notes: [`docs/portfolio/release-notes-v0.1.0.md`](docs/portfolio/release-notes-v0.1.0.md)
- Changelog: [`CHANGELOG.md`](CHANGELOG.md)
- Case studies: [`docs/case-studies/`](docs/case-studies/)
- Architecture decisions: [`docs/decisions/`](docs/decisions/)
- Quality, security and performance: [`docs/reliability/quality-gates.md`](docs/reliability/quality-gates.md), [`docs/reliability/security-assessment.md`](docs/reliability/security-assessment.md), [`docs/reliability/performance-baseline.md`](docs/reliability/performance-baseline.md)
- n8n integration: [`integrations/n8n/README.md`](integrations/n8n/README.md)

## Security boundaries and limitations

- The API, dashboard and n8n webhook are unauthenticated loopback prototypes.
- Documents and model outputs are untrusted data.
- Schema validity is not factual accuracy. Evidence existence is not field support.
- `READY_FOR_HUMAN_REVIEW` is not financial approval.
- Persistence is one SQLite file on one machine. Distributed exactly-once execution is not claimed.
- Source document bytes are not stored, so the inspector cannot show a full document preview.
- No software license has been selected. Public repository visibility does not automatically grant reuse rights.
- Production authentication, public deployment, customers, measured revenue savings and fraud prevention are not claimed.

Further limitations: [`docs/portfolio/release-notes-v0.1.0.md`](docs/portfolio/release-notes-v0.1.0.md) and [`docs/verification/final-quality-gate.md`](docs/verification/final-quality-gate.md).
