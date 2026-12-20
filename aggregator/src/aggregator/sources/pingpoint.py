"""PingPoint NOC: down devices (`/api/overview`) and active alerts (`/api/alerts`), with a viewer account."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx

from ..branding import ENV_PREFIX
from ..config import Settings
from ..models import Alert, DownItem, Severity, SourceSnapshot, SourceStatus
from .base import SourceError, fetch_bytes


def _utc(value: object) -> datetime:
    """PingPoint date in any reasonable format (epoch s or ms, ISO); if it cannot be parsed, "now"."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            seconds = value / 1000 if value > 1e11 else value
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value.strip())
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        pass
    return datetime.now(timezone.utc)


def map_overview(payload: dict) -> list[DownItem]:
    """Devices with `source_status == "down"`, except guests PingPoint knows were powered off on purpose."""
    return [
        DownItem(name=str(d.get("name", d.get("id", "?"))), source="pingpoint")
        for d in payload.get("devices", [])
        if d.get("source_status") == "down" and not d.get("powered_off")
    ]


def has_stale(payload: dict) -> bool:
    return any(d.get("source_status") == "stale" for d in payload.get("devices", []))


def _severity(value: str | None) -> Severity:
    return "critical" if value == "critical" else "warning" if value == "warning" else "info"


def map_alerts(payload: dict) -> tuple[list[Alert], bool]:
    """Active alerts and whether the PingPoint alert engine is `ok`."""
    alerts = [
        Alert(
            id=f"pingpoint:{a['id']}",
            source="pingpoint",
            title=str(a.get("message") or a.get("rule_id") or "alert")[:200],
            severity=_severity(a.get("severity")),
            state="firing",
            ts=_utc(a.get("fired_utc") or a.get("first_triggered_utc")),
        )
        for a in payload.get("active", [])
        if not a.get("silenced_until_utc")  # silenced on purpose in PingPoint
    ]
    return alerts, payload.get("engine", {}).get("status") == "ok"


class PingPointSource:
    name = "pingpoint"
    key = True

    def __init__(self, settings: Settings) -> None:
        self._s = settings
        self._token: str | None = None

    async def fetch(self, client: httpx.AsyncClient) -> SourceSnapshot:
        overview = await self._get_json(client, "/api/overview")
        alerts_payload = await self._get_json(client, "/api/alerts?status=firing")
        alerts, engine_ok = map_alerts(alerts_payload)
        return SourceSnapshot(
            status=SourceStatus(
                name=self.name,
                key=self.key,
                freshness="stale" if has_stale(overview) else "current",
                updated_at=datetime.now(timezone.utc),
            ),
            alerts=alerts,
            down=map_overview(overview),
            engine_ok=engine_ok,
        )

    def _base(self) -> str:
        if not self._s.pingpoint_url:
            raise SourceError(f"{ENV_PREFIX}PINGPOINT_URL not configured")
        return self._s.pingpoint_url.rstrip("/")

    async def _login(self, client: httpx.AsyncClient) -> None:
        status, body = await fetch_bytes(
            client,
            "POST",
            f"{self._base()}/api/login",
            json={"username": self._s.pingpoint_user, "password": self._s.pingpoint_password},
        )
        if status != 200:
            raise SourceError(f"login to PingPoint failed: HTTP {status}")
        try:
            self._token = json.loads(body)["token"]
        except (ValueError, KeyError, TypeError) as exc:
            raise SourceError("login response without token") from exc

    async def _get_json(self, client: httpx.AsyncClient, path: str) -> dict:
        if self._token is None:
            await self._login(client)
        for attempt in (1, 2):
            status, body = await fetch_bytes(
                client,
                "GET",
                f"{self._base()}{path}",
                headers={"Authorization": f"Bearer {self._token}"},
            )
            if status == 401 and attempt == 1:
                self._token = None
                await self._login(client)
                continue
            break
        if status != 200:
            raise SourceError(f"PingPoint {path}: HTTP {status}")
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise SourceError(f"PingPoint {path}: invalid JSON") from exc
        if not isinstance(data, dict):
            raise SourceError(f"PingPoint {path}: JSON object expected")
        return data
