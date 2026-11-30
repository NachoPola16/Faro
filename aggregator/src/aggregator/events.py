"""Events: state comparison (pure) and a ring-buffer bus for the SSE stream."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass

from .models import State


@dataclass(frozen=True)
class Event:
    id: int
    kind: str
    data: dict


def diff_states(prev: State | None, new: State) -> list[tuple[str, dict]]:
    """Events (kind, data) that take `prev` to `new`.

    Only the alerts in `recent` (capped at 10) are seen: an alert that leaves that list without being
    marked resolved produces no event.
    """
    prev_alerts = {a.id: a for a in prev.alerts.recent} if prev else {}
    out: list[tuple[str, dict]] = []
    for alert in new.alerts.recent:
        before = prev_alerts.get(alert.id)
        was_firing = before is not None and before.state == "firing"
        if alert.state == "firing" and not was_firing:
            out.append(("alert_new", {"alert": alert.model_dump(mode="json")}))
        elif alert.state == "resolved" and was_firing:
            out.append(("alert_resolved", {"alert": alert.model_dump(mode="json")}))
    prev_down = {(d.source, d.name) for d in prev.down} if prev else set()
    new_down = {(d.source, d.name): d for d in new.down}
    for key, item in new_down.items():
        if key not in prev_down:
            out.append(("down_new", {"item": item.model_dump(mode="json")}))
    if prev is not None:
        for item in prev.down:
            if (item.source, item.name) not in new_down:
                out.append(("down_resolved", {"item": item.model_dump(mode="json")}))
    if prev is not None and prev.overall != new.overall:
        out.append(("overall_changed", {"from": prev.overall, "to": new.overall}))
    return out


_END = object()  # end-of-stream marker: the subscriber was evicted for being slow


class EventBus:
    def __init__(self, maxlen: int = 500, start_id: int = 1, max_queue: int = 100) -> None:
        self._ring: deque[Event] = deque(maxlen=maxlen)
        self._next_id = start_id
        self._max_queue = max_queue
        self._subs: set[asyncio.Queue] = set()

    @staticmethod
    def boot_start_id() -> int:
        """First id of a boot: time-based, so ids do not repeat after restarting the service."""
        return int(time.time()) * 1_000_000

    @property
    def latest_id(self) -> int:
        return self._next_id - 1

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def publish(self, kind: str, data: dict) -> Event:
        event = Event(self._next_id, kind, data)
        self._next_id += 1
        self._ring.append(event)
        for queue in list(self._subs):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:  # dead or slow subscriber: drop it so it reconnects with Last-Event-ID
                self._subs.discard(queue)
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(_END)
        return event

    def since(self, last_id: int) -> list[Event]:
        return [e for e in self._ring if e.id > last_id]

    async def subscribe(
        self, last_id: int = 0, heartbeat: float | None = None
    ) -> AsyncIterator[Event | None]:
        """Yields the events with id > last_id, then new ones. With `heartbeat`, yields `None` after that
        much time without events (the API turns it into an SSE heartbeat)."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._max_queue)
        backlog = self.since(last_id)  # no await between this and the registration: no gaps
        self._subs.add(queue)
        try:
            for event in backlog:
                yield event
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), heartbeat)
                except asyncio.TimeoutError:
                    yield None
                    continue
                if item is _END:
                    return
                yield item
        finally:
            self._subs.discard(queue)
