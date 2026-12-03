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
