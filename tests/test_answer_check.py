from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart

from app.answer_check import check_answer, requested_pollutants


def history(question, *results, earlier=()):
    msgs = []
    for q, r in earlier:
        msgs += [ModelRequest(parts=[UserPromptPart(q)]), ModelRequest(parts=[ToolReturnPart("t", r, "e")])]
    msgs.append(ModelRequest(parts=[UserPromptPart(question)]))
    for i, r in enumerate(results):
        msgs.append(ModelResponse(parts=[ToolCallPart("t", {}, f"c{i}")]))
        msgs.append(ModelRequest(parts=[ToolReturnPart("t", r, f"c{i}")]))
    return msgs


SUMMARY = {"summary": {"period_average": 27.4, "highest_hourly": {"value": 41.0, "time": "2026-11-18 08:00 UTC"},
                       "completeness_percent": 71, "period": {"start": "2026-11-15 00:00 UTC", "days": 7}},
           "facts": ["EU daily limit 50 µg/m³, in force now (may be exceeded on at most 35 days a year)"]}
NO_DATA = {"summary": {"status": "no_data", "period": {"start": "2027-01-01 00:00 UTC", "end": "2027-01-07 23:59 UTC", "days": 7}}}
CALL = lambda p: [{"tool": "summarize_air_quality", "args": {"pollutant": p}}]


def test_grounded_answer_passes_including_turkish_decimal_comma():
    q = "5401 PM10 ortalaması ne?"
    answer = "PM10 ortalaması 27,4 µg/m³; en yüksek saatlik değer 41 (2026-11-18 08:00). Günlük sınır 50 µg/m³, yılda 35 gün."
    assert check_answer(answer, q, history(q, SUMMARY), CALL("pm10")) == []


def test_zero_average_without_data_is_rejected():
    q = "5401 sensörünün 2027-01-01 ile 2027-01-07 arasındaki PM10 ortalaması ne?"
    problems = check_answer("Ortalama 0 µg/m³.", q, history(q, NO_DATA), CALL("pm10"))
    assert any("0" in p and "do not appear" in p for p in problems)


def test_swapped_pollutant_is_rejected():
    q = "5401 sensörünün son haftadaki PM1 ortalaması ne?"
    problems = check_answer("PM10 ortalaması 27.4.", q, history(q, SUMMARY), CALL("pm10"))
    assert any("PM1" in p for p in problems)
    assert requested_pollutants("PM10 and PM2.5?") == {"pm10", "pm25"}
    assert requested_pollutants("pm1 please") == {"pm1"}


def test_incomplete_comparison_must_be_mentioned():
    q = "Compare PM10"
    result = {"comparison_is_complete": False,
              "ranking_by_period_average": [{"sensor_name": "Sensor 1", "period_average": 27.4}]}
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    assert check_answer("Sensor 1 is highest with 27.4.", q, history(q, result), calls)
    assert not check_answer("Sensor 1 is highest with 27.4, but the comparison is incomplete.", q, history(q, result), calls)


def test_pm25_daily_limit_needs_2030():
    q = "PM2.5 daily limit?"
    result = {"facts": ["EU daily limit 25 µg/m³ from 2030 (at most 18 days a year)"]}
    assert check_answer("The daily limit of 25 µg/m³ applies now.", q, history(q, result), CALL("pm25"))
    assert not check_answer("From 2030 the daily limit will be 25 µg/m³.", q, history(q, result), CALL("pm25"))


def test_numbers_from_earlier_turns_and_the_question_are_allowed():
    q = "And how does 27.4 compare with the week before?"
    earlier = [("first question", {"period_average": 45.3})]
    assert check_answer("It was 45.3 before and 27.4 now.", q, history(q, earlier=earlier), CALL("pm10")) == []


def test_dates_in_the_question_must_be_used():
    q = "Compare PM10 between 2026-11-14 and 2026-11-18"
    result = {"comparison_is_complete": True, "facts": ["x 27.4"]}
    default = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    dated = [{"tool": "compare_sensors", "args": {"pollutant": "pm10", "start_date": "2026-11-14", "end_date": "2026-11-18"}}]
    assert any("start_date=2026-11-14" in p for p in check_answer("27.4", q, history(q, result), default))
    assert check_answer("27.4", q, history(q, result), dated) == []


def test_tool_call_written_as_text_is_rejected():
    q = "PM10?"
    text = '{"name": "summarize_air_quality", "parameters": {"pollutant": "pm10"}}'
    assert any("tool call as text" in p for p in check_answer(text, q, history(q), CALL("pm10")))


def test_comparison_request_needs_compare_tool():
    q = "Bütün sensörleri PM10 bakımından karşılaştır"
    one = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10"}}]
    assert any("compare_sensors" in p for p in check_answer("27.4", q, history(q, {"x": 27.4}), one))
    inventory = "Hangi hava kalitesi sensörleri var?"
    assert check_answer("5401", inventory, history(inventory, {"id": "5401"}), []) == []


def test_ranking_order_must_be_kept():
    q = "Compare PM10 across sensors"
    names = ["A centre", "B east", "C Rakican", "D Bakovci", "E Krog"]
    result = {"comparison_is_complete": True,
              "ranking_by_period_average": [{"sensor_name": n, "period_average": 30 - i} for i, n in enumerate(names)]}
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    good = "1. A centre 30\n2. B east 29\n3. C Rakican 28\n4. D Bakovci 27\n5. E Krog 26"
    bad = "1. A centre 30\n2. B east 29\n3. C Rakican 28\n4. E Krog 26\n5. D Bakovci 27"
    assert check_answer(good, q, history(q, result), calls) == []
    assert any("wrong order" in p for p in check_answer(bad, q, history(q, result), calls))


WEEK = {"summary": {"status": "ok", "period_average": 47.9, "limit_checks": [
    {"rule": "EU daily limit 50", "in_force": "now", "limit": 50, "days_evaluated": 7, "days_above": 4}]}}


def test_period_average_next_to_daily_limit_is_rejected():
    q = "5401 PM10 2026-11-08 2026-11-14"
    calls = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10", "start_date": "2026-11-08", "end_date": "2026-11-14"}}]
    bad = "PM10'in haftalık ortalaması 47,9 µg/m³. Bu, 50 µg/m³ günlük sınırını aştığı için sorun var. 4 gün aşıldı."
    good = "Günlük sınır 50 µg/m³ 7 günün 4 gününde aşıldı. Dönem ortalaması 47,9 µg/m³."
    also_good = "Dönem ortalaması 47,9 µg/m³; günlük ortalama 7 günün 4 gününde 50 µg/m³ sınırının üstündeydi."
    assert check_answer(also_good, q, history(q, WEEK), calls) == []
    assert any("period average" in p for p in check_answer(bad, q, history(q, WEEK), calls))
    assert check_answer(good, q, history(q, WEEK), calls) == []


def test_exceedances_in_force_now_must_be_reported():
    q = "5401 PM10 2026-11-08 2026-11-14"
    calls = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10", "start_date": "2026-11-08", "end_date": "2026-11-14"}}]
    assert any("exceeded" in p for p in check_answer("Hava genel olarak iyi.", q, history(q, WEEK), calls))


def test_complete_comparison_must_not_be_called_incomplete():
    q = "And the week before?"
    result = {"comparison_is_complete": True, "ranking_by_period_average": [{"sensor_name": "A", "period_average": 47.9}]}
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    assert any("IS complete" in p for p in check_answer("A 47.9, but the comparison is not complete.", q, history(q, result), calls))

