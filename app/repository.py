"""Turns raw dataset records into sensors and measurements.

Field names of the real datasets are only known on the day. The candidate
lists below cover the guide's example and common variants; after profiling the
real endpoints, adjust the candidates (or the record shapes) here and nowhere else.
"""

import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import Settings
from app.connector import ConnectorClient, FetchResult
from app.geo import Shape, parse_shape
from app.provenance import SourceRecord
from app.timeutil import cet_date, day_end, day_start

MAX_DAY_CHUNKS = 31  # longest window read day by day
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

# Traffic counters, traffic counts and districts (shapes guessed; adjust after profiling).
COUNTER_ID_KEYS = ("entity_id", "counter_id", "id", "counterId", "station_id", "stationId")
COUNTER_NAME_KEYS = ("name", "title", "label", "description", "street")
COUNT_COUNTER_KEYS = ("entity_id", "counter_id", "counterId", "station_id", "stationId", "sensor_id", "id")
COUNT_VALUE_KEYS = ("vehicle_count", "vehicles", "count", "total", "volume", "traffic", "num_vehicles", "value")
DISTRICT_ID_KEYS = ("id", "district_id", "districtId", "code", "entity_id")
DISTRICT_NAME_KEYS = ("name", "title", "label", "district", "district_name", "naziv", "ime")
GEOMETRY_KEYS = ("geometry", "geom", "the_geom", "shape", "wkt", "polygon", "boundary")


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


@dataclass
class TrafficCounter:
    id: str
    name: str
    lat: float | None
    lon: float | None

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "lat": self.lat, "lon": self.lon}


@dataclass
class TrafficCount:
    time: datetime
    counter_id: str
    vehicles: float


@dataclass
class District:
    id: str
    name: str
    shape: Shape | None


def _point(raw: dict[str, Any]) -> tuple[float | None, float | None]:
    """lat/lon from plain fields, or from a GeoJSON Point geometry ([lon, lat])."""
    lat, lon = to_float(first(raw, LAT_KEYS)), to_float(first(raw, LON_KEYS))
    geom = first(raw, ("geometry", "location", "position"))
    if (lat is None or lon is None) and isinstance(geom, dict) and geom.get("type") == "Point":
        coords = geom.get("coordinates") or []
        if len(coords) >= 2:
            lon, lat = to_float(coords[0]), to_float(coords[1])
    return lat, lon


def _properties(raw: dict[str, Any]) -> dict[str, Any]:
    """A GeoJSON Feature keeps its fields under "properties"."""
    props = raw.get("properties")
    return {**props, **{k: v for k, v in raw.items() if k != "properties"}} if isinstance(props, dict) else raw


def normalize_counter(raw: dict[str, Any]) -> TrafficCounter | None:
    raw = _properties(raw)
    cid = first(raw, COUNTER_ID_KEYS)
    if cid is None:
        return None
    lat, lon = _point(raw)
    return TrafficCounter(id=str(cid), name=str(first(raw, COUNTER_NAME_KEYS) or f"Counter {cid}"), lat=lat, lon=lon)


def normalize_count(raw: dict[str, Any]) -> TrafficCount | None:
    t = parse_time(first(raw, TIME_KEYS))
    cid = first(raw, COUNT_COUNTER_KEYS)
    vehicles = to_float(first(raw, COUNT_VALUE_KEYS))
    if t is None or cid is None or vehicles is None or vehicles < 0:
        return None
    return TrafficCount(time=t, counter_id=str(cid), vehicles=vehicles)


def normalize_district(raw: dict[str, Any]) -> District | None:
    shape = parse_shape(raw) if raw.get("type") == "Feature" else None
    raw = _properties(raw)
    name = first(raw, DISTRICT_NAME_KEYS)
    if name is None:
        return None
    if shape is None:
        shape = parse_shape(first(raw, GEOMETRY_KEYS))
    did = first(raw, DISTRICT_ID_KEYS)
    return District(id=str(did if did is not None else name), name=str(name), shape=shape)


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
        self._counters: tuple[list[TrafficCounter], SourceRecord] | None = None
        self._districts: tuple[list[District], SourceRecord] | None = None
        # first/latest timestamp of the measurements: asked by every request, changes slowly
        self._range: tuple[float, tuple[datetime | None, datetime | None, SourceRecord | None]] | None = None
        self._lock = threading.Lock()

    def sensors(self) -> tuple[list[Sensor], SourceRecord]:
        """Sensor metadata is small and rarely changes: load once per process."""
        if self._sensors is None:
            result = self.client.fetch("air_sensors")
            sensors = [s for s in (normalize_sensor(r) for r in result.items) if s]
            self._sensors = (sensors, result.source)
        return self._sensors

    def traffic_counters(self) -> tuple[list[TrafficCounter], SourceRecord]:
        """Counter locations rarely change: load once per process."""
        if self._counters is None:
            result = self.client.fetch("traffic_counters")
            self._counters = ([c for c in (normalize_counter(r) for r in result.items) if c], result.source)
        return self._counters

    def districts(self) -> tuple[list[District], SourceRecord]:
        if self._districts is None:
            result = self.client.fetch("city_districts")
            self._districts = ([d for d in (normalize_district(r) for r in result.items) if d], result.source)
        return self._districts

    def traffic_counts(
        self, start: datetime, end: datetime, counter_ids: set[str] | None = None
    ) -> tuple[list[TrafficCount], SourceRecord]:
        """Vehicle counts in [start, end]. Rows for the same counter and hour (lanes, directions,
        15-minute intervals) are summed into one hourly count."""
        params = {"fromTime": iso(start), "toTime": iso(end)} if self.settings.measurements_time_filter else {}
        result = self.client.fetch("traffic_counts", params)
        hourly: dict[tuple[str, datetime], float] = {}
        for raw in result.items:
            c = normalize_count(raw)
            if c and start <= c.time <= end and (not counter_ids or c.counter_id in counter_ids):
                key = (c.counter_id, c.time.replace(minute=0, second=0, microsecond=0))
                hourly[key] = hourly.get(key, 0.0) + c.vehicles
        rows = [TrafficCount(time=t, counter_id=cid, vehicles=v) for (cid, t), v in sorted(hourly.items(), key=lambda kv: kv[0][1])]
        return rows, result.source

    def measurements(
        self, start: datetime, end: datetime, sensor_ids: set[str] | None = None
    ) -> tuple[list[Measurement], SourceRecord]:
        params: dict[str, Any] = {}
        if self.settings.measurements_time_filter:
            params = {"fromTime": iso(start), "toTime": iso(end)}
        result = self.client.fetch("air_measurements", params)
        if result.source.truncated and self.settings.measurements_time_filter and end - start > timedelta(days=1):
            # The page budget ran out inside the window: read it one day at a time, each day with its own budget.
            result = self._fetch_by_day(start, end) or result
        rows = []
        for raw in result.items:
            m = normalize_measurement(raw)
            # Client-side filtering too: it is a no-op when the endpoint already
            # filtered, and required when it ignores fromTime/toTime.
            if m and start <= m.time <= end and (sensor_ids is None or m.sensor_id in sensor_ids):
                rows.append(m)
        return rows, result.source

    def _fetch_by_day(self, start: datetime, end: datetime):
        """Merge one fetch per CET day. Returns None when the endpoint does not honour fromTime/toTime
        (then day-by-day reads would only repeat the same rows) or the window is too long to chunk."""
        chunks: list[tuple[datetime, datetime]] = []
        cursor = start
        while cursor <= end:
            last = day_end(cet_date(cursor))
            chunks.append((cursor, min(last, end)))
            cursor = last + timedelta(seconds=1)
        if len(chunks) > MAX_DAY_CHUNKS:
            return None

        def one(chunk):
            return self.client.fetch("air_measurements", {"fromTime": iso(chunk[0]), "toTime": iso(chunk[1])})

        first = one(chunks[0])
        probe = [m for m in (normalize_measurement(r) for r in first.items) if m]
        if any(not chunks[0][0] <= m.time <= chunks[0][1] for m in probe):
            return None  # rows outside the requested day: the endpoint ignores the time filter
        if self.settings.fetch_workers > 1:
            with ThreadPoolExecutor(max_workers=self.settings.fetch_workers) as pool:
                results = [first, *pool.map(one, chunks[1:])]
        else:
            results = [first, *(one(c) for c in chunks[1:])]
        totals = [r.source.total_available for r in results]
        source = results[0].source.model_copy(update={
            "params": {"fromTime": iso(start), "toTime": iso(end), "read_by_day": len(chunks)},
            "records": sum(r.source.records for r in results),
            "total_available": sum(totals) if all(t is not None for t in totals) else None,
            "pages": sum(r.source.pages for r in results),
            "truncated": any(r.source.truncated for r in results),
        })
        return FetchResult(items=[row for r in results for row in r.items], source=source)

    def time_range(self) -> tuple[datetime | None, datetime | None, SourceRecord | None]:
        """Cached for SCOPE_TTL_SECONDS: every request needs it, and it costs up to two HTTP calls."""
        with self._lock:
            cached = self._range
        if cached and time.monotonic() - cached[0] < self.settings.scope_ttl_seconds:
            return cached[1]
        value = self._load_time_range()
        with self._lock:
            self._range = (time.monotonic(), value)
        return value

    def _load_time_range(self) -> tuple[datetime | None, datetime | None, SourceRecord | None]:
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
        first_day = cet_date(latest) - timedelta(days=self.settings.default_window_days - 1)
        return day_start(first_day), end, source


def iso(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
