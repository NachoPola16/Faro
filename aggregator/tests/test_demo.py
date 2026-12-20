from datetime import datetime, timedelta, timezone

import httpx

from aggregator.compute import compute_state
from aggregator.config import Settings
from aggregator.sources.demo import PHASES, DemoSource, build_sources

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


async def snapshot_at(seconds: float, phase: float = 10):
    now = T0 + timedelta(seconds=seconds)
    source = DemoSource(phase_seconds=phase, clock=lambda: now, start=T0)
    snap = await source.fetch(httpx.AsyncClient())
    return source, snap, compute_state({source.name: snap}, now, {source.name: source.key})


async def test_demo_cycles_through_the_three_colours():
    colours = [(await snapshot_at(i * 10 + 1))[2].overall for i in range(len(PHASES))]
    assert colours == ["green", "amber", "red"]


async def test_demo_wraps_around():
    assert (await snapshot_at(len(PHASES) * 10 + 1))[2].overall == "green"


async def test_demo_red_phase_lists_something_down_and_a_critical_alert():
    _, snap, state = await snapshot_at(25)
    assert state.overall == "red"
    assert state.down and state.alerts.counts.get("critical")


async def test_demo_green_phase_is_clean():
    _, snap, state = await snapshot_at(1)
    assert not state.down and not state.alerts.recent and state.sources["demo"].freshness == "current"


def test_demo_refuses_to_run_next_to_real_sources(monkeypatch):
    """A leftover DEMO=1 in a production env file must not replace the real state with invented data."""
    import pytest

    from aggregator.branding import ENV_PREFIX

    monkeypatch.setenv(f"{ENV_PREFIX}DEMO", "1")
    monkeypatch.setenv(f"{ENV_PREFIX}PINGPOINT_URL", "http://pingpoint.example")
    with pytest.raises(RuntimeError, match="demo"):
        build_sources(Settings())


def test_demo_is_off_by_default_and_replaces_real_sources_when_on(monkeypatch):
    from aggregator.branding import ENV_PREFIX

    monkeypatch.delenv(f"{ENV_PREFIX}DEMO", raising=False)
    names = [s.name for s in build_sources(Settings())]
    assert names == ["pingpoint", "ntfy"]
    monkeypatch.setenv(f"{ENV_PREFIX}DEMO", "1")
    assert [s.name for s in build_sources(Settings())] == ["demo"]
