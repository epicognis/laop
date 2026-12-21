"""Run the gateway: `uv run python -m laop` (settings from env / .env)."""

from __future__ import annotations

import logging
import sys

import uvicorn

from .api import create_app
from .config import get_settings


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    try:
        app = create_app(settings)
    except ValueError as e:
        print(f"laop: configuration error: {e}", file=sys.stderr)
        return 2
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        access_log=False,  # our middleware logs request IDs without query strings or bodies
        proxy_headers=False,
        server_header=False,
        timeout_graceful_shutdown=10,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
