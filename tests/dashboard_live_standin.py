"""Labeled live stand-in used only by dashboard tests.

It reuses the offline demo catalog and marks the response as a live, non-simulated
extraction. It never calls a network provider and never reads credentials.
"""

from __future__ import annotations

from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.offline_demo import OfflineDemoProvider


class LiveStandInProvider:
    name = "dashboard-live-standin"
    mode = "live"
    model: str | None = "standin-model"

    def __init__(self) -> None:
        self._inner = OfflineDemoProvider()

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        response = self._inner.generate(request)
        return ProviderResponse(
            raw_text=response.raw_text,
            provider_name=self.name,
            model=self.model,
            mode=self.mode,
            usage=response.usage,
            mock_generated=False,
            response_model_version="standin-v1",
        )


def create_standin_app():
    from awre.api import ApiSettings, create_app

    return create_app(
        ApiSettings.from_environment(),
        provider_factory=lambda _settings: LiveStandInProvider(),
    )
