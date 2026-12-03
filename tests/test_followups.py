from datetime import date

from app.clarify import DataScope, Frame, Period
from app.followups import follow_ups
from app.provenance import Evidence
from app.repository import Sensor


def scope(first=date(2026, 11, 1)):
    return DataScope([Sensor("5401", "Centre", None, None, None, ["pm10", "pm25"]),
                      Sensor("5402", "East", None, None, None, ["pm10", "pm25"])],
                     first, date(2026, 11, 21), (date(2026, 11, 15), date(2026, 11, 21)))


def evidence():
    return Evidence(periods=[{"start": "2026-11-15 00:00 UTC", "end": "2026-11-21 23:59 UTC"}])


def test_previous_period_and_measure_change_preserve_the_users_scope():
    frame = Frame(question="Peaks", intent="compare", pollutants=["pm10"], sensors=["5401", "5402"],
                  period=Period(weeks_back=0), metric="highest_hourly")
    choices = follow_ups(frame, scope(), evidence())
    previous = choices[0]["message"]
    assert "2026-11-08 to 2026-11-14" in previous
    assert "single highest hourly" in previous and "5401, 5402" in previous
    average = choices[1]["message"]
    assert "averages" in average and "2026-11-15 to 2026-11-21" in average and "5401, 5402" in average


def test_does_not_offer_an_out_of_coverage_previous_period():
    frame = Frame(question="Average", intent="compare", pollutants=["pm10"], period=Period(weeks_back=0))
    choices = follow_ups(frame, scope(first=date(2026, 11, 15)), evidence())
    assert not any("previous" in c["label"] for c in choices)


def test_inventory_suggestion_names_the_pollutant_measure_and_period():
    choices = follow_ups(Frame(question="List sensors", intent="inventory"), scope(), Evidence())
    assert len(choices) == 1
    assert choices[0]["label"] == "Compare PM10 averages · latest week"
    assert "all sensors" in choices[0]["message"]


def test_pm25_daily_check_does_not_suggest_a_current_daily_limit():
    frame = Frame(question="Average", intent="single", sensors=["5401"], pollutants=["pm25"],
                  period=Period(weeks_back=0))
    choices = follow_ups(frame, scope(), evidence())
    rule = next(c for c in choices if "daily limit" in c["label"])
    assert "2030" in rule["label"] and "2030" in rule["message"]
    assert "current" not in rule["message"]


def test_missing_context_or_failed_tools_do_not_generate_questions():
    frame = Frame(question="Average", intent="single", sensors=["5401"], pollutants=["pm10"],
                  period=Period(weeks_back=0))
    assert follow_ups(frame, None, evidence()) == []
    assert follow_ups(frame, scope(), Evidence()) == []
    unknown = DataScope(scope().sensors, None, None, None)
    assert follow_ups(frame, unknown, evidence()) == []


def test_saved_answer_suggestions_do_not_drift_when_the_latest_data_changes():
    frame = Frame(question="Average", intent="compare", pollutants=["pm10"], period=Period(weeks_back=0))
    updated = scope()
    updated.last = date(2026, 11, 28)
    updated.latest_week = (date(2026, 11, 22), date(2026, 11, 28))
    choices = follow_ups(frame, updated, evidence())
    assert "2026-11-15 to 2026-11-21" in choices[1]["message"]
    assert "2026-11-08 to 2026-11-14" in choices[0]["message"]
