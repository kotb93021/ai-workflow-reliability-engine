"""Local launcher: ``python -m awre.api``.

Binds to 127.0.0.1 by default. This API has no authentication, so a non-loopback host is refused
unless the operator passes an explicit acknowledgement flag.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
ACK_FLAG = "--i-understand-this-api-is-unauthenticated"


def parse_bind(argv: Sequence[str]) -> tuple[str, int]:
    parser = argparse.ArgumentParser(
        prog="python -m awre.api",
        description="AWRE local demo API (no authentication).",
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(ACK_FLAG, dest="acknowledged", action="store_true")
    args = parser.parse_args(list(argv))
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.host not in LOOPBACK_HOSTS and not args.acknowledged:
        parser.error(
            f"refusing to bind {args.host!r}: this API has no authentication and is for local use. "
            f"Pass {ACK_FLAG} to override."
        )
    return args.host, args.port


def main(argv: Sequence[str] | None = None) -> int:
    host, port = parse_bind(sys.argv[1:] if argv is None else argv)
    import uvicorn

    from awre.api.app import create_app

    uvicorn.run(create_app(), host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
