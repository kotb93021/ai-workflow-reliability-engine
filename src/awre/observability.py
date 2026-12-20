"""Minimal structured operational logging (REQ-076).

Log records carry stable operational fields only. They never include raw document
text, credentials, private paths, or unrestricted provider responses. Logging does
not rewrite stored workflow evidence and is not a metrics source.
"""

from __future__ import annotations

import logging

from awre.workflows.models import WorkflowResult
from awre.workflows.provenance import NOT_RECORDED

LOGGER = logging.getLogger("awre.workflow")


def log_workflow_result(result: WorkflowResult) -> None:
    """Record one completed workflow decision without document contents."""

    contract_mode = result.contract_provenance.execution_mode
    invoice_mode = result.invoice_provenance.execution_mode
    if contract_mode == invoice_mode:
        provider_mode = contract_mode
    elif NOT_RECORDED in {contract_mode, invoice_mode}:
        provider_mode = invoice_mode if contract_mode == NOT_RECORDED else contract_mode
    else:
        provider_mode = "MIXED"
    LOGGER.info(
        "workflow_execution_id=%s component=workflow outcome=%s reason_code=%s "
        "duration_ms=%s retry_eligible=%s provider_mode=%s",
        result.workflow_execution_id,
        result.routing_outcome.value,
        result.reason_codes[0],
        result.duration_ms,
        result.retry_eligible,
        provider_mode,
    )
