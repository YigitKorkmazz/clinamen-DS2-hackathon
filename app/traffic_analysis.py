"""'Was it the traffic?': air readings joined hour by hour with the nearest traffic counter.

Everything here is computed in Python and returned as numbers and plain verdict labels. The
wording of the answer is the model's job; the labels only say what the numbers show. The join
can show whether pollution moves with traffic and whether the worst days had unusual traffic;
it cannot prove a cause.
"""

from collections import defaultdict
from datetime import date, datetime
from statistics import correlation, mean, median
from typing import Any

from app.analysis import MIN_HOURS_PER_DAY, fmt_time, r1
from app.timeutil import cet_date, to_cet

MAX_COUNTER_KM = 1.0  # farther than this, a counter says little about the street air at a sensor
MIN_MATCHED_HOURS = 48  # fewer joined hours than this: no conclusion
MIN_COUNT_HOURS_PER_DAY = 20  # a day's traffic total needs (almost) every hour
STANDOUT = 1.2  # a "high" day is at least 20% above a typical day
HIGH_DAYS = 5
BASELINE_DAYS = 28  # "typical day" = median over the 4 weeks up to the end of the period
NORMAL_TRAFFIC = (85, 115)  # % of a usual day that counts as ordinary traffic
NOT_ASSESSED = "not_assessed"


def _hour(t: datetime) -> datetime:
    return t.replace(minute=0, second=0, microsecond=0)


def link_strength(r: float) -> str:
    if r >= 0.6:
        return "strongly"
    if r >= 0.3:
        return "moderately"
    return "hardly"


def join(series: list[tuple[datetime, float | None]], counts: list[tuple[datetime, float]]) -> list[tuple[datetime, float, float]]:
    """(hour, pollutant value, vehicles) for every hour that has both."""
    vehicles = {_hour(t): v for t, v in counts}
    return [(_hour(t), v, vehicles[_hour(t)]) for t, v in series if v is not None and _hour(t) in vehicles]


def _daily(series, counts) -> tuple[dict[date, float], dict[date, float]]:
    """Daily average pollutant (days with enough hours) and daily vehicle totals (complete days)."""
    by_day_air: dict[date, list[float]] = defaultdict(list)
    for t, v in series:
        if v is not None:
            by_day_air[cet_date(t)].append(v)
    by_day_traffic: dict[date, list[float]] = defaultdict(list)
    for t, v in counts:
        by_day_traffic[cet_date(t)].append(v)
    return ({d: mean(vs) for d, vs in by_day_air.items() if len(vs) >= MIN_HOURS_PER_DAY},
            {d: sum(vs) for d, vs in by_day_traffic.items() if len(vs) >= MIN_COUNT_HOURS_PER_DAY})


def analyse(
    sensor_name: str,
    counter_name: str,
    distance_km: float | None,
    series: list[tuple[datetime, float | None]],
    counts: list[tuple[datetime, float]],
    pollutant_name: str,
    unit: str,
    span: str,
    baseline_series: list[tuple[datetime, float | None]] | None = None,
    baseline_counts: list[tuple[datetime, float]] | None = None,
) -> dict[str, Any]:
    """The join for one sensor and its counter, with facts written from the numbers.

    series/counts cover the period asked about; the baseline (the 4 weeks up to its end, which
    include it) says what a typical day is, so a period that is mostly unusual still stands out."""
    pairs = join(series, counts)
    out: dict[str, Any] = {
        "sensor_name": sensor_name,
        "traffic_counter": counter_name,
        **({} if distance_km is None else {"counter_distance_km": round(distance_km, 2)}),
        "hours_matched": len(pairs),
    }
    # no distance: the counters are added together, since the data does not say where anything is
    who = (f"{sensor_name} and traffic counters {counter_name} added together" if distance_km is None
           else f"{sensor_name} and traffic counter {counter_name} ({out['counter_distance_km']} km apart)")
    head = f"{who}, {pollutant_name}, {span}: {len(pairs)} hours have both an air reading and a traffic count."
    if len(pairs) < MIN_MATCHED_HOURS:
        out["status"] = "too_few_hours"
        out["facts"] = [head, f"That is too few hours (fewer than {MIN_MATCHED_HOURS}) to say anything about "
                              f"traffic and {pollutant_name} at {sensor_name}."]
        return out

    values, vehicles = [p[1] for p in pairs], [p[2] for p in pairs]
    # A constant series has no correlation at all: that is "cannot tell", not "unrelated".
    varies = len(set(values)) > 1 and len(set(vehicles)) > 1
    r = round(correlation(values, vehicles), 2) if varies else None
    ordered = sorted(pairs, key=lambda p: p[2])
    quarter = max(1, len(ordered) // 4)
    quiet, busy = ordered[:quarter], ordered[-quarter:]
    hourly = {
        "correlation": r,
        "follows_traffic": link_strength(r) if r is not None else NOT_ASSESSED,
        "busiest_quarter": {"vehicles_per_hour": round(mean(p[2] for p in busy)), "average": r1(mean(p[1] for p in busy))},
        "quietest_quarter": {"vehicles_per_hour": round(mean(p[2] for p in quiet)), "average": r1(mean(p[1] for p in quiet))},
    }
    out["hourly"] = hourly
    if r is None:
        link = (f"Hour by hour, {pollutant_name} at {sensor_name} cannot be compared with the traffic count, because "
                f"{'the traffic count' if len(set(vehicles)) <= 1 else pollutant_name} did not change over these hours.")
    else:
        link = (f"Hour by hour, {pollutant_name} at {sensor_name} {hourly['follows_traffic']} follows the traffic count "
                f"(correlation {r}; 1 would mean they rise and fall exactly together, 0 that they are unrelated).")
    facts = [
        head,
        f"{link} "
        f"In the busiest quarter of hours (about {hourly['busiest_quarter']['vehicles_per_hour']} vehicles per hour) "
        f"the average was {hourly['busiest_quarter']['average']} {unit}; in the quietest quarter (about "
        f"{hourly['quietest_quarter']['vehicles_per_hour']} vehicles per hour) it was "
        f"{hourly['quietest_quarter']['average']} {unit}.",
    ]

    # ---- the worst days: did they have unusual traffic? ------------------------------------
    day_avg, day_total = _daily(baseline_series or series, baseline_counts or counts)
    in_period = {cet_date(t) for t, _ in series}
    reference = sorted(set(day_avg) & set(day_total))
    days = [d for d in reference if d in in_period]
    usual_traffic = median(day_total[d] for d in reference) if reference else 0
    if days and len(reference) >= 3 and usual_traffic <= 0:
        # Most days have no counted vehicles: no "% of a usual day" exists, so the days are not assessed.
        out["baseline_days"] = len(reference)
        facts.append(f"A usual day has no counted vehicles at this counter (the middle value of the {len(reference)} "
                     "days up to the end of this period is 0), so traffic on the worst days cannot be compared with usual.")
    elif days and len(reference) >= 3:
        usual_air = median(day_avg[d] for d in reference)
        out["baseline_days"] = len(reference)
        top = sorted(days, key=lambda d: -day_avg[d])[:HIGH_DAYS]
        standouts = [d for d in top if day_avg[d] >= STANDOUT * usual_air]
        high = [{"date": d.isoformat(), "daily_average": r1(day_avg[d]),
                 "traffic_percent_of_usual": round(100 * day_total[d] / usual_traffic)} for d in standouts]
        out["days"] = {"typical_daily_average": r1(usual_air), "usual_vehicles_per_day": round(usual_traffic),
                       "high_days": high}
        if not high:
            facts.append(
                f"No day stood out: the highest daily average ({r1(day_avg[top[0]])} {unit}) was less than 20% above "
                f"a typical day ({r1(usual_air)} {unit}, the middle value of the {len(reference)} days up to the end "
                "of this period)."
            )
        else:
            listing = ", ".join(f"{h['date']} ({h['daily_average']} {unit}, traffic {h['traffic_percent_of_usual']}% of usual)"
                                for h in high)
            pcts = [h["traffic_percent_of_usual"] for h in high]
            lo, hi = NORMAL_TRAFFIC
            if all(lo <= p <= hi for p in pcts):
                verdict = "ordinary"
            elif mean(pcts) > hi:
                verdict = "higher"
            elif mean(pcts) < lo:
                verdict = "lower"
            else:
                verdict = "mixed"
            out["days"]["high_days_traffic"] = verdict
            facts.append(
                f"The days that stood out (daily average at least 20% above a typical day of {r1(usual_air)} {unit}, "
                f"the middle value of the {len(reference)} days up to the end of this period; a usual day has about "
                f"{round(usual_traffic)} vehicles): {listing}. Traffic on those days compared with a usual day: {verdict} "
                f"(ordinary = {lo}-{hi}% of usual)."
            )

    # ---- the single worst hour ------------------------------------------------------------
    t_peak, v_peak, n_peak = max(pairs, key=lambda p: p[1])
    same_clock = [p[2] for p in pairs if to_cet(p[0]).hour == to_cet(t_peak).hour]
    usual_at_hour = round(median(same_clock))
    out["peak_hour"] = {"time": fmt_time(t_peak), "value": r1(v_peak), "vehicles": round(n_peak),
                        "usual_vehicles_at_this_hour": usual_at_hour}
    facts.append(
        f"The highest hourly value with a traffic count, {r1(v_peak)} {unit} at {fmt_time(t_peak)}, came with "
        f"{round(n_peak)} vehicles in that hour; a usual {to_cet(t_peak):%H}:00 hour has about {usual_at_hour}."
    )
    out["status"] = "ok"
    out["facts"] = facts
    return out


def compact_fact(r: dict[str, Any], unit: str) -> str:
    """One line per sensor, for checks across several sensors (small models drown in long lists)."""
    if r.get("status") != "ok":
        return r["facts"][-1]
    h = r["hourly"]
    where = f" (counter {r['counter_distance_km']} km away)" if "counter_distance_km" in r else ""
    link = (f"{h['follows_traffic']} follows traffic (correlation {h['correlation']}; " if h["correlation"] is not None
            else "hour by hour cannot be compared with traffic (one of the two did not change; ")
    line = (f"{r['sensor_name']}{where}: {link}busiest hours {h['busiest_quarter']['average']} {unit}, quietest "
            f"{h['quietest_quarter']['average']} {unit})")
    days = r.get("days") or {}
    high = days.get("high_days") or []
    if high:
        listing = ", ".join(f"{d['date']} traffic {d['traffic_percent_of_usual']}% of usual" for d in sorted(high, key=lambda d: d["date"]))
        line += f"; high days: {listing} ({days['high_days_traffic']} traffic)"
    elif days:
        line += "; no day stood out"
    return line + "."


def _hourly_link(strengths: set[str]) -> str:
    """How the pollutant moves with traffic hour by hour, over all sensors that could be judged."""
    judged = strengths - {NOT_ASSESSED}
    if not judged:
        return NOT_ASSESSED
    if judged == {"hardly"}:
        return "hardly_follows_traffic"
    if "hardly" not in judged:
        return "follows_traffic"
    return "mixed"


def _high_days(labels: set[str]) -> str:
    """What traffic was like on the days with the highest pollution, over all sensors that could be judged."""
    judged = labels - {NOT_ASSESSED}
    if not judged:
        return NOT_ASSESSED
    if judged == {"no_high_days"}:
        return "no_high_days"
    if judged <= {"ordinary", "lower", "no_high_days"}:
        return "not_higher"
    if judged <= {"higher", "no_high_days"}:
        return "higher"
    return "mixed"


def verdict(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Labels for 'was it the traffic?', from the per-sensor numbers. No sentences: the model words the answer.

    The two questions are judged apart and both are returned, so neither can hide the other:
    hourly_link: does the pollutant rise and fall with traffic hour by hour (follows_traffic,
        hardly_follows_traffic, mixed, not_assessed);
    high_days: was traffic unusual on the most polluted days (higher, not_higher, no_high_days, mixed,
        not_assessed).
    overall combines them:
    - mixed: the sensors disagree on either question (hourly_link or high_days is mixed), or the high days had
      more traffic while the pollutant hardly follows it hour by hour. Checked first, so that more traffic on
      the high days never hides a sensor that points the other way;
    - traffic_may_have_contributed: the high days had more traffic, and the hours do not contradict it (they
      follow traffic, or could not be compared: the days alone may still point towards traffic);
    - follows_traffic_hour_by_hour: the pollutant moves with traffic, but the high days did not have more
      traffic (or no day stood out, or the days could not be judged);
    - no_link_found: the hourly link was judged and is hardly there, and the high days had no more traffic
      than usual (or none stood out, or they could not be judged);
    - insufficient_data: the hourly link could not be judged (traffic or the pollutant did not change) and the
      days do not point towards traffic. Ordinary traffic on the high days, or no standout day, is not
      evidence against a link when the hours could not be compared: with constant traffic every day is
      ordinary, so this is not called no_link_found.
    None of these is a cause: proves_cause is always False."""
    per_sensor = {}
    for r in results:
        if r.get("status") != "ok":
            continue
        days = r.get("days") or {}
        per_sensor[r["sensor_name"]] = {
            "high_days_traffic": days.get("high_days_traffic") or ("no_high_days" if days else NOT_ASSESSED),
            "hourly_link_to_traffic": r["hourly"]["follows_traffic"],
            "hourly_correlation": r["hourly"]["correlation"],
        }
    hourly = _hourly_link({v["hourly_link_to_traffic"] for v in per_sensor.values()})
    high = _high_days({v["high_days_traffic"] for v in per_sensor.values()})
    if hourly == "mixed" or high == "mixed" or (high == "higher" and hourly == "hardly_follows_traffic"):
        overall = "mixed"
    elif high == "higher":
        overall = "traffic_may_have_contributed"
    elif hourly == "follows_traffic":
        overall = "follows_traffic_hour_by_hour"
    elif hourly == "hardly_follows_traffic":
        overall = "no_link_found"
    else:
        overall = "insufficient_data"
    return {"overall": overall, "hourly_link": hourly, "high_days": high, "per_sensor": per_sensor,
            "proves_cause": False}
