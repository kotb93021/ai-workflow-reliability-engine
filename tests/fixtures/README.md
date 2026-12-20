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
