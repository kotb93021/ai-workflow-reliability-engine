# Test fixtures

Source documents live under `samples/`. Independently specified expected values live under `tests/fixtures/expected/`.

These fixtures are synthetic. TXT and PDF files are source documents, not LLM extraction outputs. PDF fixtures can be regenerated with `scripts/generate_pdf_fixtures.py`. The multi-page verification fixture `samples/invoices/ver-f-multipage-repeated-001.pdf` is a synthetic two-page invoice used for page and repeated-evidence checks.

Verification fixtures A–H cover a labeled total, subtotal/fees/total, conflicting totals, multiple currencies, a missing total, multi-page repeated values, misleading embedded instructions, and an unsupported layout.
