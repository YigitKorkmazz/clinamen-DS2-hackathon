"""Quality rules for the sensor readings, and per-sensor quality figures.

The live Murska Sobota data contains values that are not measurements. They are removed here,
once, so no average or limit check can include them, and every removal is counted and reported.
"""

from collections import Counter
from datetime import datetime
from typing import Any

SENTINEL = 65535.0  # an all-ones 16-bit register: the sensor had no value
LONG_GAP_HOURS = 24

# Flags whose values were removed; the others are kept and only reported.
REMOVED = ("sentinel_65535", "negative", "pm_all_zero")
KEPT = ("pm25_above_pm10",)
PM = ("pm1", "pm10", "pm25")

# For the model: what each flag means, so it can word the finding itself.
MEANINGS = {
    "sentinel_65535": "value 65535, an error code rather than a measurement (removed)",
    "negative": "negative value (removed)",
    "pm_all_zero": "PM10 and PM2.5 both exactly 0, which real air does not give (PM values removed)",
    "pm25_above_pm10": "PM2.5 higher than PM10, although PM2.5 is a part of PM10 (kept, but doubtful)",
}


def clean(values: dict[str, float | None]) -> tuple[dict[str, float | None], tuple[str, ...]]:
    """(values with faulty ones set to None, the flags found in this reading)."""
    out, flags = dict(values), []
    for key, v in values.items():
        if v is not None and (v == SENTINEL or v < 0):
            out[key] = None
            flags.append("sentinel_65535" if v == SENTINEL else "negative")
    if out.get("pm10") == 0 and out.get("pm25") == 0 and not out.get("pm1"):
        for key in PM:
            if out.get(key) is not None:
                out[key] = None
        flags.append("pm_all_zero")
    if out.get("pm10") is not None and out.get("pm25") is not None and out["pm25"] > out["pm10"]:
        flags.append("pm25_above_pm10")
    return out, tuple(dict.fromkeys(flags))


def flag_counts(rows: list[Any], sensor_id: str | None = None) -> dict[str, int]:
    """Readings per flag, for one sensor or for all rows."""
    counts: Counter = Counter()
    for m in rows:
        if sensor_id is None or m.sensor_id == sensor_id:
            counts.update(m.flags)
    return {k: counts[k] for k in (*REMOVED, *KEPT) if counts[k]}


def removed_count(rows: list[Any], sensor_id: str) -> int:
    return sum(1 for m in rows if m.sensor_id == sensor_id and any(f in REMOVED for f in m.flags))


def longest_gap(times: list[datetime], start: datetime, end: datetime) -> tuple[float, datetime, datetime]:
    """(hours, from, to) of the longest stretch without a usable reading inside [start, end]."""
    points = [start, *sorted(times), end]
    a, b = max(zip(points, points[1:]), key=lambda p: p[1] - p[0])
    return (b - a).total_seconds() / 3600, a, b


def usable(m: Any) -> bool:
    return any(v is not None for v in m.values.values())
