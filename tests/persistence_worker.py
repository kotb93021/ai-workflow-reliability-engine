"""Worker process for the restart and crash tests (PER-033).

Run as ``python -m tests.persistence_worker DB KEY [--invoice FIXTURE] [--crash-at POINT]``.

It opens the database, runs one workflow submission with a scripted offline provider, and prints
one JSON line describing the result. With ``--crash-at`` it terminates the whole process with
``os._exit`` (no cleanup, no rollback call, no ``finally``) the moment that fault point is reached.
This is a deliberately abrupt process death, the closest a test can get to a crash or ``kill -9``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from awre.persistence import FaultInjector
from tests.persistence_helpers import build_persistent_harness
from tests.workflow_helpers import MATCHING, SwitchableProvider

CRASH_EXIT_CODE = 86


class CrashingFaults(FaultInjector):
    def __init__(self, point: str) -> None:
        super().__init__()
        self._point = point

    def hit(self, point: str) -> None:
        if point == self._point:
            os._exit(CRASH_EXIT_CODE)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("db")
    parser.add_argument("key")
    parser.add_argument("--invoice", default=MATCHING)
    parser.add_argument("--crash-at", default=None)
    args = parser.parse_args(argv)

    provider = SwitchableProvider()
    faults = CrashingFaults(args.crash_at) if args.crash_at else FaultInjector()
    harness, stores = build_persistent_harness(
        Path(args.db), faults=faults, provider=provider
    )
    try:
        result = harness.run(key=args.key, invoice=args.invoice)
    finally:
        stores.close()
    print(
        json.dumps(
            {
                "pid": os.getpid(),
                "routing_outcome": result.routing_outcome.value,
                "idempotency_outcome": result.idempotency_outcome.value,
                "workflow_execution_id": result.workflow_execution_id,
                "original_workflow_execution_id": result.original_workflow_execution_id,
                "provider_calls": provider.call_count,
                "review_item_created": result.review_item_created,
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
