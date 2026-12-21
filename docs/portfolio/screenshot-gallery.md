# Screenshot gallery

All images below are real browser screenshots already stored in `docs/screenshots/`. They were not recaptured for Day 005 Task 003. Historical Day 005 Task 001 screenshots remain available.

These images are **synthetic demonstration evidence**. The isolated product demonstration uses labeled simulated extraction (`offline-demo-simulated`). Simulated provenance is not live Gemini provenance. No n8n editor screenshot exists; the isolated editor asks for a local owner account, and none was fabricated.

The screenshots contain synthetic vendor and invoice names, stored hashes, and loopback dashboard chrome. They do not show credentials, personal account information, private filesystem paths, or customer documents.

## Dashboard overview

![Isolated demo dashboard overview](../screenshots/day-005-task-002-overview-desktop.png)

Day 005 Task 002 isolated demo. Stored counts: 7 executions, 2 invoices, 4 open review cases, 1 business exception. Health is offline, simulated, schema 3, provider `offline-demo-simulated`.

## Overbilling workflow inspector

![Overbilling workflow inspector](../screenshots/day-005-task-002-inspector-overbilling-desktop.png)

Stored `BUSINESS_EXCEPTION` for the synthetic overbilling sample. Reason codes include `RULE-004:AMOUNT_OVERBILLED`. Financial approval and payment action are false.

## Independent source verification and business evidence

![Business-rule table for the overbilling execution](../screenshots/day-005-task-002-inspector-business-viewport-desktop.png)

RULE-004 expected `1250.00`, observed `1400.00`, discrepancy `150.00`. Source-verification stages completed before business validation. This demo screenshot uses simulated extraction. The same numeric discrepancy was also observed in the live Gemini experiment recorded separately.

![Business validation table](../screenshots/day-005-task-002-business-evidence-desktop.png)

## Historical extraction provenance

![Simulated invoice provenance](../screenshots/day-005-task-002-provenance-desktop.png)

Classification `SIMULATED`, provider `offline-demo-simulated`, execution mode `mock`, simulated `true`. This is original stored provenance for the offline demonstration. It is not a live Gemini record.

## Human review center

![Review detail with ACKNOWLEDGE history](../screenshots/day-005-task-002-review-detail-desktop.png)

Review state `ACKNOWLEDGED`. Actor `UNAUTHENTICATED_LOCAL_REQUEST`. The recorded note states that acknowledgement is not a financial approval.

Day 005 Task 001 review-queue screenshot, retained as historical evidence:

![Review center queue](../screenshots/day-005-reviews-desktop.png)

## Mobile and tablet layout

![Mobile overview](../screenshots/day-005-overview-mobile.png)

![Tablet overview](../screenshots/day-005-overview-tablet.png)

These Task 001 layout screenshots show the responsive dashboard. Their stored counts differ from the later isolated demo seed.

## Additional retained screenshots

- [`day-005-task-002-submit-desktop.png`](../screenshots/day-005-task-002-submit-desktop.png)
- [`day-005-task-002-webhook-inspector-desktop.png`](../screenshots/day-005-task-002-webhook-inspector-desktop.png)
- [`day-005-overview-desktop.png`](../screenshots/day-005-overview-desktop.png)
- [`day-005-submit-desktop.png`](../screenshots/day-005-submit-desktop.png)
- [`day-005-inspector-desktop.png`](../screenshots/day-005-inspector-desktop.png)
- [`day-005-inspector-mobile.png`](../screenshots/day-005-inspector-mobile.png)
- [`day-005-invoices-desktop.png`](../screenshots/day-005-invoices-desktop.png)
- [`day-005-system-desktop.png`](../screenshots/day-005-system-desktop.png)
- [`day-005-review-detail-desktop.png`](../screenshots/day-005-review-detail-desktop.png)
