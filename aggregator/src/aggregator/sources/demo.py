"""Synthetic source for trying the panel and the bar integration without a lab: cycles green, amber, red.

Every name here is invented. It is switched on with `<PREFIX>DEMO=1` and replaces the real sources."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import httpx

from ..config import Settings
from ..models import Alert, DownItem, SourceSnapshot, SourceStatus

log = logging.getLogger("aggregator.demo")

PHASES = ("green", "amber", "red")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DemoSource:
    name = "demo"
    key = True

    def __init__(
        self,
        phase_seconds: float = 10,
        clock: Callable[[], datetime] = _utcnow,
        start: datetime | None = None,
    ) -> None:
        self._phase_seconds = max(1.0, phase_seconds)
        self._clock = clock
        self._start = start or clock()

    def phase(self, now: datetime) -> str:
        elapsed = max(0.0, (now - self._start).total_seconds())
        return PHASES[int(elapsed // self._phase_seconds) % len(PHASES)]

    async def fetch(self, client: httpx.AsyncClient) -> SourceSnapshot:
        now = self._clock()
        phase = self.phase(now)
        alerts: list[Alert] = []
        down: list[DownItem] = []
        if phase in ("amber", "red"):
            alerts.append(
                Alert(id="demo:disk", source=self.name, title="Disk 91% full on storage-1", severity="warning", ts=now - timedelta(minutes=12))
            )
        if phase == "red":
            down.append(DownItem(name="media-server", source=self.name, since=now - timedelta(minutes=3)))
            alerts.append(
                Alert(id="demo:uplink", source=self.name, title="Uplink lost on gateway-1", severity="critical", ts=now - timedelta(minutes=3))
            )
        status = SourceStatus(name=self.name, key=self.key, freshness="current", updated_at=now)
        return SourceSnapshot(status=status, alerts=alerts, down=down, engine_ok=True)


def build_sources(settings: Settings) -> list:
    """The real sources, or only the demo one when demo mode is on."""
    if settings.demo:
        if settings.pingpoint_url or settings.ntfy_url:
            raise RuntimeError(
                "demo mode is on but real sources are configured: remove the demo setting "
                "(it would show invented data instead of the real state)"
            )
        log.warning("DEMO MODE: the state shown is invented and says nothing about the real systems")
        return [DemoSource(settings.demo_phase_seconds)]
    from .ntfy import NtfySource
    from .pingpoint import PingPointSource

    return [PingPointSource(settings), NtfySource(settings)]
