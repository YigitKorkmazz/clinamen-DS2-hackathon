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


def test_two_sensors_in_one_sentence_with_swapped_values_are_rejected():
    q = "Which sensor had the highest PM10 in the latest week?"
    for wrong in ("Rakičan averaged 18.6 µg/m³ and Center averaged 31.4 µg/m³.",
                  "Rakičan (18.6 µg/m³) and Center (31.4 µg/m³) were compared.",
                  "At Rakičan the average was 18.6 µg/m³, and at Center 31.4 µg/m³."):
        assert "sensor_value" in codes(check_answer(wrong, q, history(q, RANKING), COMPARE, language="en")), wrong
    for right in ("Rakičan averaged 31.4 µg/m³ and Center averaged 18.6 µg/m³.",
                  "Rakičan (31.4 µg/m³) and Center (18.6 µg/m³) were compared.",
                  "Center averaged 18.6 µg/m³, well below the 31.4 µg/m³ at Rakičan.",
                  "Rakičan peaked at 77.2 µg/m³, Center at 44.1 µg/m³."):
        assert check_answer(right, q, history(q, RANKING), COMPARE, language="en") == [], right


def test_a_value_of_another_sensor_is_rejected():
    q = "Which sensor had the highest PM10 in the latest week?"
    wrong = "Rakičan had the highest PM10 average. Center averaged 31.4 µg/m³."
    assert "sensor_value" in codes(check_answer(wrong, q, history(q, RANKING), COMPARE, language="en"))
    both = "Center averaged 18.6 µg/m³, well below the 31.4 µg/m³ at Rakičan."
    assert check_answer(both, q, history(q, RANKING), COMPARE, language="en") == []
    contrast = "Center averaged 18.6 µg/m³, against 31.4 µg/m³ at the top sensor."
    assert check_answer(contrast, q, history(q, RANKING), COMPARE, language="en") == []


def test_the_first_value_after_a_name_is_that_names_own():
    """A value between two names was accepted for either; "Rakičan averaged 18.6" gave Center's value to Rakičan."""
    q = "Which sensor had the highest PM10 in the latest week?"
    for wrong, lang in (("Rakičan averaged 18.6, while Center averaged 18.6.", "en"),
                        ("Rakičan averaged 18.6 µg/m³ and Center averaged 31.4 µg/m³.", "en"),
                        ("Rakičan (18.6 µg/m³) and Center (31.4 µg/m³) were compared.", "en"),
                        ("At Rakičan the average was 18.6 µg/m³, and at Center 31.4 µg/m³.", "en"),
                        ("The 18.6 µg/m³ at Rakičan compares with 31.4 µg/m³ at Center.", "en"),
                        ("Rakičan'da ortalama 18,6, Center'da 31,4 idi.", "tr"),
                        ("Rakičan'da ortalama 18,6 µg/m³ iken Center'da da 18,6 µg/m³ idi.", "tr")):
        assert "sensor_value" in codes(check_answer(wrong, q, history(q, RANKING), COMPARE, language=lang)), wrong
    for right, lang in (("Rakičan averaged 31.4 µg/m³ and Center averaged 18.6 µg/m³.", "en"),
                        ("Rakičan (31.4 µg/m³) and Center (18.6 µg/m³) were compared.", "en"),
                        ("Center averaged 18.6 µg/m³, well below the 31.4 µg/m³ at Rakičan.", "en"),
                        ("Rakičan peaked at 77.2 µg/m³, Center at 44.1 µg/m³.", "en"),
                        ("Center averaged 18.6 µg/m³, against 31.4 µg/m³ at the top sensor.", "en"),
                        ("The 31.4 µg/m³ at Rakičan compares with 18.6 µg/m³ at Center.", "en"),
                        ("Rakičan averaged 31.4 µg/m³ and peaked at 77.2 µg/m³, while Center averaged 18.6 µg/m³.", "en"),
                        ("Rakičan was well above the 18.6 µg/m³ measured at Center.", "en"),
                        ("Rakičan'da ortalama 31,4, Center'da 18,6 idi.", "tr"),
                        ("In Rakičan lag der Durchschnitt bei 31,4 µg/m³, in Center bei 18,6 µg/m³.", "de")):
        assert check_answer(right, q, history(q, RANKING), COMPARE, language=lang) == [], right
    # A numbered list: the list numbers and the ids in brackets are not values.
    listed = {"comparison_is_complete": True, "ranked_by": "period_average", "ranking_by_period_average": [
        {"sensor_id": "5418", "sensor_name": "Ciril Metodova ulica", "period_average": 63.3},
        *RANKING["ranking_by_period_average"]]}
    right = ("1. Ciril Metodova ulica (5418): 63.3 µg/m³\n2. Rakičan (5416): 31.4 µg/m³\n"
             "3. Center (5410): 18.6 µg/m³")
    assert check_answer(right, q, history(q, listed), COMPARE, language="en") == []
    wrong = right.replace("63.3", "x").replace("31.4", "63.3").replace("x", "31.4")
    assert "sensor_value" in codes(check_answer(wrong, q, history(q, listed), COMPARE, language="en"))


def test_after_a_failed_request_small_earlier_numbers_are_not_the_answer():
    """Whole numbers below 10 were never stale, so an earlier average of 8 or 0 passed as the new one."""
    q = "And in the week before?"
    failed = {"error": "Data could not be retrieved: the Connector did not answer."}

    def problems(answer, average, language="en"):
        earlier = [("What was PM10 at Rakičan?", {**SUMMARY, "summary": {**SUMMARY["summary"], "period_average": average}})]
        return codes(check_answer(answer, q, history(q, failed, earlier=earlier), CALL, language=language))

    for answer, average, language in (("The average was 8 µg/m³.", 8, "en"), ("The average was 0 µg/m³.", 0, "en"),
                                      ("The average was 8.", 8, "en"), ("Rakičan: 8 µg/m³.", 8, "en"),
                                      ("The average was 8 µg/m³.", 8.3, "en"),  # rounded
                                      ("Povprečje je bilo 0 µg/m³.", 0, "sl"), ("Az átlag 8 µg/m³ volt.", 8, "hu"),
                                      # a word that counts nothing does not make it a count
                                      ("The average was 8 at Rakičan.", 8, "en"),
                                      ("The average was 8 and the maximum stayed low.", 8, "en"),
                                      ("Önceki haftanın ortalaması 8 idi.", 8, "tr"), ("Az átlag 8 volt.", 8, "hu"),
                                      ("Der Durchschnitt lag bei 8 im Mittel.", 8, "de")):
        assert "stale_numbers" in problems(answer, average, language), (answer, average)
    # A small number that counts something is not a measurement, even next to "average" (7 ~ 7.4, 1 ~ 1.2).
    for answer, average in (("The data for the last 7 days could not be read.", 7.4),
                            ("The average for the last 7 days could not be computed.", 7.4),
                            ("The 7-day average could not be computed.", 7.4),
                            ("Only 1 sensor answered before the error, so there is no average.", 1.2)):
        assert problems(answer, average) == set(), answer
    for answer, language in (("Son 7 günün ortalaması hesaplanamadı.", "tr"),
                             ("Der Durchschnitt der letzten 7 Tage konnte nicht berechnet werden.", "de"),
                             ("Povprečja zadnjih 7 dni ni bilo mogoče izračunati.", "sl")):
        assert problems(answer, 7.4, language) == set(), answer


def test_after_a_failed_request_earlier_numbers_are_not_the_answer():
    q = "And in the week before?"
    earlier = [("What was PM10 at Rakičan in the latest week?", SUMMARY)]
    failed = {"error": "Data could not be retrieved: the Connector did not answer."}
    problems = check_answer("The PM10 average was 12.3 µg/m³.", q, history(q, failed, earlier=earlier), CALL, language="en")
    assert "stale_numbers" in codes(problems)
    honest = "The data for the week before could not be read, so I cannot give its average."
    assert check_answer(honest, q, history(q, failed, earlier=earlier), CALL, language="en") == []
    # Whole numbers too: an earlier 88 is not this question's average.
    whole = [("What was PM10 at Rakičan?", {**SUMMARY, "summary": {**SUMMARY["summary"], "period_average": 88}})]
    problems = check_answer("The average was 88 µg/m³.", q, history(q, failed, earlier=whole), CALL, language="en")
    assert "stale_numbers" in codes(problems)
    # Counts, limits and small numbers of an honest reply are not measurements.
    counts = [("Which sensors are there?", {"sensors_listed": 18, "period": {"days": 7}, "limit": 50})]
    honest = "The data for the 18 sensors over these 7 days could not be read; the daily limit stays 50 µg/m³."
    assert check_answer(honest, q, history(q, failed, earlier=counts), CALL, language="en") == []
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


class _Settings:
    enable_multilingual = True

    def __init__(self, deadline):
        self.request_deadline_seconds = deadline


def _serve(monkeypatch, seconds_per_answer, deadline):
    """main._chat replaced by a fake that takes a fixed time and records overlapping runs per session."""
    running, overlaps = set(), []

    async def fake(req, progress=None):
        if req.session_id in running:
            overlaps.append(req.session_id)
        running.add(req.session_id)
        try:
            await asyncio.sleep(seconds_per_answer)
        finally:
            running.discard(req.session_id)
        return {"session_id": req.session_id, "answer": req.message}

    monkeypatch.setattr(main, "_chat", fake)
    monkeypatch.setattr(main.app.state, "sessions", {}, raising=False)
    monkeypatch.setattr(main.app.state, "limiter", None, raising=False)
    monkeypatch.setattr(main.app.state, "settings", _Settings(deadline), raising=False)
    return overlaps


async def _ask_all(*requests):
    return await asyncio.gather(*(main.chat(main.ChatRequest(message=m, session_id=s)) for m, s in requests),
                                return_exceptions=True)


def test_requests_in_one_session_do_not_overlap(monkeypatch):
    overlaps = _serve(monkeypatch, 0.05, deadline=0)
    answers = asyncio.run(asyncio.wait_for(_ask_all(("q0", "s1"), ("q1", "s1"), ("q", "s2")), 5))
    assert [a["answer"] for a in answers] == ["q0", "q1", "q"] and overlaps == []


def test_waiting_for_an_earlier_question_counts_towards_the_deadline(monkeypatch):
    """Deadline 0.1 s, each answer 0.06 s: the third question of a conversation would end at 0.18 s."""
    overlaps = _serve(monkeypatch, 0.06, deadline=0.1)
    answers = asyncio.run(asyncio.wait_for(_ask_all(("q0", "s1"), ("q1", "s1"), ("q2", "s1"), ("q", "s2")), 5))
    assert answers[0]["answer"] == "q0" and answers[3]["answer"] == "q"
    assert isinstance(answers[2], main.HTTPException) and answers[2].status_code == 504
    assert overlaps == []
