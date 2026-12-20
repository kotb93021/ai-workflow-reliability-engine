# Case study: valid evidence with a wrong AI claim

Date of execution: 2026-12-20. Host clock reported `Sun Dec 20 03:12:16 AM UTC 2026`, which is 5:12 AM Africa/Cairo (UTC+2).

This case uses a controlled simulated provider response. It does not claim that a live Gemini model produced the incorrect extraction.

## Original synthetic document

Source: `samples/invoices/matching-invoice-001.txt`

Independently specified source total, from `tests/fixtures/expected/verification-matching-invoice-001.json` and the labeled source line:

```text
Total Amount: 1250.00
```

The ingested text contained that labeled total. Observed offsets for the quote `Total Amount: 1250.00` were start `143`, end `164`, page `1`.

## Schema-valid incorrect extraction

The mock scenario `incorrect_amount` returned a schema-valid invoice payload. That payload is a controlled simulated provider response authored in `src/awre/extraction/providers/mock_responses.py`.

Observed extraction:

- extraction status: `succeeded`
- extracted total: `9999.00`
- candidate quote: `Total Amount: 1250.00`
- `factual_accuracy_verified`: `False`

The quote is genuine. It exists in the source. The extracted amount is not the source total.

## Why evidence existence is insufficient

If verification accepted a field whenever the quote existed, this claim could look supported: the quote `Total Amount: 1250.00` is present on page 1. Quote existence does not prove that the extracted value `9999.00` is the source total.

A second observed case used fixture `samples/invoices/ver-b-subtotal-fees-total-001.txt`. The simulated extraction claimed total `2100.00` with quote `Subtotal: 1800.00`. That quote is genuine and supports the subtotal, not the total. Evidence existence alone would miss the field-context error.

## Independent semantic verification

Observed verification for the incorrect-amount case:

- field: `total_amount`
- original extracted value: `9999.00`
- independently observed source value: `1250.00`
- status: `CONTRADICTED`
- reason code: `VALUE_CONTRADICTED`
- document outcome: `REVIEW_REQUIRED`
- `financial_approval`: `False`
- original extraction claim after verification: `9999.00`

The verifier did not rewrite the AI claim. The independently observed source value remained distinct.

Observed verification for the wrong-field quote case:

- extracted total: `2100.00`
- source total: `2100.00`
- quote: `Subtotal: 1800.00`
- status: `EVIDENCE_MISMATCH`
- reason code: `SUBTOTAL_USED_AS_TOTAL`
- document outcome: `REVIEW_REQUIRED`

The amount happened to match the labeled total, and the claim still failed because the quote did not support the total field.

## Test and mutation evidence

- `VER-003` checks the schema-valid incorrect amount.
- `VER-005` and `VER-006` check genuine quotes that do not support the total field.
- Mutation A temporarily accepted a field whenever the quote existed. `VER-005` and `VER-006` then failed with exit code `1`. After restoration, those tests passed again.

## Engineering decisions

- Locate quotes independently in stored extracted text.
- Compare the extracted value with an independently parsed source value.
- Require the quote to belong to the claimed field label.
- Keep contradiction distinct from missing or unverifiable evidence.
- Do not treat verification as approval.

## Limitations

- Only documented labeled synthetic layouts are in scope.
- This is not a universal hallucination detector.
- No live Gemini verification was run.
- No cross-document invoice-to-contract business check was run.
- No financial approval or payment action exists.
