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

from app import analysis, quality, traffic_analysis
from app.config import Settings
from app.connector import DataSourceError
from app.datasets import DatasetNotConfigured
from app import evidence_text
from app.clarify import SLOT_NAMES, DataScope, Frame
from app.context_tools import ContextTools, MIN_OVERLAP_DAYS
from app.geo import contains, distance_km
from app.overview import OverviewTools
from app.provenance import ChartSeries, ChartSpec, Evidence
from app.repository import AirQualityRepository, District, Sensor, TrafficCounter, fold, normalize_pollutant
from app.timeutil import cet_date, day_end, day_start
from app.tool_args import ToolError, clean, clean_ids
from app.standards import reference_result

HOURLY_CHART_MAX_DAYS = 2
MAX_CHART_SENSORS = 8  # presentation only: comparisons always include every sensor
MAX_MODEL_ROWS = 10  # longer rankings reach the model as the leading rows plus the last one
LEADING_ROWS = 5
MIN_RANKED_PERCENT = 25  # derived sensor lists: below this share of hours a sensor is named, not ranked
MAX_WEEKS_BACK = 52
HOURLY_PEAK_CHART_MAX_DAYS = 14
LIMIT_WORDS = re.compile(r"\blimit\b|target value", re.IGNORECASE)
UNIT_CAVEAT = ("Units: the data does not state them; the readings are assumed to be in µg/m³, which the pilot has "
               "not confirmed yet. Every limit result here holds only if that assumption is right.")
RANK_BY_ALIASES = {
    "period_average": "period_average", "average": "period_average", "mean": "period_average", "avg": "period_average",
    "highest_hourly": "highest_hourly", "highest": "highest_hourly", "peak": "highest_hourly", "max": "highest_hourly",
    "maximum": "highest_hourly", "highest_single": "highest_hourly", "single": "highest_hourly",
}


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


# No "not" or "no": the translator insists on a plain negation for those.
UNCERTAIN_LIMIT = "Uncertain, only from the records that were read: "
# Ends the sentence that counts thin sensors past MAX_MODEL_ROWS judged and not above a limit: a limit result
# too, so after a partial read it is marked like the sentence of each sensor (see _limit_facts).
QUIET_SENSORS = " more sensor(s) were judged against the limits and were not above them."


class AirQualityTools(OverviewTools, ContextTools):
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

    def get_air_quality_standards(self, pollutant: str | None = None) -> dict[str, Any]:
        if self.frame and self.frame.intent == "standards":
            keys = self.frame.pollutants or list(self.limits["pollutants"])
        else:
            try:
                keys = [self._pollutant(pollutant)] if pollutant else list(self.limits["pollutants"])
            except ToolError as exc:
                return {"error": str(exc)}
        return self._run("get_air_quality_standards", {"pollutants": keys}, self._standards, keys)

    def _standards(self, keys: list[str]) -> dict[str, Any]:
        result = reference_result(self.settings, keys)
        if result["reference"] not in self.evidence.references:
            self.evidence.references.append(result["reference"])
        self._facts(result["facts"])
        return result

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

    def check_traffic(
        self,
        pollutant: str,
        sensor_id: str | list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        weeks_before_latest: int | None = None,
    ) -> dict[str, Any]:
        args = {
            "pollutant": pollutant,
            "sensor_ids": clean_ids(sensor_id),
            "start_date": clean(start_date),
            "end_date": clean(end_date),
            "weeks_before_latest": clean(weeks_before_latest),
        }
        if refusal := self._normalize(args) or self._gate("check_traffic", args):
            return refusal
        return self._run("check_traffic", args, self._check_traffic, *args.values())

    def compare_districts(
        self,
        pollutant: str,
        start_date: str | None = None,
        end_date: str | None = None,
        weeks_before_latest: int | None = None,
        rank_by: str | None = None,
        include_traffic: bool = False,
    ) -> dict[str, Any]:
        try:
            rank_key = clean_rank_by(rank_by)
        except ToolError as exc:
            return {"error": str(exc)}
        args = {
            "pollutant": pollutant,
            "start_date": clean(start_date),
            "end_date": clean(end_date),
            "weeks_before_latest": clean(weeks_before_latest),
            "rank_by": rank_key,
        }
        if refusal := self._normalize(args) or self._gate("compare_districts", args):
            return refusal
        args["rank_by"] = args["rank_by"] or "period_average"
        args["include_traffic"] = include_traffic
        return self._run("compare_districts", args, self._compare_districts, *args.values())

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
        if f.intent == "about_data":
            return {"error": "The user asked about the data itself. Use describe_data and answer."}
        if f.intent == "standards":
            return {"error": "The user asked about official standards. Use get_air_quality_standards; no sensor analysis is needed."}
        if f.intent == "overview" and tool != "check_traffic":
            return {"error": "The user asked a general question about the air. Use air_overview and answer."}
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
        elif f.intent != "overview":  # after an overview, "was it the traffic?" may use the model's pollutant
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
        elif tool == "check_traffic":
            # The settled sensors, or every sensor when the request was about all of them.
            if f.sensors:
                args["sensor_ids"] = list(f.sensors)
            elif f.intent == "single":
                missing.append("sensor")
            else:
                args["sensor_ids"] = None
        else:
            if tool == "compare_sensors":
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
        districts = self._sensor_districts()
        if place:
            wanted = fold(place)
            matched = [s for s in sensors if wanted in fold(f"{s.name} {s.area or ''} {s.id} {districts.get(s.id, '')}")]
            if matched:
                sensors = matched
            else:
                notes.append(f"No sensor name or area matches '{place}'; listing all sensors instead.")
        for s in sensors:
            self._add_sensor(s)
        if self.repo.sensors_are_derived:
            notes.append("This list is derived from the measurements: the data has no sensor names or coordinates. "
                         "An area marked unconfirmed comes from the organisers' materials, not from the data.")
        listed = [{**s.public(), **({"district": districts[s.id]} if s.id in districts else {})} for s in sensors]
        return {"sensors": listed, "sensors_listed": len(listed), "notes": notes}

    def _summarize(self, sensor_id, pollutant, start_date, end_date, weeks_back) -> dict[str, Any]:
        key = self._pollutant(pollutant)
        sensor = self._sensor(sensor_id)
        self._add_sensor(sensor)
        self._check_measures(sensor, key)
        start, end = self._window(start_date, end_date, weeks_back)
        rows, source = self.repo.measurements(start, end, {sensor.id})
        self._note_source(source)
        series = analysis.series_for(rows, sensor.id, key)
        summary = analysis.summarize(series, key, start, end, self.limits)
        self.evidence.add_period(summary["period"]["start"], summary["period"]["end"])
        facts = analysis.summary_facts(sensor.name, summary)
        faults = self._removed_faults(rows, [sensor], start, end)
        facts += self._fault_facts(faults)
        silent = sensor.last_reading if sensor.last_reading and sensor.last_reading < start else None
        if silent:
            facts.append(f"{sensor.name} has not reported since {cet_date(silent).isoformat()}.")
        incomplete = self._read_incomplete(source)
        if incomplete:
            facts.insert(0, incomplete)
        if summary["status"] == "no_data":
            facts.append(self._coverage_fact())
            self.evidence.warn(self._text("no_readings", sensor=sensor.name,
                                          pollutant=evidence_text.pollutant_name(self._lang, key, summary["pollutant"])))
        else:
            self._note_completeness(sensor, summary)
            self._chart(key, start, end, [(sensor, series)])
        shown, facts = self._limit_facts(facts, [summary], bool(incomplete))
        self._facts(shown)
        if incomplete:
            summary = self._unconfirmed(summary)
        return {
            "sensor": sensor.public(),
            "summary": summary,
            "facts": facts,
            "pollutant_info": self._info(key),
            **({"faulty_readings": faults, "fault_meanings": quality.MEANINGS} if faults else {}),
            **({"data_read_incomplete": True} if incomplete else {}),
        }

    def _compare(self, pollutant, sensor_ids, start_date, end_date, weeks_back, rank_by="period_average") -> dict[str, Any]:
        key = self._pollutant(pollutant)
        if sensor_ids:
            sensors = [self._sensor(sid) for sid in dict.fromkeys(sensor_ids)]
        else:
            sensors = [s for s in self._all_sensors() if not s.pollutants or key in s.pollutants]
        skipped = [s.id for s in sensors if s.pollutants and key not in s.pollutants]
        sensors = [s for s in sensors if s.id not in skipped]
        if len(sensors) < 2:
            raise ToolError(f"Need at least two sensors that measure {key} to compare.")
        start, end = self._window(start_date, end_date, weeks_back)
        # "all sensors": one that stopped reporting before the period is named, not ranked
        silent = [] if sensor_ids else [s for s in sensors if s.last_reading and s.last_reading < start]
        sensors = [s for s in sensors if s not in silent]
        rows, source = self.repo.measurements(start, end, {s.id for s in sensors})
        self._note_source(source)

        summaries, chart_input = [], []
        for s in sensors:
            series = analysis.series_for(rows, s.id, key)
            summary = analysis.summarize(series, key, start, end, self.limits)
            if summary["status"] == "ok":
                # with a long derived list, the one summary warning below names them all
                if not (len(sensors) > MAX_MODEL_ROWS and getattr(self.repo, "sensors_are_derived", False)):
                    self._note_completeness(s, summary)
                chart_input.append((s, series))
            summaries.append((s.id, summary))
            self._add_sensor(s)
        if not summaries:
            raise ToolError("No sensor reported in this period.")
        thin: list[tuple[str, int]] = []
        if not sensor_ids and (getattr(self.repo, "sensors_are_derived", False)
                               or getattr(self.repo, "sensor_observation_source", None) is not None):
            few = {sid for sid, s in summaries if s["status"] != "ok" or s["completeness_percent"] < MIN_RANKED_PERCENT}
            if len(summaries) - len(few) >= 2:
                thin = [(s.name, next(m.get("completeness_percent", 0) for sid, m in summaries if sid == s.id))
                        for s in sensors if s.id in few]
                summaries = [(sid, m) for sid, m in summaries if sid not in few]
                chart_input = [(s, series) for s, series in chart_input if s.id not in few]
        faults = self._removed_faults(rows, sensors, start, end)
        period = summaries[0][1]["period"]
        self.evidence.add_period(period["start"], period["end"])
        incomplete = self._read_incomplete(source)
        if too_few := self._too_few_to_rank(key, period, summaries, sensors, incomplete):
            return too_few
        ranking = analysis.rank(summaries, rank_by)
        names = {s.id: s.name for s in sensors}
        rows = analysis.ranking_rows(ranking)
        for row in rows:
            row["sensor_name"] = names[row["sensor_id"]]
        self.evidence.leading_sensor = rows[0]["sensor_id"] if rows else None
        facts = self._ranking_facts(key, period, ranking, names, summaries, read_incomplete=bool(incomplete))
        if incomplete:
            facts.insert(0, incomplete)
        if not rows:
            facts.append(self._coverage_fact())
        if not ranking["comparison_is_complete"]:
            weak = ranking["sensors_with_low_completeness"] + ranking["sensors_without_data"]
            self.evidence.warn(self._text("incomplete_comparison", sensors=", ".join(names[sid] for sid in weak)))
        if chart_input:
            if len(chart_input) > MAX_CHART_SENSORS:
                # Keep the winner visible even when it was last in the catalogue.
                order = {row["sensor_id"]: i for i, row in enumerate(rows)}
                chart_input.sort(key=lambda item: order[item[0].id])
                chart_input = chart_input[:MAX_CHART_SENSORS]
                self.evidence.warn(self._text("chart_top", shown=MAX_CHART_SENSORS, total=len(rows)))
            # a ranking by single hourly values is only visible on an hourly chart
            hourly = rank_by == "highest_hourly" and end - start <= timedelta(days=HOURLY_PEAK_CHART_MAX_DAYS)
            self._chart(key, start, end, chart_input, force_hourly=hourly)
        too_thin = [{"sensor_name": name, "completeness_percent": pct} for name, pct in thin]
        if too_thin:
            facts.append(f"Not ranked, readings in fewer than {MIN_RANKED_PERCENT}% of the hours: "
                         + ", ".join(f"{r['sensor_name']} ({r['completeness_percent']}%)" for r in too_thin) + ".")
        not_reporting = [{"sensor_name": s.name, "last_reading": cet_date(s.last_reading).isoformat()} for s in silent]
        if not_reporting:
            facts.append("Not ranked, because they stopped reporting before this period: "
                         + ", ".join(f"{r['sensor_name']} (last reading {r['last_reading']})" for r in not_reporting) + ".")
        shown, facts = self._limit_facts([*facts, *self._fault_facts(faults)], [s for _, s in summaries], bool(incomplete))
        self._facts(shown)
        extra: dict[str, Any] = {}
        if len(rows) > MAX_MODEL_ROWS and not incomplete:
            facts, extra = self._compact_ranking(key, period, ranking, rows)
            facts += [f for f in self.evidence.key_facts if f.startswith("Not ranked")]
        if incomplete:
            for key_name, _ in analysis.RANK_KEYS.values():
                if key_name in ranking:
                    ranking[key_name] = [self._unconfirmed(row) for row in ranking[key_name]]
        if incomplete and ranking["comparison_is_complete"]:
            del ranking["comparison_is_complete"]  # nothing is known to be complete after a partial read
        return {
            "period": period,
            **ranking,
            "facts": facts,
            "pollutant_info": self._info(key),
            **extra,
            **({"sensors_not_reporting": not_reporting} if not_reporting else {}),
            **({"sensors_not_ranked_too_little_data": too_thin} if too_thin else {}),
            **({"faulty_readings": faults, "fault_meanings": quality.MEANINGS} if faults and not extra else {}),
            **({"data_read_incomplete": True} if incomplete else {}),
            **({"skipped_sensors_not_measuring_this": skipped} if skipped else {}),
        }

    def _too_few_to_rank(self, key, period, summaries, sensors, incomplete: str | None) -> dict[str, Any] | None:
        """No sensor has readings in MIN_RANKED_PERCENT of the hours: any order would come from a few stray
        readings, so the result names each sensor with its coverage instead of a ranking or a leader. A day or
        hour with enough readings is still judged against the limits, as summarize_air_quality would judge it:
        the sensors are not ranked, but their limit results are kept, sensor by sensor."""
        with_data = sorted(((sid, m) for sid, m in summaries if m["status"] == "ok"),
                           key=lambda p: -p[1]["hours_with_reading"])
        if not with_data or any(m["completeness_percent"] >= MIN_RANKED_PERCENT for _, m in with_data):
            return None
        info = self.limits["pollutants"][key]
        names = {s.id: s.name for s in sensors}
        rows = [{"sensor_name": names[sid], "hours_with_reading": m["hours_with_reading"],
                 "hours_expected": m["hours_expected"], "completeness_percent": m["completeness_percent"],
                 **({"limit_checks": m["limit_checks"]} if m.get("limit_checks") else {})}
                for sid, m in with_data[:MAX_MODEL_ROWS]]
        span = f"{period['start']} to {period['end']} ({period['days']} days)"
        # after a partial read the few readings may be all that could be read, not all the sensors sent
        read = ", in the records that were read" if incomplete else ""
        listed = "; ".join(f"{r['sensor_name']} {r['hours_with_reading']} of {r['hours_expected']} hours "
                           f"({r['completeness_percent']}%)" for r in rows)
        facts = [f"{info['name']}, {span}{read}: too few readings to rank the sensors. No sensor has readings in at "
                 f"least {MIN_RANKED_PERCENT}% of the hours, so no sensor is named highest or lowest and no average "
                 f"is compared. Readings per sensor: {listed}."]
        facts += self._thin_limit_facts(info, [(names[sid], m) for sid, m in with_data])
        without = [names[sid] for sid, m in summaries if m["status"] != "ok"]
        if without:
            facts.append(f"No {info['name']} readings at all: {', '.join(without)}.")
        if incomplete:
            facts.insert(0, incomplete)
        self.evidence.warn(self._text("incomplete_comparison", sensors=", ".join(r["sensor_name"] for r in rows)))
        shown, facts = self._limit_facts(facts, [m for _, m in with_data], bool(incomplete))
        self._facts(shown)
        if incomplete:
            rows = [self._unconfirmed(r) for r in rows]
        # the rows stop at MAX_MODEL_ROWS, and after a partial read so do the limit sentences: every sensor's
        # limit result still reaches the model here
        cut = ({"sensors_with_readings": len(with_data),
                "limit_results_of_all_sensors": self._limits_across([(names[sid], m) for sid, m in with_data],
                                                                    bool(incomplete))}
               if len(with_data) > MAX_MODEL_ROWS else {})
        return {"period": period, "status": "too_few_readings_to_rank", "pollutant_info": self._info(key),
                "sensors_with_too_few_readings": rows, **cut,
                **({"sensors_without_data": without} if without else {}), "facts": facts,
                **({"data_read_incomplete": True} if incomplete else {})}

    @staticmethod
    def _limits_across(named: list[tuple[str, dict[str, Any]]], incomplete: bool) -> list[dict[str, Any]]:
        """Each rule across all sensors: every sensor above it by name, the others counted, those with nothing
        to judge apart, so none reads as having stayed below. After a partial read the verdict and counts are
        named after the records that were read, with certain=False, as in analysis.limit_verdicts."""
        read = analysis.IN_RECORDS_READ if incomplete else ""
        across: dict[str, dict[str, Any]] = {}
        for name, m in named:
            for c in m.get("limit_checks", []):
                entry = across.setdefault(c["rule"], {"rule": c["rule"], "in_force": c["in_force"], "limit": c["limit"],
                                                     "sensors_above": [], "sensors_judged_and_not_above": 0,
                                                     "sensors_with_nothing_to_judge": 0})
                unit = "hours" if "hours_above" in c else "days"
                if not c[f"{unit}_evaluated"]:
                    entry["sensors_with_nothing_to_judge"] += 1
                elif c[f"{unit}_above"]:
                    entry["sensors_above"].append({"sensor_name": name, f"{unit}_above{read}": c[f"{unit}_above"],
                                                   f"{unit}_evaluated{read}": c[f"{unit}_evaluated"]})
                else:
                    entry["sensors_judged_and_not_above"] += 1
        for entry in across.values():
            verdict = ("above_limit_at_some_sensors" if entry["sensors_above"] else
                       "no_sensor_above_on_the_days_that_could_be_judged" if entry["sensors_judged_and_not_above"]
                       else "cannot_be_judged")
            entry["verdict"] = verdict + read
            if incomplete:
                entry["certain"] = False
        return list(across.values())

    @staticmethod
    def _thin_limit_facts(info, named: list[tuple[str, dict[str, Any]]]) -> list[str]:
        """Limit results of sensors too thin to rank, one sentence per sensor and rule, for the days or hours
        that could be judged. Past MAX_MODEL_ROWS sensors only those above a limit are spelled out."""
        unit, facts, judged_any, quiet, nothing = info["unit"], [], False, 0, []
        for i, (name, m) in enumerate(named):
            judged = [c for c in m.get("limit_checks", []) if c.get("days_evaluated", c.get("hours_evaluated"))]
            if not judged:
                if m.get("limit_checks"):
                    nothing.append(name)
                continue
            judged_any = True
            if i < MAX_MODEL_ROWS or any(c.get("days_above", c.get("hours_above")) for c in judged):
                facts += [f"{name}: {analysis.limit_fact(c, unit)}" for c in judged]
            else:
                quiet += 1
        if quiet:
            facts.append(f"{quiet}{QUIET_SENSORS}")
        if nothing:
            more = f" and {len(nothing) - MAX_MODEL_ROWS} more" if len(nothing) > MAX_MODEL_ROWS else ""
            facts.append(f"Not enough readings on any day to check the limits: {', '.join(nothing[:MAX_MODEL_ROWS])}{more}.")
        if judged_any and info.get("no_daily_limit_now"):
            facts.append(info["no_daily_limit_now"])
        return facts

    def _compact_ranking(self, key, period, ranking, rows) -> tuple[list[str], dict[str, Any]]:
        """Many sensors: cut the ranking in place to its leading rows and the last one, and summarise the limit
        checks across all of them. The user still gets every row's facts; the model gets this."""
        info = self.limits["pollutants"][key]
        across: dict[str, dict[str, Any]] = {}
        for row in rows:
            for c in row.get("limit_checks", []):
                entry = across.setdefault(c["rule"], {"rule": c["rule"], "in_force": c["in_force"], "limit": c["limit"],
                                                     "sensors_above": [], "sensors_not_above": 0})
                above = c.get("days_above", c.get("hours_above", 0))
                if above:
                    unit = "hours_above" if "hours_above" in c else "days_above"
                    entry["sensors_above"].append({"sensor_name": row["sensor_name"], unit: above})
                else:
                    entry["sensors_not_above"] += 1
        kept = [*rows[:LEADING_ROWS], rows[-1]]
        for key_name, _ in analysis.RANK_KEYS.values():
            if key_name in ranking:
                ranking[key_name] = [{**row, "rank": rows.index(row) + 1,
                                      "limit_checks": [{k: v for k, v in c.items() if k != "dates_above"}
                                                       for c in row.get("limit_checks", [])]} for row in kept]
        peak = ranking["ranked_by"] == "highest_hourly"
        value = (lambda r: r["highest_hourly"]["value"]) if peak else (lambda r: r["period_average"])
        measure = "the single highest hourly value" if peak else "period average"
        span = f"{period['start']} to {period['end']} ({period['days']} days)"
        facts = [f"Ranking of {len(rows)} sensors by {measure}, {info['name']}, {span}. Leading: "
                 + "; ".join(f"{i}. {r['sensor_name']} {value(r)} {info['unit']}" for i, r in enumerate(rows[:LEADING_ROWS], 1))
                 + f". Last: {len(rows)}. {rows[-1]['sensor_name']} {value(rows[-1])} {info['unit']}."]
        for entry in across.values():
            if entry["in_force"] == "now" and entry["sensors_above"]:
                above = "; ".join(f"{r['sensor_name']} on {r[unit]} {unit.removesuffix('_above')}"
                                  for r in entry["sensors_above"] for unit in ("days_above", "hours_above") if unit in r)
                facts.append(f"{entry['rule']}: exceeded at {above}.")
        if not ranking["comparison_is_complete"]:
            weak = ranking["sensors_with_low_completeness"] + ranking["sensors_without_data"]
            names = {r["sensor_id"]: r["sensor_name"] for r in rows}
            facts.append("The comparison is NOT complete: " + ", ".join(names.get(sid, f"Sensor {sid}") for sid in weak)
                         + " have readings for fewer than 75% of the hours, so their place in the ranking is uncertain.")
        return facts, {"sensors_ranked": len(rows), "rows_shown": "leading rows and the last one",
                       "limit_checks_across_all_sensors": list(across.values())}

    def _check_traffic(self, pollutant, sensor_ids, start_date, end_date, weeks_back) -> dict[str, Any]:
        key = self._pollutant(pollutant)
        info = self.limits["pollutants"][key]
        if sensor_ids:
            sensors = [self._sensor(sid) for sid in dict.fromkeys(sensor_ids)]
            for s in sensors:
                self._check_measures(s, key)
        else:
            sensors = [s for s in self._all_sensors() if not s.pollutants or key in s.pollutants]
        start, end = self._window(start_date, end_date, weeks_back)
        if not self.repo.has("traffic_counters"):
            return self._check_traffic_network(key, sensors, start, end)
        _, last = self._traffic_range()
        coverage = self._coverage(last)
        asked = {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)}
        moved = clipped = False
        if self.frame is not None and "period" in self.frame.assumed and last - start < timedelta(days=MIN_OVERLAP_DAYS):
            start, end = self._latest_full_week(last)
            moved = True
            self._use_period(start, end)
        elif start > last:
            return self._no_traffic(key, asked, last, coverage)
        elif end > last:
            end = last.replace(minute=59, second=59, microsecond=0)
            clipped = True
        counters = self._counters()
        nearest = {s.id: self._nearest_counter(s, counters) for s in sensors}
        matched = [s for s in sensors if nearest[s.id]]
        span = self._span(start, end)
        self.evidence.add_period(analysis.fmt_time(start), analysis.fmt_time(end))

        facts: list[str] = []
        if coverage["stops_before_air_data"]:
            facts.append(f"Traffic counts end on {coverage['data_ends']}; there is no traffic data after that day.")
        if moved:
            facts.append(f"There is too little traffic data for {asked['start']} to {asked['end']}; "
                         f"the check uses {span}, the latest full week with traffic counts.")
        if clipped:
            facts.append(f"The check covers only {span}, the part of the period that has traffic counts.")
        results: list[dict[str, Any]] = []
        incomplete = None
        if matched:
            # One read covers the period and the 4 weeks before its end, which tell what a typical day is.
            base_start = min(start, day_start(cet_date(end) - timedelta(days=traffic_analysis.BASELINE_DAYS - 1)))
            rows, source = self.repo.measurements(base_start, end, {s.id for s in matched})
            self._note_source(source)
            counts, traffic_source = self.repo.traffic_counts(base_start, end, {nearest[s.id][0].id for s in matched})
            self._note_source(traffic_source)
            incomplete = self._read_incomplete(source) or self._read_incomplete(traffic_source, "traffic count")
            chart_air, chart_traffic = [], {}
            for s in matched:
                counter, km = nearest[s.id]
                baseline = analysis.series_for(rows, s.id, key)
                baseline_counts = [(c.time, c.vehicles) for c in counts if c.counter_id == counter.id]
                series = [(t, v) for t, v in baseline if start <= t <= end]
                counter_series = [(t, v) for t, v in baseline_counts if start <= t <= end]
                result = traffic_analysis.analyse(s.name, counter.name, km, series, counter_series,
                                                  info["name"], info["unit"], span, baseline, baseline_counts)
                result["sensor_id"] = s.id
                results.append(result)
                self._add_sensor(s)
                if result["status"] == "ok":
                    chart_air.append((s, series))
                    chart_traffic[counter.id] = (counter, counter_series)
            if chart_air:
                if len(chart_air) > MAX_CHART_SENSORS:
                    self.evidence.warn(self._text("traffic_chart_top", shown=MAX_CHART_SENSORS, total=len(chart_air)))
                    chart_air = chart_air[:MAX_CHART_SENSORS]
                    shown = {nearest[s.id][0].id for s, _ in chart_air}
                    chart_traffic = {cid: v for cid, v in chart_traffic.items() if cid in shown}
                self._chart(key, start, end, chart_air)
                self._traffic_chart(start, end, list(chart_traffic.values()))
        if len(results) == 1:
            facts.extend(results[0]["facts"])
        elif results:
            span_fact = f"Each sensor's {info['name']} compared with its nearest traffic counter, {span}:"
            facts.extend([span_fact, *(traffic_analysis.compact_fact(r, info["unit"]) for r in results)])
        for s in sensors:
            if not nearest[s.id]:
                self.evidence.add_sensor(s.public())
                facts.append(f"There is no traffic counter within {traffic_analysis.MAX_COUNTER_KM:g} km of {s.name}, "
                             "so traffic cannot be checked there.")
        if incomplete:
            facts.insert(0, incomplete)
        self._facts(facts)
        return {
            "period": {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)},
            "pollutant_info": self._info(key),
            "verdict": traffic_analysis.verdict(results),
            "traffic_coverage": coverage,
            "traffic_method": "nearest_counter_within_1_km",
            **({"period_asked_for": asked, "period_moved_to_latest_traffic_week": True} if moved else {}),
            **({"period_cut_at_traffic_end": True} if clipped else {}),
            # the facts above already carry each sensor's sentences; keep the numbers only
            "results": [{k: v for k, v in r.items() if k != "facts"} for r in results],
            "sensors_without_nearby_counter": [s.id for s in sensors if not nearest[s.id]],
            "facts": facts,
            **({"data_read_incomplete": True} if incomplete else {}),
        }

    def _compare_districts(self, pollutant, start_date, end_date, weeks_back, rank_by="period_average",
                           include_traffic=False) -> dict[str, Any]:
        key = self._pollutant(pollutant)
        info = self.limits["pollutants"][key]
        unit, name = info["unit"], info["name"]
        districts = self._districts()
        sensors = [s for s in self._all_sensors() if not s.pollutants or key in s.pollutants]
        if all(s.lat is None or s.lon is None for s in sensors) and not any(
                self._district_of(None, None, s.area, districts) for s in sensors):
            return self._districts_without_positions(key, districts, sensors)
        home = {s.id: self._district_of(s.lat, s.lon, s.area, districts) for s in sensors}
        placed = [s for s in sensors if home[s.id]]
        start, end = self._window(start_date, end_date, weeks_back)
        span = self._span(start, end)
        rows, source = self.repo.measurements(start, end, {s.id for s in placed})
        self._note_source(source)

        summaries = {}
        chart_input = []
        for s in placed:
            series = analysis.series_for(rows, s.id, key)
            summaries[s.id] = analysis.summarize(series, key, start, end, self.limits)
            self.evidence.add_sensor(s.public())
            if summaries[s.id]["status"] == "ok":
                chart_input.append((Sensor(s.id, f"{home[s.id].name}: {s.name}", s.area, s.lat, s.lon), series))
        self.evidence.add_period(analysis.fmt_time(start), analysis.fmt_time(end))

        traffic = self._district_traffic(start, end, districts) if include_traffic else {}
        out_rows, weak, without_data = [], [], []
        for d in districts:
            members = [s for s in placed if home[s.id].id == d.id]
            if not members:
                continue
            ok = [s for s in members if summaries[s.id]["status"] == "ok"]
            without_data += [s.name for s in members if s not in ok]
            weak += [s.name for s in ok if summaries[s.id]["completeness_percent"] < analysis.COMPARABLE_COMPLETENESS * 100]
            if not ok:
                continue
            row: dict[str, Any] = {"district": d.name, "sensors": [s.name for s in ok],
                                   "completeness_percent": min(summaries[s.id]["completeness_percent"] for s in ok)}
            if rank_by == "highest_hourly":
                top = max(ok, key=lambda s: summaries[s.id]["highest_hourly"]["value"])
                row["highest_hourly"] = summaries[top.id]["highest_hourly"]
                row["value"] = row["highest_hourly"]["value"]
            else:
                row["value"] = analysis.r1(sum(summaries[s.id]["period_average"] for s in ok) / len(ok))
            if d.id in traffic:
                row["vehicles_per_day"] = traffic[d.id]
            out_rows.append(row)
        out_rows.sort(key=lambda r: (-r["value"], r["district"]))
        no_sensor = [d.name for d in districts if not any(home[s.id].id == d.id for s in placed)]
        outside = [s.name for s in sensors if not home[s.id]]

        def describe(r):
            who = r["sensors"][0] if len(r["sensors"]) == 1 else f"average of {len(r['sensors'])} sensors: " + ", ".join(r["sensors"])
            if rank_by == "highest_hourly":
                return f"{r['district']} {r['value']} {unit} at {r['highest_hourly']['time']} ({who})"
            return f"{r['district']} {r['value']} {unit} ({who}, {r['completeness_percent']}% of hours)"

        measure = "the single highest hourly value" if rank_by == "highest_hourly" else "period average"
        incomplete = self._read_incomplete(source)
        facts = [f"Ranking of districts by {measure}, {name}, {span}: "
                 + "; ".join(f"{i}. {describe(r)}" for i, r in enumerate(out_rows, 1)) + "."
                 if out_rows else f"No district has {name} readings from {span}, so no comparison is possible."]
        if rank_by == "highest_hourly":
            facts.append("These are single hourly readings, not averages: one short spike can put a district first.")
        if weak or without_data:
            facts.append("The comparison is NOT complete: " + ", ".join(weak + without_data)
                         + " have readings for fewer than 75% of the hours, so their district's place is uncertain.")
            self.evidence.warn(self._text("district_incomplete", sensors=", ".join(weak + without_data)))
        elif out_rows and not incomplete:
            facts.append("The comparison is complete: every sensor used has readings for at least 75% of the hours.")
        if no_sensor:
            facts.append(f"Districts with no air sensor measuring {name}: {', '.join(no_sensor)}. "
                         "Nothing can be said about the air there.")
        if outside:
            facts.append(f"Sensors outside every district outline (not used): {', '.join(outside)}.")
        with_traffic = [r for r in out_rows if "vehicles_per_day" in r]
        if with_traffic:
            facts.append("Traffic counted in the district (average vehicles per day in this period): "
                         + "; ".join(f"{r['district']} {r['vehicles_per_day']}" for r in with_traffic) + ".")
        for s in placed:  # limit checks, sensor by sensor
            if summaries[s.id]["status"] == "ok":
                facts.extend(f"{s.name} (district {home[s.id].name}): {f}"
                             for f in analysis.summary_facts(s.name, summaries[s.id])[3:] if not f.startswith("Days with"))
        if incomplete:
            facts.insert(0, incomplete)
        if chart_input:
            self._chart(key, start, end, chart_input)
        shown, facts = self._limit_facts(facts, list(summaries.values()), bool(incomplete))
        self._facts(shown)
        verdicts = [{"sensor_name": s.name, **v} for s in placed if incomplete
                    for v in analysis.limit_verdicts(summaries[s.id].get("limit_checks", []))]
        return {
            "period": {"start": analysis.fmt_time(start), "end": analysis.fmt_time(end)},
            "ranked_by": rank_by,
            "districts": out_rows,
            "districts_without_sensor": no_sensor,
            "limit_checks_by_sensor": [{"sensor_name": s.name, "district": home[s.id].name,
                                         **({"limit_verdicts": analysis.limit_verdicts(summaries[s.id].get("limit_checks", []))}
                                            if incomplete else {"limit_checks": summaries[s.id].get("limit_checks", [])})}
                                        for s in placed if summaries[s.id]["status"] == "ok"],
            **({} if incomplete and not weak and not without_data
               else {"district_comparison_complete": not weak and not without_data}),
            "facts": facts,
            "pollutant_info": self._info(key),
            **({"data_read_incomplete": True} if incomplete else {}),
            **({"limit_verdicts": verdicts} if verdicts else {}),
        }

    # ---- places and traffic -----------------------------------------------------

    def _counters(self) -> list[TrafficCounter]:
        counters, source = self.repo.traffic_counters()
        self._note_source(source)
        return counters

    def _districts(self) -> list[District]:
        districts, source = self.repo.districts()
        self._note_source(source)
        for district in districts:
            if outline_source := self.repo.outline_sources.get(district.id):
                self._note_source(outline_source)
        if not districts:
            raise ToolError("The district dataset returned no districts.")
        return districts

    @staticmethod
    def _nearest_counter(sensor: Sensor, counters: list[TrafficCounter]) -> tuple[TrafficCounter, float] | None:
        if sensor.lat is None or sensor.lon is None:
            return None
        placed = [(c, distance_km(sensor.lat, sensor.lon, c.lat, c.lon)) for c in counters if c.lat is not None and c.lon is not None]
        best = min(placed, key=lambda p: p[1], default=None)
        return best if best and best[1] <= traffic_analysis.MAX_COUNTER_KM else None

    @staticmethod
    def _district_of(lat, lon, area, districts: list[District]) -> District | None:
        """By outline when both are known; otherwise by a matching area name."""
        if lat is not None and lon is not None:
            for d in districts:
                if d.shape and contains(d.shape, lat, lon):
                    return d
        if area:
            return next((d for d in districts if fold(d.name) == fold(area)), None)
        return None

    def _district_traffic(self, start, end, districts: list[District]) -> dict[str, int]:
        """Average vehicles per day per district (sum of its counters). Empty when there is no traffic data."""
        try:
            counters = self._counters()
            home = {c.id: self._district_of(c.lat, c.lon, None, districts) for c in counters}
            home = {cid: d for cid, d in home.items() if d}
            if not home:
                return {}
            counts, source = self.repo.traffic_counts(start, end, set(home))
            self._note_source(source)
        except (DataSourceError, DatasetNotConfigured):
            return {}
        days = {cet_date(c.time) for c in counts}
        totals: dict[str, float] = {}
        for c in counts:
            totals[home[c.counter_id].id] = totals.get(home[c.counter_id].id, 0.0) + c.vehicles
        return {did: round(v / len(days)) for did, v in totals.items()} if days else {}

    def _sensor_districts(self) -> dict[str, str]:
        """Sensor id -> district name, for listings. Empty when the district data is unavailable."""
        try:
            sensors = self._all_sensors()
            if all(s.lat is None and self.repo.sensors_are_derived for s in sensors):
                return {}  # nothing to place: do not fetch the outlines
            districts = self._districts()
        except (DataSourceError, DatasetNotConfigured, ToolError):
            return {}
        out = {}
        for s in self._all_sensors():
            if d := self._district_of(s.lat, s.lon, s.area, districts):
                out[s.id] = d.name
        return out

    @staticmethod
    def _span(start: datetime, end: datetime) -> str:
        days = max(1, round((end - start).total_seconds() / 86400))
        return f"{analysis.fmt_time(start)} to {analysis.fmt_time(end)} ({days} days)"

    def _traffic_chart(self, start: datetime, end: datetime, data: list[tuple[TrafficCounter, list]]) -> None:
        hourly = end - start <= timedelta(days=HOURLY_CHART_MAX_DAYS)
        series = []
        for counter, counts in data:
            if hourly:
                points = [(t.astimezone(analysis.CET).strftime("%Y-%m-%dT%H:00"), round(v)) for t, v in counts]
            else:
                by_day: dict[Any, list[float]] = {}
                for t, v in counts:
                    by_day.setdefault(cet_date(t), []).append(v)
                points = [(d.isoformat(), round(sum(vs)) if len(vs) >= traffic_analysis.MIN_COUNT_HOURS_PER_DAY else None)
                          for d, vs in sorted(by_day.items())]
            series.append(ChartSeries(name=counter.name, points=points))
        self.evidence.charts.append(ChartSpec(
            title=self._text("chart_traffic_hourly" if hourly else "chart_traffic_daily"),
            unit=self._text("unit_vehicles"), granularity="hour" if hourly else "day", series=series))

    def _ranking_facts(self, key, period, ranking, names, summaries, read_incomplete: bool = False) -> list[str]:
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
            # "complete" next to the partial-read warning would contradict it
            if not read_incomplete:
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
            if name != "find_sensors" and (name != "get_air_quality_standards"
                                            or self.frame is not None and self.frame.intent == "standards"):
                self.analysis_ran = True
            return self._with_unit_caveat(result)
        except ToolError as exc:
            return {"error": str(exc)}
        except (DataSourceError, DatasetNotConfigured) as exc:
            self.evidence.warn(self._text("not_retrieved", error=exc))
            return {"error": f"Data could not be retrieved: {exc}"}

    def _with_unit_caveat(self, result: Any) -> Any:
        """Until the pilot confirms the units, a limit result is only as good as the µg/m³ assumption: say so
        next to every result that judges a limit, so it is never presented as a settled compliance finding."""
        if (self.limits.get("units_confirmed", True) or not isinstance(result, dict) or "error" in result
                or "reference" in result):  # reference units are stated; only sensor units are assumed
            return result
        facts = result.get("facts") or []
        if not any(LIMIT_WORDS.search(f) for f in facts if isinstance(f, str)):
            return result
        self.evidence.warn(self._text("unit_assumed"))
        self._facts([UNIT_CAVEAT])
        return {**result, "unit_assumed": {"unit": "µg/m³", "confirmed": False},
                "facts": [*facts, UNIT_CAVEAT]}

    @property
    def _lang(self) -> str:
        """The user's language for text shown to the user (warnings, chart labels); never for facts."""
        return evidence_text.lang_of(self.frame)

    def _text(self, key: str, **values) -> str:
        return evidence_text.text(self._lang, key, **values)

    @staticmethod
    def _read_incomplete(source, what: str = "measurement") -> str | None:
        """Said first in the facts when the Connector read stopped early: every figure below it
        (averages, days over the limit, completeness) may then be off and must be presented that way."""
        if not source.truncated:
            return None
        total = source.total_available or "more"
        return (
            f"WARNING: only {source.records} of {total} records of the {what} data could be read, "
            "so the figures below may be incomplete or wrong. Before anything else, tell the user that only part "
            "of the data could be read (few readings at a sensor is another matter), and do not present counts "
            "of days over a limit as certain."
        )

    def _limit_facts(self, facts: list[str], summaries: list[dict[str, Any]], incomplete: bool) -> tuple[list[str], list[str]]:
        """(facts shown to the user, facts given to the model). After a partial read the flat limit sentences
        are kept from the model, which gets limit_verdicts (and limit_results_of_all_sensors) instead, and are
        marked where the user sees them."""
        if not incomplete:
            return facts, facts
        limits = {analysis.limit_fact(c, s["unit"]) for s in summaries for c in s.get("limit_checks", [])}
        scoped_limits = {f for f in facts if any(f == limit or f.endswith(": " + limit) for limit in limits)
                         or f.endswith(QUIET_SENSORS) and f.removesuffix(QUIET_SENSORS).isdigit()}
        return ([UNCERTAIN_LIMIT + f if f in scoped_limits else f for f in facts],
                [f for f in facts if f not in scoped_limits])

    @staticmethod
    def _unconfirmed(row: dict[str, Any]) -> dict[str, Any]:
        """A summary or ranking row with its limit checks restated as unconfirmed verdicts."""
        if "limit_checks" not in row:
            return row
        return {**{k: v for k, v in row.items() if k != "limit_checks"},
                "limit_verdicts": analysis.limit_verdicts(row["limit_checks"])}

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
        if observation_source := getattr(self.repo, "sensor_observation_source", None):
            self._note_source(observation_source)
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

    def _window(self, start_date, end_date, weeks_back, series: str = "air_measurements") -> tuple[datetime, datetime]:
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
            start, end, source = (self.repo.default_window() if series == "air_measurements"
                                  else self.repo.default_window(series))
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
            if source.total_available:
                self.evidence.warn(self._text("partial_read", dataset=source.dataset, records=source.records,
                                              total=source.total_available))
            else:
                self.evidence.warn(self._text("partial_read_unknown", dataset=source.dataset, records=source.records))

    def _note_completeness(self, sensor: Sensor, summary: dict[str, Any]) -> None:
        pct = summary["completeness_percent"]
        if pct < analysis.COMPARABLE_COMPLETENESS * 100:
            self.evidence.warn(self._text("low_completeness", sensor=sensor.name, pct=pct))

    def _chart(self, key: str, start: datetime, end: datetime, data: list[tuple[Sensor, list]], force_hourly: bool = False,
               max_series: int | None = None) -> None:
        info = self.limits["pollutants"][key]
        granularity = "hour" if force_hourly or end - start <= timedelta(days=HOURLY_CHART_MAX_DAYS) else "day"
        # Prefer the limit in force now; fall back to the 2030 one (its label says so).
        matching = [c for c in info.get("checks", []) if c["averaging"] == granularity]
        check = next((c for c in matching if c["in_force"] == "now"), matching[0] if matching else None)
        lines = [ChartSeries(name=s.name, points=analysis.chart_points(series, granularity, start, end)) for s, series in data]
        lines = [line for line in lines if any(value is not None for _, value in line.points)][:max_series]
        if data and not lines:
            return  # a legend without a single line would only mislead
        self.evidence.charts.append(
            ChartSpec(
                title=self._text("chart_hourly" if granularity == "hour" else "chart_daily",
                                 name=evidence_text.pollutant_name(self._lang, key, info["name"])),
                unit=info["unit"],
                granularity=granularity,
                series=lines,
                limit_value=check["value"] if check else None,
                limit_label=evidence_text.limit_label(self._lang, check["label"]) if check else None,
            )
        )


def _end_of_day(t: datetime) -> datetime:
    """The last second of the CET day that `t` falls on."""
    return day_end(cet_date(t))
