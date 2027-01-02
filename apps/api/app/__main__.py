"""CLI entrypoint for `python -m app`."""

from __future__ import annotations

import argparse
import os
import sys

import uvicorn
from pydantic import ValidationError

from app.config import Settings, format_validation_errors


def _load_or_exit() -> Settings:
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        for line in format_validation_errors(exc):
            print(line, file=sys.stderr)
        sys.exit(2)


def main(argv: list[str] | None = None) -> int:
    """Validate configuration and optionally start the Uvicorn server."""
    parser = argparse.ArgumentParser(prog="python -m app")
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate configuration and exit without starting the server.",
    )
    args = parser.parse_args(argv)

    settings = _load_or_exit()
    if args.check_config:
        print(f"config ok ({settings.environment})")
        return 0

    is_dev = settings.environment == "development"
    # Locally, listen on loopback only so the API is not reachable from the local network.
    # Hosted environments (Railway) must listen on all interfaces and on the port they assign.
    host = "127.0.0.1" if is_dev else "0.0.0.0"
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=host,
        port=port,
        reload=is_dev,
        server_header=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
