import json
from pathlib import Path

import httpx
import pytest

from aggregator.config import Settings
from aggregator.sources.base import SourceError
from aggregator.sources.pingpoint import PingPointSource, has_stale, map_alerts, map_overview

FX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def make_source():
    return PingPointSource(
        Settings(pingpoint_url="http://pp.test", pingpoint_user="viewer", pingpoint_password="pw")
    )


class FakePingPoint:
    """Fake server with login and a token that can be rotated."""

    def __init__(self):
        self.login_token = "t1"
        self.valid = {"t1"}
        self.logins = 0
        self.login_status = 200
        self.overview_body = None  # bytes; defaults to the fixture
        self.raise_on_get = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/login":
            self.logins += 1
            if self.login_status != 200:
                return httpx.Response(self.login_status, json={"error": "no"})
            return httpx.Response(200, json={"token": self.login_token, "username": "viewer"})
        if self.raise_on_get:
            raise self.raise_on_get
        auth = request.headers.get("authorization", "")
        if auth.removeprefix("Bearer ") not in self.valid:
            return httpx.Response(401, json={"error": "unauthorized"})
        if request.url.path == "/api/overview":
            body = self.overview_body
            if body is None:
                body = (FX / "pingpoint_overview.json").read_bytes()
            return httpx.Response(200, content=body)
        if request.url.path == "/api/alerts":
            return httpx.Response(200, content=(FX / "pingpoint_alerts.json").read_bytes())
        return httpx.Response(404)

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def test_silenced_alerts_are_skipped():
    payload = {
        "active": [
            {"id": 1, "severity": "critical", "message": "loud", "fired_utc": 1796040000},
            {"id": 2, "severity": "critical", "message": "muted", "fired_utc": 1796040000, "silenced_until_utc": 1796050000},
        ],
        "engine": {"status": "ok"},
    }
    alerts, _ = map_alerts(payload)
    assert [a.title for a in alerts] == ["loud"]


def test_powered_off_guest_is_not_reported_as_down():
    """A VM switched off on purpose (PingPoint flags `powered_off`) must not turn the whole state red."""
    payload = {
        "devices": [
            {"name": "vm-off", "source_status": "down", "powered_off": True},
            {"name": "vm-dead", "source_status": "down", "powered_off": False},
            {"name": "vm-old-api", "source_status": "down"},
        ]
    }
    assert [d.name for d in map_overview(payload)] == ["vm-dead", "vm-old-api"]


def test_map_overview_down_and_stale():
    payload = load("pingpoint_overview.json")
    down = map_overview(payload)
    assert [d.name for d in down] == ["host-b"]
    assert down[0].source == "pingpoint"
    assert has_stale(payload) is True


def test_map_alerts_severity_and_engine():
    alerts, engine_ok = map_alerts(load("pingpoint_alerts.json"))
    assert engine_ok is True
    by_id = {a.id: a for a in alerts}
    assert by_id["pingpoint:7"].severity == "critical"
    assert by_id["pingpoint:8"].severity == "warning"
    assert by_id["pingpoint:8"].state == "firing"
    assert "svc-x" in by_id["pingpoint:7"].title
    assert by_id["pingpoint:7"].ts.year == 2026


def test_map_alerts_engine_not_ok():
    payload = load("pingpoint_alerts.json")
    payload["engine"]["status"] = "stale"
    assert map_alerts(payload)[1] is False


async def test_fetch_returns_snapshot_and_marks_stale():
    fake = FakePingPoint()
    async with fake.client() as client:
        snap = await make_source().fetch(client)
    assert snap.status.name == "pingpoint" and snap.status.key is True
    assert snap.status.freshness == "stale"  # the fixture has a stale device
    assert [d.name for d in snap.down] == ["host-b"]
    assert len(snap.alerts) == 2
    assert snap.engine_ok is True


async def test_fetch_logs_in_once_and_reuses_token():
    fake = FakePingPoint()
    source = make_source()
    async with fake.client() as client:
        await source.fetch(client)
        await source.fetch(client)
    assert fake.logins == 1


async def test_fetch_relogin_on_401():
    fake = FakePingPoint()
    source = make_source()
    async with fake.client() as client:
        await source.fetch(client)
        fake.login_token, fake.valid = "t2", {"t2"}  # the server rotates the token
        snap = await source.fetch(client)
    assert fake.logins == 2
    assert len(snap.alerts) == 2


async def test_login_failure_raises_sourceerror():
    fake = FakePingPoint()
    fake.login_status = 401
    async with fake.client() as client:
        with pytest.raises(SourceError):
            await make_source().fetch(client)


async def test_fetch_malformed_json_raises_sourceerror():
    fake = FakePingPoint()
    fake.overview_body = b"{not json"
    async with fake.client() as client:
        with pytest.raises(SourceError):
            await make_source().fetch(client)


async def test_fetch_timeout_raises_sourceerror():
    fake = FakePingPoint()
    fake.raise_on_get = httpx.ReadTimeout("slow")
    async with fake.client() as client:
        with pytest.raises(SourceError):
            await make_source().fetch(client)


async def test_response_over_2MB_is_rejected():
    fake = FakePingPoint()
    fake.overview_body = b"x" * 2_000_001
    async with fake.client() as client:
        with pytest.raises(SourceError):
            await make_source().fetch(client)


async def test_missing_url_raises_sourceerror():
    source = PingPointSource(Settings(pingpoint_url=""))
    async with FakePingPoint().client() as client:
        with pytest.raises(SourceError):
            await source.fetch(client)


# ---- final review: finding 6 (date formats) ----

@pytest.mark.parametrize(
    "value",
    [1796039060, 1796039060.5, 1796039060000, "2026-11-30T11:44:20Z", "2026-11-30T11:44:20", "2026-11-30T13:44:20+02:00"],
)
def test_alert_timestamp_formats(value):
    payload = load("pingpoint_alerts.json")
    payload["active"][0]["fired_utc"] = value
    alerts, _ = map_alerts(payload)
    ts = next(a for a in alerts if a.id == "pingpoint:7").ts
    assert ts.year == 2026 and ts.tzinfo is not None


def test_alert_garbage_timestamp_does_not_raise():
    payload = load("pingpoint_alerts.json")
    payload["active"][0]["fired_utc"] = "yesterday"
    alerts, _ = map_alerts(payload)
    assert next(a for a in alerts if a.id == "pingpoint:7").ts.tzinfo is not None
