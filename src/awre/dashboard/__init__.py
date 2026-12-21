"""Local operations dashboard served by the AWRE FastAPI application (REQ-094)."""

from awre.dashboard.routes import STATIC_DIR, router

__all__ = ["STATIC_DIR", "router"]
