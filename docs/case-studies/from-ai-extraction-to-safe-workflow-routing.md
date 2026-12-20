# From AI extraction to safe workflow routing

Day 002 Task 003. All extraction results below are **simulated** by an offline scripted provider. They are not Gemini output. Everything shown was observed by running `scripts/offline_workflow_demo.py` and the test suite in this repository.

## The problem

By the end of Task 002 the repository had three independent safety components for a contract and an invoice: semantic verification (did the AI read the document correctly), business validation (does the invoice agree with the contract), and duplicate detection (have we seen this invoice before). Each returns its own outcome, and each is correct on its own. The remaining risk is in the seams:

- A caller can still get a "success" by only looking at the component that happened to pass.
- A retry can repeat side effects, or turn into a different answer.
- A provider timeout and a genuine overbilling are both "something went wrong" to a naive pipeline, but they need completely different handling: one is retried, the other goes to a person who may dispute the invoice.

The workflow layer is the thin piece that joins those outcomes into one decision. Its design question was not "how do we make this succeed" but "what is the only combination allowed to succeed, and what happens to everything else".

## Ten cases, one policy

The demo runs ten requests through the real components with one shared registry and one shared ledger. Only the provider is simulated.

| # | Case | Routing outcome | Retry eligible | Registry | Review items | Provider calls |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Valid new invoice | `READY_FOR_HUMAN_REVIEW` | no | 1 | 1 | 2 |
| 2 | Simulated AI reads the total as 9999.00 | `SOURCE_VERIFICATION_REQUIRED` | no | 1 | 2 | 2 |
| 3 | Invoice that genuinely overbills the contract | `BUSINESS_EXCEPTION` | no | 2 | 3 | 2 |
| 4 | Same file again under a new key | `DUPLICATE_BLOCKED` | no | 2 | 3 | 2 |
| 5 | Re-issued document with the same invoice identity | `DUPLICATE_BLOCKED` | no | 2 | 3 | 2 |
| 6 | Same identity, different amount | `DUPLICATE_CONFLICT` | no | 2 | 4 | 2 |
| 7 | Provider timeout on the invoice | `RETRYABLE_FAILURE` | **yes** | 2 | 4 | 2 |
| 8 | Same key, same request as step 1 | `IDEMPOTENT_REPLAY` | no | 2 | 4 | **0** |
| 9 | Step 1 key, a different invoice | `IDEMPOTENCY_CONFLICT` | no | 2 | 4 | **0** |
| 10 | Step 1 key, a different contract | `IDEMPOTENCY_CONFLICT` | no | 2 | 4 | **0** |

The columns tell the story. The registry grows twice in ten requests, even though seven of them contained a normal-looking invoice. Review items grow four times, once for each case that needs a person. The three requests that were answered from the ledger made no provider call at all.

## Three distinctions the policy keeps

**An AI mistake is not a business finding (cases 2 and 3).** Case 2 and case 3 both end with "the amount looks wrong" to a human glancing at the totals. They are routed differently on purpose. In case 2 the semantic verifier contradicted the extracted total against the source text, so the business rules are `BLOCKED`, duplicate classification is `SKIPPED`, and nothing is registered. The exception category is `UNSUPPORTED_OR_CONTRADICTED_EXTRACTION`, and a person is asked to look at the extraction. In case 3 the extraction was verified and the invoice really exceeds the contract: rule `RULE-004:AMOUNT_OVERBILLED` fails, and the category is `BUSINESS_RULE_VIOLATION`, for a person who disputes the invoice. Treating case 2 as case 3 would send a model error to a vendor.

**A duplicate is not a failure (cases 4 to 6).** A byte-identical resubmission and a re-issued document with the same identity are blocked, create no second record and no second review item: a person has already been told about this invoice. A conflicting duplicate is different. It is the same invoice identity with a different amount, which is exactly the case where blocking silently would hide a real problem, so it goes to a person with the conflicting field named, and the stored record is not overwritten. Case 6 also keeps the business finding `RULE-004:AMOUNT_OVERBILLED` in its reason codes, because a conflict classification must not erase what the business rules found.

**A retryable failure is not a rejected invoice (case 7).** A provider timeout says nothing about the invoice. The result is stored nowhere, consumes no key, and is marked `retry_eligible`. Authentication and configuration failures are deliberately not marked retryable, because repeating the call cannot fix them. The workflow does not retry by itself; it only states whether a retry is safe.

## What "replay" actually protects

Cases 8 to 10 use the key from case 1. The workflow computes a fingerprint from the two document hashes and the three policy versions, reads the ledger, and decides before any provider is contacted.

- Same key, same request: the original answer comes back with a new execution ID and a reference to the original. No provider call, no second review item, registry unchanged.
- Same key, different invoice or different contract: a conflict. The original stays authoritative and nothing is overwritten.

Case 10 matters because an idempotency check could easily cover only the invoice. A changed contract changes what a valid invoice means, so the contract hash is part of the fingerprint. In a mutation experiment the contract hash was removed from the fingerprint, and three tests failed (a conflict test, a hand-built canonical-form test and a per-component test). See `docs/verification/day-002-task-003.md`.

## Failing closed, in two layers

The routing function is a pure function over the component results with a documented precedence. Its default is `PROCESSING_FAILED`, not success: `READY_FOR_HUMAN_REVIEW` is reachable by exactly one combination (business rules passed and a new invoice), which a test confirms by enumerating every combination of business outcome, duplicate classification, missing report and unrecognized value.

Behind the function sits a second layer: the result model validates its own consistency (for example, no review item for a duplicate, no registration for a blocked case, no success without both reports). In a mutation experiment that made the router return a success for a case that needs source verification, the result model rejected the combination and the workflow returned `PROCESSING_FAILED` with `RESULT_INVARIANT_VIOLATION` rather than a success. The tests still failed on the wrong outcome, so the defect was detected, but it is worth stating what stopped it: the second layer, not the first.

## What this does not do

Be careful reading the table above as more than it is.

- It is synthetic documents, a simulated provider and in-memory stores. Nothing survives the process.
- A `READY_FOR_HUMAN_REVIEW` result is a recommendation to a person. It is not an approval, and there is no payment or approval capability.
- Provider calls are not memoized: a retry, including a retry after the invoice was already registered, calls the provider again. A replay and a key conflict do not.
- A ledger and a registry are separate stores. The recovery path for a failure between them is retry plus idempotent registration, not a transaction, and it is not exactly-once.
- After `SOURCE_VERIFICATION_REQUIRED` the key is consumed. A corrected document needs a new key; under the old key it is a conflict.
- Registering a business-exception invoice as "seen" is a demonstration policy.

## Lessons

1. The valuable test is the one that enumerates combinations. "Exactly one path reaches READY" is a stronger statement than any number of tests that individual paths do not.
2. Put the idempotency decision before the expensive, non-deterministic step. Replays and conflicts here are decided without a provider call, and a test counts calls to prove it.
3. When a layer catches a defect that another layer should have caught, record which layer did. A passing test suite hides that.
4. Say what each result means and does not mean. "Ready for human review" and "registered" both read like approval to someone skimming; the model types and the documentation both say otherwise.
