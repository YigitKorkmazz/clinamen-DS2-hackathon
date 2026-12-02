"""The agent's tools as plain Python, independent of any agent framework.

Each tool fetches through the repository, computes with analysis.py, records
provenance/charts/warnings in Evidence, and returns a compact dict for the
model. Errors come back as {"error": ...} so a small model can recover.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Any

from app import analysis
from app.config import Settings
from app.connector import DataSourceError
from app.datasets import DatasetNotConfigured
from app.provenance import ChartSeries, ChartSpec, Evidence
from app.repository import AirQualityRepository, Sensor, fold, normalize_pollutant

HOURLY_CHART_MAX_DAYS = 2
MAX_COMPARED_SENSORS = 8


NULL_STRINGS = {"", "null", "none", "undefined", "nan", "n/a"}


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
    if isinstance(value, str):
        value = [v for v in value.replace(";", ",").split(",")]
    ids = [str(v).strip() for v in value if clean(v) is not None]
    return ids or None


class AirQualityTools:
    def __init__(self, repo: AirQualityRepository, settings: Settings, evidence: Evidence):
        self.repo = repo
        self.settings = settings
        self.evidence = evidence
        self.limits = analysis.load_limits(settings.knowledge_dir)

    # ---- tools --------------------------------------------------------------

    def find_sensors(self, pollutant: str | None = None, place: str | None = None) -> dict[str, Any]:
        pollutant, place = clean(pollutant), clean(place)
        return self._run("find_sensors", {"pollutant": pollutant, "place": place}, self._find_sensors, pollutant, place)

    def summarize_air_quality(
        self, sensor_id: str, pollutant: str, start_date: str | None = None, end_date: str | None = None
    ) -> dict[str, Any]:
        start_date, end_date = clean(start_date), clean(end_date)
        args = {"sensor_id": sensor_id, "pollutant": pollutant, "start_date": start_date, "end_date": end_date}
        return self._run("summarize_air_quality", args, self._summarize, sensor_id, pollutant, start_date, end_date)

    def compare_sensors(
        self,
        pollutant: str,
        sensor_ids: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        sensor_ids, start_date, end_date = clean_ids(sensor_ids), clean(start_date), clean(end_date)
        args = {"pollutant": pollutant, "sensor_ids": sensor_ids, "start_date": start_date, "end_date": end_date}
        return self._run("compare_sensors", args, self._compare, pollutant, sensor_ids, start_date, end_date)

    # ---- implementations ----------------------------------------------------

    def _find_sensors(self, pollutant: str | None, place: str | None) -> dict[str, Any]:
        sensors = self._all_sensors()
        notes = []
        if pollutant:
            key = self._pollutant(pollutant)
            known = [s for s in sensors if not s.pollutants or key in s.pollutants]
            if len(known) < len(sensors):
                notes.append(f"{len(sensors) - len(known)} sensor(s) do not measure {key} and were left out.")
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

    def _summarize(self, sensor_id, pollutant, start_date, end_date) -> dict[str, Any]:
        key = self._pollutant(pollutant)
        sensor = self._sensor(sensor_id)
        self._check_measures(sensor, key)
        self.evidence.add_sensor(sensor.public())
        start, end = self._window(start_date, end_date)
        rows, source = self.repo.measurements(start, end, {sensor.id})
        self._note_source(source)
        series = analysis.series_for(rows, sensor.id, key)
        summary = analysis.summarize(series, key, start, end, self.limits)
        self._note_completeness(sensor, summary)
        self._chart(key, start, end, [(sensor, series)])
        return {"sensor": sensor.public(), "summary": summary, "pollutant_info": self._info(key)}

    def _compare(self, pollutant, sensor_ids, start_date, end_date) -> dict[str, Any]:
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
        start, end = self._window(start_date, end_date)
        rows, source = self.repo.measurements(start, end, {s.id for s in sensors})
        self._note_source(source)

        summaries, chart_input = [], []
        for s in sensors:
            series = analysis.series_for(rows, s.id, key)
            summary = analysis.summarize(series, key, start, end, self.limits)
            self._note_completeness(s, summary)
            summaries.append((s.id, summary))
            chart_input.append((s, series))
            self.evidence.add_sensor(s.public())
        ranking = analysis.rank(summaries)
        names = {s.id: s.name for s in sensors}
        for row in ranking["ranking_by_average"]:
            row["sensor_name"] = names[row["sensor_id"]]
        if not ranking["comparison_is_complete"]:
            self.evidence.warn(
                "Comparison is not complete: some sensors have too few readings "
                f"({', '.join(ranking['sensors_with_low_completeness'])})."
            )
        self._chart(key, start, end, chart_input)
        return {
            "pollutant_info": self._info(key),
            "period": {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)},
            **ranking,
            **({"skipped_sensors_not_measuring_this": skipped} if skipped else {}),
        }

    # ---- helpers --------------------------------------------------------------

    def _run(self, name, args, fn, *fn_args) -> dict[str, Any]:
        self.evidence.tool_calls.append({"tool": name, "args": {k: v for k, v in args.items() if v is not None}})
        try:
            return fn(*fn_args)
        except ToolError as exc:
            return {"error": str(exc)}
        except (DataSourceError, DatasetNotConfigured) as exc:
            self.evidence.warn(f"Data could not be retrieved: {exc}")
            return {"error": f"Data could not be retrieved: {exc}"}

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
            raise ToolError(f"Unknown pollutant '{name}'. Use one of: pm10, pm25, no2, o3.")
        return key

    def _check_measures(self, sensor: Sensor, key: str) -> None:
        if sensor.pollutants and key not in sensor.pollutants:
            raise ToolError(
                f"Sensor {sensor.id} ({sensor.name}) does not measure {key}; it measures {', '.join(sensor.pollutants)}."
            )

    def _window(self, start_date: str | None, end_date: str | None) -> tuple[datetime, datetime]:
        def parse(value: str, label: str) -> datetime:
            try:
                return datetime.strptime(value.strip()[:10], "%Y-%m-%d").replace(tzinfo=UTC)
            except ValueError:
                raise ToolError(f"{label} must be a date like 2026-11-20, got '{value}'.") from None

        days = self.settings.default_window_days
        if not start_date and not end_date:
            start, end, source = self.repo.default_window()
            if source:
                self._note_source(source)
            return start, end
        if end_date:
            end = datetime.combine(parse(end_date, "end_date").date(), time(23, 59, 59), UTC)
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
        pct = summary.get("completeness_percent", 0)
        if pct < analysis.COMPARABLE_COMPLETENESS * 100:
            self.evidence.warn(f"{sensor.name} has readings for only {pct}% of the hours in the period.")
        self.evidence.add_period(summary["period"]["start"], summary["period"]["end"])

    def _chart(self, key: str, start: datetime, end: datetime, data: list[tuple[Sensor, list]]) -> None:
        info = self.limits["pollutants"][key]
        granularity = "hour" if end - start <= timedelta(days=HOURLY_CHART_MAX_DAYS) else "day"
        check = info.get("check") or {}
        show_limit = (check.get("averaging") == "day" and granularity == "day") or (
            check.get("averaging") == "hour" and granularity == "hour"
        )
        self.evidence.charts.append(
            ChartSpec(
                title=f"{info['name']} - {'hourly values' if granularity == 'hour' else 'daily averages'}",
                unit=info["unit"],
                granularity=granularity,
                series=[ChartSeries(name=s.name, points=analysis.chart_points(series, granularity)) for s, series in data],
                limit_value=check.get("value") if show_limit else None,
                limit_label=check.get("label") if show_limit else None,
            )
        )
