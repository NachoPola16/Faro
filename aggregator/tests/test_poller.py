from datetime import datetime, timedelta, timezone

from aggregator.config import Settings
from aggregator.events import EventBus
from aggregator.models import Alert, DownItem, SourceSnapshot, SourceStatus
from aggregator.poller import StateStore
from aggregator.sources.base import SourceError

T0 = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class FakeSource:
    def __init__(self, name, key, results):
        self.name, self.key = name, key
        self.results = list(results)

    async def fetch(self, client):
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, Exception):
            raise result
        return result


def snap(name, key, alerts=(), down=(), freshness="current"):
    return SourceSnapshot(
        status=SourceStatus(name=name, key=key, freshness=freshness, updated_at=T0),
        alerts=list(alerts),
        down=list(down),
    )


def crit(i=1):
    return Alert(id=f"a{i}", source="ntfy", title="boom", severity="critical", ts=T0)


def make(pp, nt, clock=None, bus=None):
    clock = clock or Clock()
    bus = bus or EventBus()
    store = StateStore(
        [FakeSource("pingpoint", True, pp), FakeSource("ntfy", False, nt)],
        Settings(),
        bus,
        clock,
    )
    return store, bus, clock


def ok():
    return [snap("pingpoint", True)], [snap("ntfy", False)]


def test_initial_state_before_first_poll_is_red():
    store, _, _ = make(*ok())
    assert store.current().overall == "red"


async def test_success_updates_state_and_publishes_event():
    store, bus, _ = make([snap("pingpoint", True)], [snap("ntfy", False, alerts=[crit()])])
    await store.poll_once(None)
    assert store.current().overall == "red"
    assert [e.kind for e in bus.since(0)] == ["alert_new"]
    assert bus.since(0)[0].data["alert"]["id"] == "a1"


async def test_overall_change_publishes_overall_changed():
    store, bus, _ = make(
        [snap("pingpoint", True), snap("pingpoint", True, down=[DownItem(name="host-a", source="pingpoint")])],
        [snap("ntfy", False)],
    )
    await store.poll_once(None)
    assert store.current().overall == "green"
    await store.poll_once(None)
    assert store.current().overall == "red"
    assert [e.kind for e in bus.since(0)] == ["down_new", "overall_changed"]


async def test_three_failures_mark_source_stale():
    store, _, clock = make([snap("pingpoint", True), SourceError("x")], [snap("ntfy", False)])
    await store.poll_once(None)
    for expected in ("current", "current", "stale"):
        clock.advance(1)
        await store.poll_once(None)
        assert store.current().sources["pingpoint"].freshness == expected


async def test_300s_without_data_marks_unavailable_and_red():
    store, _, clock = make([snap("pingpoint", True), SourceError("down")], [snap("ntfy", False)])
    await store.poll_once(None)
    clock.advance(301)
    await store.poll_once(None)
    state = store.current()
    assert state.sources["pingpoint"].freshness == "unavailable"
    assert state.sources["pingpoint"].error == "down"
    assert state.overall == "red"


async def test_failure_keeps_last_good_data():
    store, _, clock = make(
        [snap("pingpoint", True, down=[DownItem(name="host-a", source="pingpoint")]), SourceError("x")],
        [snap("ntfy", False)],
    )
    await store.poll_once(None)
    clock.advance(1)
    await store.poll_once(None)
    assert [d.name for d in store.current().down] == ["host-a"]


async def test_never_succeeded_source_is_unavailable_not_green():
    store, _, _ = make([SourceError("never")], [SourceError("never")])
    await store.poll_once(None)
    state = store.current()
    assert state.overall == "red"
    assert state.sources["ntfy"].freshness == "unavailable"


async def test_one_failing_source_does_not_stop_others():
    store, _, _ = make([snap("pingpoint", True)], [SourceError("ntfy down")])
    await store.poll_once(None)
    state = store.current()
    assert state.sources["pingpoint"].freshness == "current"
    assert state.sources["ntfy"].freshness == "unavailable"
    assert state.overall == "amber"


async def test_unexpected_exception_in_a_source_is_contained():
    store, _, _ = make([snap("pingpoint", True)], [ValueError("bug")])
    await store.poll_once(None)
    assert store.current().sources["ntfy"].freshness == "unavailable"


# ---- final review: findings 1, 2 and 3 ----

import asyncio  # noqa: E402


async def test_two_consecutive_failures_before_first_success_do_not_crash():
    pp = FakeSource("pingpoint", True, [SourceError("x")])
    store = StateStore([pp, FakeSource("ntfy", False, [snap("ntfy", False)])], Settings(), EventBus(), Clock())
    await store.poll_once(None)
    await store.poll_once(None)  # before the fix: KeyError and the poll died forever
    assert store.current().sources["pingpoint"].freshness == "unavailable"
    pp.results = [snap("pingpoint", True)]
    await store.poll_once(None)
    assert store.current().sources["pingpoint"].freshness == "current"


async def test_run_survives_an_exception_in_poll_once():
    store = StateStore(
        [FakeSource("pingpoint", True, [snap("pingpoint", True)]), FakeSource("ntfy", False, [snap("ntfy", False)])],
        Settings(poll_seconds=0.01),
        EventBus(),
        Clock(),
    )
    calls = []

    async def flaky(client):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("bug")

    store.poll_once = flaky
    task = asyncio.create_task(store.run())
    for _ in range(100):
        if len(calls) >= 2:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with __import__("contextlib").suppress(asyncio.CancelledError):
        await task
    assert len(calls) >= 2


async def test_stalled_poller_degrades_state_to_red_and_flags_stalled():
    store, _, clock = make(*ok())
    await store.poll_once(None)
    assert store.current().overall == "green" and store.stalled() is False
    clock.advance(301)
    assert store.stalled() is True
    assert store.current().overall == "red"


class SlowSource:
    name, key = "ntfy", False

    async def fetch(self, client):
        await asyncio.sleep(10)


async def test_slow_source_cannot_stall_the_poll():
    store = StateStore(
        [FakeSource("pingpoint", True, [snap("pingpoint", True)]), SlowSource()],
        Settings(fetch_timeout_seconds=0.05),
        EventBus(),
        Clock(),
    )
    await asyncio.wait_for(store.poll_once(None), 2)
    state = store.current()
    assert state.sources["pingpoint"].freshness == "current"
    assert state.sources["ntfy"].freshness == "unavailable"
    assert "TimeoutError" in state.sources["ntfy"].error


# ---- minor 8 and 10 ----

import json  # noqa: E402

import httpx  # noqa: E402

from aggregator.sources.ntfy import NtfySource  # noqa: E402


async def test_ntfy_alerts_expire_even_if_ntfy_stays_down():
    clock = Clock()
    state = {"fail": False}

    def handler(request):
        if state["fail"]:
            return httpx.Response(500)
        line = {
            "id": "a", "time": int(clock.now.timestamp()) - 60, "event": "message", "topic": "t",
            "priority": 5, "title": "boom", "message": "x", "tags": [],
        }
        return httpx.Response(200, content=json.dumps(line).encode())

    settings = Settings(ntfy_url="http://n.test", ntfy_topics=["t"], ntfy_active_hours=6)
    store = StateStore(
        [FakeSource("pingpoint", True, [snap("pingpoint", True)]), NtfySource(settings, clock=clock)],
        settings,
        EventBus(),
        clock,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await store.poll_once(client)
        assert store.current().overall == "red"
        state["fail"] = True
        clock.advance(7 * 3600)
        await store.poll_once(client)
    assert store.current().alerts.counts["critical"] == 0


async def test_error_text_does_not_expose_internal_urls():
    store, _, _ = make(
        [SourceError("ConnectError: failed at http://192.0.2.10:8000/api/overview")], [snap("ntfy", False)]
    )
    await store.poll_once(None)
    error = store.current().sources["pingpoint"].error
    assert "192.0.2.10" not in error and "<url>" in error


def test_overall_since_before_first_poll_is_the_start_time():
    store, _, _ = make(*ok())
    assert store.current().overall_since == T0


async def test_overall_since_moves_only_when_the_colour_changes():
    store, _, clock = make(
        [snap("pingpoint", True), snap("pingpoint", True), snap("pingpoint", True, down=[DownItem(name="host-a", source="pingpoint")])],
        [snap("ntfy", False)],
    )
    clock.advance(10)
    await store.poll_once(None)  # first poll: red (not polled) -> green
    green_at = clock.now
    assert store.current().overall_since == green_at
    clock.advance(30)
    await store.poll_once(None)  # still green
    assert store.current().overall_since == green_at
    clock.advance(30)
    await store.poll_once(None)  # green -> red
    assert store.current().overall == "red"
    assert store.current().overall_since == clock.now


async def test_overall_since_when_the_poller_stalls_is_the_moment_it_stalled():
    store, _, clock = make(*ok())
    await store.poll_once(None)
    clock.advance(301)
    state = store.current()
    assert state.overall == "red"
    assert state.overall_since == T0 + timedelta(seconds=Settings().unavailable_after_seconds)
