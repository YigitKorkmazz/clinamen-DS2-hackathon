"""The live Murska Sobota offers: no sensor or counter list, faulty values, traffic that stops early.

The data here is small and made up, but shaped like the live Connector: one URL for every dataset,
the token selects the dataset, time series are paged, outlines come one per ?id=.
"""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart

from app import quality
from app.agent import INSTRUCTIONS
from app.answer_check import check_answer, mentions_date
from app.clarify import DataScope, Frame, Period
from app.config import Settings
from app.connector import ConnectorClient
from app.followups import follow_ups
from app.interpretation import Interpretation, resolve_interpretation
from app.provenance import Evidence
from app.repository import AirQualityRepository
from app.tools import AirQualityTools

URL = "https://connector.test/api/public"
START = datetime(2026, 10, 1, tzinfo=UTC)
AIR_END = datetime(2026, 11, 30, 22, tzinfo=UTC)
TRAFFIC_END = datetime(2026, 11, 2, 13, tzinfo=UTC)
FULL_SENSORS = [5408, 5409, 5415, 5416, 5417, 5607, 5608, 5609, 5610, 5611, 5637]
HALF_SENSOR, THIN_SENSOR, SILENT_SENSOR = 5418, 5421, 5605
FAULT_TIME = datetime(2026, 11, 28, 10, tzinfo=UTC)
NAMES = ("air_measurements", "traffic_counts", "city_districts", "settlements", "streets", "bike_stations", "geo")


def stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def hours(start: datetime, end: datetime):
    t = start
    while t <= end:
        yield t
        t += timedelta(hours=1)


def reading(t, sensor, pm10, pm25, pm1=1.0):
    return {"time": stamp(t), "entity_id": sensor, "pm1": pm1, "pm10": pm10, "pm25": pm25, "o3": None, "no2": None}


def air_rows():
    rows = [reading(datetime(2026, 2, 21, 8, tzinfo=UTC), SILENT_SENSOR, 12.0, 8.0)]
    for i, t in enumerate(hours(START, AIR_END)):
        for rank, sensor in enumerate([*FULL_SENSORS, HALF_SENSOR, THIN_SENSOR]):
            if (sensor == HALF_SENSOR and i % 2) or (sensor == THIN_SENSOR and i % 20):
                continue
            level = 90.0 if sensor == THIN_SENSOR else 60.0 if sensor == 5637 else 10.0 + rank + (t.hour % 5)
            rows.append(reading(t, sensor, level, level / 2))
    faults = {FAULT_TIME: (65535.0, 65535.0, 65535.0), FAULT_TIME + timedelta(hours=1): (0.0, 0.0, 0.0),
              FAULT_TIME + timedelta(hours=2): (5.0, 9.0, 1.0)}
    for row in rows:
        t = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
        if row["entity_id"] == 5416 and t in faults:
            row["pm10"], row["pm25"], row["pm1"] = faults[t]
    return rows


def traffic_rows():
    rows = []
    for i, t in enumerate(hours(START, TRAFFIC_END)):
        rows += [{"time": stamp(t), "entity_id": 5426, "count": 20.0 + 5 * t.hour},
                 {"time": stamp(t), "entity_id": 5427, "count": 10.0 + t.hour}]
        if i % 50 == 0:  # a counter that hardly reports is left out of the town-wide sum
            rows.append({"time": stamp(t), "entity_id": 5429, "count": 999.0})
    return rows


SERIES = {"air_measurements": sorted(air_rows(), key=lambda r: r["time"]), "traffic_counts": traffic_rows()}
LISTS = {
    "city_districts": [{"id": 5410, "naziv": "Center"}, {"id": 5411, "naziv": "Park"}],
    "settlements": [{"id": 2, "naziv": "Bakovci", "ulice": True}, {"id": 3, "naziv": "Murska Sobota", "ulice": True}],
    "streets": [{"id": 25, "naziv": "Cvetna ulica", "naselje": "Bakovci"},
                {"id": 26, "naziv": "Slovenska ulica", "naselje": "Murska Sobota"}],
    "bike_stations": [{"id": "1", "name": "Murska Sobota - Park", "totalSlotNumber": 10},
                      {"id": "2", "name": "MURSKA SOBOTA - Kolodvor", "totalSlotNumber": 8},
                      {"id": "3", "name": "Moravske Toplice - Bike Center", "totalSlotNumber": 10}],
}
SQUARE = {"type": "MultiPolygon", "coordinates": [[[[16.16, 46.65], [16.17, 46.65], [16.17, 46.66],
                                                    [16.16, 46.66], [16.16, 46.65]]]]}


def handler(request: httpx.Request) -> httpx.Response:
    dataset = request.headers["Authorization"].removeprefix("token-")
    q = dict(request.url.params)
    if dataset == "geo":
        return httpx.Response(200, json=SQUARE if q.get("id") else None)
    if dataset in LISTS:
        return httpx.Response(200, json=LISTS[dataset])
    rows = SERIES[dataset]
    size, page = int(q.get("pageSize", 100)), int(q.get("page", 1))
    if size > 1000:
        return httpx.Response(500)
    if "fromTime" in q:
        rows = [r for r in rows if r["time"] >= q["fromTime"]]
    if "toTime" in q:
        rows = [r for r in rows if r["time"] <= q["toTime"]]
    if "entityId" in q:
        rows = [r for r in rows if str(r["entity_id"]) == q["entityId"]]
    if q.get("order") == "desc":
        rows = rows[::-1]
    return httpx.Response(200, json={"page": page, "pageSize": size, "total": len(rows),
                                     "items": rows[(page - 1) * size : page * size]})


@pytest.fixture
def live(monkeypatch, tmp_path):
    for name in NAMES:
        monkeypatch.setenv(f"DS2_{name.upper()}_URL", URL)
        monkeypatch.setenv(f"DS2_{name.upper()}_TOKEN", f"token-{name}")
    for name in ("AIR_SENSORS", "TRAFFIC_COUNTERS"):
        monkeypatch.setenv(f"DS2_{name}_URL", "")
        monkeypatch.setenv(f"DS2_{name}_TOKEN", "")
    settings = Settings(data_mode="connector", llm_provider="test", cache_dir=tmp_path / "cache")
    client = ConnectorClient(settings, transport=httpx.MockTransport(handler), use_cache=False)
    repo = AirQualityRepository(client, settings)
    scope = DataScope.load(repo)

    def tools(frame=None):
        return AirQualityTools(repo, settings, Evidence(), frame=frame, scope=scope)

    return tools, repo, scope


# ---- faulty values --------------------------------------------------------------------------


def test_cleaning_removes_error_codes_and_all_zero_particles():
    values, flags = quality.clean({"pm10": 65535.0, "pm25": 4.0, "no2": -1.0})
    assert values == {"pm10": None, "pm25": 4.0, "no2": None} and set(flags) == {"sentinel_65535", "negative"}
    values, flags = quality.clean({"pm1": 0.0, "pm10": 0.0, "pm25": 0.0, "o3": 30.0})
    assert values == {"pm1": None, "pm10": None, "pm25": None, "o3": 30.0} and flags == ("pm_all_zero",)
    values, flags = quality.clean({"pm10": 5.0, "pm25": 9.0})
    assert values["pm25"] == 9.0 and flags == ("pm25_above_pm10",)  # doubtful, but kept


def test_faulty_readings_never_reach_an_average(live):
    tools = live[0]()
    out = tools.summarize_air_quality("5416", "pm10", weeks_before_latest=0)
    assert "65535" not in str(out["facts"][0]) and out["faulty_readings"]
    assert any("65535" in f and "removed" in f for f in out["facts"])


# ---- sensors without a sensor list -------------------------------------------------------------


def test_sensor_list_comes_from_the_measurements(live):
    _, repo, scope = live
    by_id = {s.id: s for s in scope.sensors}
    assert set(by_id) == {str(i) for i in [*FULL_SENSORS, HALF_SENSOR, THIN_SENSOR, SILENT_SENSOR]}
    assert by_id["5416"].area == "Markišavci" and by_id["5416"].place_status == "unconfirmed"
    assert "not the data" in by_id["5416"].public()["area_source"]
    assert live[0]().find_sensors()["sensors_listed"] == len(by_id)
    assert by_id["5416"].pollutants == ["pm10", "pm25", "pm1"] and by_id["5416"].interval_minutes == 60
    assert scope.sensors[-1].id == "5605" and by_id["5605"].last_reading.date() == date(2026, 2, 21)
    assert repo.sensors_are_derived


def test_data_quality_names_each_kind_of_problem(live):
    out = live[0]().check_data_quality(weeks_before_latest=0)
    status = out["sensors_by_status"]
    assert status["no_usable_data"] == ["Sensor 5605"] and "Sensor 5421" in status["large_gaps"]
    assert "Sensor 5416" in status["usable_with_minor_faults"] and "Sensor 5408" in status["good"]
    assert out["fault_totals"] == {"sentinel_65535": 1, "pm_all_zero": 1, "pm25_above_pm10": 1}
    assert out["sensors_without_any_finding"] + out["sensors_with_a_finding"] == out["sensors_checked"] == 14


def test_comparison_leaves_out_silent_and_barely_reporting_sensors(live):
    tools = live[0]()
    out = tools.compare_sensors("pm10", weeks_before_latest=0, rank_by="period_average")
    assert out["sensors_not_reporting"] and out["sensors_not_ranked_too_little_data"]
    text = " ".join(out["facts"])
    assert "Sensor 5605" in text and "Sensor 5421" in text
    assert out["rows_shown"] == "leading rows and the last one" and out["sensors_ranked"] == 12  # 11 full sensors and the half-complete one
    assert len(out["ranking_by_period_average"]) == 6  # the model gets the leading sensors; the page gets all of them
    assert any("exceeded at Sensor" in f for f in out["facts"])  # a breached limit is among the model's facts

    names = [row["sensor_name"] for row in out["ranking_by_period_average"]]
    history = [ModelRequest(parts=[UserPromptPart("Rank them")]),
               ModelResponse(parts=[ToolCallPart("compare_sensors", {})]),
               ModelRequest(parts=[ToolReturnPart("compare_sensors", out, tool_call_id="t")])]

    def order_problem(*listed):
        found = check_answer("; ".join(listed), "Rank them", history, [{"tool": "compare_sensors", "args": {}}])
        return any(getattr(p, "code", "") == "order" for p in found)

    assert not order_problem(names[0], names[-1], names[1], names[2])  # 'highest ..., lowest ...' first
    assert order_problem(names[2], names[1], names[0])


# ---- traffic without counter positions ---------------------------------------------------------


def traffic_frame(period, assumed=()):
    return Frame(question="Was it the traffic?", intent="compare", pollutants=["pm10"], period=period,
                 assumed=list(assumed))


def test_assumed_week_without_traffic_moves_to_the_latest_counted_week(live):
    frame = traffic_frame(Period(weeks_back=0), ["period"])
    tools = live[0](frame)
    out = tools.check_traffic("pm10")
    assert out["period_moved_to_latest_traffic_week"] and out["period"]["start"].startswith("2026-10-26")
    assert out["traffic_coverage"] == {"data_ends": "2026-11-02", "stops_before_air_data": True}
    assert out["counters_used"] == ["5426", "5427"]
    assert out["traffic_method"] == "all_reporting_counters_added_together"
    assert frame.period == Period(start=date(2026, 10, 26), end=date(2026, 11, 1))
    assert tools.evidence.tool_calls[-1]["args"]["start_date"] == "2026-10-26"


def test_chosen_days_after_the_traffic_data_are_not_moved(live):
    frame = traffic_frame(Period(start=date(2026, 11, 10), end=date(2026, 11, 16)))
    tools = live[0](frame)
    out = tools.check_traffic("pm10")
    assert out["verdict"]["overall"] == "no_traffic_data_in_period"
    week = {"start": "2026-10-26", "end": "2026-11-01"}
    assert out["latest_full_week_with_traffic"] == week == tools.evidence.traffic_overlap_week

    suggestion = follow_ups(frame, live[2], tools.evidence)[0]
    assert "across all sensors" in suggestion["message"] and "2026-10-26" in suggestion["message"]


def test_partly_covered_period_is_cut_where_traffic_ends(live):
    out = live[0](traffic_frame(Period(start=date(2026, 10, 28), end=date(2026, 11, 5)))).check_traffic("pm10")
    assert out["period_cut_at_traffic_end"] and out["period"]["end"].startswith("2026-11-02")


def test_traffic_summary_and_missing_weeks(live):
    tools = live[0]
    out = tools().summarize_traffic("2026-10-19", "2026-10-25")
    assert out["counters_added_together"] == ["5426", "5427"] and out["together"]["average_vehicles_per_day"] > 0
    assert out["counter_locations"] == "not_in_the_data"
    later = tools().summarize_traffic(weeks_before_latest=0, start_date="2026-11-20", end_date="2026-11-26")
    assert later["status"] == "no_traffic_data_in_period"


def test_answer_must_say_when_the_traffic_data_ends():
    result = {"traffic_coverage": {"data_ends": "2026-11-02", "stops_before_air_data": True}}
    history = [ModelRequest(parts=[UserPromptPart("How busy was the traffic?")]),
               ModelResponse(parts=[ToolCallPart("summarize_traffic", {})]),
               ModelRequest(parts=[ToolReturnPart("summarize_traffic", result, tool_call_id="t")])]

    def codes(answer):
        found = check_answer(answer, "How busy was the traffic?", history, [{"tool": "summarize_traffic", "args": {}}])
        return {getattr(p, "code", "") for p in found}

    assert "traffic_ends" in codes("Traffic was steady.")
    assert "traffic_ends" not in codes("Traffic was steady. The counts end on 2 November 2026.")
    assert mentions_date("Podatki segajo do 2. novembra 2026.", "2026-11-02")
    assert not mentions_date("Data for 2026-11-12.", "2026-11-02")


# ---- places ----------------------------------------------------------------------------------


def test_places_answer_from_the_reference_datasets(live):
    tools = live[0]
    street = tools().describe_places("Cvetna ulica")
    assert street["streets"] == [{"name": "Cvetna ulica", "settlement": "Bakovci"}]
    overview = tools().describe_places()
    assert overview["bike_stations_by_municipality"] == {"Murska Sobota": 2, "Moravske Toplice": 1}
    assert overview["districts"][0]["area_km2"] > 0
    assert tools().describe_places("Atlantis")["status"] == "not_found"
    kind = tools().describe_places("bike")  # a kind of thing, not the station called "Bike Center"
    assert kind["bike_stations_total"] == 3 and "asked_about" not in kind


def test_districts_cannot_be_ranked_without_sensor_positions(live):
    out = live[0]().compare_districts("pm10", weeks_before_latest=0)
    assert out["status"] == "no_sensor_can_be_placed_in_a_district"
    assert [d["district"] for d in out["districts"]] == ["Center", "Park"]


# ---- the new kinds of question ----------------------------------------------------------------


def test_new_intents_need_only_what_they_use():
    assert Frame(question="x", intent="quality").required() == ["period"]
    assert Frame(question="x", intent="traffic").required() == ["period"]
    assert Frame(question="x", intent="places").required() == []


def test_all_sensors_is_never_followed_by_which_sensor():
    text = "Was traffic related to PM10 across all sensors from 2026-10-26 to 2026-11-01?"
    value = Interpretation(language="en", relation="new", intent=None, ranks_sensors=False, metric=None,
                           period=None, pollutants=["pm10"], sensors=[], all_sensors=True,
                           evidence={"pollutant": "PM10"})
    frame, _ = resolve_interpretation(value, text, None)
    assert frame.intent == "compare" and "sensor" not in frame.required()


def test_the_user_message_states_the_language_without_ordering_it():
    """Azure's prompt shield blocked 'Which bike stations are in Murska Sobota?' as a jailbreak
    when an order about the language was appended to the user's own message."""
    prompt = Frame(question="Which bike stations are in Murska Sobota?", language="en",
                   intent="places").prompt(None)
    assert prompt.splitlines()[:2] == ["Which bike stations are in Murska Sobota?", "Response language: en"]
    assert "keep all explanations in that language" in INSTRUCTIONS
