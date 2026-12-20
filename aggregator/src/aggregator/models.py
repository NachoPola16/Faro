"""Shared models of the aggregator (see docs/DESIGN.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "warning", "critical"]
Freshness = Literal["current", "stale", "unavailable"]
Overall = Literal["green", "amber", "red"]

SCHEMA_VERSION = 1


class Alert(BaseModel):
    id: str
    source: str
    title: str
    severity: Severity
    state: Literal["firing", "resolved"] = "firing"
    ts: datetime


class DownItem(BaseModel):
    name: str
    source: str
    since: datetime | None = None


class SourceStatus(BaseModel):
    name: str
    key: bool
    freshness: Freshness
    updated_at: datetime | None = None
    error: str | None = None


class SourceSnapshot(BaseModel):
    """The latest known state of a source: its status plus the alerts and down items it contributed."""

    status: SourceStatus
    alerts: list[Alert] = Field(default_factory=list)
    down: list[DownItem] = Field(default_factory=list)
    engine_ok: bool | None = None


class AlertsView(BaseModel):
    counts: dict[str, int] = Field(default_factory=dict)
    recent: list[Alert] = Field(default_factory=list)


class State(BaseModel):
    schema_version: int = SCHEMA_VERSION
    generated_at: datetime
    overall: Overall
    overall_since: datetime | None = None  # when `overall` last changed (additive field, same schema version)
    sources: dict[str, SourceStatus] = Field(default_factory=dict)
    down: list[DownItem] = Field(default_factory=list)
    alerts: AlertsView = Field(default_factory=AlertsView)
