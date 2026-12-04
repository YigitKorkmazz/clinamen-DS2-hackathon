"""Plain calculations. Every number the agent explains is computed here, not by the model."""

import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import mean
from typing import Any

from app.repository import Measurement, as_utc
from app.timeutil import CET, cet_date

MIN_HOURS_PER_DAY = 18
MIN_HOURS_PER_8H = 6
COMPARABLE_COMPLETENESS = 0.75
THIN_PERCENT = 25  # below this share of hours an average stands for a few readings, not for the period


@lru_cache
def load_limits(knowledge_dir: Path) -> dict[str, Any]:
    return json.loads((knowledge_dir / "air_quality_limits.json").read_text())


def series_for(rows: list[Measurement], sensor_id: str, pollutant: str) -> list[tuple[datetime, float | None]]:
    """Hourly series for one sensor: readings are averaged per clock hour, so
    15-minute (or irregular) data counts hours, not records. Hours where every
    reading is empty stay in the series as None."""
    buckets: dict[datetime, list[float]] = defaultdict(list)
    seen: set[datetime] = set()
    for m in rows:
        if m.sensor_id != sensor_id:
            continue
        hour = as_utc(m.time).replace(minute=0, second=0, microsecond=0)
        seen.add(hour)
        v = m.values.get(pollutant)
        if v is not None:
            buckets[hour].append(v)
    return [(h, mean(buckets[h]) if buckets[h] else None) for h in sorted(seen)]


def fmt_time(t: datetime) -> str:
    return as_utc(t).astimezone(CET).strftime("%Y-%m-%d %H:%M CET")


def r1(x: float | None) -> float | None:
    return None if x is None else round(x, 1)


def daily_means(series: list[tuple[datetime, float | None]]) -> dict[date, tuple[float | None, int]]:
    """date -> (mean or None if too few hours, number of valid hours)."""
    by_day: dict[date, list[float]] = defaultdict(list)
    for t, v in series:
        if v is not None:
            by_day[cet_date(as_utc(t))].append(v)
    return {d: ((mean(vs) if len(vs) >= MIN_HOURS_PER_DAY else None), len(vs)) for d, vs in sorted(by_day.items())}


def max_daily_8h_means(series: list[tuple[datetime, float | None]]) -> dict[date, float]:
    hourly = {as_utc(t).replace(minute=0, second=0, microsecond=0): v for t, v in series if v is not None}
    result: dict[date, float] = {}
    for end in sorted(hourly):
        window = [hourly.get(end - timedelta(hours=h)) for h in range(8)]
        valid = [v for v in window if v is not None]
        if len(valid) >= MIN_HOURS_PER_8H:
            m = mean(valid)
            day = cet_date(end)
            result[day] = max(result.get(day, m), m)
    return result


def summarize(
    series: list[tuple[datetime, float | None]],
    pollutant: str,
    start: datetime,
    end: datetime,
    limits: dict[str, Any],
) -> dict[str, Any]:
    """Summary of one hourly series. Field names say exactly what each number is
    (period average vs. hourly value vs. daily check) so it cannot be mistaken."""
    info = limits["pollutants"][pollutant]
    days = max(1, round((end - start).total_seconds() / 86400))
    out: dict[str, Any] = {
        "pollutant": info["name"],
        "unit": info["unit"],
        "period": {"start": fmt_time(start), "end": fmt_time(end), "days": days},
    }
    valid = [(t, v) for t, v in series if v is not None]
    if not valid:
        # No numbers at all here: nothing for the model to turn into "average 0".
        out["status"] = "no_data"
        out["message"] = f"There are no {info['name']} readings in this period."
        return out

    expected_hours = max(1, math.ceil((end - start).total_seconds() / 3600))
    lo = min(valid, key=lambda p: p[1])
    hi = max(valid, key=lambda p: p[1])
    out.update(
        {
            "status": "ok",
            "hours_expected": expected_hours,
            "hours_with_reading": len(valid),
            "completeness_percent": round(100 * min(1.0, len(valid) / expected_hours)),
            "period_average": r1(mean(v for _, v in valid)),
            "lowest_hourly": {"value": r1(lo[1]), "time": fmt_time(lo[0])},
            "highest_hourly": {"value": r1(hi[1]), "time": fmt_time(hi[0])},
            "latest_hourly": {"value": r1(valid[-1][1]), "time": fmt_time(valid[-1][0])},
        }
    )

    daily = daily_means(series)
    complete_days = {d: m for d, (m, _) in daily.items() if m is not None}
    checks = []
    for check in info.get("checks", []):
        result: dict[str, Any] = {"rule": check["label"], "in_force": check["in_force"], "limit": check["value"]}
        if check["averaging"] == "day":
            over = sorted(d.isoformat() for d, m in complete_days.items() if m > check["value"])
            result.update({"days_evaluated": len(complete_days), "days_above": len(over), "dates_above": over[:10]})
            if complete_days:
                result["highest_daily_average"] = r1(max(complete_days.values()))
        elif check["averaging"] == "hour":
            over = [t for t, v in valid if v > check["value"]]
            result.update({"hours_evaluated": len(valid), "hours_above": len(over)})
        elif check["averaging"] == "8h":
            maxima = max_daily_8h_means(series)
            over = sorted(d.isoformat() for d, m in maxima.items() if m > check["value"])
            result.update({"days_evaluated": len(maxima), "days_above": len(over), "dates_above": over[:10]})
            if maxima:
                result["highest_8h_average"] = r1(max(maxima.values()))
        checks.append(result)
    out["limit_checks"] = checks
    if info.get("no_daily_limit_now"):
        out["no_daily_limit_now"] = info["no_daily_limit_now"]
    if not checks:
        out["no_limit"] = f"There is no EU limit value for {info['name']}."
    incomplete = [d.isoformat() for d, (m, _) in daily.items() if m is None]
    if incomplete:
        out["days_with_too_few_readings"] = incomplete[:10]
    return out


def limit_fact(c: dict[str, Any], unit: str) -> str:
    if "hours_above" in c:
        return f"{c['rule']}: {c['hours_above']} of {c['hours_evaluated']} hours were above {c['limit']} {unit}."
    if c["days_evaluated"] == 0:
        return f"{c['rule']}: no day had enough readings to check."
    what = "highest 8-hour average" if "highest_8h_average" in c else "daily average"
    dates = f" ({', '.join(c['dates_above'])})" if c["days_above"] else ""
    return (f"{c['rule']}: the {what} was above {c['limit']} {unit} on {c['days_above']} of "
            f"{c['days_evaluated']} days{dates}.")


LIMIT_RESULT_KEYS = ("days_evaluated", "days_above", "dates_above", "highest_daily_average", "highest_8h_average",
                     "hours_evaluated", "hours_above")
IN_RECORDS_READ = "_in_records_read"


def limit_verdicts(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Limit checks computed from a read that stopped early. Fields only, for the model to phrase: each
    result is named after what it covers and carries certain=False, so none reads as a settled outcome."""
    out = []
    for c in checks:
        evaluated = c.get("days_evaluated", c.get("hours_evaluated", 0))
        above = c.get("days_above", c.get("hours_above", 0))
        verdict = "nothing_to_check" if not evaluated else "above_limit" if above else "none_above_limit"
        out.append({**{k: v for k, v in c.items() if k not in LIMIT_RESULT_KEYS},
                    "verdict": verdict + IN_RECORDS_READ, "certain": False,
                    **{k + IN_RECORDS_READ: c[k] for k in LIMIT_RESULT_KEYS if k in c}})
    return out


def summary_facts(sensor_name: str, s: dict[str, Any]) -> list[str]:
    """Plain-language statements written by code from a summary; the model may
    rephrase them but should not need to compute or interpret anything."""
    p, unit, name = s["period"], s["unit"], s["pollutant"]
    span = f"{p['start']} to {p['end']} ({p['days']} days)"
    if s["status"] == "no_data":
        return [f"{sensor_name}: there are no {name} readings from {span}, so no average can be given."]
    facts = [
        f"{sensor_name}, {name}, {span}: readings in {s['hours_with_reading']} of {s['hours_expected']} hours "
        f"({s['completeness_percent']}%).",
        (f"Average over the whole period: {s['period_average']} {unit}. This is a period average and is not "
         "compared with daily or annual limits." if s["completeness_percent"] >= THIN_PERCENT else
         f"Average of the few readings there are: {s['period_average']} {unit}, from only {s['hours_with_reading']} of "
         f"{s['hours_expected']} hours, so it does not stand for the whole period. It is not compared with daily or "
         "annual limits."),
        f"Highest single hourly value: {s['highest_hourly']['value']} {unit} at {s['highest_hourly']['time']}.",
    ]
    facts += [limit_fact(c, unit) for c in s.get("limit_checks", [])]
    if s.get("no_daily_limit_now"):
        facts.append(s["no_daily_limit_now"])
    if s.get("no_limit"):
        facts.append(s["no_limit"])
    if s.get("days_with_too_few_readings"):
        facts.append("Days with too few readings to check: " + ", ".join(s["days_with_too_few_readings"]) + ".")
    return facts


def chart_points(
    series: list[tuple[datetime, float | None]], granularity: str,
    start: datetime | None = None, end: datetime | None = None,
) -> list[tuple[str, float | None]]:
    """A regular hourly or CET-day timeline: missing records and missing boundary periods stay
    visible as gaps, rather than shortening time or joining across an outage.

    Without explicit bounds, preserve the span from the first to last reading.
    Tools supply the full requested window, including empty leading/trailing days.
    """
    series = sorted((as_utc(t), v) for t, v in series)
    if not series and (start is None or end is None):
        return []
    start = as_utc(start if start is not None else series[0][0])
    end = as_utc(end if end is not None else series[-1][0])
    if granularity == "hour":
        values = {t.replace(minute=0, second=0, microsecond=0): r1(v) for t, v in series}
        current = start.replace(minute=0, second=0, microsecond=0)
        last = end.replace(minute=0, second=0, microsecond=0)
        points = []
        while current <= last:
            points.append((current.astimezone(CET).strftime("%Y-%m-%dT%H:00"), values.get(current)))
            current += timedelta(hours=1)
        return points
    values = {d: r1(m) for d, (m, _) in daily_means(series).items()}
    current, last = cet_date(start), cet_date(end)
    points = []
    while current <= last:
        points.append((current.isoformat(), values.get(current)))
        current += timedelta(days=1)
    return points


RANK_KEYS = {
    "period_average": ("ranking_by_period_average", lambda s: s["period_average"]),
    "highest_hourly": ("ranking_by_highest_hourly", lambda s: s["highest_hourly"]["value"]),
}


def rank(summaries: list[tuple[str, dict[str, Any]]], by: str = "period_average") -> dict[str, Any]:
    """Rank sensors by period average or by their single highest hourly value (the
    two can order sensors differently: one short spike can top the second list).
    Only call the comparison complete when every sensor has enough readings."""
    key_name, value = RANK_KEYS[by]
    with_data = [(sid, s) for sid, s in summaries if s["status"] == "ok"]
    ordered = sorted(with_data, key=lambda p: (-value(p[1]), p[0]))
    weak = [sid for sid, s in with_data if s["completeness_percent"] < COMPARABLE_COMPLETENESS * 100]
    without = [sid for sid, s in summaries if s["status"] != "ok"]
    return {
        "ranked_by": by,
        key_name: [
            {
                "sensor_id": sid,
                "period_average": s["period_average"],
                "highest_hourly": s["highest_hourly"],
                "completeness_percent": s["completeness_percent"],
                "limit_checks": s.get("limit_checks", []),
            }
            for sid, s in ordered
        ],
        "sensors_without_data": without,
        "comparison_is_complete": not weak and not without,
        "sensors_with_low_completeness": weak,
    }


def ranking_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    """The ranking rows of a compare_sensors result, whatever it was ranked by."""
    for key_name, _ in RANK_KEYS.values():
        if isinstance(result.get(key_name), list):
            return result[key_name]
    return []
