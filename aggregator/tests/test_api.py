import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from aggregator.api import create_app, sse_stream
from aggregator.auth import TokenStore
from aggregator.events import EventBus
from aggregator.models import State

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


class StubStore:
    def current(self):
        return State(generated_at=NOW, overall="amber")

    def stalled(self):
        return False


@pytest.fixture
def setup(tmp_path):
    tokens = TokenStore(tmp_path / "t.json")
    token = tokens.add("pc")
    tokens.load()
    return tokens, token, EventBus()


def client_for(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://aggregator.test")


async def test_state_requires_token(setup):
    tokens, token, bus = setup
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        assert (await c.get("/api/v1/state")).status_code == 401
        assert (await c.get("/api/v1/state", headers={"Authorization": "Bearer bad"})).status_code == 401
        assert (await c.get("/api/v1/state", headers={"Authorization": f"Basic {token}"})).status_code == 401


async def test_state_returns_schema_version_1_and_overall(setup):
    tokens, token, bus = setup
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        r = await c.get("/api/v1/state", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["schema_version"] == 1 and body["overall"] == "amber"
    assert r.headers["cache-control"] == "no-store"


async def test_healthz_open(setup):
    tokens, _, bus = setup
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        assert (await c.get("/healthz")).status_code == 200


async def test_events_requires_token(setup):
    tokens, _, bus = setup
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        assert (await c.get("/api/v1/events")).status_code == 401


async def test_events_streams_published_event_as_sse(setup):
    tokens, token, bus = setup
    bus.publish("alert_new", {"alert": {"id": "a1"}})
    bus.publish("overall_changed", {"from": "green", "to": "red"})
    app = create_app(StubStore(), tokens, bus, sse_max_events=2)
    async with client_for(app) as c:
        r = await c.get("/api/v1/events", headers={"Authorization": f"Bearer {token}", "Last-Event-ID": "0"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert 'id: 1\nevent: alert_new\ndata: {"alert": {"id": "a1"}}\n\n' in r.text
    assert "id: 2\nevent: overall_changed\n" in r.text


async def test_events_resumes_from_last_event_id(setup):
    tokens, token, bus = setup
    for i in range(3):
        bus.publish("alert_new", {"i": i})
    app = create_app(StubStore(), tokens, bus, sse_max_events=1)
    async with client_for(app) as c:
        r = await c.get("/api/v1/events", headers={"Authorization": f"Bearer {token}", "Last-Event-ID": "2"})
    assert "id: 3\n" in r.text and "id: 2\n" not in r.text


async def test_sse_stream_sends_heartbeat_when_idle():
    bus = EventBus()
    agen = sse_stream(bus, last_id=0, heartbeat=0.05)
    assert await asyncio.wait_for(agen.__anext__(), 1) == ": ping\n\n"
    await agen.aclose()


async def test_no_cors_headers(setup):
    tokens, token, bus = setup
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        r = await c.get(
            "/api/v1/state", headers={"Authorization": f"Bearer {token}", "Origin": "http://evil.test"}
        )
    assert "access-control-allow-origin" not in r.headers


async def test_docs_are_disabled(setup):
    tokens, _, bus = setup
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        assert (await c.get("/docs")).status_code == 404
        assert (await c.get("/openapi.json")).status_code == 404


# ---- final review: findings 2 and 4 ----

async def test_sse_stream_ends_when_token_is_no_longer_valid():
    bus = EventBus()
    items = [x async for x in sse_stream(bus, 0, 0.05, keep_open=lambda: False)]
    assert items == []


async def test_healthz_is_503_when_poller_stalled(setup):
    tokens, _, bus = setup

    class Stalled(StubStore):
        def stalled(self):
            return True

    async with client_for(create_app(Stalled(), tokens, bus)) as c:
        r = await c.get("/healthz")
    assert r.status_code == 503 and r.json()["ok"] is False


# ---- minor 11: SSE stream cap per client ----

from aggregator.api import StreamLimiter  # noqa: E402


def test_stream_limiter_counts_and_releases():
    limiter = StreamLimiter(2)
    assert limiter.acquire("pc") and limiter.acquire("pc")
    assert limiter.acquire("pc") is False
    assert limiter.acquire("tablet") is True
    limiter.release("pc")
    assert limiter.acquire("pc") is True


async def test_stream_limit_returns_429(setup):
    tokens, token, bus = setup
    app = create_app(StubStore(), tokens, bus, max_streams_per_client=0)
    async with client_for(app) as c:
        r = await c.get("/api/v1/events", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 429
