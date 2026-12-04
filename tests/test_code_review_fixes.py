"""Regressions for the code review: each test is one finding, reproduced the way the reviewer did."""

import asyncio
from datetime import UTC, datetime, timedelta

from app import main, traffic_analysis
from app.answer_check import check_answer
from tests.test_answer_check import history
from tests.test_sensor_catalogue import catalogue  # noqa: F401 - fixture

CALL = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10"}}]
COMPARE = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
SUMMARY = {"sensor": {"id": "5416", "name": "Rakičan"},
           "summary": {"status": "ok", "period_average": 12.3, "highest_hourly": {"value": 88.8, "time": "2026-11-18 08:00 UTC"},
                       "completeness_percent": 96}}
RANKING = {"comparison_is_complete": True, "ranked_by": "period_average", "ranking_by_period_average": [
    {"sensor_id": "5416", "sensor_name": "Rakičan", "period_average": 31.4, "highest_hourly": {"value": 77.2}},
    {"sensor_id": "5410", "sensor_name": "Center", "period_average": 18.6, "highest_hourly": {"value": 44.1}},
]}


def codes(problems):
    return {p.code for p in problems}


# ---- 1. an average is not a maximum, a value belongs to its sensor, no stale numbers -----------------------


def test_swapped_average_and_maximum_are_rejected():
    q = "What was PM10 at Rakičan in the latest week?"
    swapped = "At Rakičan the PM10 average was 88.8 µg/m³ and the maximum was 12.3 µg/m³."
    assert "measure" in codes(check_answer(swapped, q, history(q, SUMMARY), CALL, language="en"))
    right = "At Rakičan the PM10 average was 12.3 µg/m³ and the maximum was 88.8 µg/m³."
    assert check_answer(right, q, history(q, SUMMARY), CALL, language="en") == []


def test_swapped_measures_are_rejected_in_other_languages():
    q = "Rakičan'da PM10 nasıldı?"
    swapped = "Rakičan'da PM10 ortalaması 88,8 µg/m³, en yüksek saatlik değer ise 12,3 µg/m³ idi."
    assert "measure" in codes(check_answer(swapped, q, history(q, SUMMARY), CALL, language="tr"))
    right = "Rakičan'da PM10 ortalaması 12,3 µg/m³, en yüksek saatlik değer ise 88,8 µg/m³ idi."
    assert check_answer(right, q, history(q, SUMMARY), CALL, language="tr") == []
    de = "In Rakičan lag der Durchschnitt bei 88,8 µg/m³, der Höchstwert bei 12,3 µg/m³."
    assert "measure" in codes(check_answer(de, q, history(q, SUMMARY), CALL, language="de"))


def test_usual_ranking_wording_is_not_mistaken_for_a_mix_up():
    q = "Which sensor had the highest PM10 in the latest week?"
    answers = [
        "Rakičan had the highest PM10 average, 31.4 µg/m³, followed by Center with 18.6 µg/m³.",
        "Rakičan was highest with 31.4 µg/m³ on average; its peak hour reached 77.2 µg/m³.",
        "The highest average was at Rakičan (31.4 µg/m³). Center averaged 18.6 µg/m³ and peaked at 44.1 µg/m³.",
        "The maximum was 77.2 µg/m³ at Rakičan, and 31.4 µg/m³ on average.",
    ]
    for answer in answers:
        assert check_answer(answer, q, history(q, RANKING), COMPARE, language="en") == [], answer


def test_a_value_of_another_sensor_is_rejected():
    q = "Which sensor had the highest PM10 in the latest week?"
    wrong = "Rakičan had the highest PM10 average. Center averaged 31.4 µg/m³."
    assert "sensor_value" in codes(check_answer(wrong, q, history(q, RANKING), COMPARE, language="en"))
    both = "Center averaged 18.6 µg/m³, well below the 31.4 µg/m³ at Rakičan."
    assert check_answer(both, q, history(q, RANKING), COMPARE, language="en") == []
    contrast = "Center averaged 18.6 µg/m³, against 31.4 µg/m³ at the top sensor."
    assert check_answer(contrast, q, history(q, RANKING), COMPARE, language="en") == []


def test_after_a_failed_request_earlier_numbers_are_not_the_answer():
    q = "And in the week before?"
    earlier = [("What was PM10 at Rakičan in the latest week?", SUMMARY)]
    failed = {"error": "Data could not be retrieved: the Connector did not answer."}
    problems = check_answer("The PM10 average was 12.3 µg/m³.", q, history(q, failed, earlier=earlier), CALL, language="en")
    assert "stale_numbers" in codes(problems)
    honest = "The data for the week before could not be read, so I cannot give its average."
    assert check_answer(honest, q, history(q, failed, earlier=earlier), CALL, language="en") == []
    # Without a failure an earlier number may still be referred to (a follow-up comparison).
    assert check_answer("It was 12.3 µg/m³ before.", q, history(q, earlier=earlier), CALL, language="en") == []


# ---- 2. a usual day with no counted vehicles ---------------------------------------------------------------


def test_zero_traffic_baseline_does_not_crash():
    start = datetime(2026, 10, 1, tzinfo=UTC)
    hours = [start + timedelta(hours=h) for h in range(24 * 10)]
    series = [(t, 20.0 + (40.0 if t.day == 5 else 0.0) + (t.hour % 3)) for t in hours]
    counts = [(t, 0.0) for t in hours]
    out = traffic_analysis.analyse("Rakičan", "901", 0.4, series, counts, "PM10", "µg/m³", "1-10 October")
    assert out["status"] == "ok" and "days" not in out
    assert any("no counted vehicles" in f for f in out["facts"])
    assert traffic_analysis.verdict([out])["overall"] == "insufficient_data"
    assert traffic_analysis.compact_fact(out, "µg/m³")


# ---- 3. a remembered outline is not a source of a list ------------------------------------------------------


def test_settlement_list_after_an_outline_question_does_not_cite_geo(catalogue):  # noqa: F811
    repo, _, tools = catalogue
    tools().describe_places("Bakovci", kind="settlements")
    assert repo.outline_sources
    listing = tools()
    result = listing.describe_places(None, kind="settlements")
    assert result["settlements"] and not any("area_km2" in r for r in result["settlements"])
    assert "geo" not in {s.dataset for s in listing.evidence.sources}


# ---- 4. two requests in one conversation run one after the other --------------------------------------------


def test_requests_in_one_session_do_not_overlap(monkeypatch):
    running, overlaps = set(), []

    async def fake(req, progress=None):
        if req.session_id in running:
            overlaps.append(req.session_id)
        running.add(req.session_id)
        await asyncio.sleep(0.05)
        running.discard(req.session_id)
        return {"session_id": req.session_id}

    monkeypatch.setattr(main, "_chat_in_time", fake)
    monkeypatch.setattr(main.app.state, "sessions", {}, raising=False)
    monkeypatch.setattr(main.app.state, "limiter", None, raising=False)

    async def both():
        same = [main.chat(main.ChatRequest(message=f"q{i}", session_id="s1")) for i in range(2)]
        other = main.chat(main.ChatRequest(message="q", session_id="s2"))
        return await asyncio.gather(*same, other)

    started = asyncio.run(asyncio.wait_for(both(), 5))
    assert len(started) == 3 and overlaps == []
