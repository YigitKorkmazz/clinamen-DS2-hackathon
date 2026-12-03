"""The agent's tools as plain Python, independent of any agent framework.

Each tool fetches through the repository, computes with analysis.py, records
provenance/charts/warnings/facts in Evidence, and returns a compact dict for
the model. Every result carries "facts": sentences written by code that state
what the numbers mean, so the model only has to rephrase, not interpret.
Errors come back as {"error": ...} so a small model can recover.

With a request frame (see clarify.py) the analysis tools also act as the gate
for clarifying questions: they use the details the user settled, and refuse to
run while a needed detail is missing, so a measurement analysis never starts
on a guess.
"""

import re
from datetime import datetime, timedelta
from typing import Any

from app import analysis
from app.config import Settings
from app.connector import DataSourceError
from app.datasets import DatasetNotConfigured
from app.clarify import SLOT_NAMES, DataScope, Frame
from app.provenance import ChartSeries, ChartSpec, Evidence
from app.repository import AirQualityRepository, Sensor, fold, normalize_pollutant
from app.timeutil import cet_date, day_end, day_start

HOURLY_CHART_MAX_DAYS = 2
MAX_COMPARED_SENSORS = 8
MAX_WEEKS_BACK = 52
NULL_STRINGS = {"", "null", "none", "undefined", "nan", "n/a"}
HOURLY_PEAK_CHART_MAX_DAYS = 14
RANK_BY_ALIASES = {
    "period_average": "period_average", "average": "period_average", "mean": "period_average", "avg": "period_average",
    "highest_hourly": "highest_hourly", "highest": "highest_hourly", "peak": "highest_hourly", "max": "highest_hourly",
    "maximum": "highest_hourly", "highest_single": "highest_hourly", "single": "highest_hourly",
}


class ToolError(Exception):
    pass


def clean(value):
    """Small models often send "null" or "" for optional arguments."""
    if isinstance(value, str) and value.strip().lower() in NULL_STRINGS:
        return None
    return value


def clean_ids(value) -> list[str] | None:
    value = clean(value)
    if value is None:
        return None
    if isinstance(value, str):  # "5401, 5402", "['5401', '5402']", '["5401"]' ...
        value = re.findall(r"[^\s\[\]'\",;]+", value)
    ids = [str(v).strip().strip("[]'\" ") for v in value if clean(v) is not None]
    ids = [i for i in ids if i and i.lower() not in ("all", "*", "every", "any")]  # "all" = omit the list
    return ids or None


def clean_int(value) -> int | None:
    value = clean(value)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"weeks_before_latest must be a whole number like 0 or 1, got '{value}'.") from None


def clean_rank_by(value) -> str | None:
    value = clean(value)
    if value is None:
        return None
    key = RANK_BY_ALIASES.get(fold(str(value)).strip().replace(" ", "_"))
    if key is None:
        raise ToolError(f"rank_by must be 'period_average' or 'highest_hourly', got '{value}'.")
    return key


class AirQualityTools:
    def __init__(
        self,
        repo: AirQualityRepository,
        settings: Settings,
        evidence: Evidence,
        question: str = "",
        frame: Frame | None = None,
        scope: DataScope | None = None,
    ):
        self.repo = repo
        self.settings = settings
        self.evidence = evidence
        self.limits = analysis.load_limits(settings.knowledge_dir)
        self.frame = frame
        self.scope = scope
        self.refused: set[str] = set()  # details an analysis tool found missing in this run
        self.analysis_ran = False
        # Without a frame: dates written in the question; the tools refuse to silently use another period.
        dates = sorted(set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", question))) if frame is None else []
        self.question_dates = (dates[0], dates[-1]) if dates else None

    # ---- tools --------------------------------------------------------------

    def find_sensors(self, pollutant: str | None = None, place: str | None = None) -> dict[str, Any]:
        pollutant, place = clean(pollutant), clean(place)
        return self._run("find_sensors", {"pollutant": pollutant, "place": place}, self._find_sensors, pollutant, place)

    def summarize_air_quality(
        self,
        sensor_id: str,
        pollutant: str,
        start_date: str | None = None,
        end_date: str | None = None,
        weeks_before_latest: int | None = None,
    ) -> dict[str, Any]:
        args = {
            "sensor_id": sensor_id,
            "pollutant": pollutant,
            "start_date": clean(start_date),
            "end_date": clean(end_date),
            "weeks_before_latest": clean(weeks_before_latest),
        }
        if refusal := self._normalize(args) or self._gate("summarize_air_quality", args):
            return refusal
        return self._run("summarize_air_quality", args, self._summarize, *args.values())

    def compare_sensors(
        self,
        pollutant: str,
        sensor_ids: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        weeks_before_latest: int | None = None,
        rank_by: str | None = None,
    ) -> dict[str, Any]:
        try:
            rank_key = clean_rank_by(rank_by)
        except ToolError as exc:
            return {"error": str(exc)}
        args = {
            "pollutant": pollutant,
            "sensor_ids": clean_ids(sensor_ids),
            "start_date": clean(start_date),
            "end_date": clean(end_date),
            "weeks_before_latest": clean(weeks_before_latest),
            "rank_by": rank_key,
        }
        if refusal := self._normalize(args) or self._gate("compare_sensors", args):
            return refusal
        args["rank_by"] = args["rank_by"] or "period_average"
        return self._run("compare_sensors", args, self._compare, *args.values())

    @staticmethod
    def _normalize(args: dict[str, Any]) -> dict[str, Any] | None:
        """Small models send numbers as strings; record what is actually used."""
        try:
            args["weeks_before_latest"] = clean_int(args.get("weeks_before_latest"))
        except ToolError as exc:
            return {"error": str(exc)}
        return None

    # ---- the clarification gate ------------------------------------------------

    def _gate(self, tool: str, args: dict[str, Any]) -> dict[str, Any] | None:
        """Apply the user's settled details to the arguments (in place). If a detail the
        analysis needs is missing, return a refusal for the model instead: nothing is fetched
        or computed. Free text must be interpreted and validated before it reaches this gate."""
        f = self.frame
        if f is None:
            return None
        if f.intent == "inventory":
            return {"error": "The user only asked which sensors exist. Use find_sensors and answer; no measurements are needed."}
        if tool == "compare_sensors" and f.intent == "single" and len(f.sensors) == 1:
            return {"error": f"The user asked about one sensor ({f.sensors[0]}). Use summarize_air_quality for it."}
        if tool == "summarize_air_quality" and f.intent == "compare":
            return {"error": "The user asked to compare sensors. Use compare_sensors for the settled sensor scope."}
        missing: list[str] = []

        if f.period:
            args.update({"start_date": None, "end_date": None, "weeks_before_latest": None, **f.period.tool_args()})
        else:
            missing.append("period")

        asked = normalize_pollutant(str(args.get("pollutant") or ""))
        if f.pollutants:
            if asked not in f.pollutants:
                if len(f.pollutants) > 1:
                    names = ", ".join(self.limits["pollutants"][p]["name"] for p in f.pollutants)
                    return {"error": f"The user asked about {names}. Call the tool once for each of them."}
                args["pollutant"] = f.pollutants[0]
        else:
            missing.append("pollutant")

        if tool == "summarize_air_quality":
            if f.sensors:
                try:
                    chosen = self._sensor(args["sensor_id"]).id
                except ToolError:
                    chosen = None
                if chosen not in f.sensors:
                    if len(f.sensors) > 1:
                        return {"error": f"The user asked about sensors {', '.join(f.sensors)}. Use one of those."}
                    args["sensor_id"] = f.sensors[0]
            elif f.intent == "single":
                missing.append("sensor")
        else:
            args["sensor_ids"] = list(f.sensors) or None
            if f.metric:
                args["rank_by"] = f.metric
            elif f.ranks_sensors:
                missing.append("metric")

        if not missing:
            return None
        self.refused.update(missing)
        return {
            "error": "Not run: the user has not said which " + " or ".join(SLOT_NAMES[m] for m in missing)
            + " they mean, and you must not choose for them.",
            "missing_information": missing,
            "next_step": f'Call ask_user with slot "{missing[0]}".',
        }

    # ---- implementations ----------------------------------------------------

    def _find_sensors(self, pollutant: str | None, place: str | None) -> dict[str, Any]:
        sensors = self._all_sensors()
        notes = []
        if pollutant:
            key = self._pollutant(pollutant)
            known = [s for s in sensors if not s.pollutants or key in s.pollutants]
            if len(known) < len(sensors):
                notes.append(f"{len(sensors) - len(known)} sensor(s) do not measure {key} and were left out.")
            if not known:
                notes.append(f"No sensor measures {key}.")
            sensors = known
        if place:
            wanted = fold(place)
            matched = [s for s in sensors if wanted in fold(f"{s.name} {s.area or ''} {s.id}")]
            if matched:
                sensors = matched
            else:
                notes.append(f"No sensor name or area matches '{place}'; listing all sensors instead.")
        for s in sensors:
            self.evidence.add_sensor(s.public())
        return {"sensors": [s.public() for s in sensors], "notes": notes}

    def _summarize(self, sensor_id, pollutant, start_date, end_date, weeks_back) -> dict[str, Any]:
        key = self._pollutant(pollutant)
        sensor = self._sensor(sensor_id)
        self.evidence.add_sensor(sensor.public())
        self._check_measures(sensor, key)
        start, end = self._window(start_date, end_date, weeks_back)
        rows, source = self.repo.measurements(start, end, {sensor.id})
        self._note_source(source)
        series = analysis.series_for(rows, sensor.id, key)
        summary = analysis.summarize(series, key, start, end, self.limits)
        self.evidence.add_period(summary["period"]["start"], summary["period"]["end"])
        facts = analysis.summary_facts(sensor.name, summary)
        incomplete = self._read_incomplete(source)
        if incomplete:
            facts.insert(0, incomplete)
        if summary["status"] == "no_data":
            facts.append(self._coverage_fact())
            self.evidence.warn(f"{sensor.name} has no {summary['pollutant']} readings in this period.")
        else:
            self._note_completeness(sensor, summary)
            self._chart(key, start, end, [(sensor, series)])
        self._facts(facts)
        return {
            "sensor": sensor.public(),
            "summary": summary,
            "facts": facts,
            "pollutant_info": self._info(key),
            **({"data_read_incomplete": True} if incomplete else {}),
        }

    def _compare(self, pollutant, sensor_ids, start_date, end_date, weeks_back, rank_by="period_average") -> dict[str, Any]:
        key = self._pollutant(pollutant)
        if sensor_ids:
            sensors = [self._sensor(sid) for sid in sensor_ids[:MAX_COMPARED_SENSORS]]
        else:
            sensors = [s for s in self._all_sensors() if not s.pollutants or key in s.pollutants]
            sensors = sensors[:MAX_COMPARED_SENSORS]
        skipped = [s.id for s in sensors if s.pollutants and key not in s.pollutants]
        sensors = [s for s in sensors if s.id not in skipped]
        if len(sensors) < 2:
            raise ToolError(f"Need at least two sensors that measure {key} to compare.")
        start, end = self._window(start_date, end_date, weeks_back)
        rows, source = self.repo.measurements(start, end, {s.id for s in sensors})
        self._note_source(source)

        summaries, chart_input = [], []
        for s in sensors:
            series = analysis.series_for(rows, s.id, key)
            summary = analysis.summarize(series, key, start, end, self.limits)
            if summary["status"] == "ok":
                self._note_completeness(s, summary)
                chart_input.append((s, series))
            summaries.append((s.id, summary))
            self.evidence.add_sensor(s.public())
        period = summaries[0][1]["period"]
        self.evidence.add_period(period["start"], period["end"])
        ranking = analysis.rank(summaries, rank_by)
        names = {s.id: s.name for s in sensors}
        rows = analysis.ranking_rows(ranking)
        for row in rows:
            row["sensor_name"] = names[row["sensor_id"]]
        facts = self._ranking_facts(key, period, ranking, names, summaries)
        incomplete = self._read_incomplete(source)
        if incomplete:
            facts.insert(0, incomplete)
        if not rows:
            facts.append(self._coverage_fact())
        if not ranking["comparison_is_complete"]:
            weak = ranking["sensors_with_low_completeness"] + ranking["sensors_without_data"]
            self.evidence.warn(
                "Comparison is not complete: some sensors have too few readings ("
                + ", ".join(names[sid] for sid in weak) + ")."
            )
        if chart_input:
            # a ranking by single hourly values is only visible on an hourly chart
            hourly = rank_by == "highest_hourly" and end - start <= timedelta(days=HOURLY_PEAK_CHART_MAX_DAYS)
            self._chart(key, start, end, chart_input, force_hourly=hourly)
        self._facts(facts)
        return {
            "period": period,
            **ranking,
            "facts": facts,
            "pollutant_info": self._info(key),
            **({"data_read_incomplete": True} if incomplete else {}),
            **({"skipped_sensors_not_measuring_this": skipped} if skipped else {}),
        }

    def _ranking_facts(self, key, period, ranking, names, summaries) -> list[str]:
        unit = self.limits["pollutants"][key]["unit"]
        name = self.limits["pollutants"][key]["name"]
        span = f"{period['start']} to {period['end']} ({period['days']} days)"
        rows = analysis.ranking_rows(ranking)
        if not rows:
            return [f"No sensor has {name} readings from {span}, so no comparison is possible."]
        if ranking["ranked_by"] == "highest_hourly":
            facts = [
                f"Ranking by the single highest hourly value, {name}, {span}: "
                + "; ".join(
                    f"{i}. {r['sensor_name']} {r['highest_hourly']['value']} {unit} at {r['highest_hourly']['time']} "
                    f"({r['completeness_percent']}% of hours)"
                    for i, r in enumerate(rows, 1)
                )
                + ".",
                "These are single hourly readings, not averages: one short spike can put a sensor first. "
                "This ranking says nothing about the average level.",
            ]
        else:
            facts = [
                f"Ranking by period average, {name}, {span}: "
                + "; ".join(
                    f"{i}. {r['sensor_name']} {r['period_average']} {unit} ({r['completeness_percent']}% of hours)"
                    for i, r in enumerate(rows, 1)
                )
                + "."
            ]
        if ranking["comparison_is_complete"]:
            facts.append("The comparison is complete: every sensor has readings for at least 75% of the hours.")
        else:
            weak = ranking["sensors_with_low_completeness"] + ranking["sensors_without_data"]
            facts.append(
                "The comparison is NOT complete: "
                + ", ".join(names[sid] for sid in weak)
                + " have readings for fewer than 75% of the hours, so their place in the ranking is uncertain."
            )
        for sid, s in summaries:  # limit checks, sensor by sensor
            if s["status"] == "ok":
                facts.extend(f for f in analysis.summary_facts(names[sid], s)[3:] if not f.startswith("Days with"))
        return facts

    # ---- helpers --------------------------------------------------------------

    def _run(self, name, args, fn, *fn_args) -> dict[str, Any]:
        self.evidence.tool_calls.append({"tool": name, "args": {k: v for k, v in args.items() if v is not None}})
        try:
            result = fn(*fn_args)
            if name != "find_sensors":
                self.analysis_ran = True
            return result
        except ToolError as exc:
            return {"error": str(exc)}
        except (DataSourceError, DatasetNotConfigured) as exc:
            self.evidence.warn(f"Data could not be retrieved: {exc}")
            return {"error": f"Data could not be retrieved: {exc}"}

    @staticmethod
    def _read_incomplete(source) -> str | None:
        """Said first in the facts when the Connector read stopped early: every figure below it
        (averages, days over the limit, completeness) may then be off and must be presented that way."""
        if not source.truncated:
            return None
        total = source.total_available or "more"
        return (
            f"WARNING: only {source.records} of {total} records of the measurement data could be read, "
            "so the figures below may be incomplete or wrong. Tell the user this before anything else and "
            "do not present counts of days over a limit as certain."
        )

    def _facts(self, facts: list[str]) -> None:
        for f in facts:
            if f not in self.evidence.key_facts:
                self.evidence.key_facts.append(f)

    def _coverage_fact(self) -> str:
        first, last, source = self.repo.time_range()
        if source:
            self._note_source(source)
        if not first:
            return "The measurement dataset returned no readings at all."
        return f"The measurement dataset has readings from {analysis.fmt_time(first)} to {analysis.fmt_time(last)}."

    def _all_sensors(self) -> list[Sensor]:
        sensors, source = self.repo.sensors()
        self._note_source(source)
        if not sensors:
            raise ToolError("The sensor dataset returned no sensors.")
        return sensors

    def _sensor(self, sensor_id: str) -> Sensor:
        sensors = self._all_sensors()
        wanted = fold(str(sensor_id).strip())
        for s in sensors:
            if fold(s.id) == wanted:
                return s
        matches = [s for s in sensors if wanted and wanted in fold(f"{s.name} {s.area or ''}")]
        if len(matches) == 1:
            return matches[0]
        valid = ", ".join(f"{s.id} ({s.name})" for s in sensors)
        raise ToolError(f"Unknown sensor '{sensor_id}'. Valid sensor ids: {valid}")

    def _pollutant(self, name: str) -> str:
        key = normalize_pollutant(str(name))
        if key is None:
            raise ToolError(f"Unknown pollutant '{name}'. Use one of: pm10, pm25, no2, o3, pm1.")
        return key

    def _check_measures(self, sensor: Sensor, key: str) -> None:
        if sensor.pollutants and key not in sensor.pollutants:
            raise ToolError(
                f"Sensor {sensor.id} ({sensor.name}) does not measure {self.limits['pollutants'][key]['name']}; "
                f"it measures {', '.join(sensor.pollutants)}. Tell the user; do not answer with another pollutant."
            )

    def _window(self, start_date, end_date, weeks_back) -> tuple[datetime, datetime]:
        """Resolve the period. weeks_before_latest counts whole 7-day weeks back
        from the newest reading, so the model never does date arithmetic."""

        def parse(value: str, label: str) -> datetime:
            try:
                return day_start(datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date())
            except ValueError:
                raise ToolError(f"{label} must be a date like 2026-11-20, got '{value}'.") from None

        days = self.settings.default_window_days
        weeks = clean_int(weeks_back)
        if self.question_dates and not (start_date or end_date):
            first, last = self.question_dates
            raise ToolError(
                f"The user asked about {first}" + (f" to {last}" if last != first else "")
                + f". Call again with start_date={first} and end_date={last}."
            )
        if start_date or end_date:
            if weeks:  # 0 is the default; small models often send it along with dates
                raise ToolError("Give either weeks_before_latest or dates, not both.")
            weeks = None
        if weeks is not None or (not start_date and not end_date):
            weeks = weeks or 0
            if not 0 <= weeks <= MAX_WEEKS_BACK:
                raise ToolError(f"weeks_before_latest must be between 0 and {MAX_WEEKS_BACK}.")
            start, end, source = self.repo.default_window()
            if source:
                self._note_source(source)
            shift = timedelta(days=7 * weeks)
            return start - shift, end - shift if weeks == 0 else _end_of_day(end - shift)
        if end_date:
            end = _end_of_day(parse(end_date, "end_date"))
        else:
            end = parse(start_date, "start_date") + timedelta(days=days) - timedelta(seconds=1)
        start = parse(start_date, "start_date") if start_date else end - timedelta(days=days) + timedelta(seconds=1)
        if end <= start:
            raise ToolError("end_date must be after start_date.")
        if end - start > timedelta(days=62):
            raise ToolError("Please ask for at most about two months at a time.")
        return start, end

    def _info(self, key: str) -> dict[str, Any]:
        info = self.limits["pollutants"][key]
        return {"name": info["name"], "what_it_is": info["description"], "unit": info["unit"], "limits": info["limits"]}

    def _note_source(self, source) -> None:
        self.evidence.add_source(source)
        if source.truncated:
            self.evidence.warn(
                f"Only part of '{source.dataset}' was read ({source.records} of "
                f"{source.total_available or 'unknown'} records); results may be incomplete."
            )

    def _note_completeness(self, sensor: Sensor, summary: dict[str, Any]) -> None:
        pct = summary["completeness_percent"]
        if pct < analysis.COMPARABLE_COMPLETENESS * 100:
            self.evidence.warn(f"{sensor.name} has readings for only {pct}% of the hours in the period.")

    def _chart(self, key: str, start: datetime, end: datetime, data: list[tuple[Sensor, list]], force_hourly: bool = False) -> None:
        info = self.limits["pollutants"][key]
        granularity = "hour" if force_hourly or end - start <= timedelta(days=HOURLY_CHART_MAX_DAYS) else "day"
        # Prefer the limit in force now; fall back to the 2030 one (its label says so).
        matching = [c for c in info.get("checks", []) if c["averaging"] == granularity]
        check = next((c for c in matching if c["in_force"] == "now"), matching[0] if matching else None)
        self.evidence.charts.append(
            ChartSpec(
                title=f"{info['name']} - {'hourly values' if granularity == 'hour' else 'daily averages'}",
                unit=info["unit"],
                granularity=granularity,
                series=[ChartSeries(name=s.name, points=analysis.chart_points(series, granularity)) for s, series in data],
                limit_value=check["value"] if check else None,
                limit_label=check["label"] if check else None,
            )
        )


def _end_of_day(t: datetime) -> datetime:
    """The last second of the CET day that `t` falls on."""
    return day_end(cet_date(t))
