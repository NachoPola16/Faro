from aggregator.branding import ENV_PREFIX
from aggregator.config import Settings


def test_settings_reads_prefixed_env(monkeypatch):
    monkeypatch.setenv(ENV_PREFIX + "NTFY_ACTIVE_HOURS", "12")
    monkeypatch.setenv(ENV_PREFIX + "NTFY_TOPICS", "a,b")
    s = Settings()
    assert s.ntfy_active_hours == 12
    assert s.ntfy_topics == ["a", "b"]


def test_defaults(monkeypatch):
    for var in (ENV_PREFIX + "NTFY_ACTIVE_HOURS", ENV_PREFIX + "NTFY_TOPICS", ENV_PREFIX + "UNAVAILABLE_AFTER_SECONDS"):
        monkeypatch.delenv(var, raising=False)
    s = Settings()
    assert s.ntfy_active_hours == 6
    assert s.unavailable_after_seconds == 300
    assert s.stale_after_failures == 3
    assert s.poll_seconds == 20
    assert s.ntfy_topics == []


def test_topics_ignore_blanks_and_spaces(monkeypatch):
    monkeypatch.setenv(ENV_PREFIX + "NTFY_TOPICS", " a , ,b ")
    assert Settings().ntfy_topics == ["a", "b"]


# ---- audit: URLs must be http(s) ----

import pytest  # noqa: E402
from pydantic import ValidationError  # noqa: E402


@pytest.mark.parametrize("field", ["pingpoint_url", "ntfy_url"])
@pytest.mark.parametrize("value", ["file:///etc/passwd", "ftp://host", "host:8000", "javascript:alert(1)"])
def test_urls_must_be_http_or_https(field, value):
    with pytest.raises(ValidationError):
        Settings(**{field: value})


@pytest.mark.parametrize("value", ["", "http://pp.test", "https://pp.test:8443/"])
def test_valid_urls_are_accepted(value):
    assert Settings(pingpoint_url=value, ntfy_url=value).pingpoint_url == value
