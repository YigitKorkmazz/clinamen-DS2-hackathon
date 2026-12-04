"""The nine live offer shapes, exercised without the network or a language model."""

from datetime import date

import httpx
import pytest

from app.clarify import DataScope, Frame, Period
from app.answer_check import check_answer
from app.config import Settings
from app.connector import ConnectorClient
from app.provenance import Evidence
from app.repository import AirQualityRepository, normalize_sensor
from app.tools import AirQualityTools
from tests.test_live_data import LISTS, NAMES, SERIES, SILENT_SENSOR, THIN_SENSOR, handler
from tests.test_answer_check import history


@pytest.fixture
def catalogue(monkeypatch, tmp_path):
    sensors = [{"id": str(sid), "name": f"Catalogue place {sid}",
                "location": {"type": "Point", "coordinates": [16.165, 46.655]}}
               for sid in sorted({r["entity_id"] for r in SERIES["air_measurements"]})]
    monkeypatch.setitem(LISTS, "air_sensors", sensors)
    monkeypatch.setitem(LISTS, "traffic_counters", [
        {"id": "5426", "name": "Catalogue counter", "location": {
            "type": "Point", "coordinates": [16.1651, 46.6551]}}])
    for key in (*NAMES, "air_sensors", "traffic_counters"):
        monkeypatch.setenv(f"DS2_{key.upper()}_URL", "https://connector.test/api/public")
        monkeypatch.setenv(f"DS2_{key.upper()}_TOKEN", f"token-{key}")
    settings = Settings(data_mode="connector", llm_provider="test", cache_dir=tmp_path)
    client = ConnectorClient(settings, transport=httpx.MockTransport(handler), use_cache=False)
    repo = AirQualityRepository(client, settings)
    scope = DataScope.load(repo)

    def tools(frame=None):
        return AirQualityTools(repo, settings, Evidence(), frame=frame, scope=scope)

    yield repo, scope, tools
    client.close()


def test_geojson_sensor_location_is_a_point_not_an_area_string():
    sensor = normalize_sensor({"type": "Feature", "properties": {"id": "5416", "name": "Markišavci"},
                               "geometry": {"type": "Point", "coordinates": [16.16, 46.68]}})
    assert (sensor.lat, sensor.lon, sensor.name, sensor.area) == (46.68, 16.16, "Markišavci", None)
    sensor = normalize_sensor({"id": "1", "location": {"type": "Point", "coordinates": [16.1, 46.6]}})
    assert sensor.area is None and sensor.lat == 46.6


def test_catalogue_keeps_authoritative_names_and_positions_with_observed_capabilities(catalogue):
    repo, scope, tools = catalogue
    assert not repo.sensors_are_derived
    assert repo.sensor_observation_source.dataset == "air_measurements"
    for sensor in scope.sensors:
        assert sensor.name == f"Catalogue place {sensor.id}"
        assert (sensor.lat, sensor.lon) == (46.655, 16.165)
        assert "pm10" in sensor.pollutants and sensor.last_reading
        assert sensor.place_status is None and sensor.area is None
    assert scope.sensor(str(SILENT_SENSOR)).last_reading.date() == date(2026, 2, 21)
    tool = tools()
    listed = tool.find_sensors("no2")
    assert listed["sensors"] == []  # catalogue has no capabilities; observations say no sensor measures it
    assert {s.dataset for s in tool.evidence.sources} >= {"air_sensors", "air_measurements"}


def test_catalogue_metadata_refreshes_without_replacing_names(catalogue):
    repo, _, _ = catalogue
    repo._sensors_at = 0
    refreshed, _ = repo.sensors()
    assert all(s.last_reading and s.name.startswith("Catalogue place") for s in refreshed)


def test_catalogue_does_not_restore_thin_sensors_to_the_ranking(catalogue):
    tool = catalogue[2]()
    result = tool.compare_sensors("pm10", weeks_before_latest=0)
    assert any(f"ranking includes all {result['sensors_ranked']} sensors" in warning
               for warning in tool.evidence.warnings)
    assert result["sensors_not_reporting"][0]["sensor_name"] == f"Catalogue place {SILENT_SENSOR}"
    assert any(r["sensor_name"] == f"Catalogue place {THIN_SENSOR}"
               for r in result["sensors_not_ranked_too_little_data"])


def test_positioned_traffic_still_reports_missing_dates_and_offers_overlap(catalogue):
    tools = catalogue[2]()
    result = tools.check_traffic("pm10", start_date="2026-11-20", end_date="2026-11-26")
    assert result["verdict"]["overall"] == "no_traffic_data_in_period"
    assert result["traffic_coverage"]["data_ends"] == "2026-11-02"
    assert tools.evidence.traffic_overlap_week == {"start": "2026-10-26", "end": "2026-11-01"}


def test_positioned_traffic_uses_nearest_counter_and_records_both_catalogues(catalogue):
    tool = catalogue[2]()
    result = tool.check_traffic("pm10", sensor_id="5416", start_date="2026-10-26", end_date="2026-11-01")
    assert result["traffic_method"] == "nearest_counter_within_1_km"
    assert result["traffic_coverage"]["stops_before_air_data"]
    assert result["results"][0]["traffic_counter"] == "Catalogue counter"
    assert result["results"][0]["counter_distance_km"] < 1
    assert {s.dataset for s in tool.evidence.sources} >= {
        "air_sensors", "traffic_counters", "air_measurements", "traffic_counts"}


def test_assumed_traffic_period_moves_but_explicit_period_only_clips(catalogue):
    frame = Frame(question="Was traffic related to PM10?", intent="compare", pollutants=["pm10"],
                  period=Period(weeks_back=0), assumed=["period"])
    tool = catalogue[2](frame)
    result = tool.check_traffic("pm10")
    assert result["period_moved_to_latest_traffic_week"]
    assert frame.period.start == date(2026, 10, 26) and frame.period.end == date(2026, 11, 1)
    result = catalogue[2]().check_traffic("pm10", start_date="2026-10-30", end_date="2026-11-06")
    assert result["period_cut_at_traffic_end"] and result["period"]["end"].startswith("2026-11-02")
    assert not result.get("period_moved_to_latest_traffic_week")


def test_catalogue_positions_enable_districts_and_confirmed_place_descriptions(catalogue):
    tool = catalogue[2]()
    result = tool.compare_districts("pm10", weeks_before_latest=0)
    assert result["districts"][0]["district"] == "Center"
    assert {s.dataset for s in tool.evidence.sources} >= {"geo", "city_districts", "air_sensors"}
    assert result["limit_checks_by_sensor"][0]["sensor_name"].startswith("Catalogue place")
    assert "no_sensor_can_be_placed_in_a_district" not in str(result)
    places = catalogue[2]().describe_places("Catalogue place 5416")
    assert places["notes"]["sensor_coordinates"] == "available"
    assert places["air_sensors"][0]["place"] == "Catalogue place 5416"
    assert not places["air_sensors"][0].get("place_status")


def test_district_limit_results_require_a_named_sensor():
    result = {"districts": [{"district": "Park", "value": 63.3}], "limit_checks_by_sensor": [
        {"sensor_name": "Lendavska ulica", "district": "Center", "limit_checks": [
            {"rule": "EU daily PM10", "in_force": "now", "limit": 50, "days_above": 2, "days_evaluated": 6}]}]}
    calls = [{"tool": "compare_districts", "args": {"pollutant": "pm10"}}]
    def problems(answer):
        return [p.code for p in check_answer(answer, "PM10?", history("PM10?", result), calls, language="en")]
    assert "district_limit_sensor" in problems("In Park the daily average exceeded the EU daily limit of 50 on 2 of 6 days.")
    assert "district_limit_sensor" not in problems("At Lendavska ulica, the EU daily limit of 50 was exceeded on 2 of 6 days.")
