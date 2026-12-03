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


def test_grounded_answer_passes_including_decimal_comma():
    q = "What is the PM10 average of sensor 5401?"
    answer = "The PM10 average is 27,4 µg/m³; the highest hourly value was 41 (2026-11-18 08:00). The daily limit is 50 µg/m³, 35 days a year."
    assert check_answer(answer, q, history(q, SUMMARY), CALL("pm10")) == []


def test_zero_average_without_data_is_rejected():
    q = "What was the PM10 average of sensor 5401 from 2027-01-01 to 2027-01-07?"
    problems = check_answer("The average was 0 µg/m³.", q, history(q, NO_DATA), CALL("pm10"))
    assert any("0" in p and "do not appear" in p for p in problems)


def test_swapped_pollutant_is_rejected():
    q = "What is the PM1 average of sensor 5401 in the most recent week?"
    problems = check_answer("The PM10 average is 27.4.", q, history(q, SUMMARY), CALL("pm10"))
    assert any("PM1" in p for p in problems)
    assert requested_pollutants("PM10 and PM2.5?") == {"pm10", "pm25"}
    assert requested_pollutants("pm1 please") == {"pm1"}


INCOMPLETE = {"comparison_is_complete": False, "sensors_with_low_completeness": ["5405"], "sensors_without_data": [],
              "ranking_by_period_average": [
                  {"sensor_id": "5401", "sensor_name": "Centre", "period_average": 27.4, "completeness_percent": 99},
                  {"sensor_id": "5405", "sensor_name": "Bakovci", "period_average": 16.4, "completeness_percent": 71}]}


def test_incomplete_comparison_must_be_mentioned():
    q = "Compare PM10 across sensors"
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    assert check_answer("Centre is highest with 27.4.", q, history(q, INCOMPLETE), calls)
    ok = "Centre is highest with 27.4, but the comparison is incomplete: Bakovci has readings for only 71% of hours."
    assert not check_answer(ok, q, history(q, INCOMPLETE), calls)


def test_checks_work_in_other_languages():
    # Slovenian question and answer: no English keyword is needed to pass.
    q = "Primerjaj senzorje za PM10"
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    ok = "Najvišje povprečje ima Centre (27,4 µg/m³). Primerjava ni popolna, ker ima Bakovci le 71 % ur z meritvami."
    assert check_answer(ok, q, history(q, INCOMPLETE), calls) == []
    invented = "Najvišje povprečje ima Centre (31,0 µg/m³). Bakovci ima premalo meritev."
    assert any("31,0" in p for p in check_answer(invented, q, history(q, INCOMPLETE), calls))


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
    q = "Compare all sensors for PM10"
    one = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10"}}]
    assert any("compare_sensors" in p for p in check_answer("27.4", q, history(q, {"x": 27.4}), one))
    inventory = "Which air quality sensors are there?"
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
    q = "PM10 at 5401 from 2026-11-08 to 2026-11-14"
    calls = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10", "start_date": "2026-11-08", "end_date": "2026-11-14"}}]
    bad = "The weekly PM10 average was 47.9 µg/m³. This is above the 50 µg/m³ daily limit. It was exceeded on 4 days."
    good = "The 50 µg/m³ daily limit was exceeded on 4 of 7 days. The period average was 47.9 µg/m³."
    also_good = "The period average was 47.9 µg/m³; the daily average was above the 50 µg/m³ limit on 4 of 7 days."
    assert check_answer(also_good, q, history(q, WEEK), calls) == []
    assert any("period average" in p for p in check_answer(bad, q, history(q, WEEK), calls))
    assert check_answer(good, q, history(q, WEEK), calls) == []


def test_exceedances_in_force_now_must_be_reported():
    q = "PM10 at 5401 from 2026-11-08 to 2026-11-14"
    calls = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10", "start_date": "2026-11-08", "end_date": "2026-11-14"}}]
    assert any("exceeded" in p for p in check_answer("The air quality was generally good.", q, history(q, WEEK), calls))


def test_complete_comparison_must_not_be_called_incomplete():
    q = "And the week before?"
    result = {"comparison_is_complete": True, "ranking_by_period_average": [{"sensor_name": "A", "period_average": 47.9}]}
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    assert any("IS complete" in p for p in check_answer("A 47.9, but the comparison is not complete.", q, history(q, result), calls))



def test_rewrite_feedback_is_not_a_new_question():
    """Pydantic AI sends 'rewrite' feedback as a user prompt part: the current results stay current,
    and a number the feedback quotes (an invented one) does not become grounded."""
    q = "Compare PM10"
    result = {"comparison_is_complete": False, "sensors_with_low_completeness": ["5"], "sensors_without_data": [],
              "ranking_by_period_average": [{"sensor_id": "1", "sensor_name": "Sensor 1", "period_average": 27.4},
                                            {"sensor_id": "5", "sensor_name": "Bakovci", "period_average": 16.4,
                                             "completeness_percent": 71}]}
    feedback = ModelRequest(parts=[UserPromptPart("<pyai:retry_feedback>\nThese numbers do not appear: 999\n</pyai:retry_feedback>")])
    msgs = history(q, result) + [ModelResponse(parts=[TextPart("999")]), feedback]
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    problems = check_answer("Sensor 1 is highest with 999.", q, msgs, calls)
    assert any("999" in p for p in problems)
    assert any("not complete" in p for p in problems)


def test_a_partial_read_must_be_admitted():
    from app.answer_check import check_answer
    from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
    result = {"data_read_incomplete": True, "facts": ["WARNING: only 5000 of 245767 records of the measurement data could be read, so the figures below may be incomplete or wrong."],
              "summary": {"period_average": 27.4}}
    messages = [ModelRequest(parts=[UserPromptPart("PM10 at sensor 5401?")]),
                ModelResponse(parts=[ToolCallPart("summarize_air_quality", {"sensor_id": "5401", "pollutant": "pm10"})]),
                ModelRequest(parts=[ToolReturnPart("summarize_air_quality", result, tool_call_id="x")])]
    problems = check_answer("The PM10 average was 27.4 µg/m³.", "PM10 at sensor 5401?", messages, [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10"}}])
    assert any("Only part of the measurement data" in p for p in problems)
    ok = check_answer("Only part of the data was read, so the PM10 average of 27.4 µg/m³ is incomplete.", "PM10 at sensor 5401?", messages, [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10"}}])
    assert not any("Only part of the measurement data" in p for p in ok)

def test_settled_one_sensor_intent_overrides_comparison_keywords():
    # The tool gate refuses compare_sensors for a one-sensor request; this check must not demand it.
    q = "Where was the air worst in the most recent week?"
    answer = "The PM10 average at the city centre was 27.4 µg/m³."
    assert any("compared" in p for p in check_answer(answer, q, history(q, SUMMARY), CALL("pm10")))
    assert check_answer(answer, q, history(q, SUMMARY), CALL("pm10"), wants_comparison=False) == []
