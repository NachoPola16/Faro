"""Configuration from environment variables with the prefix defined in branding.py (no secrets in the repo)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from .branding import ENV_PREFIX


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore")

    # The aggregator's own server
    host: str = "127.0.0.1"
    port: int = 8300
    tokens_file: Path = Path("tokens.json")

    # PingPoint (read-only viewer account)
    pingpoint_url: str = ""
    pingpoint_user: str = ""
    pingpoint_password: str = ""

    # ntfy (read-only token)
    ntfy_url: str = ""
    ntfy_token: str = ""
    ntfy_topics: Annotated[list[str], NoDecode] = []
    ntfy_active_hours: int = 6
    # Topics whose messages are events with no "resolved" follow-up (a SIEM, say) can expire sooner: "topic=hours,...".
    ntfy_topic_hours: Annotated[dict[str, int], NoDecode] = {}
    # A message whose title or tags match this resolves the previous alert (e.g. Kuma's "Up").
    ntfy_resolved_pattern: str = r"(?i)(\bresolved\b|\bresuelto\b|\brecovered\b|\bis up\b|✅|white_check_mark)"

    # Kuma: postponed in v1 (comes in through ntfy)
    kuma_url: str | None = None

    # Polling and freshness
    poll_seconds: float = 20
    fetch_timeout_seconds: float = 15.0  # total deadline per source and poll (httpx's is per read)
    stale_after_failures: int = 3
    max_streams_per_client: int = 4  # simultaneous SSE streams per token
    unavailable_after_seconds: int = 300

    # Demo mode: a synthetic source cycling green/amber/red replaces the real ones (for trying it out).
    demo: bool = False
    demo_phase_seconds: float = 10

    # Web panel: served by the aggregator itself; links are "Name=https://url" pairs shown in the panel.
    web_enabled: bool = True
    web_links: Annotated[list[tuple[str, str]], NoDecode] = []

    @field_validator("ntfy_topic_hours", mode="before")
    @classmethod
    def _parse_topic_hours(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        hours: dict[str, int] = {}
        for part in value.split(","):
            if not part.strip():
                continue
            topic, sep, number = part.partition("=")
            topic, number = topic.strip(), number.strip()
            if not sep or not topic or not number.isdigit() or int(number) < 1:
                raise ValueError("topic hours must look like topic=hours with hours >= 1")
            hours[topic] = int(number)
        return hours

    @field_validator("web_links", mode="before")
    @classmethod
    def _parse_links(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        links: list[tuple[str, str]] = []
        for part in value.split(","):
            if not part.strip():
                continue
            name, sep, url = part.partition("=")
            name, url = name.strip(), url.strip()
            if not sep or not name or not url.lower().startswith(("http://", "https://")):
                raise ValueError("links must look like Name=https://host (http or https only)")
            links.append((name, url))
        return links

    @field_validator("pingpoint_url", "ntfy_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if value and not value.lower().startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value

    @field_validator("ntfy_topics", mode="before")
    @classmethod
    def _split_topics(cls, value: object) -> object:
        if isinstance(value, str):
            return [t.strip() for t in value.split(",") if t.strip()]
        return value
