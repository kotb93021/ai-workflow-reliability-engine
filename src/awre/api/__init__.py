"""FastAPI backend for AWRE (Day 003 Task 002). Only this package imports FastAPI."""

from awre.api.app import ApiStartupError, create_app
from awre.api.settings import ApiSettings

__all__ = ["ApiSettings", "ApiStartupError", "create_app"]
