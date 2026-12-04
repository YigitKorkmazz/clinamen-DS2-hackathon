"""Each answer cites its own dependencies, even after another request warms the repository."""

from tests.test_sensor_catalogue import catalogue


def keys(tools):
    return {source.dataset for source in tools.evidence.sources}


def test_bike_query_reads_and_cites_only_bike_stations(catalogue, monkeypatch):
    repo, _, tools = catalogue
    def unrelated():
        raise AssertionError("A bike query must not load unrelated reference datasets")
    for name in ("districts", "settlements", "streets", "sensors"):
        monkeypatch.setattr(repo, name, unrelated)
    tool = tools()
    result = tool.describe_places("Murska Sobota", kind="bike_stations")
    assert len(result["bike_stations"]) == 2
    assert keys(tool) == {"bike_stations"}
    assert not result.get("districts") and not tool.evidence.sensors


def test_broad_place_search_cites_only_matching_datasets(catalogue):
    tool = catalogue[2]()
    result = tool.describe_places("Cvetna ulica")
    assert result["streets"]
    assert keys(tool) == {"streets"}


def test_previous_outline_requests_do_not_leak_into_next_answer(catalogue):
    repo, _, tools = catalogue
    before = tools()
    before.describe_places("Bakovci", kind="settlements")
    assert repo.outline_sources  # this process has already used GEO in an earlier question
    after = tools()
    after.describe_places("Murska Sobota", kind="bike_stations")
    assert keys(after) == {"bike_stations"}
    street = tools()
    street.describe_places("Cvetna ulica", kind="streets")
    assert keys(street) == {"streets"}


def test_air_and_traffic_questions_keep_necessary_dependencies(catalogue):
    tools = catalogue[2]
    air = tools()
    air.summarize_air_quality("5416", "pm10", weeks_before_latest=0)
    assert keys(air) == {"air_sensors", "air_measurements"}
    districts = tools()
    districts.compare_districts("pm10", weeks_before_latest=0)
    assert keys(districts) == {"air_sensors", "air_measurements", "city_districts", "geo"}
    traffic = tools()
    traffic.summarize_traffic(start_date="2026-10-26", end_date="2026-11-01")
    # counters are named and placed in a district, so those lists are sources too
    assert keys(traffic) == {"traffic_counts", "traffic_counters", "city_districts", "geo"}
    joined = tools()
    joined.check_traffic("pm10", sensor_id="5416", start_date="2026-10-26", end_date="2026-11-01")
    assert keys(joined) == {"air_sensors", "air_measurements", "traffic_counters", "traffic_counts"}


def test_single_area_uses_only_its_own_outline(catalogue):
    repo, _, tools = catalogue
    repo.districts()  # warm every district outline first
    tool = tools()
    tool.describe_places("Center", kind="districts")
    outlines = [s for s in tool.evidence.sources if s.dataset == "geo"]
    assert len(outlines) == 1 and outlines[0].params == {"id": "5410"}
