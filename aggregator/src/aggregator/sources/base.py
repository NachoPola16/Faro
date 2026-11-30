"""Common interface of the sources and bounded-read utilities."""

from __future__ import annotations

from typing import Protocol

import httpx

from ..models import SourceSnapshot

MAX_RESPONSE_BYTES = 2_000_000


class SourceError(Exception):
    """The source could not give us valid data (network, HTTP, JSON or size)."""


class Source(Protocol):
    name: str
    key: bool

    async def fetch(self, client: httpx.AsyncClient) -> SourceSnapshot: ...


async def fetch_bytes(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    max_bytes: int = MAX_RESPONSE_BYTES,
    **kwargs,
) -> tuple[int, bytes]:
    """Makes the request and reads the body without exceeding `max_bytes`; any network failure is a SourceError."""
    try:
        async with client.stream(method, url, **kwargs) as response:
            buf = bytearray()
            async for chunk in response.aiter_bytes():
                buf += chunk
                if len(buf) > max_bytes:
                    raise SourceError("response too large")
            return response.status_code, bytes(buf)
    except httpx.HTTPError as exc:
        raise SourceError(f"{type(exc).__name__}: {exc}") from exc
