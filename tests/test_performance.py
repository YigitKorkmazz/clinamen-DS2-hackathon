"""Parallel page reads, day-by-day reads of truncated windows, the scope cache and CET days.

The parallel path must be indistinguishable from the sequential one: same items in the same
order, same pages/total/truncated, same errors. It only changes how fast the pages arrive.
"""

import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app import analysis
from app.config import Settings
from app.connector import ConnectorClient, DataSourceError
from app.provenance import Evidence
from app.repository import AirQualityRepository, normalize_measurement
from app.sample_transport import SampleTransport
from app.timeutil import CET, cet_date, day_end, day_start
from app.tools import AirQualityTools


def settings_for(tmp_path, monkeypatch, **kw):
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_URL", "https://example.test/measurements")
    monkeypatch.setenv("DS2_AIR_MEASUREMENTS_TOKEN", "secret-token-123")
    return Settings(data_mode="connector", cache_dir=tmp_path / "cache", llm_provider="test", **kw)


def rows(n):
    return [{"time": f"2026-11-01T{i % 24:02d}:00:00Z", "entity_id": 1, "pm10": i} for i in range(n)]


def paged(total, per_page_cap=None, ignore_page=False, calls=None):
    data = rows(total)

    def handler(request: httpx.Request):
        page, size = int(request.url.params["page"]), int(request.url.params["pageSize"])
        if calls is not None:
            calls.append(page)
        size = min(size, per_page_cap) if per_page_cap else size
        page = 1 if ignore_page else page
        return httpx.Response(200, json={"page": page, "pageSize": size, "total": total, "items": data[(page - 1) * size : page * size]})

    return handler


def fetch(tmp_path, monkeypatch, handler, workers, **kw):
    settings = settings_for(tmp_path, monkeypatch, fetch_workers=workers, **kw)
    client = ConnectorClient(settings, transport=httpx.MockTransport(handler), use_cache=False)
    result = client.fetch("air_measurements")
    return result.items, result.source.model_dump(exclude={"fetched_at"})


SCENARIOS = {
    "plain": dict(total=95, page_size=10),
    "exact_multiple": dict(total=100, page_size=10),
    "single_page": dict(total=7, page_size=10),
    "empty": dict(total=0, page_size=10),
    "truncated_by_page_budget": dict(total=500, page_size=10, max_pages=4),
    "server_caps_page_size": dict(total=500, page_size=200, per_page_cap=50),
    "ignores_page_parameter": dict(total=500, page_size=50, ignore_page=True),
}


@pytest.mark.parametrize("name", SCENARIOS)
def test_parallel_and_sequential_reads_are_identical(tmp_path, monkeypatch, name):
    spec = dict(SCENARIOS[name])
    total = spec.pop("total")
    handler_args = {k: spec.pop(k) for k in ("per_page_cap", "ignore_page") if k in spec}
    sequential = fetch(tmp_path / "s", monkeypatch, paged(total, **handler_args), workers=1, **spec)
    parallel = fetch(tmp_path / "p", monkeypatch, paged(total, **handler_args), workers=4, **spec)
    assert parallel == sequential


def test_parallel_read_keeps_page_order(tmp_path, monkeypatch):
    items, _ = fetch(tmp_path, monkeypatch, paged(95), workers=4, page_size=10)
    assert [r["pm10"] for r in items] == list(range(95))


def test_parallel_read_really_overlaps_and_is_capped(tmp_path, monkeypatch):
    live, peak, lock = 0, 0, threading.Lock()
    data = rows(120)

    def slow(request):
        nonlocal live, peak
        with lock:
            live += 1
            peak = max(peak, live)
        time.sleep(0.05)
        with lock:
            live -= 1
        page, size = int(request.url.params["page"]), int(request.url.params["pageSize"])
        return httpx.Response(200, json={"page": page, "pageSize": size, "total": 120, "items": data[(page - 1) * size : page * size]})

    fetch(tmp_path / "a", monkeypatch, slow, workers=3, page_size=10)
    assert 2 <= peak <= 3
    peak = 0
    fetch(tmp_path / "b", monkeypatch, slow, workers=1, page_size=10)
    assert peak == 1


def test_page_two_is_read_alone_before_going_parallel(tmp_path, monkeypatch):
    """An endpoint that ignores the page parameter costs two requests, not a burst of them."""
    calls = []
    fetch(tmp_path, monkeypatch, paged(500, ignore_page=True, calls=calls), workers=4, page_size=50)
    assert calls == [1, 2]


def test_a_rejected_parallel_page_falls_back_to_sequential_reads(tmp_path, monkeypatch):
    data, hits = rows(100), []

    def throttled_once(request):
        page, size = int(request.url.params["page"]), int(request.url.params["pageSize"])
        hits.append(page)
        if page == 5 and hits.count(5) == 1:
            return httpx.Response(429, json={"error": "slow down"})
        return httpx.Response(200, json={"page": page, "pageSize": size, "total": 100, "items": data[(page - 1) * size : page * size]})

    items, source = fetch(tmp_path, monkeypatch, throttled_once, workers=4, page_size=10)
    assert [r["pm10"] for r in items] == list(range(100)) and not source["truncated"]
    assert hits.count(5) == 2  # the sequential loop asked for the rejected page again


def test_a_persistent_error_is_raised_exactly_like_the_sequential_read(tmp_path, monkeypatch):
    data = rows(100)

    def always_429_on_3(request):
        page, size = int(request.url.params["page"]), int(request.url.params["pageSize"])
        if page == 3:
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"page": page, "pageSize": size, "total": 100, "items": data[(page - 1) * size : page * size]})

    for workers in (1, 4):
        with pytest.raises(DataSourceError, match="HTTP 429"):
            fetch(tmp_path / str(workers), monkeypatch, always_429_on_3, workers=workers, page_size=10)


def test_sample_data_is_the_same_with_and_without_parallel_reads(tmp_path):
    def run(workers):
        settings = Settings(data_mode="sample", fetch_workers=workers, page_size=100, llm_provider="test")
        client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
        result = client.fetch("air_measurements")
        return result.items, result.source.model_dump(exclude={"fetched_at"})

    assert run(1) == run(4)


# ---- day-by-day reads when the page budget runs out inside the window ----------------------------


def hourly_endpoint(days, honour_time_filter=True, calls=None):
    start = datetime(2026, 11, 1, tzinfo=CET).astimezone(UTC)
    data = [{"time": (start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"), "entity_id": 1, "pm10": float(h)} for h in range(days * 24)]

    def handler(request):
        q = request.url.params
        items = data
        if honour_time_filter and "fromTime" in q:
            lo, hi = (datetime.fromisoformat(q[k].replace("Z", "+00:00")) for k in ("fromTime", "toTime"))
            items = [r for r in data if lo <= datetime.fromisoformat(r["time"].replace("Z", "+00:00")) <= hi]
        if calls is not None:
            calls.append(dict(q))
        page, size = int(q["page"]), int(q["pageSize"])
        return httpx.Response(200, json={"page": page, "pageSize": size, "total": len(items), "items": items[(page - 1) * size : page * size]})

    return handler, data


def test_truncated_window_is_read_one_day_at_a_time(tmp_path, monkeypatch):
    handler, data = hourly_endpoint(days=3)
    settings = settings_for(tmp_path, monkeypatch, page_size=30, max_pages=1)  # 72 rows do not fit one page
    repo = AirQualityRepository(ConnectorClient(settings, transport=httpx.MockTransport(handler), use_cache=False), settings)
    start, end = day_start(datetime(2026, 11, 1).date()), day_end(datetime(2026, 11, 3).date())
    measurements, source = repo.measurements(start, end)
    assert len(measurements) == 72 and not source.truncated
    assert source.params["read_by_day"] == 3 and source.records == 72


def test_day_by_day_read_is_skipped_when_the_endpoint_ignores_the_time_filter(tmp_path, monkeypatch):
    calls = []
    handler, _ = hourly_endpoint(days=3, honour_time_filter=False, calls=calls)
    settings = settings_for(tmp_path, monkeypatch, page_size=30, max_pages=1)
    repo = AirQualityRepository(ConnectorClient(settings, transport=httpx.MockTransport(handler), use_cache=False), settings)
    start, end = day_start(datetime(2026, 11, 2).date()), day_end(datetime(2026, 11, 3).date())
    _, source = repo.measurements(start, end)
    assert source.truncated and len(calls) == 2  # the original read plus one probe day, no burst


# ---- the scope cache ------------------------------------------------------------------------------


def test_time_range_is_remembered_between_requests(tmp_path):
    settings = Settings(data_mode="sample", llm_provider="test", scope_ttl_seconds=60)
    transport = SampleTransport(settings.sample_dir)
    hits = []
    inner = transport.handle_request

    def counting(request):
        hits.append(request.url.path)
        return inner(request)

    client = ConnectorClient(settings, transport=httpx.MockTransport(counting), use_cache=False)
    repo = AirQualityRepository(client, settings)
    first = repo.time_range()
    after_first = len(hits)
    assert repo.time_range() == first and repo.default_window() and len(hits) == after_first

    stale = Settings(data_mode="sample", llm_provider="test", scope_ttl_seconds=0)
    repo2 = AirQualityRepository(ConnectorClient(stale, transport=httpx.MockTransport(counting), use_cache=False), stale)
    repo2.time_range()
    mark = len(hits)
    repo2.time_range()
    assert len(hits) > mark  # ttl 0 never reuses it


# ---- days are CET (UTC+1) ----------------------------------------------------------------------------


def test_a_reading_just_before_midnight_utc_belongs_to_the_next_cet_day():
    t = datetime(2026, 11, 8, 23, 30, tzinfo=UTC)
    assert cet_date(t).isoformat() == "2026-11-09"
    assert day_start(cet_date(t)) == datetime(2026, 11, 8, 23, 0, tzinfo=UTC)
    assert day_end(cet_date(t)) == datetime(2026, 11, 9, 22, 59, 59, tzinfo=UTC)


def test_daily_means_and_labels_use_cet_days():
    series = [(datetime(2026, 11, 8, 23, 0, tzinfo=UTC) + timedelta(hours=h), 60.0) for h in range(24)]  # one CET day
    assert list(analysis.daily_means(series)) == [datetime(2026, 11, 9).date()]
    assert analysis.fmt_time(datetime(2026, 11, 8, 23, 0, tzinfo=UTC)) == "2026-11-09 00:00 CET"


def test_explicit_dates_start_at_cet_midnight(tmp_path):
    settings = Settings(data_mode="sample", llm_provider="test", cache_dir=tmp_path)
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    tools = AirQualityTools(AirQualityRepository(client, settings), settings, Evidence())
    out = tools.summarize_air_quality("5401", "pm10", start_date="2026-11-08", end_date="2026-11-14")
    period = out["summary"]["period"]
    assert period["start"] == "2026-11-08 00:00 CET" and period["end"] == "2026-11-14 23:59 CET" and period["days"] == 7
    assert out["summary"]["hours_with_reading"] > 150


def test_measurements_stay_utc_instants():
    m = normalize_measurement({"time": "2026-11-08T23:30:00Z", "entity_id": 1, "pm10": 5})
    assert m.time.utcoffset() == timedelta(0)
