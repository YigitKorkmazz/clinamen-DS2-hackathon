"""Tools around the air readings: data quality, traffic on its own, places, and the traffic check
for data without counter locations.

Mixed into AirQualityTools (tools.py), which owns provenance, periods and the clarification gate.
Results are structured fields for the model to word; "facts" are short data lines, also shown to
the user when the model cannot produce an answer that passes the checks.
"""

import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import mean
from typing import Any, Literal

from app import analysis, quality, traffic_analysis
from app.connector import DataSourceError
from app.datasets import DatasetNotConfigured
from app.repository import Sensor, TrafficCount, TrafficCounter, fold
from app.timeutil import cet_date, day_end, day_start, to_cet
from app.tool_args import ToolError, clean, clean_ids

COUNTER_REPORTING_SHARE = 0.75  # a counter belongs to the town-wide sum if it reports this share of the hours
MIN_OVERLAP_DAYS = 4  # an assumed period sharing fewer days with the traffic data is moved to one that fits
MODEL_SENSOR_ROWS = 6  # more sensors than this: the model gets the leading ones, the user gets all of them
FAULTY_SHARE = 0.05
MAX_LISTED = 15
PROBLEM_SENSORS = 10
WEEKEND = (5, 6)
# A 'place' made only of these names a kind of thing ('bike stations'), not somewhere or one station.
KIND_WORDS = frozenset("bike bikes bicycle bicycles hire rental sharing share docking dock station stations "
                       "street streets settlement settlements district districts".split())
PlaceKind = Literal["all", "districts", "settlements", "streets", "bike_stations", "sensors"]


class ContextTools:
    """Expects the attributes and helpers of AirQualityTools."""

    # ---- public tools ----------------------------------------------------------

    def check_data_quality(
        self,
        sensor_ids: list[str] | str | None = None,
        pollutant: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        weeks_before_latest: int | None = None,
    ) -> dict[str, Any]:
        args = {"sensor_ids": clean_ids(sensor_ids), "pollutant": clean(pollutant), "start_date": clean(start_date),
                "end_date": clean(end_date), "weeks_before_latest": clean(weeks_before_latest)}
        if refusal := self._normalize(args) or self._period_gate(args):
            return refusal
        if self.frame:
            if self.frame.sensors:
                args["sensor_ids"] = list(self.frame.sensors)
            if len(self.frame.pollutants) == 1:
                args["pollutant"] = self.frame.pollutants[0]
        return self._run("check_data_quality", args, self._data_quality, *args.values())

    def summarize_traffic(
        self, start_date: str | None = None, end_date: str | None = None, weeks_before_latest: int | None = None
    ) -> dict[str, Any]:
        args = {"start_date": clean(start_date), "end_date": clean(end_date),
                "weeks_before_latest": clean(weeks_before_latest)}
        if refusal := self._normalize(args) or self._period_gate(args):
            return refusal
        return self._run("summarize_traffic", args, self._traffic_summary, *args.values())

    def describe_places(self, place: str | None = None, kind: PlaceKind = "all") -> dict[str, Any]:
        place = clean(place)
        if kind not in ("all", "districts", "settlements", "streets", "bike_stations", "sensors"):
            return {"error": "Unknown place kind. Use all, districts, settlements, streets, bike_stations or sensors."}
        return self._run("describe_places", {"place": place, "kind": kind}, self._places, place, kind)

    def _period_gate(self, args: dict[str, Any]) -> dict[str, Any] | None:
        """These tools need only a period; the user's settled one replaces the model's."""
        f = self.frame
        if f is None:
            return None
        if f.period:
            args.update({"start_date": None, "end_date": None, "weeks_before_latest": None, **f.period.tool_args()})
            return None
        self.refused.add("period")
        return {"error": "Not run: the user has not said which period they mean, and you must not choose for them.",
                "missing_information": ["period"], "next_step": 'Call ask_user with slot "period".'}

    # ---- sensors and their faults -------------------------------------------------

    def _add_sensor(self, sensor: Sensor) -> None:
        self.evidence.add_sensor(sensor.public())
        if sensor.place_status:
            self.evidence.warn(self._text("place_unconfirmed"))

    def _removed_faults(self, rows, sensors: list[Sensor], start: datetime, end: datetime) -> dict[str, dict[str, int]]:
        """Faulty readings inside the period, per sensor name; the user is warned about removals."""
        inside = [m for m in rows if start <= m.time <= end]
        out = {}
        for s in sensors:
            if counts := quality.flag_counts(inside, s.id):
                out[s.name] = counts
                if removed := quality.removed_count(inside, s.id):
                    self.evidence.warn(self._text("faulty_removed", sensor=s.name, count=removed))
        return out

    @staticmethod
    def _fault_facts(faults: dict[str, dict[str, int]]) -> list[str]:
        return [f"Faulty readings of {name} in this period: "
                + "; ".join(f"{n} x {quality.MEANINGS[flag]}" for flag, n in counts.items()) + "."
                for name, counts in faults.items()]

    def _data_quality(self, sensor_ids, pollutant, start_date, end_date, weeks_back) -> dict[str, Any]:
        key = self._pollutant(pollutant) if pollutant else None
        sensors = [self._sensor(s) for s in dict.fromkeys(sensor_ids)] if sensor_ids else self._all_sensors()
        start, end = self._window(start_date, end_date, weeks_back)
        rows, source = self.repo.measurements(start, end, {s.id for s in sensors})
        self._note_source(source)
        self.evidence.add_period(analysis.fmt_time(start), analysis.fmt_time(end))
        expected = max(1, math.ceil((end - start).total_seconds() / 3600))
        by_sensor: dict[str, list] = defaultdict(list)
        for m in rows:
            by_sensor[m.sensor_id].append(m)

        reports = []
        for s in sensors:
            mine = by_sensor.get(s.id, [])
            good = [m.time for m in mine if (m.values.get(key) is not None if key else quality.usable(m))]
            hours = len({t.replace(minute=0, second=0, microsecond=0) for t in good})
            pct = round(100 * min(1.0, hours / expected))
            report: dict[str, Any] = {"sensor_name": s.name, "readings": len(mine), "hours_with_usable_value": hours,
                                      "completeness_percent": pct}
            if s.area:
                report["area"] = s.area + (f" ({s.place_status})" if s.place_status else "")
            faults = quality.flag_counts(mine)
            if faults:
                report["faults"] = faults
            if good:
                gap, a, b = quality.longest_gap(good, start, end)
                if gap > quality.LONG_GAP_HOURS:
                    report["longest_gap"] = {"hours": round(gap), "from": analysis.fmt_time(a), "to": analysis.fmt_time(b)}
            removed = quality.removed_count(mine, s.id)
            if not good:
                report["status"] = "no_usable_data"
                if s.last_reading and s.last_reading < start:
                    report["last_reading"] = cet_date(s.last_reading).isoformat()
            elif removed > FAULTY_SHARE * len(mine):
                report["status"] = "many_faulty_readings"
            elif pct < analysis.COMPARABLE_COMPLETENESS * 100:
                report["status"] = "large_gaps"
            elif faults:
                report["status"] = "usable_with_minor_faults"
            else:
                report["status"] = "good"
            reports.append(report)
            self._add_sensor(s)

        order = ["no_usable_data", "many_faulty_readings", "large_gaps", "usable_with_minor_faults", "good"]
        reports.sort(key=lambda r: (order.index(r["status"]), r["completeness_percent"], r["sensor_name"]))
        by_status = {status: [r["sensor_name"] for r in reports if r["status"] == status] for status in order}
        by_status = {k: v for k, v in by_status.items() if v}
        totals = quality.flag_counts(rows)
        span = self._span(start, end)
        facts = [f"Data quality, {span}: {len(sensors)} sensors checked, {len(rows)} readings."]
        facts += [f"{status.replace('_', ' ')}: {', '.join(names)}." for status, names in by_status.items()]
        facts += [f"{n} readings: {quality.MEANINGS[flag]}." for flag, n in totals.items()]
        incomplete = self._read_incomplete(source)
        if incomplete:
            facts.insert(0, incomplete)
        self._facts(facts)
        shown = reports if len(reports) <= MODEL_SENSOR_ROWS else reports[:PROBLEM_SENSORS]
        return {
            "period": {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end), "hours": expected},
            **({"pollutant": self.limits["pollutants"][key]["name"]} if key else {}),
            "sensors_checked": len(sensors),
            "sensors_without_any_finding": len(by_status.get("good", [])),
            "sensors_with_a_finding": len(sensors) - len(by_status.get("good", [])),
            "readings": len(rows),
            "sensors_by_status": by_status,
            "fault_totals": totals,
            "fault_meanings": {flag: quality.MEANINGS[flag] for flag in totals},
            "sensors": shown,
            "rules": {"large_gaps": "usable values in fewer than 75% of the hours",
                      "many_faulty_readings": "more than 5% of the readings had to be removed",
                      "long_gap": f"more than {quality.LONG_GAP_HOURS} hours without a usable value"},
            "facts": facts[:1] + facts[-len(totals):] if totals else facts[:1],
            **({"data_read_incomplete": True} if incomplete else {}),
        }

    # ---- traffic -------------------------------------------------------------------

    def _traffic_range(self) -> tuple[datetime, datetime]:
        first, last, source = self.repo.traffic_range()
        if source:
            self._note_source(source)
        if not last:
            raise ToolError("The traffic count dataset returned no records.")
        return first, last

    def _coverage(self, last: datetime) -> dict[str, Any]:
        air_last, _ = self.repo.latest_time()
        ends = cet_date(last)
        stops = bool(air_last and cet_date(air_last) - ends > timedelta(days=1))
        if stops:
            self.evidence.warn(self._text("traffic_ends", date=ends.isoformat()))
        return {"data_ends": ends.isoformat(), "stops_before_air_data": stops}

    @staticmethod
    def _latest_full_week(last: datetime) -> tuple[datetime, datetime]:
        """The most recent 7 days that the traffic data covers to the end of the last of them."""
        day = cet_date(last) if to_cet(last).hour >= 23 else cet_date(last) - timedelta(days=1)
        return day_start(day - timedelta(days=6)), day_end(day)

    def _network(self, counts: list[TrafficCount], start: datetime, end: datetime) -> tuple[list[str], dict[str, int]]:
        """(counters reporting often enough in [start, end], hours reported per counter)."""
        hours: dict[str, int] = defaultdict(int)
        for c in counts:
            if start <= c.time <= end:
                hours[c.counter_id] += 1
        expected = max(1, math.ceil((end - start).total_seconds() / 3600))
        return sorted(i for i, n in hours.items() if n >= COUNTER_REPORTING_SHARE * expected), dict(hours)

    @staticmethod
    def _summed(counts: list[TrafficCount], counters: list[str]) -> list[tuple[datetime, float]]:
        """Hourly sum of the counters, only for hours in which every one of them reported."""
        by_hour: dict[datetime, dict[str, float]] = defaultdict(dict)
        for c in counts:
            if c.counter_id in counters:
                by_hour[c.time][c.counter_id] = c.vehicles
        return [(t, sum(v.values())) for t, v in sorted(by_hour.items()) if len(v) == len(counters)]

    def _network_chart(self, start, end, counters: list[str], series: list[tuple[datetime, float]]) -> None:
        name = " + ".join(counters)
        self._traffic_chart(start, end, [(TrafficCounter(name, name, None, None), series)])

    def _check_traffic_network(self, key, sensors: list[Sensor], start: datetime, end: datetime) -> dict[str, Any]:
        """'Was it the traffic?' when the data places neither sensors nor counters: every reporting
        counter is added up, which describes traffic in the town as a whole."""
        info = self.limits["pollutants"][key]
        _, last = self._traffic_range()
        coverage = self._coverage(last)
        asked = {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)}
        moved = clipped = False
        assumed = self.frame is not None and "period" in self.frame.assumed
        if assumed and last - start < timedelta(days=MIN_OVERLAP_DAYS):
            start, end = self._latest_full_week(last)
            moved = True
            self._use_period(start, end)
        elif start > last:
            return self._no_traffic(key, asked, last, coverage)
        elif end > last:
            end = last.replace(minute=59, second=59, microsecond=0)
            clipped = True
        span = self._span(start, end)
        self.evidence.add_period(analysis.fmt_time(start), analysis.fmt_time(end))

        sensors = [s for s in sensors if not (s.last_reading and s.last_reading < start)]
        base_start = min(start, day_start(cet_date(end) - timedelta(days=traffic_analysis.BASELINE_DAYS - 1)))
        counts, traffic_source = self.repo.traffic_counts(base_start, end)
        self._note_source(traffic_source)
        counters, _ = self._network(counts, start, end)
        method = {"traffic_method": "all_reporting_counters_added_together",
                  "locations_of_counters_and_sensors": "not_in_the_data", "counters_used": counters}
        facts = [f"Traffic counts end on {coverage['data_ends']}; there is no traffic data after that day."]
        if moved:
            facts.append(f"The traffic data shares too few days with {asked['start']} to {asked['end']}, so the "
                         f"check uses {span}, the latest full week with traffic counts.")
        if clipped:
            facts.append(f"The check covers only {span}, the part of the period that has traffic counts.")
        results: list[dict[str, Any]] = []
        incomplete = self._read_incomplete(traffic_source, "traffic count")
        if counters and sensors:
            facts.append(f"The data does not say where the counters or sensors are: counters {', '.join(counters)} "
                         "are added together, which is traffic in the town as a whole, not next to a sensor.")
            rows, source = self.repo.measurements(base_start, end, {s.id for s in sensors})
            self._note_source(source)
            incomplete = self._read_incomplete(source) or incomplete
            total = self._summed(counts, counters)
            total_inside = [(t, v) for t, v in total if start <= t <= end]
            faults = self._removed_faults(rows, sensors, start, end)
            chart_air = []
            for s in sensors:
                baseline = analysis.series_for(rows, s.id, key)
                series = [(t, v) for t, v in baseline if start <= t <= end]
                if s.pollutants and key not in s.pollutants:
                    continue
                result = traffic_analysis.analyse(s.name, " + ".join(counters), None, series, total_inside,
                                                  info["name"], info["unit"], span, baseline, total)
                result["sensor_id"] = s.id
                values = [v for _, v in series if v is not None]
                result["period_average"] = analysis.r1(mean(values)) if values else None
                results.append(result)
                self._add_sensor(s)
                if result["status"] == "ok":
                    chart_air.append((s, series))
            results.sort(key=lambda r: (r["status"] != "ok", -(r["period_average"] or 0)))
            if chart_air:
                order = {r["sensor_id"]: i for i, r in enumerate(results)}
                chart_air.sort(key=lambda item: order[item[0].id])
                if len(chart_air) > 8:
                    self.evidence.warn(self._text("traffic_chart_top", shown=8, total=len(chart_air)))
                self._chart(key, start, end, chart_air[:8])
                self._network_chart(start, end, counters, total_inside)
        else:
            facts.append(f"No traffic counter reported often enough in {span} to compare with the air.")
            faults = {}

        if len(results) == 1:
            detail = results[0]["facts"]
        else:
            detail = [traffic_analysis.compact_fact(r, info["unit"]) for r in results]
        fault_facts = self._fault_facts(faults)
        if incomplete:
            facts.insert(0, incomplete)
        self._facts([*facts, *detail, *fault_facts])
        many = len(results) > MODEL_SENSOR_ROWS
        model_results = results[:MODEL_SENSOR_ROWS - 2] if many else results
        return {
            "period": {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)},
            **({"period_asked_for": asked, "period_moved_to_latest_traffic_week": True} if moved else {}),
            **({"period_cut_at_traffic_end": True} if clipped else {}),
            "pollutant_info": self._info(key),
            "traffic_coverage": coverage,
            **method,
            "verdict": traffic_analysis.verdict(results),
            "results": [{k: v for k, v in r.items() if k != "facts"} for r in model_results],
            **({"sensors_checked": len(results), "results_shown": "highest period averages only"} if many else {}),
            **({"faulty_readings": faults} if faults and not many else {}),
            "facts": [*facts, *(detail[:MODEL_SENSOR_ROWS - 2] if many else detail)],
            **({"data_read_incomplete": True} if incomplete else {}),
        }

    def _no_traffic(self, key, asked: dict[str, str], last: datetime, coverage: dict[str, Any]) -> dict[str, Any]:
        week = self._latest_full_week(last)
        days = {"start": cet_date(week[0]).isoformat(), "end": cet_date(week[1]).isoformat()}
        self.evidence.add_period(asked["start"], asked["end"])
        self.evidence.traffic_overlap_week = days
        facts = [f"Traffic counts end on {coverage['data_ends']}, so there are none from {asked['start']} to "
                 f"{asked['end']} and traffic cannot be checked for that period.",
                 f"The latest full week with traffic counts is {days['start']} to {days['end']}."]
        self._facts(facts)
        return {"period": asked, "pollutant_info": self._info(key), "traffic_coverage": coverage,
                "verdict": {"overall": "no_traffic_data_in_period", "per_sensor": {}, "proves_cause": False},
                "latest_full_week_with_traffic": days, "facts": facts}

    def _use_period(self, start: datetime, end: datetime) -> None:
        """The analysis moved an assumed period: record the dates really used, so follow-ups keep them."""
        from app.clarify import Period

        first, final = cet_date(start), cet_date(end)
        if self.frame is not None:
            self.frame.period = Period(start=first, end=final)
        if self.evidence.tool_calls:
            args = self.evidence.tool_calls[-1]["args"]
            args.pop("weeks_before_latest", None)
            args.update(start_date=first.isoformat(), end_date=final.isoformat())

    def _traffic_summary(self, start_date, end_date, weeks_back) -> dict[str, Any]:
        first, last = self._traffic_range()
        coverage = self._coverage(last)
        start, end = self._window(start_date, end_date, weeks_back, series="traffic_counts")
        if start > last or end < first:
            week = self._latest_full_week(last)
            facts = [f"The traffic counts cover {cet_date(first)} to {cet_date(last)}; there are none from "
                     f"{analysis.fmt_time(start)} to {analysis.fmt_time(end)}."]
            self._facts(facts)
            return {"status": "no_traffic_data_in_period", "traffic_coverage": coverage,
                    "latest_full_week_with_traffic": {"start": cet_date(week[0]).isoformat(),
                                                      "end": cet_date(week[1]).isoformat()}, "facts": facts}
        if end > last:
            end = last.replace(minute=59, second=59, microsecond=0)
        length = end - start
        previous_start = start - timedelta(days=max(1, round(length.total_seconds() / 86400)))
        counts, source = self.repo.traffic_counts(previous_start, end)
        self._note_source(source)
        self.evidence.add_period(analysis.fmt_time(start), analysis.fmt_time(end))
        span = self._span(start, end)
        inside = [c for c in counts if start <= c.time <= end]
        counters, hours = self._network(counts, start, end)
        reference = {c.id: c for c in self._optional(self.repo.traffic_counters)} if self.repo.has("traffic_counters") else {}
        try:
            districts = self._districts() if reference else []
        except (DataSourceError, DatasetNotConfigured, ToolError):
            districts = []

        def described(cid: str) -> dict[str, str]:
            c = reference.get(cid)
            if not c:
                return {}
            d = self._district_of(c.lat, c.lon, None, districts)
            return {"counter_name": c.name, **({"district": d.name} if d else {})}

        def counter_label(cid: str) -> str:
            info = described(cid)
            if not info:
                return cid
            where = f", {info['district']} district" if "district" in info else ""
            return f"{cid} {info['counter_name']}{where}"

        without = [{"counter_id": cid, **described(cid)} for cid in sorted(reference) if cid not in hours]
        per_counter = []
        for cid in sorted(hours):
            mine = [c for c in inside if c.counter_id == cid]
            totals = _day_totals([(c.time, c.vehicles) for c in mine])
            row: dict[str, Any] = {"counter_id": cid, **described(cid), "hours_reported": len(mine),
                                   "hours_with_zero_vehicles": sum(1 for c in mine if c.vehicles == 0)}
            if totals:
                row["average_vehicles_per_day"] = round(mean(totals.values()))
                row["complete_days"] = len(totals)
            top = max(mine, key=lambda c: c.vehicles)
            row["busiest_hour"] = {"time": analysis.fmt_time(top.time), "vehicles": round(top.vehicles)}
            per_counter.append(row)

        together: dict[str, Any] = {}
        facts = [f"Traffic counts, {span}: counters with data: {', '.join(sorted(hours)) or 'none'}."]
        if counters:
            total = self._summed(inside, counters)
            totals = _day_totals(total)
            profile: dict[int, list[float]] = defaultdict(list)
            for t, v in total:
                profile[to_cet(t).hour].append(v)
            if profile:
                busy = max(profile, key=lambda h: mean(profile[h]))
                quiet = min(profile, key=lambda h: mean(profile[h]))
                together["busiest_hour_of_day"] = {"clock_hour_cet": f"{busy:02d}:00", "average_vehicles": round(mean(profile[busy]))}
                together["quietest_hour_of_day"] = {"clock_hour_cet": f"{quiet:02d}:00", "average_vehicles": round(mean(profile[quiet]))}
            if totals:
                together["average_vehicles_per_day"] = round(mean(totals.values()))
                top_day, low_day = max(totals, key=totals.get), min(totals, key=totals.get)
                together["busiest_day"] = {"date": top_day.isoformat(), "vehicles": round(totals[top_day])}
                together["quietest_day"] = {"date": low_day.isoformat(), "vehicles": round(totals[low_day])}
                for label, wanted in (("weekdays", False), ("weekend", True)):
                    values = [v for d, v in totals.items() if (d.weekday() in WEEKEND) is wanted]
                    if values:
                        together[f"average_per_{label}_day" if label == "weekend" else "average_per_weekday"] = round(mean(values))
                before = _day_totals(self._summed([c for c in counts if c.time < start], counters))
                if before:
                    previous = mean(before.values())
                    together["change_from_previous_period_percent"] = round(100 * (mean(totals.values()) / previous - 1)) if previous else None
                    together["previous_period_vehicles_per_day"] = round(previous)
                facts.append(f"Counters {', '.join(counters)} together: about {together['average_vehicles_per_day']} "
                             f"vehicles per day; the busiest day was {top_day.isoformat()} "
                             f"({round(totals[top_day])} vehicles).")
            self._network_chart(start, end, counters, total)
        if without:
            facts.append(f"Counters with no counts in this period ({len(without)}): "
                         + "; ".join(counter_label(r["counter_id"]) for r in without) + ".")
        facts += [f"Counter {counter_label(r['counter_id'])}: about {r['average_vehicles_per_day']} vehicles per day."
                  for r in per_counter if "average_vehicles_per_day" in r]
        facts.append(f"Traffic counts end on {coverage['data_ends']}.")
        incomplete = self._read_incomplete(source, "traffic count")
        if incomplete:
            facts.insert(0, incomplete)
        self._facts(facts)
        return {
            "period": {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)},
            "traffic_coverage": coverage,
            "counter_locations": "not_in_the_data" if not self.repo.has("traffic_counters") else "in_the_counter_list",
            "counters": per_counter,
            **({"counters_without_counts_in_this_period": without} if without else {}),
            "counters_added_together": counters,
            "together": together,
            "units": "vehicles per hour as counted; the data does not state the unit",
            "facts": facts,
            **({"data_read_incomplete": True} if incomplete else {}),
        }

    # ---- places ----------------------------------------------------------------------

    def _optional(self, load, sources: dict | None = None) -> list:
        """A reference dataset, or an empty list (with a warning) when it cannot be read."""
        try:
            items, source = load()
        except (DataSourceError, DatasetNotConfigured) as exc:
            self.evidence.warn(self._text("not_retrieved", error=exc))
            return []
        if sources is None:
            self._note_source(source)
        else:
            sources[source.dataset] = source
        return items

    def _places(self, place: str | None, kind: PlaceKind = "all") -> dict[str, Any]:
        if place and all(word in KIND_WORDS for word in re.findall(r"\w+", fold(place))):
            if kind == "all" and any(word in fold(place).split() for word in ("bike", "bikes", "bicycle", "bicycles")):
                kind = "bike_stations"
            place = None
        sources = {}
        districts = self._optional(self.repo.districts, sources) if kind in ("all", "districts") else []
        settlements = self._optional(self.repo.settlements, sources) if kind in ("all", "settlements") else []
        streets = self._optional(self.repo.streets, sources) if kind in ("all", "streets", "settlements") else []
        stations = self._optional(self.repo.bike_stations, sources) if kind in ("all", "bike_stations") else []
        try:
            sensors = self.repo.sensors()[0] if kind in ("all", "sensors") else []
        except (DataSourceError, DatasetNotConfigured, ToolError):
            sensors = []
        if not any((districts, settlements, streets, stations, sensors)) and not sources:
            raise ToolError("None of the place datasets could be read.")
        placed = [s for s in sensors if s.area or not self.repo.sensors_are_derived]
        notes = {}
        if kind in ("all", "bike_stations"):
            notes.update(bike_availability="not_in_the_data (only the station names and number of slots)",
                         bike_station_coordinates="not_in_the_data")
        if kind in ("all", "sensors"):
            notes["sensor_coordinates"] = "available" if any(s.lat is not None and s.lon is not None for s in sensors) else "not_in_the_data"

        def finish(result):
            # Loading a reference list to search it does not make it a source of a match in another list.
            used = set(sources) if not place or result.get("status") == "not_found" else set()
            for field, dataset in (("districts", "city_districts"), ("settlements", "settlements"),
                                   ("streets", "streets"), ("bike_stations", "bike_stations")):
                if result.get(field):
                    used.add(dataset)
            if result.get("settlements"):
                used.add("streets")  # listed street counts, including zero, come from this list
            for dataset in sources.keys() & used:
                self._note_source(sources[dataset])
            # An outline is a source only where the result uses it (an area); a remembered outline of an area
            # that is merely listed is not.
            names = {r["name"] for field in ("districts", "settlements") for r in result.get(field, []) if "area_km2" in r}
            for area in [*districts, *settlements]:
                if area.name in names and (source := self.repo.outline_sources.get(area.id)):
                    self._note_source(source)
            return result

        if place:
            return finish(self._one_place(place, districts, settlements, streets, stations, placed, notes))

        per_settlement: dict[str, int] = defaultdict(int)
        for street in streets:
            per_settlement[street.settlement] += 1
        per_town: dict[str, int] = defaultdict(int)
        for b in stations:
            per_town[b.municipality] += 1
        district_rows = [{"name": d.name, **({"area_km2": a} if (a := self.repo.area_km2(d.id)) else {})} for d in districts]
        facts = []
        if districts:
            facts.append("City districts (parts of the town of Murska Sobota): "
                         + ", ".join(r["name"] + (f" ({r['area_km2']} km2)" if "area_km2" in r else "") for r in district_rows) + ".")
        if settlements:
            facts.append(f"{len(settlements)} settlements: {', '.join(s.name for s in settlements)}.")
        if streets:
            facts.append(f"{len(streets)} streets listed.")
        if stations:
            facts.append(f"{len(stations)} bike-hire docking stations, by municipality: "
                         + ", ".join(f"{k} {v}" for k, v in sorted(per_town.items(), key=lambda p: (-p[1], p[0]))) + ".")
        sensor_places = self._sensor_places(placed)
        self._facts(facts)
        result = {
            "districts": district_rows,
            "districts_are": "parts of the town of Murska Sobota",
            "settlements": [{"name": s.name, "streets_listed": per_settlement.get(s.name, 0)} for s in settlements],
            "streets_total": len(streets),
            "bike_stations_total": len(stations),
            "bike_stations_by_municipality": dict(per_town),
            "bike_stations_in_Murska_Sobota": [{"place": b.place, "slots": b.slots} for b in stations if b.municipality == "Murska Sobota"],
            "air_sensors_with_a_known_place": sensor_places,
            "air_sensors_without_a_known_place": len(sensors) - len(placed),
            "notes": notes,
            "facts": facts,
        }
        if kind != "all":
            fields = {
                "districts": {"districts", "districts_are"},
                "settlements": {"settlements"},
                "streets": {"streets_total"},
                "bike_stations": {"bike_stations_total", "bike_stations_by_municipality", "bike_stations_in_Murska_Sobota"},
                "sensors": {"air_sensors_with_a_known_place", "air_sensors_without_a_known_place"},
            }[kind]
            result = {k: v for k, v in result.items() if k in fields or k in ("notes", "facts")}
        return finish(result)

    def _sensor_places(self, sensors: list[Sensor]) -> list[dict[str, str]]:
        if sensors:
            self._note_source(self.repo.sensors()[1])
        for s in sensors:
            self._add_sensor(s)
        districts = self._sensor_districts() if sensors else {}
        return [{"sensor_name": s.name, "place": s.area or s.name,
                 **({"district": districts[s.id]} if s.id in districts else {}), **({"place_status": s.place_status} if s.place_status else {})}
                for s in sensors]

    def _one_place(self, place, districts, settlements, streets, stations, placed, notes) -> dict[str, Any]:
        wanted = fold(place).strip().removesuffix(" district").strip()

        def hit(name: str) -> bool:
            return wanted == fold(name) or (len(wanted) >= 4 and wanted in fold(name))

        out: dict[str, Any] = {"asked_about": place, "notes": notes}
        facts: list[str] = []
        for d in districts:
            if hit(d.name):
                area = self.repo.area_km2(d.id)
                out.setdefault("districts", []).append({"name": d.name, **({"area_km2": area} if area else {}),
                                                        "is": "a district of the town of Murska Sobota",
                                                        "streets": "the street list does not say which district a street is in"})
                facts.append(f"{d.name} is a district of the town of Murska Sobota" + (f", {area} km2." if area else "."))
        for s in settlements:
            if hit(s.name):
                names = [x.name for x in streets if x.settlement == s.name]
                area = self.repo.area_km2(s.id)
                out.setdefault("settlements", []).append({"name": s.name, **({"area_km2": area} if area else {}),
                                                          "streets_listed": len(names), "some_streets": names[:MAX_LISTED]})
                facts.append(f"{s.name} is a settlement with {len(names)} listed streets" + (f", {area} km2." if area else "."))
        found = [x for x in streets if hit(x.name)]
        if found:
            out["streets"] = [{"name": x.name, "settlement": x.settlement} for x in found[:MAX_LISTED]]
            out["streets_matching"] = len(found)
            facts.append("Streets matching: " + "; ".join(f"{x.name} ({x.settlement})" for x in found[:MAX_LISTED]) + ".")
        near = [b for b in stations if hit(b.place) or hit(b.municipality)]
        if near:
            out["bike_stations"] = [{"place": b.place, "municipality": b.municipality, "slots": b.slots} for b in near[:MAX_LISTED]]
            out["bike_stations_matching"] = len(near)
            facts.append("Bike-hire stations matching: " + "; ".join(
                f"{b.municipality} - {b.place}" + (f" ({b.slots} slots)" if b.slots is not None else "") for b in near[:MAX_LISTED]) + ".")
        in_district = {}  # looked up quietly: a search that matches no sensor cites no district data
        if placed:
            try:
                areas = self.repo.districts()[0]
            except (DataSourceError, DatasetNotConfigured):
                areas = []
            in_district = {s.id: d.name for s in placed if (d := self._district_of(s.lat, s.lon, s.area, areas))}
        here = [s for s in placed if hit(s.area or s.name) or hit(in_district.get(s.id, ""))]
        if here:
            out["air_sensors"] = self._sensor_places(here)
            facts += [f"{s.name} is thought to be in {s.area} (unconfirmed)." if s.place_status
                      else f"The sensor catalogue lists {s.name} (id {s.id})"
                      + (f", in {in_district[s.id]} district." if s.id in in_district else ".") for s in here]
        if not facts:
            out["status"] = "not_found"
            out["known_districts"] = [d.name for d in districts]
            out["known_settlements"] = [s.name for s in settlements]
            facts.append(f"No district, settlement, street or bike station matches '{place}'.")
        self._facts(facts)
        return {**out, "facts": facts}

    # ---- districts without sensor positions --------------------------------------------

    def _districts_without_positions(self, key, districts, sensors: list[Sensor]) -> dict[str, Any]:
        rows = [{"district": d.name, **({"area_km2": a} if (a := self.repo.area_km2(d.id)) else {})} for d in districts]
        known = self._sensor_places([s for s in sensors if s.area])
        name = self.limits["pollutants"][key]["name"]
        facts = [f"The data does not say where any air sensor is, so no sensor can be assigned to a district and "
                 f"districts cannot be compared for {name}.",
                 "City districts: " + ", ".join(r["district"] for r in rows) + "."]
        if known:
            facts.append("Unconfirmed sensor places, none of them a town district: "
                         + ", ".join(f"{k['sensor_name']} {k['place']}" for k in known) + ".")
        self._facts(facts)
        return {"status": "no_sensor_can_be_placed_in_a_district", "districts": rows,
                "sensor_places_from_outside_the_data": known, "sensors_measuring_it": len(sensors),
                "possible_instead": "compare the sensors themselves", "facts": facts}


def _day_totals(series: list[tuple[datetime, float]]) -> dict[date, float]:
    """Vehicles per CET day, complete days only."""
    by_day: dict[date, list[float]] = defaultdict(list)
    for t, v in series:
        by_day[cet_date(t)].append(v)
    return {d: sum(v) for d, v in sorted(by_day.items()) if len(v) >= traffic_analysis.MIN_COUNT_HOURS_PER_DAY}
