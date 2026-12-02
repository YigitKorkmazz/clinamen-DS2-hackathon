from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app import analysis
from app.config import Settings
from app.connector import ConnectorClient, DataSourceError, extract_items
from app.provenance import Evidence
from app.repository import AirQualityRepository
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
    assert out["limit_check"]["days_over_limit"] == 1
    assert out["limit_check"]["days_evaluated"] == 2
    assert out["incomplete_days"] == ["2026-11-03"]
    assert out["hours_expected"] == 72 and out["hours_with_reading"] == 53


def test_tools_on_sample_data(tools):
    t, evidence = tools
    found = t.find_sensors(pollutant="pm2.5", place="rakican")
    assert "5403" not in [s["id"] for s in found["sensors"]]  # 5403 has no PM2.5

    result = t.compare_sensors("PM10", start_date="2026-11-08", end_date="2026-11-14")
    ranking = result["ranking_by_average"]
    assert ranking[0]["sensor_id"] == "5401" and result["comparison_is_complete"]
    assert evidence.charts and evidence.charts[-1].limit_value == 50
    assert all(s.origin == "sample" for s in evidence.sources)
    assert not evidence.warnings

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
    out = t.compare_sensors("pm10", sensor_ids="5401, 5402", start_date="")
    assert [r["sensor_id"] for r in out["ranking_by_average"]] == ["5401", "5402"]
