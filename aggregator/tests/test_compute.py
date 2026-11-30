from datetime import datetime, timedelta, timezone

from aggregator.compute import compute_state
from aggregator.models import Alert, DownItem, SourceSnapshot, SourceStatus

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def snap(name, key, freshness="current", alerts=(), down=(), engine_ok=None):
    return SourceSnapshot(
        status=SourceStatus(name=name, key=key, freshness=freshness, updated_at=NOW),
        alerts=list(alerts),
        down=list(down),
        engine_ok=engine_ok,
    )


def alert(i, severity="warning", state="firing", minutes_ago=0, source="ntfy"):
    return Alert(
        id=f"a{i}", source=source, title=f"alert {i}", severity=severity, state=state,
        ts=NOW - timedelta(minutes=minutes_ago),
    )


def healthy():
    return {"pingpoint": snap("pingpoint", True), "ntfy": snap("ntfy", False)}


def test_all_ok_is_green():
    assert compute_state(healthy(), NOW).overall == "green"


def test_down_item_is_red():
    s = healthy()
    s["pingpoint"] = snap("pingpoint", True, down=[DownItem(name="host-a", source="pingpoint")])
    e = compute_state(s, NOW)
    assert e.overall == "red"
    assert [d.name for d in e.down] == ["host-a"]


def test_critical_alert_is_red():
    s = healthy()
    s["ntfy"] = snap("ntfy", False, alerts=[alert(1, "critical")])
    assert compute_state(s, NOW).overall == "red"


def test_warning_alert_is_amber():
    s = healthy()
    s["ntfy"] = snap("ntfy", False, alerts=[alert(1, "warning")])
    assert compute_state(s, NOW).overall == "amber"


def test_info_alert_does_not_color():
    s = healthy()
    s["ntfy"] = snap("ntfy", False, alerts=[alert(1, "info")])
    assert compute_state(s, NOW).overall == "green"


def test_key_source_unavailable_is_red():
    s = healthy()
    s["pingpoint"] = snap("pingpoint", True, freshness="unavailable")
    assert compute_state(s, NOW).overall == "red"


def test_ntfy_unavailable_is_amber():
    s = healthy()
    s["ntfy"] = snap("ntfy", False, freshness="unavailable")
    assert compute_state(s, NOW).overall == "amber"


def test_stale_source_is_amber():
    s = healthy()
    s["pingpoint"] = snap("pingpoint", True, freshness="stale")
    assert compute_state(s, NOW).overall == "amber"


def test_engine_not_ok_is_amber():
    s = healthy()
    s["pingpoint"] = snap("pingpoint", True, engine_ok=False)
    assert compute_state(s, NOW).overall == "amber"


def test_no_snapshots_never_green():
    e = compute_state({}, NOW)
    assert e.overall == "red"
    assert e.sources["pingpoint"].freshness == "unavailable"
    assert e.sources["ntfy"].freshness == "unavailable"


def test_recent_is_capped_at_10_newest_first():
    alerts = [alert(i, "warning", minutes_ago=i) for i in range(15)]
    s = healthy()
    s["ntfy"] = snap("ntfy", False, alerts=alerts)
    e = compute_state(s, NOW)
    assert len(e.alerts.recent) == 10
    assert [a.id for a in e.alerts.recent] == [f"a{i}" for i in range(10)]
    assert sum(e.alerts.counts.values()) == 15


def test_resolved_alerts_do_not_color_but_stay_in_recent():
    s = healthy()
    s["ntfy"] = snap("ntfy", False, alerts=[alert(1, "critical", state="resolved")])
    e = compute_state(s, NOW)
    assert e.overall == "green"
    assert [a.id for a in e.alerts.recent] == ["a1"]
