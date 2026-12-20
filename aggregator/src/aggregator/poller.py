"""Polling of the sources and state in memory. API requests only read `current()`."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import httpx

from .compute import compute_state
from .config import Settings
from .events import EventBus, diff_states
from .models import State, Freshness, SourceSnapshot, SourceStatus
from .sources.base import Source

log = logging.getLogger("aggregator.poller")


_URL = re.compile(r"https?://\S+")


def _public_error(exc: Exception) -> str:
    """Error text safe for clients: no internal URLs (the full detail goes to the log)."""
    return _URL.sub("<url>", str(exc) or type(exc).__name__)[:200]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StateStore:
    def __init__(
        self,
        sources: list[Source],
        settings: Settings,
        bus: EventBus,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._sources = sources
        self._expected = {s.name: s.key for s in sources}
        self._settings = settings
        self._bus = bus
        self._clock = clock
        self._snaps: dict[str, SourceSnapshot] = {}
        self._failures: dict[str, int] = {s.name: 0 for s in sources}
        self._last_ok: dict[str, datetime] = {}
        self._started = clock()
        self._last_poll: datetime | None = None
        self._state = compute_state({}, clock(), self._expected).model_copy(
            update={"overall_since": self._started}
        )  # before the first poll: never green
        self._polled = False

    def stalled(self) -> bool:
        """The poll loop has gone more than `unavailable_after_seconds` without completing a cycle."""
        reference = self._last_poll or self._started
        return (self._clock() - reference).total_seconds() > self._settings.unavailable_after_seconds

    def current(self) -> State:
        if self.stalled():  # never serve a frozen green if polling has stopped
            reference = self._last_poll or self._started
            stalled_at = reference + timedelta(seconds=self._settings.unavailable_after_seconds)
            since = self._state.overall_since if self._state.overall == "red" else stalled_at
            return self._state.model_copy(update={"overall": "red", "overall_since": since})
        return self._state

    async def poll_once(self, client: httpx.AsyncClient | None) -> None:
        timeout = self._settings.fetch_timeout_seconds
        results = await asyncio.gather(
            *(asyncio.wait_for(s.fetch(client), timeout) for s in self._sources), return_exceptions=True
        )
        now = self._clock()
        for source, result in zip(self._sources, results):
            if isinstance(result, asyncio.CancelledError):
                raise result
            if isinstance(result, Exception):
                self._on_failure(source, result, now)
            elif isinstance(result, BaseException):
                raise result
            else:
                self._on_success(source, result, now)
        new = compute_state(self._snaps, now, self._expected)
        unchanged = self._polled and new.overall == self._state.overall
        new = new.model_copy(update={"overall_since": self._state.overall_since if unchanged else now})
        for kind, data in diff_states(self._state if self._polled else None, new):
            self._bus.publish(kind, data)
        self._state, self._polled = new, True
        self._last_poll = now

    def _on_success(self, source: Source, snap: SourceSnapshot, now: datetime) -> None:
        self._failures[source.name] = 0
        self._last_ok[source.name] = now
        status = snap.status.model_copy(update={"updated_at": now, "error": None})
        self._snaps[source.name] = snap.model_copy(update={"status": status})

    def _on_failure(self, source: Source, exc: Exception, now: datetime) -> None:
        self._failures[source.name] += 1
        error = _public_error(exc)
        log.warning("source %s failed (%d in a row): %s", source.name, self._failures[source.name], exc)
        prev = self._snaps.get(source.name)
        if prev is None or source.name not in self._last_ok:  # never had data: nothing to show as "current"
            status = SourceStatus(name=source.name, key=source.key, freshness="unavailable", error=error)
            self._snaps[source.name] = SourceSnapshot(status=status)
            return
        if hasattr(source, "expire"):  # e.g. ntfy: expired alerts stop coloring even while the source stays down
            prev = source.expire(prev, now)
        elapsed = (now - self._last_ok[source.name]).total_seconds()
        freshness: Freshness = prev.status.freshness
        if elapsed >= self._settings.unavailable_after_seconds:
            freshness = "unavailable"
        elif self._failures[source.name] >= self._settings.stale_after_failures:
            freshness = "stale"
        status = prev.status.model_copy(update={"freshness": freshness, "error": error})
        self._snaps[source.name] = prev.model_copy(update={"status": status})

    async def run(self) -> None:
        async with httpx.AsyncClient(timeout=5.0) as client:
            while True:
                try:
                    await self.poll_once(client)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("unexpected failure in poll; retrying on the next cycle")
                await asyncio.sleep(self._settings.poll_seconds)
