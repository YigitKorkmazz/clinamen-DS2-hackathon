"""Answers to broad questions: how the air is overall, and what data there is.

Mixed into AirQualityTools (tools.py), which owns provenance, periods and the clarification gate.
A broad question has a sensible default (every reporting sensor, the two particle sizes with a daily
limit or one coming), so it is answered with that default and says so, instead of asking.
Results are structured fields for the model to word; "facts" are short data lines.
"""

import json
from datetime import datetime
from statistics import mean
from typing import Any

from app import analysis, quality
from app.connector import DataSourceError
from app.datasets import DATASETS, DatasetNotConfigured
from app.repository import POLLUTANTS, Sensor, fold
from app.timeutil import cet_date
from app.tool_args import clean, clean_ids

DEFAULT_POLLUTANTS = ("pm10", "pm25")
ENOUGH_PERCENT = 25  # below this share of hours a sensor is named, not averaged in
NAMED_SENSORS = 6  # longer lists reach the model as a count and the first names
CHART_SENSORS = 8


class OverviewTools:
    """Expects the attributes and helpers of AirQualityTools."""

    def air_overview(
        self,
        sensor_ids: list[str] | str | None = None,
        pollutants: list[str] | str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        weeks_before_latest: int | None = None,
        district: str | None = None,
    ) -> dict[str, Any]:
        args = {"sensor_ids": clean_ids(sensor_ids), "pollutants": clean_ids(pollutants),
                "start_date": clean(start_date), "end_date": clean(end_date),
                "weeks_before_latest": clean(weeks_before_latest)}
        if self.frame and self.frame.intent != "overview":
            return {"error": "This request is not a general overview. Use the tool for what was asked."}
        if refusal := self._normalize(args) or self._period_gate(args):
            return refusal
        if self.frame:  # the user's own choices, if any; otherwise the defaults
            args["sensor_ids"] = list(self.frame.sensors) or None
            args["pollutants"] = list(self.frame.pollutants) or None
        wanted = fold(clean(district) or "").strip().removesuffix(" district").strip()
        name = None
        if wanted and not (self.frame and self.frame.sensors):
            inside = {sid: d for sid, d in self._sensor_districts().items() if fold(d) == wanted}
            if not inside:
                return {"error": f"No air sensor can be placed in a district called '{district}'. Say so."}
            args["sensor_ids"], name = sorted(inside), next(iter(inside.values()))
        result = self._run("air_overview", args, self._overview, *args.values())
        if name and "facts" in result:
            result["only_sensors_in_district"] = name
        return result

    def describe_data(self) -> dict[str, Any]:
        return self._run("describe_data", {}, self._describe_data)

    # ---- overview --------------------------------------------------------------

    def _overview(self, sensor_ids, pollutants, start_date, end_date, weeks_back) -> dict[str, Any]:
        keys = [self._pollutant(p) for p in pollutants] if pollutants else list(DEFAULT_POLLUTANTS)
        sensors = ([self._sensor(s) for s in dict.fromkeys(sensor_ids)] if sensor_ids else self._all_sensors())
        start, end = self._window(start_date, end_date, weeks_back)
        silent = [s for s in sensors if s.last_reading and s.last_reading < start]
        active = [s for s in sensors if s not in silent]
        rows, source = self.repo.measurements(start, end, {s.id for s in sensors})
        self._note_source(source)
        self.evidence.add_period(analysis.fmt_time(start), analysis.fmt_time(end))
        span = self._span(start, end)
        incomplete = self._read_incomplete(source)
        for s in active:
            self._add_sensor(s)
        faults = self._removed_faults(rows, active, start, end)

        shown: list[str] = [incomplete] if incomplete else []  # what the user sees if the model fails
        facts: list[str] = list(shown)  # what the model gets: no flat limit sentences after a partial read
        blocks = []
        for key in keys:
            block, lines, limit_line = self._pollutant_overview(key, active, rows, start, end, span, bool(incomplete))
            blocks.append(block)
            shown += lines
            facts += lines
            if limit_line:
                shown.append(("Uncertain, only from the records that were read: " if incomplete else "") + limit_line)
                if not incomplete:
                    facts.append(limit_line)
        not_reporting = [{"sensor_name": s.name, "last_reading": cet_date(s.last_reading).isoformat()} for s in silent]
        extra_lines = []
        if not_reporting:
            extra_lines.append("Stopped reporting before this period: "
                               + ", ".join(f"{r['sensor_name']} (last reading {r['last_reading']})"
                                           for r in not_reporting) + ".")
        removed = sum(quality.removed_count([m for m in rows if start <= m.time <= end], s.id) for s in active)
        if removed:
            extra_lines.append(f"Faulty readings removed before calculating: {removed}.")
        if not any(b.get("average_across_sensors") is not None for b in blocks):
            extra_lines.append(self._coverage_fact())
        self._facts([*shown, *extra_lines])
        return {
            "period": {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)},
            "filled_in_because_the_user_gave_none": {
                "pollutants": not pollutants, "all_sensors": not sensor_ids},
            "sensors_reporting": len(active),
            "pollutants": blocks,
            **({"sensors_not_reporting": not_reporting} if not_reporting else {}),
            **({"faulty_readings_removed": removed} if removed else {}),
            **({"faulty_readings": faults} if faults and len(faults) <= 2 else {}),
            "facts": [*facts, *extra_lines],
            **({"data_read_incomplete": True} if incomplete else {}),
        }

    def _pollutant_overview(self, key: str, sensors: list[Sensor], rows, start: datetime, end: datetime,
                            span: str, incomplete: bool) -> tuple[dict[str, Any], list[str], str | None]:
        info = self.limits["pollutants"][key]
        unit, name = info["unit"], info["name"]
        measuring = [s for s in sensors if not s.pollutants or key in s.pollutants]
        data = []
        for s in measuring:
            series = analysis.series_for(rows, s.id, key)
            summary = analysis.summarize(series, key, start, end, self.limits)
            if summary["status"] == "ok":
                data.append((s, series, summary))
        block: dict[str, Any] = {"pollutant": name, "unit": unit, "what_it_is": info["description"],
                                 "sensors_with_readings": len(data)}
        if not data:
            block["status"] = "no_data"
            return block, [f"{name}, {span}: no sensor has readings."], None
        enough = [d for d in data if d[2]["completeness_percent"] >= ENOUGH_PERCENT]
        thin = sorted((d for d in data if d[2]["completeness_percent"] < ENOUGH_PERCENT),
                      key=lambda d: -d[2]["completeness_percent"])
        thin_rows = [{"sensor_name": s.name, "completeness_percent": m["completeness_percent"],
                      "hours_with_reading": m["hours_with_reading"]} for s, _, m in thin]
        limit, limit_line = self._overview_limit(info, data, incomplete)
        if limit:
            block["limit"] = limit
        if not enough:
            # A handful of readings would still give a number: an "average" or a "highest sensor" from them
            # would read as a settled answer, so there is none.
            block.update({"status": "too_few_readings", "sensors_with_too_few_readings": thin_rows[:NAMED_SENSORS]})
            best = thin_rows[0]
            lines = [f"{name}, {span}: too few readings to say how the air was. Each of the {len(data)} sensor(s) with "
                     f"readings has them in under {ENOUGH_PERCENT}% of the hours (the most: {best['sensor_name']}, "
                     f"{best['hours_with_reading']} of {data[0][2]['hours_expected']} hours, "
                     f"{best['completeness_percent']}%), so no average and no highest sensor are given."]
            if latest := self._latest_day(data):
                block["single_latest_day_with_enough_readings"] = latest
                lines.append(self._latest_day_line(name, unit, latest))
            return block, lines, limit_line
        used = enough
        used.sort(key=lambda d: -d[2]["period_average"])

        def row(d) -> dict[str, Any]:
            return {"sensor_name": d[0].name, "period_average": d[2]["period_average"],
                    "completeness_percent": d[2]["completeness_percent"]}

        average = analysis.r1(mean(d[2]["period_average"] for d in used))
        block.update({"sensors_averaged": len(used), "average_across_sensors": average})
        if len(used) > 1:
            block.update({"highest_sensor": row(used[0]), "lowest_sensor": row(used[-1])})
            line = (f"{name}, {span}: average across {len(used)} sensors {average} {unit}; "
                    f"highest {used[0][0].name} {used[0][2]['period_average']} {unit}, "
                    f"lowest {used[-1][0].name} {used[-1][2]['period_average']} {unit}")
        else:  # nothing to rank: one sensor is not "the highest"
            block["only_sensor_in_the_average"] = row(used[0])
            line = f"{name}, {span}: {used[0][0].name} average {average} {unit}, the only sensor in this result"
        lines = [line + "."]
        if thin:
            # kept apart from the highest/lowest above, each with its own coverage, so it is never read as ranked
            block["left_out_of_the_average"] = {
                "sensor_names": [r["sensor_name"] for r in thin_rows[:NAMED_SENSORS]], "sensor_count": len(thin),
                "each_had_readings_in_less_than_percent_of_hours": ENOUGH_PERCENT,
                "percent_of_hours_with_readings": {r["sensor_name"]: r["completeness_percent"]
                                                   for r in thin_rows[:NAMED_SENSORS]}}
            listed = ", ".join(f"{r['sensor_name']} ({r['completeness_percent']}%)" for r in thin_rows[:NAMED_SENSORS])
            more = f" and {len(thin) - NAMED_SENSORS} more" if len(thin) > NAMED_SENSORS else ""
            lines.append(f"Not in the {name} average, and not ranked highest or lowest, because each had readings in "
                         f"less than {ENOUGH_PERCENT}% of the hours: {listed}{more}.")
        if latest := self._latest_day(data):
            block["single_latest_day_with_enough_readings"] = latest
            lines.append(self._latest_day_line(name, unit, latest))
        if not limit and info.get("checks") == []:
            block["no_limit"] = f"There is no EU limit value for {name}."
        self._chart(key, start, end, [(s, series) for s, series, _ in used], max_series=CHART_SENSORS)
        return block, lines, limit_line

    @staticmethod
    def _latest_day_line(name: str, unit: str, latest: dict[str, Any]) -> str:
        return (f"{name} on {latest['date']} alone, the latest day with enough readings: average across "
                f"{latest['sensors_with_enough_readings_that_day']} sensor(s) {latest['average_across_sensors']} {unit}.")

    @staticmethod
    def _latest_day(data) -> dict[str, Any] | None:
        """The newest CET day on which at least one sensor has enough hours for a daily value."""
        days: dict[Any, list[tuple[float, str]]] = {}
        for s, series, _ in data:
            for day, (value, _hours) in analysis.daily_means(series).items():
                if value is not None:
                    days.setdefault(day, []).append((value, s.name))
        if not days:
            return None
        day = max(days)
        values = days[day]
        top = max(values)
        return {"date": day.isoformat(), "sensors_with_enough_readings_that_day": len(values),
                "average_across_sensors": analysis.r1(mean(v for v, _ in values)),
                **({"highest_sensor": {"sensor_name": top[1], "daily_average": analysis.r1(top[0])}}
                   if len(values) > 1 else {"only_sensor_that_day": top[1]})}

    @staticmethod
    def _overview_limit(info, data, incomplete: bool) -> tuple[dict[str, Any] | None, str | None]:
        """The limit check across sensors, counting those that could not be judged at all, so that
        'exceeded at one sensor' is never read as 'the others stayed below'."""
        checks = info.get("checks") or []
        if not checks:
            return None, None
        check = next((c for c in checks if c["in_force"] == "now"), checks[0])
        hourly = check["averaging"] == "hour"
        above, below, unchecked = [], 0, 0
        for s, _, summary in data:
            result = next(c for c in summary["limit_checks"] if c["rule"] == check["label"])
            evaluated = result["hours_evaluated"] if hourly else result["days_evaluated"]
            count = result["hours_above"] if hourly else result["days_above"]
            if not evaluated:
                unchecked += 1
            elif count:
                above.append({"sensor_name": s.name, ("hours_above" if hourly else "days_above"): count})
            else:
                below += 1
        above.sort(key=lambda r: -(r.get("days_above") or r.get("hours_above") or 0))
        if above:
            verdict = "above_limit_at_some_sensors"
        elif below:
            verdict = "no_sensor_above_on_the_days_that_could_be_checked"
        else:
            verdict = "cannot_be_checked"
        out: dict[str, Any] = {
            "rule": check["label"], "in_force": check["in_force"], "limit": check["value"],
            "counts_cover": "every hour of the whole period" if hourly else "every day of the whole period",
            "verdict": verdict + (analysis.IN_RECORDS_READ if incomplete else ""),
            "sensors_above_count": len(above), "sensors_above": above[:NAMED_SENSORS],
            "sensors_checked_and_not_above": below, "sensors_with_too_few_readings_to_check": unchecked,
            **({"certain": False} if incomplete else {}),
        }
        unit_name = "hour(s)" if hourly else "day(s)"
        listed = ", ".join(f"{r['sensor_name']} on {r.get('days_above', r.get('hours_above'))} {unit_name}"
                           for r in above[:NAMED_SENSORS])
        line = (f"{check['label']}, over the whole period: above at {len(above)} sensor(s)"
                + (f" ({listed})" if listed else "")
                + f", checked and not above at {below}, too few readings to check at {unchecked}.")
        return out, line

    # ---- the data itself ---------------------------------------------------------

    def _describe_data(self) -> dict[str, Any]:
        catalogue = json.loads((self.settings.knowledge_dir / "data_catalogue.json").read_text())
        datasets, facts = [], []
        for key, entry in catalogue["datasets"].items():
            available = self.repo.has(key)
            row: dict[str, Any] = {"dataset": DATASETS[key].title, "catalogue_id": DATASETS[key].catalog_id,
                                   "available_in_this_app": available, "holds": entry["holds"],
                                   "fields": entry["fields"], "units": entry["units"],
                                   "update_pattern": entry["updates"]}
            if available:
                try:
                    row.update(self._dataset_state(key))
                except (DataSourceError, DatasetNotConfigured) as exc:
                    row["could_not_be_read"] = True
                    self.evidence.warn(self._text("not_retrieved", error=exc))
            elif entry.get("if_missing"):
                row["instead"] = entry["if_missing"]
            datasets.append(row)
            state = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in row.items()
                              if k in ("records_listed", "first_day", "last_day", "sensors_in_the_data"))
            facts.append(f"{row['dataset']} ({'available' if available else 'not available'})"
                         + (f": {state}." if state else "."))
        self._facts(facts)
        return {"source": catalogue["source"], "owner_and_licence": catalogue["owner_and_licence"],
                "data_origin": ("synthetic sample files" if self.settings.data_mode == "sample"
                                else "live from the DS2 Connector"),
                "times": catalogue["times"], "datasets": datasets, "facts": facts}

    def _dataset_state(self, key: str) -> dict[str, Any]:
        """What can be counted for one dataset right now, with as few requests as possible."""
        if key == "air_measurements":
            first, last, source = self.repo.time_range()
            if source:
                self._note_source(source)
            sensors = self._all_sensors()
            intervals = sorted(s.interval_minutes for s in sensors if s.interval_minutes)
            measured = {p: sum(p in s.pollutants for s in sensors) for p in POLLUTANTS}
            return {**({"first_day": cet_date(first).isoformat()} if first else {}),
                    **({"last_day": cet_date(last).isoformat()} if last else {}),
                    "sensors_in_the_data": len(sensors),
                    **({"sensors_measuring_each_pollutant": measured} if any(measured.values()) else {}),
                    **({"minutes_between_readings": {"shortest_typical": intervals[0],
                                                     "longest_typical": intervals[-1]}} if intervals else {})}
        if key == "traffic_counts":
            first, last, source = self.repo.traffic_range()
            if source:
                self._note_source(source)
            return {**({"first_day": cet_date(first).isoformat()} if first else {}),
                    **({"last_day": cet_date(last).isoformat()} if last else {})}
        loaders = {"air_sensors": self.repo.sensors, "traffic_counters": self.repo.traffic_counters,
                   "city_districts": self.repo.districts, "settlements": self.repo.settlements,
                   "streets": self.repo.streets, "bike_stations": self.repo.bike_stations}
        if key not in loaders:
            return {}
        items, source = loaders[key]()
        self._note_source(source)
        return {"records_listed": len(items)}
