# ADR-012: Business validation policy

- Status: Accepted (demonstration policy)
- Date: 2026-12-20
- Task: Day 002 Task 001
- Requirements: REQ-016, REQ-017, REQ-018 (also REQ-007, REQ-009, REQ-014)

## Context

Day 001 ends with a verified foundation outcome. That outcome says that extracted fields are supported by the source documents within a documented scope. It says nothing about whether an invoice is consistent with its contract.

Two different failures can sit behind a suspicious invoice:

- The AI extracted the wrong value. This is an extraction reliability problem.
- The AI extracted the right value, and the invoice itself disagrees with the contract. This is a business exception.

If these are mixed, a model mistake is reported as a vendor problem, or a vendor problem is hidden behind a model mistake. The business layer must keep them apart.

## Decision

### 1. Business validation consumes verified output and does not repeat verification

`BusinessValidationService.validate(contract_result, invoice_result)` takes two `PipelineResult` objects produced by the existing `FoundationPipeline`. It does not parse documents, call providers, or re-implement semantic verification. The package `awre.business` imports no provider SDK, parsing, storage, dashboard, or workflow code. BUS-021 checks this by scanning imports.

### 2. A verified input gate runs first

Rules are evaluated only when both documents pass the gate. The gate trusts evidence, not status flags. For each required field it requires:

- exactly one `VERIFIED` field verification result
- located evidence whose document id and content hash match the ingested document
- an extracted value equal to the original extracted value preserved by the verifier

A foundation outcome flag that disagrees with the verification evidence is itself a finding (`STATUS_EVIDENCE_INCONSISTENT`). The gate only builds the values used by the rules from `VERIFIED` fields.

Gate findings fall into two categories:

| Category | Examples | Document outcome |
| --- | --- | --- |
| `STRUCTURAL` | wrong document type, identity inconsistent between pipeline artifacts, same document in both roles | `VALIDATION_FAILED` |
| `SOURCE_VERIFICATION` | failed ingestion or extraction, missing / contradicted / ambiguous / unverified / incomplete fields, flag and evidence disagree | `SOURCE_VERIFICATION_REQUIRED` |

Structural findings take precedence. When the gate fails, all five rules are reported as `BLOCKED` with `BLOCKED_BY_INPUT_GATE` (or `REQUIRED_INFORMATION_INCOMPLETE` for RULE-005). Original extracted values are preserved in the report.

### 3. Rules (`business-policy-v1`, rule version `v1`)

| Rule | Check | Normalization | Failure code |
| --- | --- | --- | --- |
| RULE-001 | invoice `contract_reference` equals contract `contract_id` | trim, collapse whitespace; case-sensitive | `CONTRACT_REFERENCE_MISMATCH` |
| RULE-002 | invoice vendor equals contract vendor | Unicode NFC, collapse whitespace, casefold. No punctuation stripping, no suffix stripping, no fuzzy matching | `VENDOR_MISMATCH` |
| RULE-003 | invoice currency equals contract currency | exact ISO code; no conversion | `CURRENCY_MISMATCH` |
| RULE-004 | invoice `total_amount` equals contract `total_value` | exact `Decimal` equality; no tolerance | `AMOUNT_OVERBILLED`, `AMOUNT_UNDERBILLED` |
| RULE-005 | all required fields are present and verified | none | `REQUIRED_INFORMATION_INCOMPLETE` |

Decisions inside the rules:

- Overbilling and underbilling are separate reason codes. The discrepancy is signed: invoice minus contract, so a positive value is overbilling. A one cent difference fails.
- If RULE-003 fails, RULE-004 is `BLOCKED` with `AMOUNT_NOT_COMPARABLE_CURRENCY_MISMATCH`. Comparing amounts across currencies would require conversion, which is out of scope. No conversion is ever attempted (BUS-020).
- "Near-match" vendors such as `Northwind Demo Supplies, LLC` versus `Northwind Demo Supplies LLC` fail RULE-002. Accepting them would be a fuzzy-matching policy that this ADR does not adopt.
- Money is `Decimal` everywhere. `rule_amount` raises `TypeError` for non-`Decimal` input instead of coercing.

### 4. Document outcomes

| Outcome | Meaning | `may_continue_workflow` |
| --- | --- | --- |
| `BUSINESS_RULES_PASSED` | gate passed and all rules passed | True |
| `BUSINESS_EXCEPTION` | gate passed and at least one rule failed | False (human review required) |
| `SOURCE_VERIFICATION_REQUIRED` | gate found source verification problems | False (human review required) |
| `VALIDATION_FAILED` | gate found structural problems | False (human review required) |

### 5. Passing is not approval

`BUSINESS_RULES_PASSED` means that this invoice may continue through the workflow. It is not financial approval. `BusinessValidationReport.financial_approval` and `payment_action` are typed `Literal[False]`, so a report with either value set to `True` cannot be constructed (BUS-015, BUS-023).

### 6. Every result is traceable

Each `BusinessRuleResult` records rule id, rule version, status, reason code, explanation, expected and observed values, an exact discrepancy (RULE-004 failures only), contract and invoice document ids, and evidence references (document id, content hash, page, span, quote). `PASS` and `FAIL` results without evidence are rejected by the model. A discrepancy on any other rule or status is rejected.

## Alternatives rejected

- **Trust `VERIFIED_WITHIN_SUPPORTED_SCOPE` alone.** A forged or stale flag would admit unverified data. The gate re-checks evidence per field.
- **Re-verify inside the business layer.** This duplicates ADR-009 logic and lets two verifiers drift apart.
- **Tolerance on amounts.** No requirement defines a tolerance. A silent tolerance hides overbilling.
- **Fuzzy vendor matching.** Hard to explain and easy to exploit. Near-matches are routed to review as exceptions instead.
- **Currency conversion.** Requires a rate source and policy that do not exist.
- **Evaluate rules on partially verified data.** Would let a contradicted field influence a business conclusion.

## Consequences

- An AI extraction error and a vendor discrepancy produce different outcomes (`SOURCE_VERIFICATION_REQUIRED` versus `BUSINESS_EXCEPTION`). See `docs/case-studies/ai-error-versus-business-discrepancy.md`.
- This is a demonstration policy. It has no duplicate detection, taxes, installments, partial payments, amendments, purchase-order matching, or tolerance configuration.
- The gate supports only the documented synthetic layouts that the verifier supports.
- Reports are in memory only. No persistence, review UI, or workflow routing exists.
- Any change to rule semantics requires a new policy version and a new requirement entry.
