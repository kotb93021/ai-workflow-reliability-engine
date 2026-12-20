"""Content hashing for document identity.

Identity is the SHA-256 of the original document bytes. Filename is accepted
only so callers have a single identity function; it is not part of the hash.
"""

from __future__ import annotations

import hashlib


def document_identity_hash(*, data: bytes, filename: str) -> str:
    """Return the stable content identity for document bytes.

    ``filename`` is ignored. Identical bytes produce identical hashes
    regardless of filename.
    """

    del filename
    return hashlib.sha256(data).hexdigest()
