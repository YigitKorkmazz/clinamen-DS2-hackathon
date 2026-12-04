"""Where every number came from.

The data layer records this; the UI shows it directly. The model never writes
sources, timestamps or cache status itself.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class SourceRecord(BaseModel):
    dataset: str
    catalog_id: str
    title: str = ""
    origin: Literal["api", "cache", "sample"]
    fetched_at: datetime  # when the data left the endpoint (for cache hits: the original fetch)
    endpoint: str  # URL without token
    params: dict[str, Any] = Field(default_factory=dict)
    records: int = 0
    total_available: int | None = None
    pages: int = 0
    truncated: bool = False  # stopped before reading everything that matched


class ChartSeries(BaseModel):
    name: str
    points: list[tuple[str, float | None]]  # (ISO time or date, value)


class ChartSpec(BaseModel):
    title: str
    unit: str
    granularity: Literal["hour", "day"]
    series: list[ChartSeries]
    limit_value: float | None = None
    limit_label: str | None = None


class Evidence(BaseModel):
    """Collected by the tools during one agent run."""

    sources: list[SourceRecord] = Field(default_factory=list)
    references: list[dict[str, Any]] = Field(default_factory=list)  # web standards, separate from DS2 measurements
    sensors: list[dict[str, Any]] = Field(default_factory=list)
    periods: list[dict[str, str]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    charts: list[ChartSpec] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)  # sentences written by code from the computed results
    answer_checks: list[str] = Field(default_factory=list)  # problems the answer validator caught and had corrected
    leading_sensor: str | None = None  # the sensor a comparison put first: what a later "compare it with ..." means
    traffic_overlap_week: dict[str, str] | None = None  # the latest week with both air and traffic data, if asked-for days lack traffic

    def add_source(self, record: SourceRecord) -> None:
        key = (record.dataset, record.endpoint, tuple(sorted(record.params.items())), record.origin)
        for existing in self.sources:
            if (existing.dataset, existing.endpoint, tuple(sorted(existing.params.items())), existing.origin) == key:
                return
        self.sources.append(record)

    def add_sensor(self, sensor: dict[str, Any]) -> None:
        if all(s.get("id") != sensor.get("id") for s in self.sensors):
            self.sensors.append(sensor)

    def add_period(self, start: str, end: str) -> None:
        period = {"start": start, "end": end}
        if period not in self.periods:
            self.periods.append(period)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)
