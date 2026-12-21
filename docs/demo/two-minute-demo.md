# Two-minute AWRE walkthrough

This is a local product demonstration. Extraction is **simulated**. The separate Day 004 live Gemini experiment is documented evidence; this walkthrough is not a live Gemini run.

Start the isolated demo:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py
```

Open `http://127.0.0.1:8010/dashboard`.

## 1. The business problem

A contract and an invoice can look plausible after AI extraction and still disagree with the source documents, repeat an invoice, or need a person to review the result. AWRE stores an explainable workflow outcome. It does not approve or pay.

## 2. Correct AI extraction

Open Workflow history and the matching execution. The simulated extractor read the matching synthetic invoice. Independent verification accepted the source-backed fields. The stored outcome is `READY_FOR_HUMAN_REVIEW`.

## 3. Independent source verification

Open the misread execution. The document total is `1250.00`. The simulated reader claimed `9999.00`. AWRE refused to treat that claim as a verified amount. The stored outcome is `SOURCE_VERIFICATION_REQUIRED`.

## 4. Detection of a genuine business exception

Open the overbilling inspector. The contract amount is `1250.00`. The invoice amount is `1400.00`. RULE-004 records discrepancy `150.00`. The stored outcome is `BUSINESS_EXCEPTION`. This is a document discrepancy, not an extraction error.

## 5. Human review

Open the related review case. Record or inspect an `ACKNOWLEDGE` decision. Refresh the page. The decision history remains. Closing or acknowledging a case is not a payment approval.

## 6. Persistent evidence

Open Overview, Invoice registry and the inspector. Counts, invoice records, source quotes and simulated provenance come from stored rows. Replay is not a stored history row.

## 7. Idempotency and reliability

The demo replays the matching key and receives `IDEMPOTENT_REPLAY` with no additional persisted side effects. A stopped backend is retried with the same key and the same document bytes. An external n8n webhook submission becomes a stored workflow in the same dashboard.

Dashboard submissions call FastAPI directly. External callers can enter through n8n, then FastAPI.

## 8. Verified engineering quality

The default offline suite, dashboard browser suite, independent SQLite integrity checks, Ruff, Mypy and the coverage gate are the engineering evidence for this repository. They do not prove general extraction accuracy or production readiness.

Stop the isolated demo:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py --stop
```
