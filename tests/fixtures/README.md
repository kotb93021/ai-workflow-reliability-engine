# Test fixtures

Source documents live under `samples/`. Independently specified expected values live under `tests/fixtures/expected/`.

These fixtures are synthetic. TXT and PDF files are source documents, not LLM extraction outputs. PDF fixtures can be regenerated with `scripts/generate_pdf_fixtures.py`. The multi-page verification fixture `samples/invoices/ver-f-multipage-repeated-001.pdf` is a synthetic two-page invoice used for page and repeated-evidence checks.

Verification fixtures A–H cover a labeled total, subtotal/fees/total, conflicting totals, multiple currencies, a missing total, multi-page repeated values, misleading embedded instructions, and an unsupported layout.

## Business validation fixtures (Day 002 Task 001)

Business scenarios A–M are specified in `tests/fixtures/expected/business-scenarios.json`. That file is separate from the source documents and from the per-document expected JSON files. It lists, per scenario, the contract and invoice fixtures, how the simulated provider behaves (`ai`), and the literal expected result (outcome, per-rule status and reason code, expected and observed values, exact discrepancy, gate findings).

Added source documents:

- `samples/invoices/underbilled-invoice-001.txt` (`1100.00`)
- `samples/invoices/vendor-mismatch-invoice-001.txt`
- `samples/invoices/contract-reference-mismatch-invoice-001.txt`
- `samples/invoices/multiple-violations-invoice-001.txt`
- `samples/invoices/penny-overbilled-invoice-001.txt` (`1250.01`)
- `samples/invoices/near-match-vendor-invoice-001.txt`
- `samples/contracts/unverified-contract-001.txt` (ambiguous total `1.250,00`)

Each has a matching `tests/fixtures/expected/<name>.json`. Existing fixtures such as `valid-contract-001.txt`, `matching-invoice-001.txt`, and `amount-discrepancy-invoice-001.txt` are reused.

Simulated provider output is generated at test time by `awre.extraction.providers.scripted` from the independent expected files. It is never stored as a fixture and is never Gemini output. Source files are LF-only (enforced by `.gitattributes`) because content hashes are part of document identity.

## Duplicate detection fixtures (Day 002 Task 002)

Duplicate detection reuses the existing `matching-invoice-001.txt` (invoice `INV-2001`, total `1250.00`) as the first invoice, and `amount-discrepancy-invoice-001.txt` as a different invoice from the same vendor. Expected values for each document are in `tests/fixtures/expected/<name>.json`, separate from the sources. Expected classifications are written in the test source (`tests/integration/test_deduplication.py`) and in the demo script, not derived from the service.

Added source documents (all synthetic, all LF-only):

- `samples/invoices/reissued-invoice-001.txt`: same invoice ID, vendor, and values as `INV-2001`, different file bytes (business duplicate).
- `samples/invoices/conflicting-amount-invoice-001.txt` (`1300.00`), `conflicting-currency-invoice-001.txt` (`EUR`), `conflicting-date-invoice-001.txt` (`2026-02-15`), `conflicting-contract-reference-invoice-001.txt` (`CTR-1002`): same identity as `INV-2001` with exactly one compared value changed (conflicting duplicate).
- `samples/invoices/same-id-other-vendor-invoice-001.txt`: invoice ID `INV-2001` from a different vendor (a different business identity).
- `samples/invoices/case-variant-vendor-invoice-001.txt`: vendor name differing only in letter case (same identity).
- `samples/invoices/comma-vendor-same-id-invoice-001.txt`: vendor name differing by a comma (a different identity under the no-fuzzy-matching policy).
- `samples/invoices/missing-invoice-id-invoice-001.txt`: `Invoice ID: [MISSING]` (verification required).
- `tests/fixtures/expected/matching-invoice-001-pdf.json` points to the existing `samples/invoices/matching-invoice-001.pdf`, which has different bytes from the TXT version but the same business data.

A renamed copy of an invoice is created at test time (same bytes, different filename) and is not stored as a fixture. Simulated provider output is generated at test time by the scripted provider and is never Gemini output.
