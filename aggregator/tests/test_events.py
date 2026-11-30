import asyncio
from datetime import datetime, timezone

import pytest

from aggregator.events import EventBus, diff_states
from aggregator.models import Alert, AlertsView, State

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def a(i, severity="critical", state="firing"):
    return Alert(id=f"a{i}", source="ntfy", title=f"t{i}", severity=severity, state=state, ts=NOW)


def state(alerts=(), overall="green"):
    return State(generated_at=NOW, overall=overall, alerts=AlertsView(recent=list(alerts)))


def kinds(events):
    return [k for k, _ in events]


def test_new_alert_emits_alert_new_with_full_alert():
    ev = diff_states(state(), state([a(1)]))
    assert kinds(ev) == ["alert_new"]
    assert ev[0][1]["alert"]["id"] == "a1"
    assert ev[0][1]["alert"]["severity"] == "critical"


def test_same_alert_twice_emits_once():
    first = state([a(1)])
    assert diff_states(first, state([a(1)])) == []


def test_resolved_emits_alert_resolved():
    ev = diff_states(state([a(1)]), state([a(1, state="resolved")]))
    assert kinds(ev) == ["alert_resolved"]
    assert ev[0][1]["alert"]["id"] == "a1"


def test_overall_change_emits_overall_changed():
    ev = diff_states(state(overall="green"), state(overall="red"))
    assert ev == [("overall_changed", {"from": "green", "to": "red"})]


def test_no_change_emits_nothing():
    assert diff_states(state(overall="amber"), state(overall="amber")) == []


def test_first_state_without_prev_emits_alert_new_for_firing_only():
    ev = diff_states(None, state([a(1), a(2, state="resolved")]))
    assert kinds(ev) == ["alert_new"]
    assert ev[0][1]["alert"]["id"] == "a1"


def test_bus_ids_increase_and_since_returns_only_newer():
    bus = EventBus()
    e1 = bus.publish("alert_new", {"x": 1})
    e2 = bus.publish("alert_new", {"x": 2})
    assert (e1.id, e2.id) == (1, 2)
    assert [e.id for e in bus.since(1)] == [2]
    assert bus.latest_id == 2


def test_bus_ring_drops_oldest():
    bus = EventBus(maxlen=3)
    for i in range(5):
        bus.publish("alert_new", {"i": i})
    assert [e.id for e in bus.since(0)] == [3, 4, 5]


async def test_subscribe_receives_published_after_last_id():
    bus = EventBus()
    bus.publish("alert_new", {"i": 1})
    bus.publish("alert_new", {"i": 2})
    agen = bus.subscribe(last_id=1)
    first = await asyncio.wait_for(agen.__anext__(), 1)
    assert first.id == 2
    bus.publish("alert_new", {"i": 3})
    second = await asyncio.wait_for(agen.__anext__(), 1)
    assert second.id == 3
    await agen.aclose()


async def test_subscribe_yields_none_as_heartbeat_when_idle():
    bus = EventBus()
    agen = bus.subscribe(last_id=bus.latest_id, heartbeat=0.05)
    assert await asyncio.wait_for(agen.__anext__(), 1) is None
    bus.publish("alert_new", {"i": 1})
    ev = await asyncio.wait_for(agen.__anext__(), 1)
    assert ev is not None and ev.id == 1
    await agen.aclose()


async def test_subscriber_is_removed_on_close():
    bus = EventBus()
    agen = bus.subscribe(last_id=0, heartbeat=0.05)
    await agen.__anext__()
    assert bus.subscriber_count == 1
    await agen.aclose()
    assert bus.subscriber_count == 0


# ---- final review: finding 5 (new down items while the state is already red) ----

from aggregator.models import DownItem  # noqa: E402


def state_down(names, overall="red"):
    return State(
        generated_at=NOW,
        overall=overall,
        down=[DownItem(name=n, source="pingpoint") for n in names],
    )


def test_second_device_down_while_already_red_emits_down_new():
    ev = diff_states(state_down(["host-a"]), state_down(["host-a", "host-b"]))
    assert kinds(ev) == ["down_new"]
    assert ev[0][1]["item"]["name"] == "host-b"


def test_same_down_set_emits_nothing():
    assert diff_states(state_down(["host-a"]), state_down(["host-a"])) == []


def test_down_item_removed_emits_down_resolved():
    ev = diff_states(state_down(["host-a", "host-b"]), state_down(["host-a"]))
    assert kinds(ev) == ["down_resolved"]
    assert ev[0][1]["item"]["name"] == "host-b"


def test_first_state_without_prev_emits_down_new_for_each_down():
    ev = diff_states(None, state_down(["a", "b"]))
    assert kinds(ev) == ["down_new", "down_new"]


# ---- minor 11: bounded queues and ids that survive a restart ----

async def test_slow_subscriber_is_dropped_instead_of_growing():
    bus = EventBus(max_queue=3)
    agen = bus.subscribe(last_id=bus.latest_id, heartbeat=0.05)
    assert await asyncio.wait_for(agen.__anext__(), 1) is None  # already registered
    for i in range(5):
        bus.publish("alert_new", {"i": i})
    assert bus.subscriber_count == 0
    assert [e async for e in agen] == []  # the stream ends; the client reconnects with Last-Event-ID


def test_boot_start_id_is_time_based_and_monotonic():
    a, b = EventBus.boot_start_id(), EventBus.boot_start_id()
    assert a >= 1_700_000_000_000_000 and b >= a


def test_bus_can_start_at_a_given_id():
    bus = EventBus(start_id=5000)
    assert bus.publish("x", {}).id == 5000 and bus.latest_id == 5000
