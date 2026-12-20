"""Controlled fault-injection boundary (REQ-032).

The stores call ``hit(point)`` at named places inside the finalization transaction. The
default injector never raises. Tests arm a point to simulate a storage failure there.
Production code never arms anything.

Points (A to G in the Day 003 requirements):

========================== ==== ============================================================
point                      id   where
========================== ==== ============================================================
before_invoice_registration A   registry, before the invoice record is written
after_invoice_registration  B   registry, after the invoice record is written
after_dedup_result          C   registry, after the deduplication result is written
after_workflow_result       D   ledger, after the workflow result and its events are written
after_review_item           E   ledger, after the review item is written
before_commit               F   unit of work, immediately before COMMIT
after_commit                G   unit of work, after a successful COMMIT
========================== ==== ============================================================
"""

from __future__ import annotations

from collections import Counter

from awre.persistence.errors import PersistenceError

BEFORE_INVOICE_REGISTRATION = "before_invoice_registration"
AFTER_INVOICE_REGISTRATION = "after_invoice_registration"
AFTER_DEDUP_RESULT = "after_dedup_result"
AFTER_WORKFLOW_RESULT = "after_workflow_result"
AFTER_REVIEW_ITEM = "after_review_item"
BEFORE_COMMIT = "before_commit"
AFTER_COMMIT = "after_commit"

FAULT_POINTS = (
    BEFORE_INVOICE_REGISTRATION,
    AFTER_INVOICE_REGISTRATION,
    AFTER_DEDUP_RESULT,
    AFTER_WORKFLOW_RESULT,
    AFTER_REVIEW_ITEM,
    BEFORE_COMMIT,
    AFTER_COMMIT,
)

# Review decision transaction (Day 003 Task 002, REQ-045). Kept apart from the finalization
# points above, which describe the seven places in the workflow transaction.
AFTER_REVIEW_DECISION_INSERT = "after_review_decision_insert"
AFTER_REVIEW_STATE_UPDATE = "after_review_state_update"

REVIEW_FAULT_POINTS = (
    AFTER_REVIEW_DECISION_INSERT,
    AFTER_REVIEW_STATE_UPDATE,
)


class InjectedFault(PersistenceError):
    """A simulated storage failure at a named point."""


class FaultInjector:
    """Raises ``InjectedFault`` at armed points. Counts every point reached."""

    def __init__(self) -> None:
        self._armed: dict[str, int] = {}
        self.reached: Counter[str] = Counter()

    def arm(self, point: str, *, times: int = 1) -> None:
        if point not in FAULT_POINTS and point not in REVIEW_FAULT_POINTS:
            raise ValueError(f"unknown fault point: {point}")
        if times < 1:
            raise ValueError("times must be at least 1")
        self._armed[point] = times

    def disarm(self) -> None:
        self._armed.clear()

    def hit(self, point: str) -> None:
        self.reached[point] += 1
        remaining = self._armed.get(point, 0)
        if remaining > 0:
            self._armed[point] = remaining - 1
            raise InjectedFault(f"injected fault at {point}")


class NoFaults(FaultInjector):
    """The default: counts nothing, never raises."""

    def arm(self, point: str, *, times: int = 1) -> None:  # pragma: no cover - guard
        raise RuntimeError("the default injector cannot be armed; pass a FaultInjector")

    def hit(self, point: str) -> None:
        return None


NO_FAULTS = NoFaults()
