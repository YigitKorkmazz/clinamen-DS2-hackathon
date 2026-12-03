"""Turns raw dataset records into sensors and measurements.

Field names of the real datasets are only known on the day. The candidate
lists below cover the guide's example and common variants; after profiling the
real endpoints, adjust the candidates (or the record shapes) here and nowhere else.
"""

import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import Settings
from app.connector import ConnectorClient
from app.provenance import SourceRecord

POLLUTANTS = ("pm10", "pm25", "no2", "o3", "pm1")

SENSOR_ID_KEYS = ("entity_id", "sensor_id", "id", "entityId", "sensorId")
SENSOR_NAME_KEYS = ("name", "title", "label", "description")
SENSOR_AREA_KEYS = ("location", "area", "district", "settlement", "street", "address")
LAT_KEYS = ("latitude", "lat", "y")
LON_KEYS = ("longitude", "lon", "lng", "x")
TIME_KEYS = ("time", "timestamp", "datetime", "date", "measured_at")
MEASUREMENT_SENSOR_KEYS = ("entity_id", "sensor_id", "entityId", "sensorId", "id")
POLLUTANT_ALIASES = {
    "pm10": ("pm10", "PM10"),
    "pm25": ("pm25", "pm2_5", "pm2.5", "PM25", "PM2.5"),
    "no2": ("no2", "NO2"),
    "o3": ("o3", "O3"),
    "pm1": ("pm1", "PM1"),
}


def first(record: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in record and record[key] not in (None, ""):
            return record[key]
    return None


def fold(text: str) -> str:
    """Lowercase and strip accents so 'Rakičan' matches 'rakican'."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def as_utc(value: datetime) -> datetime:
    """Naive endpoint timestamps mean UTC; explicit offsets identify an instant."""
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def parse_time(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):  # epoch seconds or milliseconds
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return as_utc(parsed)


def to_float(value: Any) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


def normalize_pollutant(name: str) -> str | None:
    key = fold(name).replace(" ", "").replace(".", "").replace("_", "")
    return {"pm10": "pm10", "pm25": "pm25", "no2": "no2", "o3": "o3", "ozone": "o3", "pm1": "pm1"}.get(key)


@dataclass
class Sensor:
    id: str
    name: str
    area: str | None
    lat: float | None
    lon: float | None
    pollutants: list[str] = field(default_factory=list)  # empty = unknown

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "area": self.area,
            "lat": self.lat,
            "lon": self.lon,
            "pollutants": self.pollutants or "unknown",
        }


@dataclass
class Measurement:
    time: datetime
    sensor_id: str
    values: dict[str, float | None]


def normalize_sensor(raw: dict[str, Any]) -> Sensor | None:
    sid = first(raw, SENSOR_ID_KEYS)
    if sid is None:
        return None
    pollutants_raw = first(raw, ("pollutants", "measures", "parameters", "measured"))
    pollutants = []
    if isinstance(pollutants_raw, list):
        pollutants = [p for p in (normalize_pollutant(str(x)) for x in pollutants_raw) if p]
    return Sensor(
        id=str(sid),
        name=str(first(raw, SENSOR_NAME_KEYS) or f"Sensor {sid}"),
        area=(str(first(raw, SENSOR_AREA_KEYS)) if first(raw, SENSOR_AREA_KEYS) is not None else None),
        lat=to_float(first(raw, LAT_KEYS)),
        lon=to_float(first(raw, LON_KEYS)),
        pollutants=pollutants,
    )


def normalize_measurement(raw: dict[str, Any]) -> Measurement | None:
    t = parse_time(first(raw, TIME_KEYS))
    sid = first(raw, MEASUREMENT_SENSOR_KEYS)
    if t is None or sid is None:
        return None
    values = {p: to_float(first(raw, aliases)) for p, aliases in POLLUTANT_ALIASES.items()}
    return Measurement(time=t, sensor_id=str(sid), values=values)


class AirQualityRepository:
    def __init__(self, client: ConnectorClient, settings: Settings):
        self.client = client
        self.settings = settings
        self._sensors: tuple[list[Sensor], SourceRecord] | None = None

    def sensors(self) -> tuple[list[Sensor], SourceRecord]:
        """Sensor metadata is small and rarely changes: load once per process."""
        if self._sensors is None:
            result = self.client.fetch("air_sensors")
            sensors = [s for s in (normalize_sensor(r) for r in result.items) if s]
            self._sensors = (sensors, result.source)
        return self._sensors

    def measurements(
        self, start: datetime, end: datetime, sensor_ids: set[str] | None = None
    ) -> tuple[list[Measurement], SourceRecord]:
        params: dict[str, Any] = {}
        if self.settings.measurements_time_filter:
            params = {"fromTime": iso(start), "toTime": iso(end)}
        result = self.client.fetch("air_measurements", params)
        rows = []
        for raw in result.items:
            m = normalize_measurement(raw)
            # Client-side filtering too: it is a no-op when the endpoint already
            # filtered, and required when it ignores fromTime/toTime.
            if m and start <= m.time <= end and (sensor_ids is None or m.sensor_id in sensor_ids):
                rows.append(m)
        return rows, result.source

    def time_range(self) -> tuple[datetime | None, datetime | None, SourceRecord | None]:
        """First and newest measurement timestamps. The data may be historical, so
        'latest' means latest in the dataset, not now. Reads the first and last
        record (cheap: pageSize=1), assuming the endpoint is ordered by time."""
        head = self.client.fetch("air_measurements", all_pages=False, page_size=1)
        records = [m for m in (normalize_measurement(r) for r in head.items) if m]
        total = head.source.total_available
        source = head.source
        if total and total > 1:
            tail = self.client.fetch("air_measurements", all_pages=False, page_size=1, start_page=total)
            records += [m for m in (normalize_measurement(r) for r in tail.items) if m]
            source = tail.source
        # A deliberate one-record probe, not a partial read.
        source = source.model_copy(update={"truncated": False, "params": {"probe": "first/latest timestamp"}})
        if not records:
            return None, None, source
        times = [m.time for m in records]
        return min(times), max(times), source

    def latest_time(self) -> tuple[datetime | None, SourceRecord | None]:
        _, latest, source = self.time_range()
        return latest, source

    def default_window(self) -> tuple[datetime, datetime, SourceRecord | None]:
        """The last N calendar days up to the newest reading (inclusive of its hour)."""
        latest, source = self.latest_time()
        latest = as_utc(latest or datetime.now(UTC))
        end = latest.replace(minute=59, second=59, microsecond=0)
        first_day = (latest - timedelta(days=self.settings.default_window_days - 1)).date()
        start = datetime(first_day.year, first_day.month, first_day.day, tzinfo=UTC)
        return start, end, source


def iso(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
