"""Counterexamples from the hackathon readiness review."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from app import analysis
from app.config import Settings
from app.clarify import DataScope, Frame, Period, resolved_values
from app.followups import follow_ups
from app.provenance import Evidence, SourceRecord
from app.repository import AirQualityRepository, Measurement, Sensor, normalize_measurement
from app.tools import AirQualityTools


START = datetime(2026, 11, 8, tzinfo=UTC)


class NineSensorRepository:
    """The ninth sensor wins; dropping it would change the answer, not just a count."""

    def __init__(self):
        self.requested = None
        self.source = SourceRecord(dataset="air_measurements", catalog_id="review", origin="sample",
                                   fetched_at=START, endpoint="http://review.test", records=216)

    def sensors(self):
        return [Sensor(str(i), f"Sensor {i}", None, None, None, ["pm10"]) for i in range(1, 10)], self.source

    def measurements(self, start, end, sensor_ids=None):
        self.requested = sensor_ids
        return [Measurement(START + timedelta(hours=h), str(i), {"pm10": 99.0 if i == 9 else float(i)})
                for i in range(1, 10) for h in range(24) if sensor_ids is None or str(i) in sensor_ids], self.source


@pytest.mark.parametrize("ids", [None, [str(i) for i in range(1, 10)]])
@pytest.mark.parametrize("measure", ["period_average", "highest_hourly"])
def test_comparison_includes_ninth_sensor_and_keeps_winner_on_chart(tmp_path, ids, measure):
    repo, evidence = NineSensorRepository(), Evidence()
    tools = AirQualityTools(repo, Settings(llm_provider="test", cache_dir=tmp_path), evidence)
    result = tools.compare_sensors("pm10", sensor_ids=ids, start_date="2026-11-08", end_date="2026-11-08",
                                   rank_by=measure)
    ranking = analysis.ranking_rows(result)
    assert repo.requested == {str(i) for i in range(1, 10)}
    assert len(ranking) == 9 and ranking[0]["sensor_id"] == "9"
    assert ranking[0]["period_average"] == 99.0
    assert result["comparison_is_complete"]
    assert len(evidence.sensors) == 9
    assert "Sensor 9" in {s.name for s in evidence.charts[0].series}
    assert len(evidence.charts[0].series) == 8
    assert any("ranking includes all 9 sensors" in warning for warning in evidence.warnings)


def test_measurement_offset_and_hourly_labels_refer_to_the_same_instant():
    row = normalize_measurement({"entity_id": "1", "time": "2026-11-08T01:15:00+01:00", "pm10": 10})
    assert row.time == START + timedelta(minutes=15)
    assert row.time.utcoffset() == timedelta(0)
    assert analysis.chart_points(analysis.series_for([row], "1", "pm10"), "hour") == [
        ("2026-11-08T01:00", 10.0)]  # labels are CET


def test_equivalent_instants_group_in_one_hour_even_for_direct_measurements():
    rows = [Measurement(START + timedelta(minutes=15), "1", {"pm10": 10}),
            Measurement(datetime(2026, 11, 8, 1, 45, tzinfo=timezone(timedelta(hours=1))), "1", {"pm10": 30})]
    assert analysis.series_for(rows, "1", "pm10") == [(START, 20.0)]


def test_daily_completeness_uses_cet_days_whatever_the_source_offset():
    # 20:00 at UTC-2 is 22:00 UTC, which is 23:00 CET on 7 November: one hour before the CET midnight.
    local_start = datetime(2026, 11, 7, 20, tzinfo=timezone(timedelta(hours=-2)))
    rows = [Measurement(local_start + timedelta(hours=h), "1", {"pm10": 60}) for h in range(18)]
    series = analysis.series_for(rows, "1", "pm10")
    daily = analysis.daily_means(series)
    assert daily[datetime(2026, 11, 7).date()] == (None, 1)
    assert daily[START.date()] == (None, 17)
    summary = analysis.summarize(series, "pm10", START - timedelta(hours=2), START + timedelta(hours=16),
                                 analysis.load_limits(Settings().knowledge_dir))
    assert summary["limit_checks"][0]["days_evaluated"] == 0
    assert analysis.fmt_time(local_start) == "2026-11-07 23:00 CET"


def test_latest_week_boundaries_are_calculated_from_cet_date():
    settings = Settings(llm_provider="test")
    repo = AirQualityRepository(None, settings)
    # 23:30 UTC on 7 November already belongs to 8 November in CET.
    repo.latest_time = lambda: (datetime(2026, 11, 7, 23, 30, tzinfo=UTC), None)
    start, end, _ = repo.default_window()
    assert start == datetime(2026, 11, 1, 23, tzinfo=UTC)  # 2 November 00:00 CET
    assert end == datetime(2026, 11, 7, 23, 59, 59, tzinfo=UTC)


def test_hourly_chart_preserves_internal_and_boundary_gaps():
    points = analysis.chart_points([(START + timedelta(hours=1), 10), (START + timedelta(hours=3), 30)],
                                   "hour", START, START + timedelta(hours=4, minutes=59))
    assert points == [("2026-11-08T01:00", None), ("2026-11-08T02:00", 10),
                      ("2026-11-08T03:00", None), ("2026-11-08T04:00", 30),
                      ("2026-11-08T05:00", None)]


def test_daily_chart_preserves_empty_days_and_requested_boundaries():
    series = [(START + timedelta(days=d, hours=h - 1), 20.0) for d in (1, 3) for h in range(24)]  # whole CET days
    points = analysis.chart_points(series, "day", START, START + timedelta(days=4, hours=22))
    assert points == [("2026-11-08", None), ("2026-11-09", 20.0), ("2026-11-10", None),
                      ("2026-11-11", 20.0), ("2026-11-12", None)]


def test_chart_callers_without_bounds_preserve_internal_gaps():
    assert analysis.chart_points([(START, 10), (START + timedelta(hours=2), 30)], "hour") == [
        ("2026-11-08T01:00", 10), ("2026-11-08T02:00", None), ("2026-11-08T03:00", 30)]
    assert analysis.chart_points([], "hour") == []


def test_empty_chart_with_explicit_bounds_keeps_empty_timeline():
    assert analysis.chart_points([], "day", START, START + timedelta(days=1, hours=22)) == [
        ("2026-11-08", None), ("2026-11-09", None)]


def test_followup_preserves_the_measure_used_for_an_ordinary_comparison():
    frame = Frame(question="Compare PM10 in the most recent week", intent="compare",
                  pollutants=["pm10"], period=Period(weeks_back=0))
    scope = DataScope([Sensor("1", "First", None, None, None, ["pm10"]),
                       Sensor("2", "Second", None, None, None, ["pm10"])],
                      date(2026, 11, 1), date(2026, 11, 21), (date(2026, 11, 15), date(2026, 11, 21)))
    evidence = Evidence(periods=[{"start": "2026-11-15 00:00 UTC", "end": "2026-11-21 23:59 UTC"}],
                        tool_calls=[{"tool": "compare_sensors", "args": {
                            "pollutant": "pm10", "weeks_before_latest": 0, "rank_by": "highest_hourly"}}])
    resolved = resolved_values(frame, evidence.tool_calls)
    assert resolved.metric == "highest_hourly" and not resolved.ranks_sensors
    suggestions = follow_ups(resolved, scope, evidence)
    previous = next(s for s in suggestions if s["label"] == "Look at the previous period")
    switch = next(s for s in suggestions if s["label"] == "Compare period averages")
    assert "single highest hourly readings" in previous["message"]
    assert "2026-11-08 to 2026-11-14" in previous["message"]
    assert "averages" in switch["message"]
    assert not any(s["label"] == "Compare hourly peaks" for s in suggestions)


# ---- too few readings: no confident average, ranking or overview ----------------------------------------


class SparseRepository:
    """One reading per sensor in a whole week (and optionally one well-covered sensor)."""

    def __init__(self, covered: bool = False):
        self.covered = covered
        self.source = SourceRecord(dataset="air_measurements", catalog_id="review", origin="sample",
                                   fetched_at=START, endpoint="http://review.test", records=4)

    def sensors(self):
        ids = ["1", "2", "3"] + (["4"] if self.covered else [])
        return [Sensor(i, f"Sensor {i}", None, None, None, ["pm10", "pm25"]) for i in ids], self.source

    def time_range(self):
        return START, START + timedelta(days=7), self.source

    def measurements(self, start, end, sensor_ids=None):
        rows = [Measurement(START + timedelta(days=int(i), hours=12), i, {"pm10": 80.0 * int(i), "pm25": 40.0 * int(i)})
                for i in ("1", "2", "3")]
        if self.covered:
            rows += [Measurement(START + timedelta(hours=h), "4", {"pm10": 20.0, "pm25": 10.0}) for h in range(24 * 7)]
        return [m for m in rows if sensor_ids is None or m.sensor_id in sensor_ids], self.source


def sparse_tools(tmp_path, covered=False, intent="overview"):
    frame = Frame(question="How is the air?", intent=intent, period=Period(start=START.date(), end=date(2026, 11, 14)))
    return AirQualityTools(SparseRepository(covered), Settings(llm_provider="test", cache_dir=tmp_path), Evidence(),
                           frame=frame)


def test_overview_with_one_reading_per_sensor_gives_no_average(tmp_path):
    result = sparse_tools(tmp_path).air_overview(start_date="2026-11-08", end_date="2026-11-14")
    for block in result["pollutants"]:
        assert block["status"] == "too_few_readings"
        assert "average_across_sensors" not in block and "highest_sensor" not in block
        assert {r["sensor_name"] for r in block["sensors_with_too_few_readings"]} == {"Sensor 1", "Sensor 2", "Sensor 3"}
        assert block["limit"]["verdict"] == "cannot_be_judged"
    assert any("too few readings to say how the air was" in f for f in result["facts"])
    assert not any("average across" in f for f in result["facts"])


def test_overview_keeps_thin_sensors_out_of_the_ranking_and_names_them(tmp_path):
    result = sparse_tools(tmp_path, covered=True).air_overview(start_date="2026-11-08", end_date="2026-11-14")
    pm10 = result["pollutants"][0]
    assert pm10["average_across_sensors"] == 20.0 and pm10["highest_sensor"]["sensor_name"] == "Sensor 4"
    assert [r["sensor_name"] for r in pm10["left_out_readings_in_under_25_percent_of_hours"]] == [
        "Sensor 1", "Sensor 2", "Sensor 3"]
    assert any("Left out of the PM10 average and of highest/lowest" in f and "Sensor 3 (1%)" in f
               for f in result["facts"])


def test_comparison_with_one_reading_per_sensor_names_no_leader(tmp_path):
    tools = sparse_tools(tmp_path, intent="compare")
    tools.frame = None  # the comparison itself, without the overview gate
    result = tools.compare_sensors("pm10", start_date="2026-11-08", end_date="2026-11-14")
    assert result["status"] == "too_few_readings_to_rank"
    assert analysis.ranking_rows(result) == [] and tools.evidence.leading_sensor is None
    assert [r["hours_with_reading"] for r in result["sensors_with_too_few_readings"]] == [1, 1, 1]
    assert "no sensor is named highest or lowest" in result["facts"][0]
    assert not tools.evidence.charts


class OneDayRepository:
    """Two sensors with 23 hourly readings on one CET day of a week: too few to rank, enough for a daily limit.
    truncated: the Connector read stopped early, so the few readings may only be the part that was read."""

    def __init__(self, truncated: bool = False):
        self.source = SourceRecord(dataset="air_measurements", catalog_id="review", origin="sample", fetched_at=START,
                                   endpoint="http://review.test", records=46, truncated=truncated,
                                   total_available=10_000 if truncated else None)

    def sensors(self):
        return [Sensor(i, f"Sensor {i}", None, None, None, ["pm10"]) for i in ("1", "2")], self.source

    def time_range(self):
        return START, START + timedelta(days=7), self.source

    def measurements(self, start, end, sensor_ids=None):
        first = datetime(2026, 11, 9, 23, tzinfo=UTC)  # 00:00 CET on 10 November
        rows = [Measurement(first + timedelta(hours=h), i, {"pm10": value})
                for i, value in (("1", 100.0), ("2", 30.0)) for h in range(23)]
        return [m for m in rows if sensor_ids is None or m.sensor_id in sensor_ids], self.source


def one_day_tools(tmp_path, truncated=False):
    return AirQualityTools(OneDayRepository(truncated), Settings(llm_provider="test", cache_dir=tmp_path), Evidence())


def test_too_few_to_rank_still_gives_each_sensors_daily_limit_result(tmp_path):
    tools = one_day_tools(tmp_path)
    result = tools.compare_sensors("pm10", start_date="2026-11-08", end_date="2026-11-14")
    assert result["status"] == "too_few_readings_to_rank"
    assert analysis.ranking_rows(result) == [] and tools.evidence.leading_sensor is None
    rows = {r["sensor_name"]: r for r in result["sensors_with_too_few_readings"]}
    now = {name: next(c for c in r["limit_checks"] if c["in_force"] == "now") for name, r in rows.items()}
    assert (now["Sensor 1"]["days_evaluated"], now["Sensor 1"]["days_above"]) == (1, 1)
    assert (now["Sensor 2"]["days_evaluated"], now["Sensor 2"]["days_above"]) == (1, 0)
    assert any(f.startswith("Sensor 1: EU daily limit 50") and "on 1 of 1 days (2026-11-10)" in f
               for f in result["facts"])
    assert any(f.startswith("Sensor 2: EU daily limit 50") and "on 0 of 1 days" in f for f in result["facts"])
    assert result["unit_assumed"] == {"unit": "µg/m³", "confirmed": False}
    # the same data summarised for one sensor gives the same count
    single = one_day_tools(tmp_path).summarize_air_quality("1", "pm10", start_date="2026-11-08", end_date="2026-11-14")
    assert next(c for c in single["summary"]["limit_checks"] if c["in_force"] == "now")["days_above"] == 1


def test_too_few_to_rank_after_a_partial_read_warns_first_and_keeps_limits_uncertain(tmp_path):
    from tests.test_answer_check import history
    from app.answer_check import check_answer
    tools = one_day_tools(tmp_path, truncated=True)
    result = tools.compare_sensors("pm10", start_date="2026-11-08", end_date="2026-11-14")
    assert result["status"] == "too_few_readings_to_rank" and result["data_read_incomplete"] is True
    assert result["facts"][0].startswith("WARNING: only 46 of 10000 records")
    assert "in the records that were read" in result["facts"][1]
    assert analysis.ranking_rows(result) == [] and tools.evidence.leading_sensor is None
    # limit results reach the model only as unconfirmed verdicts, and the user sees them marked uncertain
    for row in result["sensors_with_too_few_readings"]:
        assert "limit_checks" not in row and all(v["certain"] is False for v in row["limit_verdicts"])
    assert not any(f.startswith("Sensor 1: EU daily limit") for f in result["facts"])
    assert any(f.startswith("Uncertain, only from the records that were read: Sensor 1: EU daily limit")
               for f in tools.evidence.key_facts)
    q = "Which sensor had the most PM10?"
    problems = check_answer("No sensor can be named highest for PM10 this week.", q, history(q, result),
                            [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}], asked_pollutants={"pm10"})
    assert "partial_read" in [p.code for p in problems]


def test_overview_with_too_few_readings_keeps_limit_and_partial_read_warning(tmp_path):
    frame = Frame(question="How is the air?", intent="overview", period=Period(start=START.date(), end=date(2026, 11, 14)))
    tools = AirQualityTools(OneDayRepository(truncated=True), Settings(llm_provider="test", cache_dir=tmp_path),
                            Evidence(), frame=frame)
    result = tools.air_overview(start_date="2026-11-08", end_date="2026-11-14", pollutants=["pm10"])
    block = result["pollutants"][0]
    assert block["status"] == "too_few_readings" and result["data_read_incomplete"] is True
    assert result["facts"][0].startswith("WARNING:")
    assert block["limit"]["verdict"] == "above_limit_at_some_sensors_in_records_read"
    assert block["limit"]["certain"] is False and block["limit"]["sensors_above"] == [
        {"sensor_name": "Sensor 1", "days_above": 1}]


def test_one_sensor_with_a_few_readings_says_the_average_is_not_the_period(tmp_path):
    tools = sparse_tools(tmp_path)
    tools.frame = None
    result = tools.summarize_air_quality("2", "pm10", start_date="2026-11-08", end_date="2026-11-14")
    assert any("Average of the few readings there are: 160.0" in f and "1 of 168 hours" in f for f in result["facts"])
    assert not any(f.startswith("Average over the whole period") for f in result["facts"])


# ---- limit results carry the unconfirmed unit -------------------------------------------------------------


def test_limit_results_say_the_unit_is_assumed_until_confirmed(tmp_path):
    tools = AirQualityTools(NineSensorRepository(), Settings(llm_provider="test", cache_dir=tmp_path), Evidence())
    result = tools.compare_sensors("pm10", start_date="2026-11-08", end_date="2026-11-08")
    assert result["unit_assumed"] == {"unit": "µg/m³", "confirmed": False}
    assert any(f.startswith("Units: the data does not state them") for f in result["facts"])
    assert any("µg/m³" in w and "not confirmed" in w for w in tools.evidence.warnings)


def test_confirmed_units_drop_the_caveat_and_results_without_limits_never_get_it(tmp_path):
    tools = AirQualityTools(NineSensorRepository(), Settings(llm_provider="test", cache_dir=tmp_path), Evidence())
    no_limit = {"facts": ["Sensor 1: readings in 24 of 24 hours."]}
    assert tools._with_unit_caveat(no_limit) is no_limit and not tools.evidence.warnings
    tools.limits = {**tools.limits, "units_confirmed": True}
    result = tools.compare_sensors("pm10", start_date="2026-11-08", end_date="2026-11-08")
    assert "unit_assumed" not in result and not any(f.startswith("Units:") for f in result["facts"])


# ---- too few to rank, more sensors than rows: no limit result is lost or settled -------------------------

THIN_NAMES = [f"Sensor {c}" for c in "ABCDEFGHIJKL"]  # twelve; Sensor K, the 11th, is past the ten rows


class ManyThinRepository(OneDayRepository):
    """Twelve sensors with one judged day each in a week (too few to rank); only Sensor K is above the PM10 limit."""

    def sensors(self):
        return [Sensor(str(i), name, None, None, None, ["pm10"]) for i, name in enumerate(THIN_NAMES, 1)], self.source

    def measurements(self, start, end, sensor_ids=None):
        first = datetime(2026, 11, 9, 23, tzinfo=UTC)
        rows = [Measurement(first + timedelta(hours=h), str(i), {"pm10": 100.0 if i == 11 else 30.0})
                for i in range(1, 13) for h in range(23)]
        return [m for m in rows if sensor_ids is None or m.sensor_id in sensor_ids], self.source


def many_thin(tmp_path, truncated):
    tools = AirQualityTools(ManyThinRepository(truncated), Settings(llm_provider="test", cache_dir=tmp_path), Evidence())
    return tools, tools.compare_sensors("pm10", start_date="2026-11-08", end_date="2026-11-14")


def limit_now(result):
    return next(e for e in result["limit_results_of_all_sensors"] if e["in_force"] == "now")


def test_too_few_to_rank_after_a_partial_read_keeps_an_exceedance_past_the_tenth_sensor(tmp_path):
    import json
    _, result = many_thin(tmp_path, truncated=True)
    assert result["status"] == "too_few_readings_to_rank" and result["data_read_incomplete"] is True
    assert "Sensor K" not in {r["sensor_name"] for r in result["sensors_with_too_few_readings"]}
    assert "Sensor K" in json.dumps(result)  # the model's result, not only the fallback
    now = limit_now(result)
    assert now["certain"] is False and now["verdict"].endswith("_in_records_read")
    assert now["sensors_above"] == [{"sensor_name": "Sensor K", "days_above_in_records_read": 1,
                                     "days_evaluated_in_records_read": 1}]
    assert now["sensors_judged_and_not_above"] == 11 and result["sensors_with_readings"] == 12
    assert '"days_above"' not in json.dumps(result)


def test_too_few_to_rank_after_a_full_read_keeps_an_exceedance_past_the_tenth_sensor(tmp_path):
    _, result = many_thin(tmp_path, truncated=False)
    assert "data_read_incomplete" not in result
    assert any(f.startswith("Sensor K: EU daily limit 50") and "on 1 of 1 days" in f for f in result["facts"])
    now = limit_now(result)
    assert "certain" not in now and not now["verdict"].endswith("_in_records_read")
    assert now["sensors_above"] == [{"sensor_name": "Sensor K", "days_above": 1, "days_evaluated": 1}]
    assert now["sensors_judged_and_not_above"] == 11


def test_the_count_of_quiet_sensors_is_not_settled_after_a_partial_read(tmp_path):
    from app.tools import UNCERTAIN_LIMIT
    quiet = "1 more sensor(s) were judged against the limits and were not above them."
    tools, result = many_thin(tmp_path, truncated=True)
    assert not any(f.endswith("were not above them.") for f in result["facts"])  # the model gets the count above
    assert UNCERTAIN_LIMIT + quiet in tools.evidence.key_facts and quiet not in tools.evidence.key_facts
    tools, result = many_thin(tmp_path, truncated=False)
    assert quiet in result["facts"] and quiet in tools.evidence.key_facts  # a full read keeps it as it was


def thin_codes(result, answer, language=None):
    from tests.test_answer_check import history
    from app.answer_check import check_answer
    q = "Which sensor had the most PM10?"
    return [p.code for p in check_answer(answer, q, history(q, result),
                                         [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}],
                                         asked_pollutants={"pm10"}, language=language)]


def test_too_few_to_rank_answer_must_report_an_exceedance(tmp_path):
    result = one_day_tools(tmp_path).compare_sensors("pm10", start_date="2026-11-08", end_date="2026-11-14")
    assert "exceedance" in thin_codes(result, "There are too few readings to compare the sensors.")
    assert "exceedance" not in thin_codes(result, "There are too few readings to rank the sensors. Sensor 1 was above "
                                                  "the EU daily limit of 50 µg/m³ on 1 of 1 days.")


@pytest.mark.parametrize("truncated", [False, True])
def test_too_few_to_rank_answer_must_report_an_exceedance_past_the_tenth_sensor(tmp_path, truncated):
    _, result = many_thin(tmp_path, truncated)
    read = "Only part of the data could be read. " if truncated else ""
    assert "exceedance" in thin_codes(result, read + "There are too few readings to compare the sensors.")
    assert "exceedance" not in thin_codes(result, read + "There are too few readings to rank the sensors. In the "
                                                  "records that were read, Sensor K was above the EU daily limit on 1 day.")


SHORTAGE = {
    "en": "There are too few readings to compare the sensors.",
    "sl": "Meritev je premalo, nekatere manjkajo.",
    "hu": "Túl kevés a mérés, sok adat hiányzik.",
    "de": "Es gibt zu wenige Messwerte, einige fehlen.",
    "it": "Ci sono troppo poche misure, alcune mancano.",
    "fr": "Il y a trop peu de mesures, certaines manquent.",
    "tr": "Ölçümler yetersiz, bazıları eksik.",
    "el": "Λείπουν μετρήσεις, υπάρχουν κενά.",
    "ro": "Sunt prea puține măsurători, unele lipsesc.",
}


@pytest.mark.parametrize("language", sorted(SHORTAGE))
def test_a_partial_read_is_not_admitted_by_words_about_few_readings(tmp_path, language):
    result = one_day_tools(tmp_path, truncated=True).compare_sensors("pm10", start_date="2026-11-08",
                                                                     end_date="2026-11-14")
    assert "partial_read" in thin_codes(result, SHORTAGE[language], language)
    from tests.test_language_review import READ_IN_PART
    assert "partial_read" not in thin_codes(result, READ_IN_PART[language] + " " + SHORTAGE[language], language)
