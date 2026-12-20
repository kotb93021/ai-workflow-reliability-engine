"""Deterministic workflow orchestration (REQ-022 to REQ-025, ADR-015, ADR-016).

One thin entry point connects the existing components for one contract and one
invoice::

    WorkflowService(pipeline, business, deduplication, ledger).run(
        contract_path, invoice_path, idempotency_key
    )

The service owns no extraction, verification, business-rule, or duplicate logic.
It sequences the components, records what each stage actually did, asks the
centralized routing policy for the decision, and stores terminal results in the
ledger. It makes no provider call of its own, never retries automatically, and
never approves or pays.

Order of work:

1. Identify both documents (local ingestion only, no provider call) and derive the
   workflow request fingerprint from their content hashes and the policy versions.
2. Consult the ledger. A stored result with the same fingerprint is replayed, and one
   with a different fingerprint is a conflict. Both happen before any provider call.
3. Run the foundation pipeline for the contract and for the invoice.
4. Run business validation. Run duplicate classification only if the business gate
   confirmed that both documents are verified and structurally sound.
5. Route, build the review item if one is needed, and store the terminal result and
   the review item together.
"""

from __future__ import annotations

import copy
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, TypedDict

from awre.business import (
    BusinessOutcome,
    BusinessRuleResult,
    BusinessValidationReport,
    DocumentRole,
    EvidenceReference,
    InputFinding,
    RuleStatus,
)
from awre.deduplication import (
    DeduplicationReport,
    DuplicateClassification,
    IdempotencyOutcome,
    validate_idempotency_key,
)
from awre.ingestion.errors import IngestionError
from awre.ingestion.loader import ingest_document
from awre.observability import log_workflow_result
from awre.pipeline.models import FoundationOutcome, PipelineResult
from awre.schemas.document import DocumentKind
from awre.workflows.decisions import (
    DEFAULT_WORKFLOW_POLICY,
    ExceptionCategory,
    WorkflowPolicy,
    category_for_provider_failure,
)
from awre.workflows.finalization import (
    CommitOutcomeUncertainError,
    FinalizationBoundary,
    TransactionNotStartedError,
    TransactionRolledBackError,
)
from awre.workflows.ledger import LedgerEntry, LedgerError, WorkflowLedger
from awre.workflows.models import (
    DocumentRef,
    ReviewItem,
    StageResult,
    WorkflowEvent,
    WorkflowIdempotencyOutcome,
    WorkflowResult,
    derive_invoice_key,
    workflow_request_fingerprint,
)
from awre.workflows.provenance import (
    DocumentExecutionProvenance,
    provenance_from_pipeline,
)
from awre.workflows.routing import (
    DocumentFailure,
    RoutingDecision,
    RoutingInputs,
    business_outcome_of,
    classification_of,
    decide,
    make_exception,
    may_continue_to_deduplication,
)
from awre.workflows.states import (
    ADVANCING_STATUSES,
    REVIEW_ITEM_OUTCOMES,
    STATE_AFTER_STAGE,
    STORED_TERMINAL_OUTCOMES,
    RoutingOutcome,
    StageStatus,
    StateMachine,
    WorkflowStage,
    WorkflowState,
    assert_transition,
)


class _PolicyVersions(TypedDict):
    workflow_policy_version: str
    business_policy_version: str
    dedup_policy_version: str


class _DocumentRefs(TypedDict):
    contract: DocumentRef
    invoice: DocumentRef


_ROLES = (DocumentRole.CONTRACT, DocumentRole.INVOICE)
_KINDS = {
    DocumentRole.CONTRACT: DocumentKind.CONTRACT,
    DocumentRole.INVOICE: DocumentKind.INVOICE,
}
_STAGE_ORDER = (
    WorkflowStage.INGESTION,
    WorkflowStage.EXTRACTION,
    WorkflowStage.SOURCE_VERIFICATION,
    WorkflowStage.BUSINESS_VALIDATION,
    WorkflowStage.DEDUPLICATION,
    WorkflowStage.ROUTING,
)
_PER_DOCUMENT_STAGES = (
    WorkflowStage.INGESTION,
    WorkflowStage.EXTRACTION,
    WorkflowStage.SOURCE_VERIFICATION,
)
_PROVIDER_FAILURE_OUTCOMES = {
    FoundationOutcome.PROVIDER_FAILED,
    FoundationOutcome.RESPONSE_VALIDATION_FAILED,
}

_REVIEW_SUMMARIES = {
    RoutingOutcome.READY_FOR_HUMAN_REVIEW: (
        "All automated checks passed. A person must review the invoice. This is not an approval."
    ),
    RoutingOutcome.SOURCE_VERIFICATION_REQUIRED: (
        "Source verification is required before any business conclusion can be trusted. "
        "This is not an approval."
    ),
    RoutingOutcome.BUSINESS_EXCEPTION: (
        "The verified invoice violates the contract policy. It is registered as seen, not accepted. "
        "This is not an approval."
    ),
    RoutingOutcome.DUPLICATE_CONFLICT: (
        "A registered invoice shares this business identity with conflicting verified data. "
        "The original record is unchanged. This is not an approval."
    ),
}


class PipelineRunner(Protocol):
    def run(self, path: str | Path, *, kind: DocumentKind) -> PipelineResult: ...


class BusinessValidator(Protocol):
    @property
    def policy_version(self) -> str: ...

    def validate(
        self, contract_result: PipelineResult, invoice_result: PipelineResult
    ) -> BusinessValidationReport: ...


class Deduplicator(Protocol):
    @property
    def policy_version(self) -> str: ...

    def process(
        self, invoice_result: PipelineResult, idempotency_key: str
    ) -> DeduplicationReport: ...


@dataclass
class _Run:
    """Mutable record of one execution. Only observed facts are added to it."""

    execution_id: str
    key: str
    started: float
    machine: StateMachine = field(default_factory=StateMachine)
    events: list[WorkflowEvent] = field(default_factory=list)
    stages: dict[tuple[WorkflowStage, DocumentRole | None], StageResult] = field(
        default_factory=dict
    )
    refs: dict[DocumentRole, DocumentRef] = field(default_factory=dict)
    fingerprint: str | None = None
    pipeline_run_ids: dict[str, str] = field(default_factory=dict)
    extraction_execution_ids: dict[str, str] = field(default_factory=dict)
    verification_run_ids: dict[str, str] = field(default_factory=dict)
    contract_provenance: DocumentExecutionProvenance = field(
        default_factory=DocumentExecutionProvenance.not_recorded
    )
    invoice_provenance: DocumentExecutionProvenance = field(
        default_factory=DocumentExecutionProvenance.not_recorded
    )
    business_report: Any = None
    deduplication_report: Any = None

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)


class WorkflowService:
    """Run the end-to-end workflow for one contract and one invoice."""

    def __init__(
        self,
        pipeline: PipelineRunner,
        business: BusinessValidator,
        deduplication: Deduplicator,
        ledger: WorkflowLedger,
        policy: WorkflowPolicy | None = None,
        finalization: FinalizationBoundary | None = None,
    ) -> None:
        """``finalization`` is optional. Without it the registry write and the ledger commit are
        independent (ADR-016). With it, the deduplication registry and the ledger **must** be
        stores that share the boundary's transaction (ADR-018); the service cannot check that."""

        self._pipeline = pipeline
        self._business = business
        self._deduplication = deduplication
        self._ledger = ledger
        self._finalization = finalization
        self._policy = DEFAULT_WORKFLOW_POLICY if policy is None else policy

    # ------------------------------------------------------------------ public

    def run(
        self,
        contract_path: str | Path,
        invoice_path: str | Path,
        idempotency_key: str,
    ) -> WorkflowResult:
        """Process one contract and one invoice.

        Raises ``InvalidIdempotencyKeyError`` for an unacceptable key before any side
        effect. Every other problem is returned as an explicit routing outcome.
        """

        key = validate_idempotency_key(idempotency_key)
        run = _Run(execution_id=uuid.uuid4().hex, key=key, started=time.perf_counter())
        try:
            result = self._execute(run, contract_path, invoice_path)
        except (
            Exception
        ) as error:  # fail closed: an internal defect never becomes a success
            decision = self._failure_decision(
                "UNEXPECTED_COMPONENT_ERROR",
                WorkflowStage.ROUTING,
                type(error).__name__,
            )
            result, _ = self._assemble(run, decision)
        log_workflow_result(result)
        return result

    # --------------------------------------------------------------- execution

    def _execute(
        self, run: _Run, contract_path: str | Path, invoice_path: str | Path
    ) -> WorkflowResult:
        paths = {
            DocumentRole.CONTRACT: contract_path,
            DocumentRole.INVOICE: invoice_path,
        }

        # 1. Identify both documents locally. No provider is called.
        ingestion_failures = self._identify(run, paths)
        if ingestion_failures:
            return self._finish(
                run, decide(RoutingInputs(ingestion_failures=ingestion_failures))
            )

        contract_ref, invoice_ref = (
            run.refs[DocumentRole.CONTRACT],
            run.refs[DocumentRole.INVOICE],
        )
        if contract_ref.content_sha256 is None or invoice_ref.content_sha256 is None:
            return self._finish(
                run,
                self._failure_decision(
                    "DOCUMENT_IDENTITY_MISSING", WorkflowStage.INGESTION
                ),
            )
        run.fingerprint = workflow_request_fingerprint(
            contract_sha256=contract_ref.content_sha256,
            invoice_sha256=invoice_ref.content_sha256,
            business_policy_version=self._business.policy_version,
            dedup_policy_version=self._deduplication.policy_version,
            workflow_policy_version=self._policy.version,
        )

        # 2. Workflow-level idempotency, before any provider call.
        try:
            stored = self._ledger.get(run.key)
        except LedgerError:
            return self._finish(
                run, self._failure_decision("LEDGER_FAILURE", WorkflowStage.ROUTING)
            )
        if stored is not None:
            return self._replay_or_conflict(run, stored)

        # 3. Foundation pipeline for each document.
        results: dict[DocumentRole, PipelineResult] = {}
        for role in _ROLES:
            produced = self._pipeline.run(paths[role], kind=_KINDS[role])
            if not isinstance(produced, PipelineResult):
                raise TypeError("pipeline returned an unsupported result type")
            results[role] = produced
        failures = self._record_pipeline_stages(run, results)
        if failures[0] or failures[1]:
            return self._finish(
                run,
                decide(
                    RoutingInputs(
                        ingestion_failures=failures[0], provider_failures=failures[1]
                    )
                ),
            )

        # 4a. Business validation, only when both documents completed source verification.
        if run.machine.state is WorkflowState.SOURCE_VERIFICATION_COMPLETED:
            report = self._business.validate(
                results[DocumentRole.CONTRACT], results[DocumentRole.INVOICE]
            )
            run.business_report = report
            self._record_business_stage(run, report)

        # 4b and 5. Duplicate classification, routing, and the ledger commit. With a
        # finalization boundary they share one transaction; without one they do not.
        if self._finalization is None:
            return self._classify_and_route(run, results)
        return self._finalize_atomically(run, results)

    def _classify_and_route(
        self, run: _Run, results: dict[DocumentRole, PipelineResult]
    ) -> WorkflowResult:
        # 4b. Duplicate classification, only when the business gate passed both documents.
        if (
            run.machine.state is WorkflowState.BUSINESS_VALIDATION_COMPLETED
            and may_continue_to_deduplication(run.business_report)
        ):
            dedup = self._deduplication.process(
                results[DocumentRole.INVOICE], derive_invoice_key(run.key)
            )
            run.deduplication_report = dedup
            self._record_deduplication_stage(run, dedup)

        # 5. Route.
        return self._finish(
            run,
            decide(
                RoutingInputs(
                    business_report=run.business_report,
                    deduplication_report=run.deduplication_report,
                )
            ),
        )

    # ------------------------------------------------------ atomic finalization

    def _finalize_atomically(
        self, run: _Run, results: dict[DocumentRole, PipelineResult]
    ) -> WorkflowResult:
        """Run duplicate classification, routing and the ledger commit in one transaction.

        Everything slow or external (ingestion, provider calls, business validation) already
        happened. Inside the transaction the workflow key is read again, because another
        execution may have committed it after the first read, and the duplicate
        classification reads the registry in the same transaction. A result that is not
        stored rolls the whole transaction back, including any registration made in it.
        """

        boundary = self._finalization
        assert boundary is not None
        snapshot = (list(run.events), dict(run.stages), copy.copy(run.machine))
        try:
            with boundary.transaction() as tx:
                try:
                    stored = self._ledger.get(run.key)
                except LedgerError:
                    tx.rollback()
                    return self._finish(
                        run,
                        self._failure_decision("LEDGER_FAILURE", WorkflowStage.ROUTING),
                    )
                if stored is not None:
                    tx.rollback()
                    return self._replay_or_conflict(run, stored)

                result = self._classify_and_route(run, results)
                if result.routing_outcome not in STORED_TERMINAL_OUTCOMES:
                    tx.rollback()
                    if self._registered_by_run(run):
                        return self._rolled_back_result(
                            run, snapshot, result, "TRANSACTION_ROLLED_BACK"
                        )
                return result
        except TransactionNotStartedError:
            return self._rolled_back_result(
                run, snapshot, None, "TRANSACTION_NOT_STARTED"
            )
        except TransactionRolledBackError:
            return self._rolled_back_result(
                run, snapshot, None, "TRANSACTION_ROLLED_BACK"
            )
        except CommitOutcomeUncertainError:
            return self._rolled_back_result(
                run, snapshot, None, "COMMIT_OUTCOME_UNCERTAIN"
            )
        except Exception:
            self._restore(run, snapshot)
            raise

    @staticmethod
    def _registered_by_run(run: _Run) -> bool:
        report = run.deduplication_report
        return (
            isinstance(report, DeduplicationReport)
            and report.registered
            and report.idempotency_outcome is not IdempotencyOutcome.REPLAYED
        )

    @staticmethod
    def _restore(
        run: _Run,
        snapshot: tuple[
            list[WorkflowEvent],
            dict[tuple[WorkflowStage, DocumentRole | None], StageResult],
            StateMachine,
        ],
    ) -> bool:
        """Undo the in-memory effects of the rolled back transaction. True if deduplication had run."""

        events, stages, machine = snapshot
        dedup_ran = run.deduplication_report is not None
        run.events[:] = events
        run.stages.clear()
        run.stages.update(stages)
        run.machine = copy.copy(machine)
        run.deduplication_report = None
        return dedup_ran

    def _rolled_back_result(
        self,
        run: _Run,
        snapshot: tuple[
            list[WorkflowEvent],
            dict[tuple[WorkflowStage, DocumentRole | None], StageResult],
            StateMachine,
        ],
        original: WorkflowResult | None,
        code: str,
    ) -> WorkflowResult:
        """The result when the finalization transaction did not (certainly) commit.

        The evidence says what happened: the deduplication stage is ``FAILED`` with the code,
        no deduplication report is attached (its registration was rolled back or is not known
        to have committed), and nothing claims an invoice was registered.
        """

        dedup_ran = self._restore(run, snapshot)
        if (
            dedup_ran
            and run.machine.state is WorkflowState.BUSINESS_VALIDATION_COMPLETED
        ):
            self._record_stage(
                run,
                WorkflowStage.DEDUPLICATION,
                [
                    StageResult(
                        stage=WorkflowStage.DEDUPLICATION,
                        status=StageStatus.FAILED,
                        reason_codes=(code,),
                    )
                ],
            )
        if (
            original is not None
            and original.routing_outcome is not RoutingOutcome.RETRYABLE_FAILURE
        ):
            decision = RoutingDecision(
                original.routing_outcome,
                (*original.reason_codes, code),
                original.exception,
                WorkflowStage.ROUTING,
            )
        else:
            carried = tuple(
                item
                for item in (() if original is None else original.reason_codes)
                if item not in {"FAILED_AFTER_REGISTRATION", code}
            )
            decision = RoutingDecision(
                RoutingOutcome.RETRYABLE_FAILURE,
                (code, *carried),
                make_exception(
                    ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE,
                    WorkflowStage.ROUTING,
                    code,
                ),
                WorkflowStage.ROUTING,
            )
        return self._assemble(run, decision)[0]

    # ------------------------------------------------------------ identification

    def _identify(
        self, run: _Run, paths: dict[DocumentRole, str | Path]
    ) -> list[DocumentFailure]:
        entries: list[StageResult] = []
        failures: list[DocumentFailure] = []
        for role in _ROLES:
            filename = Path(paths[role]).name
            try:
                ingested = ingest_document(paths[role], kind=_KINDS[role])
            except IngestionError as error:
                run.refs[role] = DocumentRef(
                    role=role, source_filename=filename or None
                )
                code = error.code.upper()
                entries.append(
                    StageResult(
                        stage=WorkflowStage.INGESTION,
                        subject=role,
                        status=StageStatus.FAILED,
                        reason_codes=(code,),
                    )
                )
                failures.append(
                    DocumentFailure(
                        role,
                        WorkflowStage.INGESTION,
                        ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT,
                        code,
                    )
                )
                continue
            run.refs[role] = DocumentRef(
                role=role,
                document_id=ingested.metadata.document_id,
                content_sha256=ingested.metadata.content_sha256,
                source_filename=ingested.metadata.source_filename,
            )
            entries.append(
                StageResult(
                    stage=WorkflowStage.INGESTION,
                    subject=role,
                    status=StageStatus.COMPLETED,
                    reference=ingested.metadata.document_id,
                )
            )
        self._record_stage(run, WorkflowStage.INGESTION, entries)
        return failures

    # ------------------------------------------------------- stage bookkeeping

    def _record_stage(
        self, run: _Run, stage: WorkflowStage, entries: list[StageResult]
    ) -> None:
        """Store stage results, emit one event per executed entry, and advance if allowed.

        A ``SKIPPED`` entry is stored but emits no event, because the stage did not run.
        The state advances only if every entry is an advancing status and none was skipped.
        The transition is applied on the last executed entry's event.
        """

        for entry in entries:
            run.stages[(stage, entry.subject)] = entry
        executed = [
            entry for entry in entries if entry.status is not StageStatus.SKIPPED
        ]
        advance = (
            bool(executed)
            and len(executed) == len(entries)
            and all(entry.status in ADVANCING_STATUSES for entry in entries)
        )
        for index, entry in enumerate(executed):
            previous = run.machine.state
            if advance and index == len(executed) - 1:
                run.machine.transition(STATE_AFTER_STAGE[stage])
            run.events.append(
                WorkflowEvent(
                    sequence=len(run.events) + 1,
                    workflow_execution_id=run.execution_id,
                    stage=stage,
                    subject=entry.subject,
                    previous_state=previous,
                    next_state=run.machine.state,
                    outcome=entry.status.value,
                    reason_codes=entry.reason_codes,
                    related_execution_id=entry.reference,
                    elapsed_ms=run.elapsed_ms(),
                )
            )

    def _record_pipeline_stages(
        self, run: _Run, results: dict[DocumentRole, PipelineResult]
    ) -> tuple[list[DocumentFailure], list[DocumentFailure]]:
        ingestion_failures: list[DocumentFailure] = []
        provider_failures: list[DocumentFailure] = []
        extraction: list[StageResult] = []
        verification: list[StageResult] = []
        for role in _ROLES:
            result = results[role]
            evidence = result.evidence
            ref = run.refs[role]
            run.pipeline_run_ids[role.value] = evidence.pipeline_run_id
            recorded = provenance_from_pipeline(result)
            if role is DocumentRole.CONTRACT:
                run.contract_provenance = recorded
            else:
                run.invoice_provenance = recorded
            if evidence.extraction_execution_id is not None:
                run.extraction_execution_ids[role.value] = (
                    evidence.extraction_execution_id
                )
            if evidence.verification_run_id is not None:
                run.verification_run_ids[role.value] = evidence.verification_run_id

            changed = (
                evidence.content_sha256 is not None
                and evidence.content_sha256 != ref.content_sha256
            )
            if result.outcome is FoundationOutcome.INGESTION_FAILED or changed:
                code = (
                    "DOCUMENT_CHANGED_DURING_PROCESSING"
                    if changed
                    else ((evidence.error_category or "INGESTION_FAILED").upper())
                )
                ingestion_failures.append(
                    DocumentFailure(
                        role,
                        WorkflowStage.INGESTION,
                        ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT,
                        code,
                    )
                )
                # The later fact supersedes the identity check in the stage summary. The
                # earlier INGESTION event stays in the history.
                self._append_failed_ingestion(run, role, code)
                extraction.append(
                    self._skipped(WorkflowStage.EXTRACTION, role, "INGESTION_FAILED")
                )
                verification.append(
                    self._skipped(
                        WorkflowStage.SOURCE_VERIFICATION, role, "INGESTION_FAILED"
                    )
                )
                continue

            if result.outcome in _PROVIDER_FAILURE_OUTCOMES:
                provider_code = evidence.error_category
                provider_failures.append(
                    DocumentFailure(
                        role,
                        WorkflowStage.EXTRACTION,
                        category_for_provider_failure(provider_code),
                        (provider_code or "unknown_provider_failure").upper(),
                    )
                )
                extraction.append(
                    StageResult(
                        stage=WorkflowStage.EXTRACTION,
                        subject=role,
                        status=StageStatus.FAILED,
                        reason_codes=(
                            (provider_code or "unknown_provider_failure").upper(),
                        ),
                        reference=evidence.extraction_execution_id,
                    )
                )
                verification.append(
                    self._skipped(
                        WorkflowStage.SOURCE_VERIFICATION, role, "EXTRACTION_FAILED"
                    )
                )
                continue

            incomplete = result.outcome is FoundationOutcome.EXTRACTION_INCOMPLETE
            extraction.append(
                StageResult(
                    stage=WorkflowStage.EXTRACTION,
                    subject=role,
                    status=(
                        StageStatus.COMPLETED_WITH_EXCEPTION
                        if incomplete
                        else StageStatus.COMPLETED
                    ),
                    reason_codes=("EXTRACTION_INCOMPLETE",) if incomplete else (),
                    reference=evidence.extraction_execution_id,
                )
            )
            if result.verification is None:
                verification.append(
                    StageResult(
                        stage=WorkflowStage.SOURCE_VERIFICATION,
                        subject=role,
                        status=StageStatus.FAILED,
                        reason_codes=("VERIFICATION_MISSING",),
                    )
                )
                continue
            verified = (
                result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
            )
            verification.append(
                StageResult(
                    stage=WorkflowStage.SOURCE_VERIFICATION,
                    subject=role,
                    status=StageStatus.COMPLETED
                    if verified
                    else StageStatus.COMPLETED_WITH_EXCEPTION,
                    reason_codes=()
                    if verified
                    else (result.outcome.value, *result.review_reasons[:3]),
                    reference=evidence.verification_run_id,
                )
            )

        self._record_stage(run, WorkflowStage.EXTRACTION, extraction)
        self._record_stage(run, WorkflowStage.SOURCE_VERIFICATION, verification)
        return ingestion_failures, provider_failures

    def _append_failed_ingestion(
        self, run: _Run, role: DocumentRole, code: str
    ) -> None:
        run.stages[(WorkflowStage.INGESTION, role)] = StageResult(
            stage=WorkflowStage.INGESTION,
            subject=role,
            status=StageStatus.FAILED,
            reason_codes=(code,),
        )
        run.events.append(
            WorkflowEvent(
                sequence=len(run.events) + 1,
                workflow_execution_id=run.execution_id,
                stage=WorkflowStage.INGESTION,
                subject=role,
                previous_state=run.machine.state,
                next_state=run.machine.state,
                outcome=StageStatus.FAILED.value,
                reason_codes=(code,),
                elapsed_ms=run.elapsed_ms(),
            )
        )

    @staticmethod
    def _skipped(
        stage: WorkflowStage, role: DocumentRole | None, reason: str
    ) -> StageResult:
        return StageResult(
            stage=stage,
            subject=role,
            status=StageStatus.SKIPPED,
            reason_codes=(reason,),
        )

    def _record_business_stage(self, run: _Run, report: Any) -> None:
        outcome = business_outcome_of(report)
        reference = getattr(report, "validation_run_id", None)
        status: StageStatus
        codes: tuple[str, ...]
        if outcome is BusinessOutcome.BUSINESS_RULES_PASSED:
            status, codes = StageStatus.COMPLETED, ()
        elif outcome is BusinessOutcome.BUSINESS_EXCEPTION:
            status = StageStatus.COMPLETED_WITH_EXCEPTION
            codes = tuple(
                f"{item.rule_id}:{item.reason_code}"
                for item in report.rule_results
                if item.status is RuleStatus.FAIL
            )
        elif outcome in {
            BusinessOutcome.SOURCE_VERIFICATION_REQUIRED,
            BusinessOutcome.VALIDATION_FAILED,
        }:
            status = StageStatus.BLOCKED
            codes = tuple(
                dict.fromkeys(item.reason_code for item in report.input_findings)
            )
        else:
            status, codes = StageStatus.FAILED, ("UNKNOWN_BUSINESS_OUTCOME",)
        self._record_stage(
            run,
            WorkflowStage.BUSINESS_VALIDATION,
            [
                StageResult(
                    stage=WorkflowStage.BUSINESS_VALIDATION,
                    status=status,
                    reason_codes=codes,
                    reference=reference
                    if isinstance(reference, str) and reference
                    else None,
                )
            ],
        )

    def _record_deduplication_stage(self, run: _Run, report: Any) -> None:
        classification = classification_of(report)
        reference = getattr(report, "execution_id", None)
        replayed = (
            getattr(report, "idempotency_outcome", None) is IdempotencyOutcome.REPLAYED
        )
        if classification is None:
            status, codes = StageStatus.FAILED, ("UNKNOWN_DEDUPLICATION_OUTCOME",)
        else:
            codes = tuple(report.reason_codes)
            if classification is DuplicateClassification.DEDUPLICATION_FAILED:
                status = StageStatus.FAILED
            elif classification in {
                DuplicateClassification.VERIFICATION_REQUIRED,
                DuplicateClassification.IDEMPOTENCY_CONFLICT,
            }:
                status = StageStatus.BLOCKED
            elif replayed:
                status = StageStatus.REPLAYED
            elif classification is DuplicateClassification.NEW_INVOICE:
                status = StageStatus.COMPLETED
            else:
                status = StageStatus.COMPLETED_WITH_EXCEPTION
        self._record_stage(
            run,
            WorkflowStage.DEDUPLICATION,
            [
                StageResult(
                    stage=WorkflowStage.DEDUPLICATION,
                    status=status,
                    reason_codes=codes,
                    reference=reference
                    if isinstance(reference, str) and reference
                    else None,
                )
            ],
        )

    # ----------------------------------------------------------------- routing

    @staticmethod
    def _failure_decision(
        reason_code: str, stage: WorkflowStage, error_type: str | None = None
    ) -> RoutingDecision:
        exception = make_exception(
            ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE, stage, reason_code
        )
        codes = [reason_code] + ([f"ERROR_TYPE_{error_type}"] if error_type else [])
        outcome = (
            RoutingOutcome.RETRYABLE_FAILURE
            if exception.retryable
            else RoutingOutcome.PROCESSING_FAILED
        )
        return RoutingDecision(outcome, tuple(codes), exception, stage)

    def _finish(self, run: _Run, decision: RoutingDecision) -> WorkflowResult:
        """Assemble the result, store terminal results, and handle ledger races and failures."""

        result, review_item = self._assemble(run, decision)
        if result.routing_outcome not in STORED_TERMINAL_OUTCOMES:
            return result
        assert (
            run.fingerprint is not None
        )  # stored outcomes require it (checked by the model)
        entry = LedgerEntry(
            idempotency_key=run.key, request_fingerprint=run.fingerprint, result=result
        )
        try:
            committed = self._ledger.commit(entry, review_item)
        except LedgerError:
            registered = (
                isinstance(run.deduplication_report, DeduplicationReport)
                and run.deduplication_report.registered
            )
            failure = self._failure_decision("LEDGER_FAILURE", WorkflowStage.ROUTING)
            if registered:
                failure = RoutingDecision(
                    failure.outcome,
                    (*failure.reason_codes, "FAILED_AFTER_REGISTRATION"),
                    failure.exception,
                    failure.source_stage,
                )
            return self._assemble(run, failure)[0]
        if not committed.created:  # another execution with the same key won the race
            return self._replay_or_conflict(run, committed.entry)
        return result

    def _route_event(
        self,
        run: _Run,
        outcome: RoutingOutcome,
        codes: tuple[str, ...],
        related: str | None,
    ) -> WorkflowEvent:
        previous = run.machine.state
        assert_transition(previous, WorkflowState.ROUTED)
        return WorkflowEvent(
            sequence=len(run.events) + 1,
            workflow_execution_id=run.execution_id,
            stage=WorkflowStage.ROUTING,
            previous_state=previous,
            next_state=WorkflowState.ROUTED,
            outcome=outcome.value,
            reason_codes=codes,
            related_execution_id=related,
            elapsed_ms=run.elapsed_ms(),
        )

    def _stage_results(
        self,
        run: _Run,
        routing: StageResult,
        *,
        fill_with: StageStatus = StageStatus.SKIPPED,
        fill_reference: str | None = None,
    ) -> tuple[StageResult, ...]:
        """All stage results in canonical order.

        A stage that has no recorded result did not execute in this run. It is filled
        with ``SKIPPED`` (never run) or, for a replay, ``REPLAYED`` (the result belongs to
        the referenced original execution). It is never filled with a success status.
        """

        recorded = dict(run.stages)
        recorded[(WorkflowStage.ROUTING, None)] = routing
        ordered: list[StageResult] = []
        for stage in _STAGE_ORDER:
            subjects: tuple[DocumentRole | None, ...] = (
                _ROLES if stage in _PER_DOCUMENT_STAGES else (None,)
            )
            for subject in subjects:
                existing = recorded.get((stage, subject))
                if existing is None:
                    existing = StageResult(
                        stage=stage,
                        subject=subject,
                        status=fill_with,
                        reason_codes=(
                            ("ORIGINAL_EXECUTION_RESULT",)
                            if fill_with is StageStatus.REPLAYED
                            else ("NOT_EXECUTED",)
                        ),
                        reference=fill_reference,
                    )
                ordered.append(existing)
        return tuple(ordered)

    def _versions(self) -> _PolicyVersions:
        return {
            "workflow_policy_version": self._policy.version,
            "business_policy_version": self._business.policy_version,
            "dedup_policy_version": self._deduplication.policy_version,
        }

    def _document_refs(self, run: _Run) -> _DocumentRefs:
        return {
            "contract": run.refs.get(
                DocumentRole.CONTRACT, DocumentRef(role=DocumentRole.CONTRACT)
            ),
            "invoice": run.refs.get(
                DocumentRole.INVOICE, DocumentRef(role=DocumentRole.INVOICE)
            ),
        }

    def _assemble(
        self, run: _Run, decision: RoutingDecision
    ) -> tuple[WorkflowResult, ReviewItem | None]:
        """Build the result for a decision without mutating the run.

        If the model rejects the combination (an internal inconsistency), the result is a
        ``PROCESSING_FAILED`` with ``RESULT_INVARIANT_VIOLATION``. It is never a success.
        """

        try:
            return self._build(run, decision)
        except ValueError:
            fallback = self._failure_decision(
                "RESULT_INVARIANT_VIOLATION", WorkflowStage.ROUTING
            )
            fallback = RoutingDecision(
                RoutingOutcome.PROCESSING_FAILED,
                (*fallback.reason_codes, f"REJECTED_OUTCOME_{decision.outcome.value}"),
                make_exception(
                    ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE,
                    WorkflowStage.ROUTING,
                    "RESULT_INVARIANT_VIOLATION",
                ),
                WorkflowStage.ROUTING,
            )
            return self._build(run, fallback)

    def _build(
        self, run: _Run, decision: RoutingDecision
    ) -> tuple[WorkflowResult, ReviewItem | None]:
        outcome = decision.outcome
        event = self._route_event(run, outcome, decision.reason_codes, None)
        routing_status = (
            StageStatus.COMPLETED
            if outcome is RoutingOutcome.READY_FOR_HUMAN_REVIEW
            else StageStatus.COMPLETED_WITH_EXCEPTION
        )
        routing = StageResult(
            stage=WorkflowStage.ROUTING,
            status=routing_status,
            reason_codes=decision.reason_codes,
        )
        stored = outcome in STORED_TERMINAL_OUTCOMES
        business = (
            run.business_report
            if isinstance(run.business_report, BusinessValidationReport)
            else None
        )
        dedup = (
            run.deduplication_report
            if isinstance(run.deduplication_report, DeduplicationReport)
            else None
        )
        review_item: ReviewItem | None = None
        review_id: str | None = None
        if outcome in REVIEW_ITEM_OUTCOMES:
            review_id = uuid.uuid4().hex
            review_item = self._review_item(run, review_id, decision, business, dedup)
        exception = decision.exception
        result = WorkflowResult(
            workflow_execution_id=run.execution_id,
            idempotency_key=run.key,
            request_fingerprint=run.fingerprint,
            idempotency_outcome=(
                WorkflowIdempotencyOutcome.FIRST_EXECUTION
                if stored
                else WorkflowIdempotencyOutcome.KEY_CONFLICT
                if outcome is RoutingOutcome.IDEMPOTENCY_CONFLICT
                else WorkflowIdempotencyOutcome.NOT_RECORDED
            ),
            **self._versions(),
            **self._document_refs(run),
            pipeline_run_ids=dict(run.pipeline_run_ids),
            extraction_execution_ids=dict(run.extraction_execution_ids),
            verification_run_ids=dict(run.verification_run_ids),
            business_validation_run_id=None
            if business is None
            else business.validation_run_id,
            deduplication_execution_id=None if dedup is None else dedup.execution_id,
            stage_results=self._stage_results(run, routing),
            events=(*run.events, event),
            final_state=WorkflowState.ROUTED,
            routing_outcome=outcome,
            reason_codes=decision.reason_codes,
            exception=exception,
            retry_eligible=outcome is RoutingOutcome.RETRYABLE_FAILURE,
            requires_intervention=False
            if exception is None
            else exception.requires_intervention,
            duration_ms=run.elapsed_ms(),
            review_item_id=review_id,
            review_item_created=review_id is not None,
            business_report=business,
            deduplication_report=dedup,
            contract_provenance=run.contract_provenance,
            invoice_provenance=run.invoice_provenance,
        )
        return result, review_item

    # ------------------------------------------------------------- review item

    def _review_item(
        self,
        run: _Run,
        review_id: str,
        decision: RoutingDecision,
        business: BusinessValidationReport | None,
        dedup: DeduplicationReport | None,
    ) -> ReviewItem:
        evidence: dict[tuple[str, str, str], EvidenceReference] = {}
        findings: tuple[InputFinding, ...] = ()
        business_findings: tuple[BusinessRuleResult, ...] = ()
        if business is not None:
            for rule in business.rule_results:
                if rule.status is RuleStatus.FAIL:
                    for item in rule.evidence:
                        evidence[
                            (
                                item.document_role.value,
                                item.field_name,
                                item.verification_run_id,
                            )
                        ] = item
            business_findings = tuple(
                item for item in business.rule_results if item.status is RuleStatus.FAIL
            )
            findings = tuple(business.input_findings)
        duplicate = dedup is not None and dedup.classification in {
            DuplicateClassification.CONFLICTING_DUPLICATE,
            DuplicateClassification.EXACT_FILE_DUPLICATE,
            DuplicateClassification.BUSINESS_DUPLICATE,
        }
        if dedup is not None:
            for item in dedup.evidence:
                evidence[
                    (
                        item.document_role.value,
                        item.field_name,
                        item.verification_run_id,
                    )
                ] = item
            if not findings:
                findings = tuple(dedup.input_findings)
        refs = self._document_refs(run)
        return ReviewItem(
            review_item_id=review_id,
            workflow_execution_id=run.execution_id,
            routing_outcome=decision.outcome,
            reason_codes=decision.reason_codes,
            exception_category=None
            if decision.exception is None
            else decision.exception.category,
            summary=_REVIEW_SUMMARIES[decision.outcome],
            documents=(refs["contract"], refs["invoice"]),
            verification_run_ids=dict(run.verification_run_ids),
            verification_evidence=tuple(evidence.values()),
            input_findings=findings,
            business_findings=business_findings,
            duplicate_classification=None
            if not duplicate or dedup is None
            else dedup.classification,
            duplicate_conflicts=()
            if not duplicate or dedup is None
            else tuple(dedup.conflicts),
            existing_record_id=None
            if not duplicate or dedup is None
            else dedup.existing_record_id,
            existing_document_id=None
            if not duplicate or dedup is None
            else dedup.existing_document_id,
        )

    # --------------------------------------------------------- replay / conflict

    def _replay_or_conflict(self, run: _Run, stored: LedgerEntry) -> WorkflowResult:
        if stored.request_fingerprint == run.fingerprint:
            return self._replay(run, stored)
        return self._conflict(run, stored)

    def _replay(self, run: _Run, stored: LedgerEntry) -> WorkflowResult:
        original = stored.result
        codes = ("IDEMPOTENT_REPLAY", f"ORIGINAL_{original.routing_outcome.value}")
        event = self._route_event(
            run, RoutingOutcome.IDEMPOTENT_REPLAY, codes, original.workflow_execution_id
        )
        routing = StageResult(
            stage=WorkflowStage.ROUTING,
            status=StageStatus.REPLAYED,
            reason_codes=codes,
            reference=original.workflow_execution_id,
        )
        return WorkflowResult(
            workflow_execution_id=run.execution_id,
            idempotency_key=run.key,
            request_fingerprint=run.fingerprint,
            idempotency_outcome=WorkflowIdempotencyOutcome.REPLAYED,
            original_workflow_execution_id=original.workflow_execution_id,
            original_routing_outcome=original.routing_outcome,
            **self._versions(),
            **self._document_refs(run),
            pipeline_run_ids=dict(original.pipeline_run_ids),
            extraction_execution_ids=dict(original.extraction_execution_ids),
            verification_run_ids=dict(original.verification_run_ids),
            business_validation_run_id=original.business_validation_run_id,
            deduplication_execution_id=original.deduplication_execution_id,
            stage_results=self._stage_results(
                run,
                routing,
                fill_with=StageStatus.REPLAYED,
                fill_reference=original.workflow_execution_id,
            ),
            events=(*run.events, event),
            final_state=WorkflowState.ROUTED,
            routing_outcome=RoutingOutcome.IDEMPOTENT_REPLAY,
            reason_codes=codes,
            exception=None,
            retry_eligible=False,
            requires_intervention=False,
            duration_ms=run.elapsed_ms(),
            review_item_id=original.review_item_id,
            review_item_created=False,
            business_report=original.business_report,
            deduplication_report=original.deduplication_report,
            contract_provenance=original.contract_provenance,
            invoice_provenance=original.invoice_provenance,
        )

    def _conflict(self, run: _Run, stored: LedgerEntry) -> WorkflowResult:
        original = stored.result
        changed: list[str] = []
        if (
            original.contract.content_sha256
            != run.refs[DocumentRole.CONTRACT].content_sha256
        ):
            changed.append("CONTRACT_CHANGED")
        if (
            original.invoice.content_sha256
            != run.refs[DocumentRole.INVOICE].content_sha256
        ):
            changed.append("INVOICE_CHANGED")
        versions = self._versions()
        if original.business_policy_version != versions["business_policy_version"]:
            changed.append("BUSINESS_POLICY_CHANGED")
        if original.dedup_policy_version != versions["dedup_policy_version"]:
            changed.append("DEDUP_POLICY_CHANGED")
        if original.workflow_policy_version != versions["workflow_policy_version"]:
            changed.append("WORKFLOW_POLICY_CHANGED")
        codes = ("IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST", *changed)
        event = self._route_event(
            run,
            RoutingOutcome.IDEMPOTENCY_CONFLICT,
            codes,
            original.workflow_execution_id,
        )
        routing = StageResult(
            stage=WorkflowStage.ROUTING,
            status=StageStatus.COMPLETED_WITH_EXCEPTION,
            reason_codes=codes,
            reference=original.workflow_execution_id,
        )
        exception = make_exception(
            ExceptionCategory.IDEMPOTENCY_CONFLICT,
            WorkflowStage.ROUTING,
            "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",
        )
        return WorkflowResult(
            workflow_execution_id=run.execution_id,
            idempotency_key=run.key,
            request_fingerprint=run.fingerprint,
            idempotency_outcome=WorkflowIdempotencyOutcome.KEY_CONFLICT,
            original_workflow_execution_id=original.workflow_execution_id,
            original_routing_outcome=original.routing_outcome,
            **versions,
            **self._document_refs(run),
            stage_results=self._stage_results(run, routing),
            events=(*run.events, event),
            final_state=WorkflowState.ROUTED,
            routing_outcome=RoutingOutcome.IDEMPOTENCY_CONFLICT,
            reason_codes=codes,
            exception=exception,
            retry_eligible=False,
            requires_intervention=exception.requires_intervention,
            duration_ms=run.elapsed_ms(),
        )
