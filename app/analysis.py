"""Plain calculations. Every number the agent explains is computed here, not by the model."""

import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import mean
from typing import Any

from app.repository import Measurement

MIN_HOURS_PER_DAY = 18
MIN_HOURS_PER_8H = 6
COMPARABLE_COMPLETENESS = 0.75


@lru_cache
def load_limits(knowledge_dir: Path) -> dict[str, Any]:
    return json.loads((knowledge_dir / "air_quality_limits.json").read_text())


def series_for(rows: list[Measurement], sensor_id: str, pollutant: str) -> list[tuple[datetime, float | None]]:
    return sorted(((m.time, m.values.get(pollutant)) for m in rows if m.sensor_id == sensor_id), key=lambda p: p[0])


def fmt_time(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M UTC")


def r1(x: float | None) -> float | None:
    return None if x is None else round(x, 1)


def daily_means(series: list[tuple[datetime, float | None]]) -> dict[date, tuple[float | None, int]]:
    """date -> (mean or None if too few hours, number of valid hours)."""
    by_day: dict[date, list[float]] = defaultdict(list)
    for t, v in series:
        if v is not None:
            by_day[t.date()].append(v)
    return {d: ((mean(vs) if len(vs) >= MIN_HOURS_PER_DAY else None), len(vs)) for d, vs in sorted(by_day.items())}


def max_daily_8h_means(series: list[tuple[datetime, float | None]]) -> dict[date, float]:
    hourly = {t.replace(minute=0, second=0, microsecond=0): v for t, v in series if v is not None}
    result: dict[date, float] = {}
    for end in sorted(hourly):
        window = [hourly.get(end - timedelta(hours=h)) for h in range(8)]
        valid = [v for v in window if v is not None]
        if len(valid) >= MIN_HOURS_PER_8H:
            m = mean(valid)
            result[end.date()] = max(result.get(end.date(), m), m)
    return result


def summarize(
    series: list[tuple[datetime, float | None]],
    pollutant: str,
    start: datetime,
    end: datetime,
    limits: dict[str, Any],
) -> dict[str, Any]:
    info = limits["pollutants"][pollutant]
    expected_hours = max(1, math.ceil((end - start).total_seconds() / 3600))
    valid = [(t, v) for t, v in series if v is not None]
    out: dict[str, Any] = {
        "pollutant": info["name"],
        "unit": info["unit"],
        "period": {"start": fmt_time(start), "end": fmt_time(end)},
        "hours_expected": expected_hours,
        "hours_with_reading": len(valid),
        "completeness_percent": round(100 * min(1.0, len(valid) / expected_hours)),
    }
    if not valid:
        out["note"] = "No readings for this pollutant in this period."
        return out

    lo = min(valid, key=lambda p: p[1])
    hi = max(valid, key=lambda p: p[1])
    out.update(
        {
            "average": r1(mean(v for _, v in valid)),
            "lowest": {"value": r1(lo[1]), "time": fmt_time(lo[0])},
            "highest": {"value": r1(hi[1]), "time": fmt_time(hi[0])},
            "latest": {"value": r1(valid[-1][1]), "time": fmt_time(valid[-1][0])},
        }
    )

    daily = daily_means(series)
    incomplete_days = [d.isoformat() for d, (m, _) in daily.items() if m is None]
    check = info.get("check")
    if check:
        out["limit_check"] = {"rule": check["label"]}
        if check["averaging"] == "day":
            days = {d: m for d, (m, _) in daily.items() if m is not None}
            over = sorted(d.isoformat() for d, m in days.items() if m > check["value"])
            out["limit_check"].update(
                {
                    "days_evaluated": len(days),
                    "days_over_limit": len(over),
                    "dates_over_limit": over[:10],
                    "highest_daily_average": r1(max(days.values())) if days else None,
                }
            )
        elif check["averaging"] == "hour":
            over = [t for t, v in valid if v > check["value"]]
            out["limit_check"].update({"hours_evaluated": len(valid), "hours_over_limit": len(over)})
        elif check["averaging"] == "8h":
            maxima = max_daily_8h_means(series)
            over = sorted(d.isoformat() for d, m in maxima.items() if m > check["value"])
            out["limit_check"].update(
                {
                    "days_evaluated": len(maxima),
                    "days_over_target": len(over),
                    "highest_8h_average": r1(max(maxima.values())) if maxima else None,
                }
            )
    if incomplete_days:
        out["incomplete_days"] = incomplete_days[:10]
    return out


def chart_points(
    series: list[tuple[datetime, float | None]], granularity: str
) -> list[tuple[str, float | None]]:
    if granularity == "hour":
        return [(t.strftime("%Y-%m-%dT%H:00Z"), r1(v)) for t, v in series]
    return [(d.isoformat(), r1(m)) for d, (m, _) in daily_means(series).items()]


def rank(summaries: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """Rank sensors by period average. Only call the comparison complete when
    every sensor has enough readings."""
    with_data = [(sid, s) for sid, s in summaries if s.get("average") is not None]
    ordered = sorted(with_data, key=lambda p: p[1]["average"], reverse=True)
    weak = [sid for sid, s in summaries if s.get("completeness_percent", 0) < COMPARABLE_COMPLETENESS * 100]
    return {
        "ranking_by_average": [
            {
                "sensor_id": sid,
                "average": s["average"],
                "highest": s["highest"],
                "completeness_percent": s["completeness_percent"],
                **({"limit_check": s["limit_check"]} if "limit_check" in s else {}),
            }
            for sid, s in ordered
        ],
        "sensors_without_data": [sid for sid, s in summaries if s.get("average") is None],
        "comparison_is_complete": not weak,
        "sensors_with_low_completeness": weak,
    }
