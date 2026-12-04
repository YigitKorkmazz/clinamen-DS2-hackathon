from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app import analysis
from app.config import Settings
from app.connector import ConnectorClient, DataSourceError, extract_items
from app.provenance import Evidence
from app.repository import AirQualityRepository, Measurement
from app.sample_transport import SampleTransport
from app.tools import AirQualityTools


@pytest.fixture
def sample_settings(tmp_path):
    return Settings(data_mode="sample", cache_dir=tmp_path / "cache", llm_provider="test")


@pytest.fixture
def tools(sample_settings):
    client = ConnectorClient(sample_settings, transport=SampleTransport(sample_settings.sample_dir), origin_label="sample", use_cache=False)
    evidence = Evidence()
    return AirQualityTools(AirQualityRepository(client, sample_settings), sample_settings, evidence), evidence


def connector_settings(tmp_path, monkeypatch, **kw):
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_URL", "https://example.test/measurements")
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_TOKEN", "secret-token-123")
    return Settings(data_mode="connector", cache_dir=tmp_path / "cache", **kw)


def paged_handler(total, seen):
    rows = [{"time": f"2026-11-01T{h % 24:02d}:00:00Z", "entity_id": 1, "pm10": h} for h in range(total)]

    def handler(request: httpx.Request):
        seen.append(request)
        page, size = int(request.url.params["page"]), int(request.url.params["pageSize"])
        return httpx.Response(200, json={"page": page, "pageSize": size, "total": total, "items": rows[(page - 1) * size : page * size]})

    return handler


def test_extract_items_shapes():
    assert extract_items([{"a": 1}]) == ([{"a": 1}], None, False)
    assert extract_items({"page": 1, "total": 5, "items": [{"a": 1}]}) == ([{"a": 1}], 5, True)
    assert extract_items({"type": "FeatureCollection", "features": [{"id": 1}]})[0] == [{"id": 1}]
    assert extract_items({"name": "x"}) == ([{"name": "x"}], None, False)


def test_connector_pages_sends_raw_token_and_caches(tmp_path, monkeypatch):
    settings = connector_settings(tmp_path, monkeypatch, page_size=10)
    seen = []
    client = ConnectorClient(settings, transport=httpx.MockTransport(paged_handler(25, seen)))
    first = client.fetch("air_measurements", {"fromTime": "a"})
    assert len(first.items) == 25 and first.source.pages == 3 and not first.source.truncated
    assert first.source.origin == "api"
    assert seen[0].headers["Authorization"] == "secret-token-123"
    assert "secret-token-123" not in first.source.model_dump_json()

    second = client.fetch("air_measurements", {"fromTime": "a"})
    assert second.source.origin == "cache" and len(seen) == 3
    assert second.source.fetched_at == first.source.fetched_at


def test_connector_marks_truncation(tmp_path, monkeypatch):
    settings = connector_settings(tmp_path, monkeypatch, page_size=10, max_pages=2)
    client = ConnectorClient(settings, transport=httpx.MockTransport(paged_handler(50, [])), use_cache=False)
    result = client.fetch("air_measurements")
    assert result.source.truncated and result.source.records == 20 and result.source.total_available == 50


def test_connector_rejected_token_message_has_no_token(tmp_path, monkeypatch):
    settings = connector_settings(tmp_path, monkeypatch)
    client = ConnectorClient(settings, transport=httpx.MockTransport(lambda r: httpx.Response(401)), use_cache=False)
    with pytest.raises(DataSourceError) as exc:
        client.fetch("air_measurements")
    assert "rejected the token" in str(exc.value) and "secret-token-123" not in str(exc.value)


def test_daily_limit_counting():
    start = datetime(2026, 11, 1, tzinfo=UTC)
    series = [(start + timedelta(hours=h), 60.0 if h < 24 else 10.0) for h in range(48)]
    series += [(start + timedelta(days=2, hours=h), 99.0) for h in range(5)]  # too few hours to count
    limits = analysis.load_limits(Settings().knowledge_dir)
    out = analysis.summarize(series, "pm10", start, start + timedelta(days=3) - timedelta(seconds=1), limits)
    now = out["limit_checks"][0]
    assert now["in_force"] == "now" and now["days_above"] == 1 and now["days_evaluated"] == 2
    assert out["days_with_too_few_readings"] == ["2026-11-03"]
    assert out["hours_expected"] == 72 and out["hours_with_reading"] == 53


def test_tools_on_sample_data(tools):
    t, evidence = tools
    found = t.find_sensors(pollutant="pm2.5", place="rakican")
    assert "5403" not in [s["id"] for s in found["sensors"]]  # 5403 has no PM2.5

    result = t.compare_sensors("PM10", start_date="2026-11-08", end_date="2026-11-14")
    ranking = result["ranking_by_period_average"]
    assert ranking[0]["sensor_id"] == "5401" and result["comparison_is_complete"]
    assert evidence.charts and evidence.charts[-1].limit_value == 50
    assert all(s.origin == "sample" for s in evidence.sources)
    # complete sample data: the only note is that the µg/m³ unit behind the limit checks is still unconfirmed
    assert [w for w in evidence.warnings if "µg/m³" not in w] == []
    assert result["unit_assumed"] == {"unit": "µg/m³", "confirmed": False}

    assert "error" in t.summarize_air_quality("5403", "pm25")
    assert "error" in t.summarize_air_quality("nope", "pm10")
    assert "error" in t.summarize_air_quality("5401", "pm10", start_date="last week")


def test_gap_is_reported(tools):
    t, evidence = tools
    result = t.compare_sensors("pm10", start_date="2026-11-14", end_date="2026-11-18")
    assert not result["comparison_is_complete"]
    assert any("Bakovci" in w for w in evidence.warnings)


def test_default_window_ends_at_latest_reading(tools):
    t, evidence = tools
    out = t.summarize_air_quality("5401", "no2")
    assert out["summary"]["period"]["end"].startswith("2026-11-21 23:59")
    assert out["summary"]["completeness_percent"] >= 97
    assert not any(s.truncated for s in evidence.sources)


def test_null_strings_from_small_models_are_ignored(tools):
    t, _ = tools
    out = t.summarize_air_quality("5403", "pm10", start_date="null", end_date="None")
    assert "error" not in out and out["summary"]["period"]["end"].startswith("2026-11-21")
    assert [r["sensor_id"] for r in t.compare_sensors("pm10", sensor_ids="['5401', '5402']")["ranking_by_period_average"]] == ["5401", "5402"]
    assert t.compare_sensors("pm10", sensor_ids=["all"])["comparison_is_complete"] is not None  # "all" = every sensor
    out = t.compare_sensors("pm10", sensor_ids="5401, 5402", start_date="")
    assert [r["sensor_id"] for r in out["ranking_by_period_average"]] == ["5401", "5402"]


# ---- regressions from the review ---------------------------------------------------------


def test_quarter_hour_readings_count_hours_not_records():
    start = datetime(2026, 11, 1, tzinfo=UTC)
    rows = [Measurement(start + timedelta(minutes=15 * i), "1", {"pm10": 30.0}) for i in range(24)]  # 6 hours
    series = analysis.series_for(rows, "1", "pm10")
    out = analysis.summarize(series, "pm10", start, start + timedelta(days=1) - timedelta(seconds=1),
                             analysis.load_limits(Settings().knowledge_dir))
    assert out["hours_with_reading"] == 6 and out["hours_expected"] == 24 and out["completeness_percent"] == 25


def test_server_capping_page_size_is_followed_to_the_end(tmp_path, monkeypatch):
    settings = connector_settings(tmp_path, monkeypatch, page_size=200)
    rows = [{"time": "2026-11-01T00:00:00Z", "entity_id": 1, "pm10": i} for i in range(500)]

    def capped(request):
        page = int(request.url.params["page"])
        return httpx.Response(200, json={"page": page, "pageSize": 50, "total": 500, "items": rows[(page - 1) * 50 : page * 50]})

    result = ConnectorClient(settings, transport=httpx.MockTransport(capped), use_cache=False).fetch("air_measurements")
    assert result.source.records == 500 and not result.source.truncated


def test_endpoint_ignoring_page_parameter_is_marked_partial(tmp_path, monkeypatch):
    settings = connector_settings(tmp_path, monkeypatch, page_size=50)
    rows = [{"time": "2026-11-01T00:00:00Z", "entity_id": 1, "pm10": i} for i in range(50)]
    same = lambda request: httpx.Response(200, json={"page": 1, "pageSize": 50, "total": 500, "items": rows})
    result = ConnectorClient(settings, transport=httpx.MockTransport(same), use_cache=False).fetch("air_measurements")
    assert result.source.records == 50 and result.source.truncated


def test_no_data_has_no_numbers_to_misread(tools):
    t, evidence = tools
    out = t.summarize_air_quality("5401", "pm10", start_date="2027-01-01", end_date="2027-01-07")
    summary = out["summary"]
    assert summary["status"] == "no_data" and "period_average" not in summary and "hours_with_reading" not in summary
    assert any("no PM10 readings" in f for f in out["facts"])
    assert any("readings from 2026-11-01" in f for f in out["facts"])


def test_weeks_before_latest_gives_whole_weeks(tools):
    t, _ = tools
    latest = t.compare_sensors("pm10", weeks_before_latest=0)["period"]
    before = t.compare_sensors("pm10", weeks_before_latest=1)["period"]
    assert latest["start"].startswith("2026-11-15 00:00") and latest["days"] == 7
    assert before["start"].startswith("2026-11-08 00:00") and before["end"].startswith("2026-11-14 23:59")
    assert before["days"] == 7
    assert "error" in t.compare_sensors("pm10", weeks_before_latest=1, start_date="2026-11-01")
    assert t.compare_sensors("pm10", weeks_before_latest="null")["period"] == latest
    dated = t.compare_sensors("pm10", weeks_before_latest=0, start_date="2026-11-14", end_date="2026-11-18")
    assert dated["period"]["start"].startswith("2026-11-14") and dated["period"]["days"] == 5


def test_pm25_facts_say_the_daily_limit_is_for_2030(tools):
    t, _ = tools
    facts = " ".join(t.summarize_air_quality("5401", "pm25", "2026-11-08", "2026-11-14")["facts"])
    assert "from 2030" in facts and "no EU daily limit for PM2.5 in force now" in facts
    assert "period average and is not compared" in facts


def test_pm1_is_reported_not_swapped(tools):
    t, _ = tools
    out = t.summarize_air_quality("5401", "pm1")
    assert "error" in out and "PM1" in out["error"] and "do not answer with another pollutant" in out["error"]


def test_ozone_long_term_objective_in_force_now_is_120():
    o3 = analysis.load_limits(Settings().knowledge_dir)["pollutants"]["o3"]["limits"]
    lto_now = [l for l in o3 if "in force now" in l["standard"] and "long-term" in l["standard"]]
    assert [l["value"] for l in lto_now] == [120]


def test_dates_in_the_question_cannot_be_replaced_by_the_default_week(sample_settings):
    client = ConnectorClient(sample_settings, transport=SampleTransport(sample_settings.sample_dir), origin_label="sample", use_cache=False)
    t = AirQualityTools(AirQualityRepository(client, sample_settings), sample_settings, Evidence(),
                        question="Compare PM10 between 2026-11-14 and 2026-11-18")
    assert "start_date=2026-11-14" in t.compare_sensors("pm10")["error"]
    assert t.compare_sensors("pm10", start_date="2026-11-14", end_date="2026-11-18")["period"]["days"] == 5


def test_azure_model_uses_the_deployment_and_rejects_an_old_api_version(monkeypatch):
    import pytest
    from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
    from app.agent import build_model

    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com/")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "test-key")
    base = dict(_env_file=None, llm_provider="azure", azure_openai_deployment="gpt-5.4")
    model, model_settings = build_model(Settings(**base, azure_openai_api_version="2025-04-01-preview"))
    assert isinstance(model, OpenAIResponsesModel) and model.model_name == "gpt-5.4"
    assert "temperature" not in model_settings
    model, _ = build_model(Settings(**base, azure_openai_api_version="2024-12-01-preview", azure_openai_use_responses=False))
    assert isinstance(model, OpenAIChatModel)
    with pytest.raises(ValueError, match="Responses API"):
        build_model(Settings(**base, azure_openai_api_version="2024-12-01-preview"))
