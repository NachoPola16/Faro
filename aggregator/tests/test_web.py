import httpx
import pytest

from aggregator.api import create_app
from aggregator.auth import TokenStore
from aggregator.config import Settings
from aggregator.events import EventBus
from aggregator.models import State
from datetime import datetime, timezone

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


class StubStore:
    def current(self):
        return State(generated_at=NOW, overall="green")

    def stalled(self):
        return False


@pytest.fixture
def parts(tmp_path):
    tokens = TokenStore(tmp_path / "t.json")
    token = tokens.add("pc")
    tokens.load()
    return tokens, token, EventBus()


def client_for(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://aggregator.test")


async def test_panel_is_served_without_token_with_strict_headers(parts):
    tokens, _, bus = parts
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        r = await c.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "'unsafe-inline'" not in csp and "script-src 'self'" in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "<script" in r.text and "app.js" in r.text
    assert "<script>" not in r.text  # no inline script


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("/static/app.js", "javascript"),
        ("/static/style.css", "text/css"),
        ("/static/sw.js", "javascript"),
        ("/manifest.webmanifest", "manifest+json"),
        ("/static/icon-192.png", "image/png"),
        ("/static/icon-512.png", "image/png"),
        ("/favicon.ico", "image/x-icon"),
    ],
)
async def test_static_assets_are_served(parts, path, content_type):
    tokens, _, bus = parts
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        r = await c.get(path)
    assert r.status_code == 200
    assert content_type in r.headers["content-type"]


async def test_service_worker_is_at_the_root_scope(parts):
    tokens, _, bus = parts
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        r = await c.get("/sw.js")
    assert r.status_code == 200
    assert "fetch" in r.text


async def test_service_worker_never_caches_the_api(parts):
    tokens, _, bus = parts
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        text = (await c.get("/sw.js")).text
    assert "/api/" in text and "return;" in text  # explicit bypass for API requests


async def test_api_still_requires_token_with_panel_on(parts):
    tokens, _, bus = parts
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        assert (await c.get("/api/v1/state")).status_code == 401
        assert (await c.get("/api/v1/links")).status_code == 401


async def test_panel_can_be_disabled(parts):
    tokens, _, bus = parts
    async with client_for(create_app(StubStore(), tokens, bus, web_enabled=False)) as c:
        assert (await c.get("/")).status_code == 404
        assert (await c.get("/static/app.js")).status_code == 404
        assert (await c.get("/healthz")).status_code == 200


async def test_unknown_static_file_and_path_traversal_are_404(parts):
    tokens, _, bus = parts
    async with client_for(create_app(StubStore(), tokens, bus)) as c:
        assert (await c.get("/static/nope.js")).status_code == 404
        assert (await c.get("/static/../api.py")).status_code == 404
        assert (await c.get("/static/%2e%2e/api.py")).status_code == 404


async def test_links_are_returned_with_token(parts):
    tokens, token, bus = parts
    links = [("NOC", "https://noc.example"), ("Kuma", "http://kuma.example:3001")]
    async with client_for(create_app(StubStore(), tokens, bus, web_links=links)) as c:
        r = await c.get("/api/v1/links", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json() == {"links": [{"name": "NOC", "url": "https://noc.example"}, {"name": "Kuma", "url": "http://kuma.example:3001"}]}
    assert r.headers["cache-control"] == "no-store"


def test_settings_parse_links_and_reject_non_http(monkeypatch):
    from aggregator.branding import ENV_PREFIX

    monkeypatch.setenv(f"{ENV_PREFIX}WEB_LINKS", "NOC=https://noc.example, Kuma=http://k.example/a?b=1")
    assert Settings().web_links == [("NOC", "https://noc.example"), ("Kuma", "http://k.example/a?b=1")]
    monkeypatch.setenv(f"{ENV_PREFIX}WEB_LINKS", "Bad=javascript:alert(1)")
    with pytest.raises(ValueError):
        Settings()


def test_settings_web_defaults(monkeypatch):
    from aggregator.branding import ENV_PREFIX

    monkeypatch.delenv(f"{ENV_PREFIX}WEB_LINKS", raising=False)
    s = Settings()
    assert s.web_enabled is True and s.web_links == []
