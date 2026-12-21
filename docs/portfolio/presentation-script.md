# Presentation scripts

Professional spoken scripts for AWRE version `0.1.0`. No video was recorded. The demonstration script uses the isolated offline product demonstration. Simulated extraction is not live Gemini evidence.

## A. 30-second project explanation

AWRE is a local reliability engine for synthetic contract and invoice processing. It does not treat a successful AI extraction as a successful invoice. The engine independently checks claimed fields against the source documents, applies business rules only to verified values, detects duplicates, and stores the result with human-review evidence. In a recorded live Gemini experiment, the model correctly extracted an invoice amount of 1400.00 USD against a verified contract amount of 1250.00 USD. AWRE classified the 150.00 USD difference as a business exception and required human review. HTTP 200 is not approval, and the system cannot pay.

## B. Two-minute technical demonstration

Use the isolated offline demo. Do not use the owner database. Do not start a live Gemini server.

Start:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py
```

Open <http://127.0.0.1:8010/dashboard>.

**0:00–0:20. The invoice processing problem.**  
Say: Invoice automation has to distinguish a model that misread a document from an invoice that was read correctly and still disagrees with the contract. This dashboard is a local operations view of stored evidence. Extraction in this demonstration is simulated.

**0:20–0:45. A genuine contract discrepancy.**  
Open the stored business-exception workflow. Show RULE-004: expected `1250.00`, observed `1400.00`, discrepancy `150.00`. Say: this is a business discrepancy after source verification, not an extraction error. The same numeric discrepancy was observed earlier in a live Gemini experiment; this screen is the offline demonstration of that business rule.

**0:45–1:05. Independent source verification.**  
Show the source-verification section and the stored quotes. Say: AWRE does not accept a schema-valid claim unless the source text supports it. A simulated misread is routed to source-verification review instead of business exception.

**1:05–1:25. The Workflow Inspector.**  
Show the execution summary, stage timeline, reason codes, and provenance. Point to classification `SIMULATED` and provider `offline-demo-simulated`. Say: this provenance is the original demonstration record. It is not live Gemini provenance.

**1:25–1:40. Human review.**  
Open Review center and a stored case. Record or show an `ACKNOWLEDGE` decision and the persisted history. Say: acknowledgement is case bookkeeping. It is not financial approval.

**1:40–1:55. Durable execution evidence and idempotency.**  
Return to Overview or Workflow history. Say: the counts come from stored rows. A same-key replay returns the original result and does not create a second invoice. Replays are not extra history rows.

**1:55–2:00. Published CI.**  
Show the GitHub Actions badge or the latest successful `ci.yml` run for the published commit. Say: CI runs the offline default suite and static quality gates. It does not rerun the paid live experiment.

Stop the demo afterwards:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py --stop
```

## C. Five-minute engineering walkthrough

**Minute 1. Purpose and boundaries.**  
AWRE is an independent AI-assisted portfolio prototype. It processes synthetic documents only. It has no production authentication, no public deployment, and no payment path. Default execution is offline.

**Minute 2. Architecture.**  
Walk Diagram A in [`docs/architecture/diagrams.md`](../architecture/diagrams.md). Dashboard submissions call FastAPI directly. External callers use n8n, which forwards to FastAPI. Both paths share ingestion, extraction, verification, business rules, duplicate detection, orchestration, atomic persistence, review and provenance.

**Minute 3. Decision quality.**  
Walk Diagram B. Explain `SOURCE_VERIFICATION_REQUIRED` versus `BUSINESS_EXCEPTION`. Use the live overbilling facts: contract `1250.00`, invoice `1400.00`, discrepancy `150.00`, extraction correct, human review required. Then distinguish that historical live record from the current simulated demonstration.

**Minute 4. Reliability mechanics.**  
Walk Diagram C. Registration, deduplication evidence, review, events and provenance commit together. A same-key replay returns the stored result. In the live experiment, replay made no additional generation call. This is local SQLite idempotency, not distributed exactly-once execution.

**Minute 5. Evidence and remaining work.**  
Point to the evidence index, case studies, quality gates and published CI. State the remaining limitations: unauthenticated loopback services, documented synthetic layouts only, no stored source bytes, no license selected, and production readiness not claimed. Day 006 study material is the mastery map; this walkthrough does not assess mastery.
