"""ntfy: latest messages of the topics as alerts. ntfy has no state: an alert counts as active for
`ntfy_active_hours` hours unless a resolution message arrives for the same topic and base title."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import httpx

from ..branding import ENV_PREFIX
from ..config import Settings
from ..models import Alert, Severity, SourceSnapshot, SourceStatus
from .base import SourceError, fetch_bytes

MAX_MESSAGES = 200
_NOISE_WORDS = re.compile(
    r"\b(up|down|resolved|resuelto|recovered|is|alert|alerta|critical|warning)\b", re.IGNORECASE
)


def _int(value: object, default: int | None = None) -> int | None:
    """Tolerant integer: an odd field in a message must not bring down the whole source."""
    if isinstance(value, bool):
        return default
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return default


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _severity(priority: int) -> Severity:
    return "critical" if priority >= 4 else "warning" if priority == 3 else "info"


def _base_title(title: str) -> str:
    """Title without status words or punctuation, to pair "X is DOWN" with "X is UP"."""
    cleaned = re.sub(r"[^\w ]+", " ", _NOISE_WORDS.sub(" ", title.lower()))
    return " ".join(cleaned.split())


def expire_alerts(
    alerts: list[Alert],
    now: datetime,
    active_hours: int,
    topic_of: dict[str, str] | None = None,
    topic_hours: dict[str, int] | None = None,
) -> list[Alert]:
    """Marks as `resolved` the alerts older than their topic's hours (`active_hours` unless the topic has its own)."""
    topic_of, topic_hours = topic_of or {}, topic_hours or {}
    out = []
    for a in alerts:
        hours = topic_hours.get(topic_of.get(a.id, ""), active_hours)
        out.append(a.model_copy(update={"state": "resolved"}) if a.ts < now - timedelta(hours=hours) else a)
    return out


def map_messages(
    lines: list[dict],
    now: datetime,
    active_hours: int,
    resolved_pattern: str,
    topic_hours: dict[str, int] | None = None,
    topics_out: dict[str, str] | None = None,
) -> list[Alert]:
    """`topics_out`, if given, is filled with alert id -> topic so a later `expire` can apply the per-topic hours."""
    pattern = re.compile(resolved_pattern)
    now_epoch = int(now.timestamp())
    prepared: list[tuple[int, datetime, dict]] = []
    for m in lines:
        if not isinstance(m, dict) or m.get("event") != "message":
            continue
        epoch = _int(m.get("time"))
        if epoch is None:
            continue
        epoch = min(epoch, now_epoch)  # a future timestamp is capped at "now"
        try:
            ts = datetime.fromtimestamp(epoch, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            continue
        prepared.append((epoch, ts, m))
    prepared.sort(key=lambda item: item[0])

    alerts: list[Alert] = []
    keys: list[tuple[str, str]] = []
    for epoch, ts, m in prepared:
        title, body = _text(m.get("title")), _text(m.get("message"))
        text = title or (body.splitlines()[0] if body else "")
        if not text:
            continue
        topic = _text(m.get("topic"))
        tags = [str(t) for t in m["tags"]] if isinstance(m.get("tags"), list) else []
        base = _base_title(text)
        if pattern.search(" ".join([title, *tags])):
            if base:  # a resolution without its own title cannot resolve anything
                for i, earlier in enumerate(alerts):
                    if keys[i] == (topic, base) and earlier.state == "firing":
                        alerts[i] = earlier.model_copy(update={"state": "resolved"})
            continue
        msg_id = _text(m.get("id")) or hashlib.sha1(f"{topic}|{epoch}|{text}".encode()).hexdigest()[:12]
        alerts.append(
            Alert(
                id=f"ntfy:{msg_id}",
                source="ntfy",
                title=text[:200],
                severity=_severity(_int(m.get("priority"), 3)),
                state="firing",
                ts=ts,
            )
        )
        keys.append((topic, base if base else f"\0{len(alerts)}"))  # without a base: nothing pairs with it
    topic_of = {a.id: keys[i][0] for i, a in enumerate(alerts)}
    if topics_out is not None:
        topics_out.update(topic_of)
    return expire_alerts(alerts, now, active_hours, topic_of, topic_hours)


class NtfySource:
    name = "ntfy"
    key = False

    def __init__(self, settings: Settings, clock: Callable[[], datetime] | None = None) -> None:
        self._s = settings
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._topic_of: dict[str, str] = {}

    def expire(self, snapshot: SourceSnapshot, now: datetime) -> SourceSnapshot:
        """Expires the alerts of the last good copy even while ntfy stays down (the poll calls it on failure)."""
        alerts = expire_alerts(
            snapshot.alerts, now, self._s.ntfy_active_hours, self._topic_of, self._s.ntfy_topic_hours
        )
        return snapshot.model_copy(update={"alerts": alerts})

    async def fetch(self, client: httpx.AsyncClient) -> SourceSnapshot:
        if not self._s.ntfy_url or not self._s.ntfy_topics:
            raise SourceError(f"{ENV_PREFIX}NTFY_URL or {ENV_PREFIX}NTFY_TOPICS not configured")
        url = f"{self._s.ntfy_url.rstrip('/')}/{','.join(self._s.ntfy_topics)}/json"
        headers = {"Authorization": f"Bearer {self._s.ntfy_token}"} if self._s.ntfy_token else {}
        longest = max([self._s.ntfy_active_hours, *self._s.ntfy_topic_hours.values()])
        status, body = await fetch_bytes(
            client, "GET", url, headers=headers, params={"poll": "1", "since": f"{longest}h"}
        )
        if status != 200:
            raise SourceError(f"ntfy: HTTP {status}")
        try:
            lines = [json.loads(line) for line in body.decode("utf-8").splitlines() if line.strip()]
        except (ValueError, UnicodeDecodeError) as exc:
            raise SourceError("ntfy: invalid JSON line") from exc
        if not all(isinstance(x, dict) for x in lines):
            raise SourceError("ntfy: JSON objects expected")
        now = self._clock()
        topics: dict[str, str] = {}
        alerts = map_messages(
            lines[-MAX_MESSAGES:], now, self._s.ntfy_active_hours, self._s.ntfy_resolved_pattern,
            self._s.ntfy_topic_hours, topics,
        )
        self._topic_of = topics
        return SourceSnapshot(
            status=SourceStatus(name=self.name, key=self.key, freshness="current", updated_at=now),
            alerts=alerts,
        )
