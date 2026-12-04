"""Counters and sensors can be asked about by name and district, and charts list only drawn lines."""
from tests.test_source_selection import catalogue  # noqa: F401  (fixture)


def test_traffic_summary_names_counters(catalogue):
    result = catalogue[2]().summarize_traffic(start_date="2026-10-26", end_date="2026-11-01")
    assert result["counters"] and all("counter_name" in row or row["counter_id"] not in {c.id for c in catalogue[0].traffic_counters()[0]} for row in result["counters"])


def test_sensor_places_say_the_district(catalogue):
    result = catalogue[2]().describe_places("Center district", kind="sensors")
    assert result["air_sensors"] and all(s["district"] == "Center" for s in result["air_sensors"])


def test_overview_of_one_district_uses_only_its_sensors(catalogue):
    tool = catalogue[2]()
    inside = {sid for sid, d in tool._sensor_districts().items() if d == "Center"}
    tool = catalogue[2]()
    result = tool.air_overview(district="Center district", weeks_before_latest=0)
    assert result["only_sensors_in_district"] == "Center"
    assert tool.evidence.charts
    assert result["sensors_reporting"] <= len(inside)


def test_charts_draw_every_line_they_list(catalogue):
    tool = catalogue[2]()
    tool.air_overview(weeks_before_latest=0)
    for chart in tool.evidence.charts:
        assert all(any(value is not None for _, value in line.points) for line in chart.series)
