# AWRE product demonstration

This guide starts the local AWRE product, runs an isolated demonstration, and inspects the stored results. Extraction in this local demo is **simulated**. It is not a live Gemini run. The separate Day 004 live Gemini experiment is documented evidence, not this walkthrough.

Nothing here approves an invoice or executes a payment. HTTP 200 is not business success.

## Installation prerequisites

Required for the dashboard and API:

- Windows PowerShell
- CPython 3.12
- The project virtual environment and `pip install -e ".[api,dev]"`

Required only for the n8n path:

- `scripts\install_local_n8n.ps1` (pinned portable Node.js and n8n, no administrator rights)

Optional:

- The n8n editor owner account. Create it yourself in the browser if you want to open the editor. The webhook does not need it.
- Browser-test extras. They are not required to run the product.

The owner `.env` file is not read by the launcher or the product demo. No API key is required.

## First-time installation

From a fresh checkout:

```powershell
git clone https://github.com/kotb93021/ai-workflow-reliability-engine.git
cd ai-workflow-reliability-engine
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_local_n8n.ps1
```

Skip the n8n install if you only need the dashboard and API.

## Startup commands

Already installed owner stack, AWRE + dashboard + n8n:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
```

Dashboard and API only, without n8n:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -AwreOnly
```

A repeated start of a recorded healthy stack reports that the services are already running. An occupied port is an error. The launcher does not stop a process it did not start.

Status and stop:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -Action status
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -Action stop
```

## URLs

Owner stack:

| Service | URL |
| --- | --- |
| Dashboard | `http://127.0.0.1:8000/dashboard` |
| Swagger UI | `http://127.0.0.1:8000/docs` |
| Health | `http://127.0.0.1:8000/health` |
| n8n editor | `http://127.0.0.1:5678` |
| Webhook | `POST http://127.0.0.1:5678/webhook/awre-submit` |

Isolated product demo, which leaves the owner stack alone:

| Service | URL |
| --- | --- |
| Dashboard | `http://127.0.0.1:8010/dashboard` |
| Swagger UI | `http://127.0.0.1:8010/docs` |
| n8n editor | `http://127.0.0.1:5688` |
| Webhook | `POST http://127.0.0.1:5688/webhook/awre-submit` |

All of these listeners are loopback-only.

## Two execution paths

A. Dashboard → FastAPI → AWRE → SQLite. The dashboard calls the local API directly. It does not send the submission through n8n.

B. External caller → n8n → FastAPI → AWRE → SQLite. The webhook forwards the same documents and `Idempotency-Key` to the trusted loopback API. n8n is an integration layer, not a second decision engine.

## Isolated demonstration

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py
```

The demo:

- uses simulated extraction (`offline-demo-simulated`)
- writes a separate database under `runtime\n8n\product-demo`
- does not open the owner stack database or the default API database
- binds only to loopback
- seeds scenarios through the real application interfaces
- leaves the services running for inspection

Dashboard-only isolated demo:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py --awre-only
```

Stop or reset only the demonstration environment:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py --stop
.\.venv\Scripts\python.exe scripts\product_demo.py --reset
```

`--reset` deletes only `runtime\n8n\product-demo`. It never deletes the owner database.

## Supported example documents

| Role | File | Independent source facts |
| --- | --- | --- |
| Contract | `samples\contracts\valid-contract-001.txt` | CTR-1001, contractual amount 1250.00 |
| Matching invoice | `samples\invoices\matching-invoice-001.txt` | INV-2001, 1250.00 |
| Overbilling invoice | `samples\invoices\amount-discrepancy-invoice-001.txt` | INV-2002, 1400.00 |
| Misread invoice | `samples\invoices\api-demo-misread-total-001.txt` | INV-2090, document total 1250.00 |
| Conflicting invoice | `samples\invoices\conflicting-amount-invoice-001.txt` | INV-2001, 1300.00 |

The overbilling discrepancy is `1400.00 - 1250.00 = 150.00`, taken from the source documents.

## Guided scenarios

The isolated demo seeds these outcomes through the real API and, unless `--awre-only` is set, one webhook submission:

| Scenario | Expected outcome |
| --- | --- |
| A. Matching contract and invoice | `READY_FOR_HUMAN_REVIEW` |
| B. Genuine overbilling | `BUSINESS_EXCEPTION` with discrepancy `150.00` |
| C. Incorrect simulated extraction | `SOURCE_VERIFICATION_REQUIRED` |
| D. Duplicate invoice | `DUPLICATE_BLOCKED` |
| E. Same-key replay | `IDEMPOTENT_REPLAY` with no additional persisted side effects |
| F. Human review disposition | A persisted `ACKNOWLEDGE` decision |
| G. Backend failure and safe recovery | Retry with the same key and the same document bytes |
| External webhook | A stored workflow visible in the dashboard |

Scenario C uses the existing offline misread sample. The simulated reader claims `9999.00` while the document says `1250.00`. That is not live AI.

Scenario G stops only the demo AWRE process, observes the failed request, restarts demo AWRE, and retries with the original key and bytes. After the matching invoice is already registered, the recovered outcome is `DUPLICATE_BLOCKED`.

## Dashboard walkthrough

1. Open the dashboard URL printed by the launcher or the demo.
2. On Overview, read the stored counts. They come from the API. Replays are not stored rows.
3. Open Submit documents. The page names the synthetic samples and states that dashboard submissions call FastAPI directly.
4. Select `samples\contracts\valid-contract-001.txt` and one invoice sample.
5. Submit explicitly. Read the workflow outcome, not only the HTTP status.
6. Open the stored workflow inspector from the result or from Workflow history.

## Workflow Inspector walkthrough

The inspector shows stored evidence for one execution:

- execution summary and outcome
- stage timeline
- business-rule table, including RULE-004 expected `1250.00`, observed `1400.00` and discrepancy `150.00` for the overbilling sample
- source quotes
- original extraction provenance, labeled `SIMULATED` for this demo
- review link when a review case exists

Current server mode is not historical provenance.

## Review Center walkthrough

1. Open Review center.
2. Open a case.
3. Record `ACKNOWLEDGE`, `REQUEST_CORRECTION` or `CLOSE_CASE`.
4. Refresh the page and confirm the decision history remains.

A decision is case bookkeeping. It is not a financial approval. The actor is `UNAUTHENTICATED_LOCAL_REQUEST`.

## External webhook check

Against the isolated demo:

```powershell
curl.exe -s -X POST "http://127.0.0.1:5688/webhook/awre-submit" -H "Idempotency-Key: product-demo-webhook-manual" -F "contract=@samples/contracts/valid-contract-001.txt" -F "invoice=@samples/invoices/conflicting-amount-invoice-001.txt"
```

If the demo already submitted the conflicting invoice, the stored outcome is `DUPLICATE_CONFLICT` or `DUPLICATE_BLOCKED` according to the current registry. Open Workflow history and confirm the new stored row.

## Safe shutdown

Stop the isolated demo without touching the owner stack:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py --stop
```

Stop the owner stack:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -Action stop
```

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `.venv` is missing | Create the virtual environment and install `.[api,dev]`. |
| n8n is not installed | Run `scripts\install_local_n8n.ps1`, or start with `-AwreOnly`. |
| Port already in use | Another process holds 8000, 5678, 8010 or 5688. The launcher will not stop it. Stop the owner stack only if you started it, or use the isolated demo ports. |
| Dashboard does not load | Confirm `/health` and `/dashboard` on the printed loopback URL. |
| Submission stays on “no file selected” | Select both files from the `samples` folder. A reload does not keep the selected files. |
| Retry after a transport failure | Keep the original idempotency key and the same document bytes. |
| n8n editor asks for an owner | Create the local account yourself if you want the editor. The webhook works without it. |
| Demo database already has rows | Use `--reset` for a reproducible empty start. |

## Remaining limitations

- The dashboard and API are unauthenticated loopback prototypes.
- Source document bytes are not stored, so the inspector cannot show a full document preview.
- The system page does not probe n8n health.
- The isolated demo editor asks for a local owner account before it shows workflows.
- Production authentication, public deployment, financial approval and payment execution are not implemented.
