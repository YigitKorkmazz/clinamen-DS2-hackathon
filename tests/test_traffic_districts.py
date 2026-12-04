"""'Was it the traffic?' and district comparisons on the synthetic sample data.

The sample data is built so the answers are known: rush-hour NO2 follows the counters closely,
the 10-13 November PM10 episode came with ordinary traffic, Bakovci has no counter within 1 km,
and the Park district has no sensor.
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from app import main
from app.answer_check import check_answer
from app.clarify import DataScope, Frame, is_follow_up, resolved_values
from app.config import Settings
from app.connector import ConnectorClient
from app.geo import contains, parse_shape
from app.provenance import Evidence
from app.repository import AirQualityRepository, normalize_count, normalize_counter, normalize_district
from app.sample_transport import SampleTransport
from app.tools import AirQualityTools
from tests.test_api import current_returns


def make_tools(frame=None, scope=None) -> AirQualityTools:
    settings = Settings(data_mode="sample", llm_provider="test")
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    return AirQualityTools(AirQualityRepository(client, settings), settings, Evidence(), frame=frame, scope=scope)


@pytest.fixture
def scope():
    return DataScope.load(make_tools().repo)


# ---- was it the traffic? ------------------------------------------------------------------------


def test_episode_days_had_ordinary_traffic():
    out = make_tools().check_traffic("pm10", sensor_id="5401", weeks_before_latest=1)
    result = out["results"][0]
    assert result["traffic_counter"].startswith("Sample counter A") and result["counter_distance_km"] < 0.5
    high = result["days"]["high_days"]
    assert sorted(h["date"] for h in high) == ["2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13"]
    assert all(95 <= h["traffic_percent_of_usual"] <= 105 for h in high)
    assert result["days"]["high_days_traffic"] == "ordinary"
    # PM10 moves a little with traffic hour by hour, but the episode days had ordinary traffic: both are reported
    assert out["verdict"]["overall"] == "follows_traffic_hour_by_hour"
    assert out["verdict"]["hourly_link"] == "follows_traffic" and out["verdict"]["high_days"] == "not_higher"
    assert any("compared with a usual day: ordinary" in f for f in out["facts"])
    assert not any("explain" in f or "caused" in f for f in out["facts"])  # facts carry numbers and labels, no conclusion


def test_rush_hour_no2_follows_traffic_and_far_sensors_are_skipped():
    out = make_tools().check_traffic("no2", weeks_before_latest=0)
    by_sensor = {r["sensor_id"]: r for r in out["results"]}
    assert by_sensor["5402"]["hourly"]["correlation"] >= 0.9 and by_sensor["5402"]["hourly"]["follows_traffic"] == "strongly"
    busy, quiet = by_sensor["5402"]["hourly"]["busiest_quarter"], by_sensor["5402"]["hourly"]["quietest_quarter"]
    assert busy["average"] > 2 * quiet["average"]
    assert out["sensors_without_nearby_counter"] == ["5405"]
    assert any("no traffic counter within 1 km of Sample sensor 5 - Bakovci" in f for f in out["facts"])


def test_rush_hour_no2_is_reported_as_following_traffic():
    """Regression: NO2 tracks traffic at every sensor (correlation up to 0.95) and used to be 'does not explain'."""
    v = make_tools().check_traffic("no2", weeks_before_latest=0)["verdict"]
    assert v["overall"] == "follows_traffic_hour_by_hour"
    assert v["hourly_link"] == "follows_traffic" and v["high_days"] == "no_high_days"


def test_a_quiet_week_has_no_standout_days_to_explain():
    out = make_tools().check_traffic("no2", sensor_id="5401", weeks_before_latest=0)
    assert out["results"][0]["days"]["high_days"] == []
    assert any(f.startswith("No day stood out") for f in out["facts"])


def test_traffic_check_records_sources_and_charts():
    tools = make_tools()
    tools.check_traffic("pm10", sensor_id="5404", weeks_before_latest=0)
    datasets = {s.dataset for s in tools.evidence.sources}
    assert {"air_measurements", "traffic_counters", "traffic_counts"} <= datasets
    assert [c.title for c in tools.evidence.charts] == ["PM10 - daily averages", "Traffic - vehicles per day"]
    assert tools.analysis_ran


def test_traffic_check_respects_the_gate(scope):
    single = Frame(question="Was it the traffic?", intent="single", pollutants=["pm10"])
    tools = make_tools(single, scope)
    out = tools.check_traffic("pm10", weeks_before_latest=0)
    assert set(out["missing_information"]) == {"period", "sensor"} and not tools.evidence.sources
    everywhere = Frame.from_text("Compare PM10 across all sensors in the previous week", scope)
    out = make_tools(everywhere, scope).check_traffic("no2", sensor_id="5401")  # the user's choices win
    assert {r["sensor_id"] for r in out["results"]} == {"5401", "5402", "5403", "5404"}
    # The episode days had ordinary traffic everywhere, but two sensors follow traffic hour by hour and two
    # hardly do: the sensors disagree, so neither "no link" nor "traffic" is claimed
    assert out["verdict"]["overall"] == "mixed" and out["verdict"]["proves_cause"] is False
    assert out["verdict"]["hourly_link"] == "mixed" and out["verdict"]["high_days"] == "not_higher"
    assert not any("Short answer" in f or "does NOT explain" in f for f in out["facts"])  # no prewritten conclusion
    assert "facts" not in out["results"][0]  # the numbers are returned once, not twice
    assert "PM10" in out["facts"][0] and "2026-11-08" in out["facts"][0]  # one compact line per sensor follows
    assert len(out["facts"]) == 6


def test_unknown_or_wrong_sensor_is_an_error():
    assert "Unknown sensor" in make_tools().check_traffic("pm10", sensor_id="9999")["error"]
    assert "does not measure" in make_tools().check_traffic("pm25", sensor_id="5403")["error"]


# ---- districts ---------------------------------------------------------------------------------


def test_districts_are_ranked_and_gaps_are_named():
    out = make_tools().compare_districts("pm10", weeks_before_latest=0, include_traffic=True)
    assert [r["district"] for r in out["districts"]] == ["Center", "Černelavci", "Rakičan", "Bakovci", "Krog"]
    assert out["districts"][0]["value"] == 27.4
    assert out["districts_without_sensor"] == ["Park"]
    assert out["district_comparison_complete"] is False  # Bakovci's sensor has a gap
    assert out["districts"][1]["vehicles_per_day"] > out["districts"][0]["vehicles_per_day"]
    assert "vehicles_per_day" not in out["districts"][3]  # no counter in Bakovci
    assert any("Park. Nothing can be said" in f for f in out["facts"])


def test_districts_by_single_highest_hour():
    out = make_tools().compare_districts("pm10", weeks_before_latest=0, rank_by="highest_hourly")
    assert out["districts"][0]["district"] == "Krog" and out["districts"][0]["value"] == 96.0
    assert "error" in make_tools().compare_districts("pm10", rank_by="median")


def test_find_sensors_names_the_district():
    out = make_tools().find_sensors(place="Černelavci")
    assert [(s["id"], s["district"]) for s in out["sensors"]] == [("5402", "Černelavci")]


# ---- record shapes -------------------------------------------------------------------------------


def test_geometry_formats():
    square = "POLYGON ((16.0 46.0, 16.1 46.0, 16.1 46.1, 16.0 46.1, 16.0 46.0))"
    assert contains(parse_shape(square), 46.05, 16.05) and not contains(parse_shape(square), 46.2, 16.05)
    multi = "SRID=4326;MULTIPOLYGON (((0 0, 1 0, 1 1, 0 1, 0 0)), ((5 5, 6 5, 6 6, 5 6, 5 5)))"
    assert contains(parse_shape(multi), 5.5, 5.5) and not contains(parse_shape(multi), 3, 3)
    holed = {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
                                                [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]]}
    assert contains(parse_shape(holed), 1, 1) and not contains(parse_shape(holed), 5, 5)
    feature = {"type": "Feature", "properties": {"naziv": "Park"}, "geometry": holed}
    district = normalize_district(feature)
    assert district.name == "Park" and contains(district.shape, 1, 1)


def test_counter_and_count_shapes():
    counter = normalize_counter({"properties": {"counter_id": "A1", "name": "Main"},
                                 "geometry": {"type": "Point", "coordinates": [16.17, 46.66]}})
    assert (counter.id, counter.lat, counter.lon) == ("A1", 46.66, 16.17)
    assert normalize_count({"time": "2026-11-01T08:15:00Z", "counter_id": 5, "count": -3}) is None
    tools = make_tools()
    rows = [{"time": "2026-11-20T08:00:00Z", "entity_id": 901, "vehicle_count": 100},
            {"time": "2026-11-20T08:30:00Z", "entity_id": 901, "vehicle_count": 50}]  # lanes / intervals
    tools.repo.client.fetch = lambda key, params=None, **kw: type("R", (), {"items": rows, "source": None})()
    counts, _ = tools.repo.traffic_counts(datetime(2026, 11, 20, tzinfo=UTC), datetime(2026, 11, 21, tzinfo=UTC))
    assert [(c.counter_id, c.vehicles) for c in counts] == [("901", 150.0)]


# ---- conversation ---------------------------------------------------------------------------------


def test_follow_up_and_answer_checks_know_the_new_tools():
    assert is_follow_up("Was it the traffic?") and is_follow_up("Is that really the traffic?")
    assert Frame.from_text("Which district had the worst PM10 last week?", None).intent == "compare"
    done = resolved_values(Frame(question="x", intent="compare"),
                           [{"tool": "check_traffic", "args": {"pollutant": "no2", "weeks_before_latest": 1}}])
    assert done.pollutants == ["no2"] and done.period.weeks_back == 1
    problems = check_answer("I will call check_traffic now.", "Was it the traffic?", [], [])
    assert any("tool call as text" in p for p in problems)
    q = "Which district had the highest PM10?"
    assert not any("compare_sensors" in p for p in check_answer("Nothing.", q, [], [{"tool": "compare_districts", "args": {}}]))


from app.answer_check import _exceedances_now  # noqa: E402


def traffic_agent(messages, info):
    returns = current_returns(messages)
    asked = next(p.content for m in reversed(messages) for p in getattr(m, "parts", [])
                 if isinstance(p, UserPromptPart) and "<pyai:retry_feedback>" not in str(p.content))
    if not returns:
        if "traffic" in asked.lower():
            return ModelResponse(parts=[ToolCallPart("check_traffic", {"pollutant": "pm10", "sensor_id": "5401"})])
        return ModelResponse(parts=[ToolCallPart("compare_sensors", {"pollutant": "pm10", "rank_by": "period_average"})])
    result = returns[-1].content
    if "results" in result:
        high = result["results"][0]["days"]["high_days"]
        return ModelResponse(parts=[TextPart(
            "No. PM10 was high on " + ", ".join(h["date"] for h in high) + ", but traffic on those days was "
            + ", ".join(f"{h['traffic_percent_of_usual']}%" for h in high) + " of usual, so traffic does not explain it."
        )])
    top = result["ranking_by_period_average"][0]
    days = ", ".join(str(n) for n in sorted(_exceedances_now([result]))) or "no"
    return ModelResponse(parts=[TextPart(f"{top['sensor_name']} had the highest average, {top['period_average']} µg/m³, "
                                         f"with the daily limit exceeded on {days} days.")])


def test_was_it_the_traffic_follow_up_end_to_end(monkeypatch, tmp_path, scripted_interpretation):
    monkeypatch.setenv("DATA_MODE", "sample")
    monkeypatch.setenv("LLM_PROVIDER", "test")
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    main.get_settings.cache_clear()
    with TestClient(main.app) as c:
        c.app.state.model = FunctionModel(traffic_agent)
        first = c.post("/api/chat", json={"message": "Which sensor had the highest average PM10 in the previous week?"}).json()
        assert first["type"] == "answer" and "city centre" in first["answer"]
        follow = c.post("/api/chat", json={"message": "Was it the traffic?", "session_id": first["session_id"]}).json()
    main.get_settings.cache_clear()
    assert follow["type"] == "answer", follow
    assert "2026-11-10" in follow["answer"] and "does not explain" in follow["answer"]
    call = follow["evidence"]["tool_calls"][-1]
    assert call["tool"] == "check_traffic" and call["args"]["weeks_before_latest"] == 1  # the period carried over
    assert follow["settled"]["pollutant"] == "PM10"
    assert any(ch["title"].startswith("Traffic") for ch in follow["evidence"]["charts"])


def test_probe_lists_traffic_and_district_datasets_as_optional(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_MODE", "connector")
    monkeypatch.setenv("LLM_PROVIDER", "test")
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    for key in ("AIR_SENSORS", "AIR_MEASUREMENTS"):
        monkeypatch.setenv(f"DS2_{key}_URL", "http://sample.local/x")
        monkeypatch.setenv(f"DS2_{key}_TOKEN", "t")
    for key in ("TRAFFIC_COUNTERS", "TRAFFIC_COUNTS", "CITY_DISTRICTS"):
        monkeypatch.setenv(f"DS2_{key}_URL", "")
    main.get_settings.cache_clear()
    from app import health

    class Repo:
        class client:
            @staticmethod
            def fetch(key, **kw):
                from app.datasets import endpoint_for
                endpoint_for(key, main.get_settings())
                return type("R", (), {"source": type("S", (), {"total_available": 1, "origin": "api"})()})()

    out = health.probe_data(Repo())
    main.get_settings.cache_clear()
    assert out["air_sensors"]["ok"] and not out["traffic_counts"]["ok"] and out["traffic_counts"]["optional"]
    assert all(d["ok"] or d.get("optional") for d in out.values())


# ---- the verdict and the causal-claim check --------------------------------------------------------


def traffic_history(overall):
    from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
    result = {"verdict": {"overall": overall}, "facts": ["PM10 ..."], "results": []}
    return [ModelRequest(parts=[UserPromptPart("Was it the traffic?")]),
            ModelResponse(parts=[ToolCallPart("check_traffic", {"pollutant": "pm10"})]),
            ModelRequest(parts=[ToolReturnPart("check_traffic", result, tool_call_id="t")])]


def causal_problems(answer, overall):
    return [p for p in check_answer(answer, "Was it the traffic?", traffic_history(overall), [{"tool": "check_traffic", "args": {}}],
                                    wants_comparison=False) if "traffic check" in p]


def test_a_cause_is_not_claimed_when_the_verdict_does_not_support_it():
    assert causal_problems("The high PM10 was caused by heavy traffic on those days.", "no_link_found")
    assert causal_problems("Zaradi prometa je bil PM10 visok.", "no_link_found")
    assert causal_problems("Traffic explains the peaks.", "mixed")


def test_denying_the_cause_or_a_supported_verdict_is_fine():
    assert not causal_problems("Traffic does not explain the high days; it was ordinary on those days.", "no_link_found")
    assert not causal_problems("Promet ne pojasnjuje visokih vrednosti.", "no_link_found")
    assert not causal_problems("Traffic may have contributed: it was 130% of usual.", "traffic_may_have_contributed")
    assert not causal_problems("PM10 was high on 2026-11-10 and traffic was ordinary.", "no_link_found")


# ---- the verdict judges the hourly link and the high days apart --------------------------------------------


def _hours(days: int):
    from datetime import timedelta
    start = datetime(2026, 10, 1, tzinfo=UTC)
    return [start + timedelta(hours=h) for h in range(24 * days)]


def test_perfect_hourly_link_is_never_reported_as_no_link():
    """Regression: correlation 1.00 with no standout day used to come out as 'traffic does not explain'."""
    from app import traffic_analysis
    hours = _hours(10)
    counts = [(t, 100.0 + 50.0 * (t.hour % 12)) for t in hours]
    series = [(t, v / 10) for t, v in counts]  # rises and falls exactly with traffic
    out = traffic_analysis.analyse("Centre", "A", 0.2, series, counts, "NO2", "µg/m³", "1-10 October")
    assert out["hourly"]["correlation"] == 1.0 and out["days"]["high_days"] == []
    v = traffic_analysis.verdict([out])
    assert v["overall"] == "follows_traffic_hour_by_hour"
    assert v["hourly_link"] == "follows_traffic" and v["high_days"] == "no_high_days" and v["proves_cause"] is False
    assert v["per_sensor"]["Centre"]["hourly_correlation"] == 1.0


def test_verdict_combines_hourly_link_and_high_days():
    from app import traffic_analysis

    def result(name, strength, high):
        days = {} if high == "not_assessed" else {"high_days": [] if high == "no_high_days" else [{}],
                                                  **({} if high == "no_high_days" else {"high_days_traffic": high})}
        return {"status": "ok", "sensor_name": name, "days": days,
                "hourly": {"follows_traffic": strength, "correlation": None if strength == "not_assessed" else 0.5}}

    def overall(*rows):
        return traffic_analysis.verdict([result(f"s{i}", *r) for i, r in enumerate(rows)])["overall"]

    assert overall(("strongly", "higher")) == "traffic_may_have_contributed"
    assert overall(("hardly", "higher")) == "mixed"  # more traffic on the high days, but no hourly link
    assert overall(("strongly", "ordinary")) == "follows_traffic_hour_by_hour"
    assert overall(("moderately", "not_assessed")) == "follows_traffic_hour_by_hour"
    assert overall(("hardly", "ordinary")) == "no_link_found"
    assert overall(("hardly", "no_high_days")) == "no_link_found"
    assert overall(("hardly", "ordinary"), ("strongly", "ordinary")) == "mixed"  # the sensors disagree
    assert overall(("strongly", "higher"), ("strongly", "lower")) == "mixed"
    # the sensors disagree on the hourly link: more traffic on the high days does not settle it
    assert overall(("strongly", "higher"), ("hardly", "higher")) == "mixed"
    assert overall(("hardly", "not_assessed")) == "no_link_found"  # the hourly link was judged
    # no hourly link could be computed: the days alone can only point towards traffic, never away from it
    assert overall(("not_assessed", "higher")) == "traffic_may_have_contributed"
    assert overall(("not_assessed", "no_high_days")) == "insufficient_data"
    assert overall(("not_assessed", "ordinary")) == "insufficient_data"
    assert overall(("not_assessed", "higher"), ("not_assessed", "lower")) == "mixed"
    assert overall(("not_assessed", "not_assessed")) == "insufficient_data"
    assert traffic_analysis.verdict([])["overall"] == "insufficient_data"


def test_constant_traffic_is_not_read_as_unrelated():
    from app import traffic_analysis
    hours = _hours(5)
    series = [(t, 20.0 + t.hour) for t in hours]
    out = traffic_analysis.analyse("Centre", "A", 0.2, series, [(t, 50.0) for t in hours], "PM10", "µg/m³", "1-5 October")
    assert out["hourly"]["correlation"] is None and out["hourly"]["follows_traffic"] == "not_assessed"
    assert any("cannot be compared with the traffic count" in f for f in out["facts"])
    assert "cannot be compared with traffic" in traffic_analysis.compact_fact(out, "µg/m³")
    v = traffic_analysis.verdict([out])
    assert v["hourly_link"] == "not_assessed" and v["high_days"] in ("no_high_days", "not_higher", "not_assessed")
    assert v["overall"] == "insufficient_data"
