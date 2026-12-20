"""Global color rule (docs/DESIGN.md): pure function, no I/O."""

from __future__ import annotations

from datetime import datetime

from .models import Alert, AlertsView, State, Overall, SourceSnapshot, SourceStatus

# Sources the aggregator always expects; the bool means "is key". A missing one counts as unavailable.
EXPECTED_SOURCES: dict[str, bool] = {"pingpoint": True, "ntfy": False}
RECENT_LIMIT = 10


def compute_state(
    snapshots: dict[str, SourceSnapshot], now: datetime, expected: dict[str, bool] | None = None
) -> State:
    """`expected` maps each configured source to "is key"; by default the standard pair."""
    statuses: dict[str, SourceStatus] = {}
    for name, key in (EXPECTED_SOURCES if expected is None else expected).items():
        if name not in snapshots:
            statuses[name] = SourceStatus(name=name, key=key, freshness="unavailable")
    for name, snap in snapshots.items():
        statuses[name] = snap.status

    down = [d for s in snapshots.values() for d in s.down]
    alerts: list[Alert] = [a for s in snapshots.values() for a in s.alerts]
    firing = [a for a in alerts if a.state == "firing"]

    counts = {"critical": 0, "warning": 0, "info": 0}
    for a in firing:
        counts[a.severity] += 1

    red = (
        bool(down)
        or counts["critical"] > 0
        or any(st.key and st.freshness == "unavailable" for st in statuses.values())
    )
    amber = (
        counts["warning"] > 0
        or any(st.freshness in ("stale", "unavailable") for st in statuses.values())
        or any(s.engine_ok is False for s in snapshots.values())
    )
    overall: Overall = "red" if red else "amber" if amber else "green"

    recent = sorted(alerts, key=lambda a: a.ts, reverse=True)[:RECENT_LIMIT]
    return State(
        generated_at=now,
        overall=overall,
        sources=statuses,
        down=down,
        alerts=AlertsView(counts=counts, recent=recent),
    )
