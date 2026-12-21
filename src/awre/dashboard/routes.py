"""Dashboard HTML route (REQ-094, REQ-095).

The page is a same-origin client of the existing API. This module does not
read persistence, call a provider, or invent business rules.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_FILE = STATIC_DIR / "index.html"

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", include_in_schema=False)
async def dashboard_index() -> FileResponse:
    return FileResponse(INDEX_FILE, media_type="text/html; charset=utf-8")


@router.get("/dashboard/", include_in_schema=False)
async def dashboard_index_slash() -> RedirectResponse:
    return RedirectResponse(url="/dashboard", status_code=307)
