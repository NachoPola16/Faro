"""Startup: python -m aggregator (configuration via environment variables)."""

from __future__ import annotations

import logging

import uvicorn

from .api import create_app
from .auth import TokenStore
from .config import Settings
from .events import EventBus
from .poller import StateStore
from .sources.ntfy import NtfySource
from .sources.pingpoint import PingPointSource


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings()
    tokens = TokenStore(settings.tokens_file)
    tokens.load()  # without tokens it does not start open: raises RuntimeError with the reason
    bus = EventBus(start_id=EventBus.boot_start_id())
    store = StateStore([PingPointSource(settings), NtfySource(settings)], settings, bus)
    app = create_app(store, tokens, bus, max_streams_per_client=settings.max_streams_per_client, run_poller=True)
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
