from datetime import datetime, timedelta, timezone

import httpx
import pytest

from aggregator.config import Settings
from aggregator.sources.base import SourceError
from aggregator.sources.ntfy import NtfySource, map_messages

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
PATTERN = Settings().ntfy_resolved_pattern


def msg(id, minutes_ago=0, priority=3, title="", message="x", tags=(), event="message", topic="topic-a"):
    return {
        "id": id,
        "time": int((NOW - timedelta(minutes=minutes_ago)).timestamp()),
        "event": event,
        "topic": topic,
        "priority": priority,
        "title": title,
        "message": message,
        "tags": list(tags),
    }


def run(lines, active_hours=6):
    return map_messages(lines, NOW, active_hours, PATTERN)


@pytest.mark.parametrize(
    "priority,severity", [(5, "critical"), (4, "critical"), (3, "warning"), (2, "info"), (1, "info")]
)
def test_priority_to_severity(priority, severity):
    assert run([msg("a", priority=priority, title="t")])[0].severity == severity


def test_missing_priority_defaults_to_warning():
    line = msg("a", title="t")
    del line["priority"]
    assert run([line])[0].severity == "warning"


def test_message_older_than_active_hours_is_resolved_state():
    old = run([msg("a", minutes_ago=7 * 60, priority=5, title="t")], active_hours=6)
    assert old[0].state == "resolved"
    fresh = run([msg("b", minutes_ago=5 * 60, priority=5, title="t")], active_hours=6)
    assert fresh[0].state == "firing"


def test_topic_hours_expire_a_noisy_topic_sooner():
    """A topic that never sends "resolved" (e.g. a SIEM) can expire faster than the default."""
    lines = [
        msg("soc", minutes_ago=3 * 60, priority=5, title="rule fired", topic="soc"),
        msg("kuma", minutes_ago=3 * 60, priority=5, title="Monitor web is DOWN", topic="kuma"),
    ]
    alerts = map_messages(lines, NOW, 6, PATTERN, topic_hours={"soc": 2})
    assert {a.id: a.state for a in alerts} == {"ntfy:soc": "resolved", "ntfy:kuma": "firing"}


async def test_source_expires_by_topic_even_while_ntfy_is_down():
    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json

        lines = [msg("soc", minutes_ago=30, priority=5, title="rule fired", topic="soc"),
                 msg("kuma", minutes_ago=30, priority=5, title="web DOWN", topic="kuma")]
        return httpx.Response(200, content="\n".join(_json.dumps(m) for m in lines).encode())

    settings = Settings(ntfy_url="http://ntfy.example", ntfy_topics=["soc", "kuma"], ntfy_topic_hours={"soc": 2})
    source = NtfySource(settings, clock=lambda: NOW)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        snap = await source.fetch(client)
    assert all(a.state == "firing" for a in snap.alerts)
    later = source.expire(snap, NOW + timedelta(hours=3))
    assert {a.id: a.state for a in later.alerts} == {"ntfy:soc": "resolved", "ntfy:kuma": "firing"}


def test_topic_hours_setting_parses_and_validates(monkeypatch):
    from aggregator.branding import ENV_PREFIX

    monkeypatch.setenv(f"{ENV_PREFIX}NTFY_TOPIC_HOURS", "soc-alertas=2, truenas=12")
    assert Settings().ntfy_topic_hours == {"soc-alertas": 2, "truenas": 12}
    for bad in ("soc-alertas", "soc-alertas=0", "soc-alertas=x", "=3"):
        monkeypatch.setenv(f"{ENV_PREFIX}NTFY_TOPIC_HOURS", bad)
        with pytest.raises(ValueError):
            Settings()


def test_resolution_message_resolves_matching_alert():
    alerts = run(
        [
            msg("a", minutes_ago=60, priority=4, title="Monitor web is DOWN"),
            msg("b", minutes_ago=30, priority=3, title="Monitor web is UP"),
        ]
    )
    assert [(a.id, a.state) for a in alerts] == [("ntfy:a", "resolved")]


def test_resolution_does_not_touch_other_titles():
    alerts = run(
        [
            msg("a", minutes_ago=60, priority=4, title="Monitor web is DOWN"),
            msg("b", minutes_ago=30, title="Monitor db is UP"),
        ]
    )
    assert [(a.id, a.state) for a in alerts] == [("ntfy:a", "firing")]


def test_alert_after_resolution_stays_firing():
    alerts = run(
        [
            msg("a", minutes_ago=60, priority=4, title="Monitor web is DOWN"),
            msg("b", minutes_ago=50, title="Monitor web is UP"),
            msg("c", minutes_ago=10, priority=4, title="Monitor web is DOWN"),
        ]
    )
    assert {a.id: a.state for a in alerts} == {"ntfy:a": "resolved", "ntfy:c": "firing"}


def test_resolution_by_tag():
    alerts = run(
        [
            msg("a", minutes_ago=60, priority=4, title="Backup job"),
            msg("b", minutes_ago=30, title="Backup job", tags=["white_check_mark"]),
        ]
    )
    assert [(a.id, a.state) for a in alerts] == [("ntfy:a", "resolved")]


def test_default_pattern_does_not_resolve_on_plain_up():
    alerts = run(
        [
            msg("a", minutes_ago=60, priority=4, title="Disk usage"),
            msg("b", minutes_ago=30, priority=3, title="Disk usage up 90%"),
        ]
    )
    assert {a.id: a.state for a in alerts} == {"ntfy:a": "firing", "ntfy:b": "firing"}


def test_empty_message_ignored():
    assert run([msg("a", title="", message=""), msg("b", title="  ", message=" ")]) == []


def test_future_timestamp_clamped_to_now():
    line = msg("a", title="t")
    line["time"] = int((NOW + timedelta(hours=1)).timestamp())
    assert run([line])[0].ts == NOW


def test_keepalive_and_open_events_ignored():
    assert run([msg("a", title="t", event="keepalive"), msg("b", title="t", event="open")]) == []


def test_alert_id_is_stable():
    first = run([msg("abc", title="t")])[0]
    second = run([msg("abc", title="t")])[0]
    assert first.id == second.id == "ntfy:abc"


def test_title_falls_back_to_message():
    assert run([msg("a", title="", message="something happened")])[0].title == "something happened"


# ---- fetch ----

def make_source(**kw):
    return NtfySource(
        Settings(ntfy_url="http://ntfy.test", ntfy_token="tk", ntfy_topics=["topic-a", "topic-b"], **kw)
    )


def jsonl(lines):
    import json

    return "\n".join(json.dumps(x) for x in lines).encode()


async def test_fetch_builds_request_and_maps(monkeypatch):
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, content=jsonl([msg("a", title="t", priority=4)]))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        snap = await make_source().fetch(client)
    assert seen["path"] == "/topic-a,topic-b/json"
    assert seen["params"]["poll"] == "1" and seen["params"]["since"] == "6h"
    assert seen["auth"] == "Bearer tk"
    assert snap.status.name == "ntfy" and snap.status.key is False
    assert [a.severity for a in snap.alerts] == ["critical"]


async def test_fetch_caps_messages_at_200():
    lines = [msg(f"m{i}", minutes_ago=i % 300, title=f"t{i}") for i in range(300)]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=jsonl(lines)))
    ) as client:
        snap = await make_source().fetch(client)
    assert len(snap.alerts) == 200


async def test_fetch_malformed_line_raises_sourceerror():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b'{"id": "a"}\nnot json'))
    ) as client:
        with pytest.raises(SourceError):
            await make_source().fetch(client)


async def test_fetch_http_error_raises_sourceerror():
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403))) as client:
        with pytest.raises(SourceError):
            await make_source().fetch(client)


async def test_fetch_over_2MB_is_rejected():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 2_000_001))
    ) as client:
        with pytest.raises(SourceError):
            await make_source().fetch(client)


async def test_fetch_without_topics_raises_sourceerror():
    source = NtfySource(Settings(ntfy_url="http://ntfy.test", ntfy_topics=[]))
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))) as client:
        with pytest.raises(SourceError):
            await source.fetch(client)


# ---- minor 7 and 9: odd messages and stricter resolution ----

def test_null_priority_defaults_to_warning():
    line = msg("a", title="t")
    line["priority"] = None
    assert run([line])[0].severity == "warning"


def test_non_numeric_time_skips_only_that_message():
    bad = msg("b", title="t2")
    bad["time"] = "abc"
    assert [a.id for a in run([bad, msg("a", title="t")])] == ["ntfy:a"]


def test_numeric_string_time_is_accepted():
    line = msg("a", title="t")
    line["time"] = str(line["time"])
    assert [a.id for a in run([line])] == ["ntfy:a"]


def test_mixed_time_types_do_not_break_sorting():
    s = msg("s", minutes_ago=10, title="t1")
    s["time"] = str(s["time"])
    assert {a.id for a in run([s, msg("i", minutes_ago=5, title="t2")])} == {"ntfy:s", "ntfy:i"}


def test_huge_time_is_clamped_and_hugely_negative_is_skipped():
    big = msg("big", title="t")
    big["time"] = 10**20
    neg = msg("neg", title="t")
    neg["time"] = -(10**20)
    alerts = run([big, neg])
    assert [a.id for a in alerts] == ["ntfy:big"] and alerts[0].ts == NOW


def test_tags_that_are_not_a_list_are_ignored():
    line = msg("a", title="t")
    line["tags"] = "white_check_mark"
    assert len(run([line])) == 1


def test_resolution_ignores_other_topics():
    alerts = run(
        [
            msg("a", minutes_ago=60, priority=4, title="Monitor web is DOWN", topic="topic-b"),
            msg("b", minutes_ago=30, title="Monitor web is UP", topic="topic-c"),
        ]
    )
    assert [(a.id, a.state) for a in alerts] == [("ntfy:a", "firing")]


def test_resolution_made_only_of_noise_resolves_nothing():
    alerts = run(
        [
            msg("a", minutes_ago=60, priority=5, title="CRITICAL"),
            msg("b", minutes_ago=30, title="✅"),
        ]
    )
    assert [(a.id, a.state) for a in alerts] == [("ntfy:a", "firing")]


def test_missing_id_gets_a_stable_derived_id():
    line = msg("x", title="t")
    del line["id"]
    first, second = run([line])[0].id, run([line])[0].id
    assert first == second and first.startswith("ntfy:") and len(first) == len("ntfy:") + 12
