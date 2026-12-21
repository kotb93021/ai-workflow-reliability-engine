"""Generation-attempt budget around an extraction provider (REQ-084).

The wrapper counts outbound ``generate`` attempts. It does not log credentials,
request text or raw responses. A refused attempt does not call the inner provider.
"""

from __future__ import annotations

import threading
from pathlib import Path

from awre.extraction.errors import ConfigurationError
from awre.extraction.provider import (
    ExtractionProvider,
    ProviderRequest,
    ProviderResponse,
)


class GenerationBudgetExceeded(ConfigurationError):
    """The configured generation budget is exhausted. No further attempt is made."""


class BudgetedExtractionProvider:
    """Count generation attempts and refuse work beyond a fixed budget."""

    def __init__(
        self,
        inner: ExtractionProvider,
        *,
        budget: int,
        counter_path: Path,
    ) -> None:
        if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
            raise ConfigurationError("generation budget must be a positive integer")
        self._inner = inner
        self._budget = budget
        self._counter_path = counter_path
        self._lock = threading.Lock()
        self._attempts = 0
        self.name = inner.name
        self.mode = inner.mode
        self.model = inner.model
        self._write_count(0)

    @property
    def attempts(self) -> int:
        return self._attempts

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        with self._lock:
            if self._attempts >= self._budget:
                raise GenerationBudgetExceeded(
                    "generation budget exhausted; no further provider attempt is made"
                )
            self._attempts += 1
            self._write_count(self._attempts)
        return self._inner.generate(request)

    def _write_count(self, count: int) -> None:
        self._counter_path.parent.mkdir(parents=True, exist_ok=True)
        self._counter_path.write_text(str(count), encoding="utf-8")
