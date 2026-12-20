"""Upload validation and safe temporary storage (REQ-040, ADR-019).

Nothing a client sends is trusted: not the filename, the extension or the declared MIME type.
The document type is decided from the bytes, and the three signals must agree. Files are never
written under a client-supplied name. The sanitized original name is display metadata only;
files on disk get fixed, application-generated names inside a fresh per-request directory.
"""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from awre.api.errors import ApiError

LOGGER = logging.getLogger("awre.api")

DocumentType = Literal["txt", "pdf"]
_PDF_MAGIC = b"%PDF-"
_ALLOWED_CONTENT_TYPES: dict[str, frozenset[str]] = {
    "txt": frozenset({"text/plain", "application/octet-stream"}),
    "pdf": frozenset({"application/pdf", "application/octet-stream"}),
}
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]")
_MAX_STEM_CHARS = 64
MAX_DISPLAY_NAME_CHARS = 80


@dataclass(frozen=True)
class ValidatedUpload:
    role: Literal["contract", "invoice"]
    display_name: str
    document_type: DocumentType
    data: bytes

    @property
    def disk_name(self) -> str:
        """Application-generated file name. Contains nothing the client chose except the type."""

        return f"{self.role}.{self.document_type}"


def sanitize_display_name(raw: str | None, role: str, document_type: str) -> str:
    """A safe display name: basename only, a restricted alphabet, bounded length.

    It is never used to build a path. Path separators (both kinds), traversal segments, control
    characters, NUL bytes and every character outside ``[A-Za-z0-9._ -]`` are removed or replaced.
    """

    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable())
    stem, dot, _ext = name.rpartition(".")
    stem = _UNSAFE.sub("_", stem if dot else name).strip(" .-_")
    stem = stem[:_MAX_STEM_CHARS]
    if stem == "":
        stem = role
    return f"{stem}.{document_type}"


def _extension_of(raw: str | None) -> str:
    name = (raw or "").replace("\\", "/").split("/")[-1]
    return name.rpartition(".")[2].lower() if "." in name else ""


def validate_upload(
    role: Literal["contract", "invoice"],
    filename: str | None,
    content_type: str | None,
    data: bytes,
    max_bytes: int,
) -> ValidatedUpload:
    """Decide what an uploaded file is, from its bytes, and reject any disagreement."""

    if len(data) > max_bytes:
        raise ApiError(
            413,
            "FILE_TOO_LARGE",
            "A file is larger than the per-file limit.",
            details={"role": role, "limit_bytes": max_bytes},
        )
    if len(data) == 0:
        raise ApiError(
            422, "DOCUMENT_EMPTY", "A file is empty.", details={"role": role}
        )

    if data.startswith(_PDF_MAGIC):
        detected: DocumentType = "pdf"
    elif b"\x00" in data:
        raise ApiError(
            415,
            "UNSUPPORTED_DOCUMENT_FORMAT",
            "Only text (.txt) and text-based PDF (.pdf) documents are supported.",
            details={"role": role},
        )
    else:
        detected = "txt"

    extension = _extension_of(filename)
    if extension not in ("txt", "pdf"):
        raise ApiError(
            415,
            "UNSUPPORTED_DOCUMENT_FORMAT",
            "Only text (.txt) and text-based PDF (.pdf) documents are supported.",
            details={"role": role},
        )
    declared = (content_type or "").split(";")[0].strip().lower()
    if extension != detected or (
        declared != "" and declared not in _ALLOWED_CONTENT_TYPES[detected]
    ):
        raise ApiError(
            415,
            "DOCUMENT_TYPE_MISMATCH",
            "The file extension, the file content and the declared content type do not agree.",
            details={"role": role},
        )
    return ValidatedUpload(
        role=role,
        display_name=sanitize_display_name(filename, role, detected)[
            :MAX_DISPLAY_NAME_CHARS
        ],
        document_type=detected,
        data=data,
    )


@contextmanager
def request_workspace(
    root: Path | None, uploads: tuple[ValidatedUpload, ValidatedUpload]
) -> Iterator[dict[str, Path]]:
    """Write the uploads into a fresh private directory, yield their paths, always clean up.

    The directory is created by ``tempfile.mkdtemp`` and removed in ``finally`` on success and on
    every failure. If removal itself fails the failure is logged (without the path) and the
    request outcome is not changed; nothing is silently reported as clean.
    """

    if root is not None:
        root.mkdir(parents=True, exist_ok=True)
    workspace = Path(
        tempfile.mkdtemp(prefix="awre-upload-", dir=None if root is None else str(root))
    )
    try:
        resolved = workspace.resolve()
        paths: dict[str, Path] = {}
        for upload in uploads:
            directory = workspace / upload.role
            directory.mkdir()
            target = directory / upload.disk_name
            if not target.resolve().is_relative_to(
                resolved
            ):  # defense in depth; names are generated
                raise ApiError(
                    500, "INTERNAL_ERROR", "An unexpected internal error occurred."
                )
            target.write_bytes(upload.data)
            paths[upload.role] = target
        yield paths
    finally:
        try:
            shutil.rmtree(workspace)
        except OSError as error:
            LOGGER.error("temporary upload cleanup failed (%s)", type(error).__name__)
