# AWRE 0.1.0 release notes

Date: 2026-12-21  
Package version: `0.1.0` in `pyproject.toml`  
Status: first stable **portfolio prototype** milestone. Not production-ready.

## What this release is

AWRE 0.1.0 is a reproducible local engineering prototype for synthetic contract and invoice reliability. A reviewer can install it without a Gemini API key, open the dashboard, inspect stored workflow evidence, and read the recorded live overbilling experiment.

## What a reviewer can run

- Dashboard and API only: `scripts\start_local_stack.ps1 -AwreOnly`
- Full local stack: `scripts\install_local_n8n.ps1` then `scripts\start_local_stack.ps1`
- Isolated product demonstration: `scripts\product_demo.py`

Verified host for these startup paths: Windows PowerShell, CPython 3.12.10. Default offline tests also run in GitHub Actions on Ubuntu and Windows.

## Evidence included

- Independent source verification and business-rule separation
- Durable idempotency and atomic SQLite finalization
- Local dashboard, review history and n8n integration
- Historical live Gemini validation, including contract `1250.00` USD, invoice `1400.00` USD, discrepancy `150.00` USD
- Portfolio case study, evidence index, presentation scripts and mastery map

## What this release is not

- Not a production deployment
- Not a customer system
- Not general AI accuracy
- Not measured revenue savings or fraud prevention
- Not financial approval or payment
- Not exactly-once distributed execution
- Not published to PyPI

## License

No software license file is present. GitHub repository metadata reports no license. Licensing has not been decided by the owner. Public repository visibility does not automatically grant reuse rights. Day 005 Task 003 did not select or change a license.

## Known limitations

- Unauthenticated loopback API, dashboard and webhook
- Documented synthetic layouts only
- Demonstration business policy
- One local SQLite file
- Source document bytes are not stored
- Review actor is unauthenticated
- Live Gemini validation is historical and was not rerun for this release
- Production readiness remains incomplete
