"""Clarifying questions: from an ambiguous question to the right analysis.

The API tests use a scripted model that behaves like a careful agent: it tries
the analysis, and when the tool refuses because a detail is missing it calls
ask_user for that detail. No LLM or network is needed.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, RetryPromptPart, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from app import analysis, main
from app.answer_check import check_answer
from app.clarify import (
    DataScope,
    Frame,
    Pending,
    Period,
    ReplyProblem,
    apply_option,
    build_clarification,
    catalogue,
    is_follow_up,
    parse_metric,
    parse_period,
    period_problem,
    text_answers_pending,
)
from app.config import Settings
from app.connector import ConnectorClient
from app.provenance import Evidence
from app.repository import AirQualityRepository
from app.sample_transport import SampleTransport
from app.tools import AirQualityTools

QUESTION = "Which sensor had the highest PM10?"


# ---- a scripted agent ------------------------------------------------------------------------


def current(messages):
    last = max(i for i, m in enumerate(messages) if any(isinstance(p, UserPromptPart) and "<pyai:retry_feedback>" not in str(p.content) for p in getattr(m, "parts", [])))
    parts = [p for m in messages[last:] for p in getattr(m, "parts", [])]
    prompt = next(p.content for p in parts if isinstance(p, UserPromptPart))  # the user turn starts the slice
    returns = [p for p in parts if isinstance(p, ToolReturnPart) and p.tool_name != "ask_user"]
    # a rejected ask_user comes back as a retry prompt (or a tool return, depending on the version)
    retries = [p for p in parts if isinstance(p, RetryPromptPart) or (isinstance(p, ToolReturnPart) and p.tool_name == "ask_user")]
    return prompt, returns, retries


def careful(messages, info):
    """Tries the analysis with sloppy default arguments; asks when the tool says what is missing."""
    prompt, returns, _ = current(messages)
    if not returns:
        if "sensor 5401" in prompt or "Rakičan" in prompt:
            return ModelResponse(parts=[ToolCallPart("summarize_air_quality", {"sensor_id": "5401", "pollutant": "pm10", "weeks_before_latest": 0})])
        return ModelResponse(parts=[ToolCallPart("compare_sensors", {"pollutant": "pm10", "weeks_before_latest": 0})])
    result = returns[-1].content
    if "missing_information" in result:
        return ModelResponse(parts=[ToolCallPart("ask_user", {"slot": result["missing_information"][0]})])
    if "summary" in result:
        return ModelResponse(parts=[TextPart(f"The PM10 average was {result['summary']['period_average']} µg/m³.")])
    rows = analysis.ranking_rows(result)
    value = rows[0]["highest_hourly"]["value"] if result["ranked_by"] == "highest_hourly" else rows[0]["period_average"]
    weak = [r["sensor_name"] for r in rows if r["sensor_id"] in result["sensors_with_low_completeness"]]
    note = f" The comparison is incomplete because of {', '.join(weak)}." if weak else ""
    return ModelResponse(parts=[TextPart(f"Highest: {rows[0]['sensor_name']} ({value} µg/m³).{note}")])


@pytest.fixture
def client(monkeypatch, tmp_path, scripted_interpretation):
    monkeypatch.setenv("DATA_MODE", "sample")
    monkeypatch.setenv("LLM_PROVIDER", "test")
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    main.get_settings.cache_clear()
    with TestClient(main.app) as c:
        c.app.state.model = FunctionModel(careful)
        yield c
    main.get_settings.cache_clear()


def ask(client, message, session_id=None):
    res = client.post("/api/chat", json={"message": message, "session_id": session_id})
    assert res.status_code == 200, res.text
    return res.json()


def pick(client, body, option_id, **extra):
    clar = body["clarification"]
    return client.post("/api/chat", json={
        "session_id": body["session_id"],
        "reply": {"clarification_id": clar["id"], "option_id": option_id, **extra},
    })


def analysis_calls(body):
    return [c for c in body["evidence"]["tool_calls"] if c["tool"] != "find_sensors"]


# ---- the flow through the API -------------------------------------------------------------------


def test_ambiguous_question_asks_period_then_measure_then_runs_the_chosen_analysis(client):
    first = ask(client, QUESTION)
    assert first["type"] == "clarification" and first["evidence"] is None and first["answer"] is None
    clar = first["clarification"]
    assert clar["slot"] == "period"
    ids = [o["id"] for o in clar["options"]]
    assert ids == ["latest_week", "previous_week", "date_range", "other"]
    assert "2026-11-15 to 2026-11-21" in clar["options"][0]["label"]
    assert clar["options"][2]["input"] == "date_range" and clar["options"][3]["input"] == "text"
    assert clar["date_min"] == "2026-11-01" and clar["date_max"] == "2026-11-21"

    second = pick(client, first, "latest_week").json()
    assert second["type"] == "clarification" and second["clarification"]["slot"] == "metric"
    assert [o["id"] for o in second["clarification"]["options"]] == ["period_average", "highest_hourly", "other"]

    done = pick(client, second, "highest_hourly").json()
    assert done["type"] == "answer"
    assert analysis_calls(done) == [{"tool": "compare_sensors", "args": {
        "pollutant": "pm10", "weeks_before_latest": 0, "rank_by": "highest_hourly"}}]
    assert done["answer"].startswith("Highest: Sample sensor 4 - Krog (96.0")
    assert done["settled"]["metric"] == "Single highest hourly reading"
    assert done["evidence"]["charts"][0]["granularity"] == "hour"


def test_period_average_choice_gives_the_average_ranking(client):
    first = ask(client, QUESTION)
    second = pick(client, first, "latest_week").json()
    done = pick(client, second, "period_average").json()
    assert analysis_calls(done)[0]["args"]["rank_by"] == "period_average"
    assert done["answer"].startswith("Highest: Sample sensor 1 - city centre (27.4")


def test_details_given_up_front_are_not_asked_again(client):
    body = ask(client, "Which sensor had the highest PM10 in the most recent week?")
    assert body["clarification"]["slot"] == "metric"
    body = ask(client, "Which sensor had the highest PM10 average in the most recent week?")
    assert body["type"] == "answer" and analysis_calls(body)[0]["args"]["rank_by"] == "period_average"


def test_typed_answer_is_merged_with_the_open_question(client):
    first = ask(client, QUESTION)
    second = ask(client, "the week before", first["session_id"])
    assert second["clarification"]["slot"] == "metric"
    done = ask(client, "on average", first["session_id"])
    assert done["type"] == "answer"
    assert analysis_calls(done)[0]["args"] == {"pollutant": "pm10", "weeks_before_latest": 1, "rank_by": "period_average"}


def test_other_with_readable_text_and_with_text_left_to_the_agent(client):
    first = ask(client, QUESTION)
    second = pick(client, first, "other", text="from 8 to 14 November").json()
    assert second["clarification"]["slot"] == "metric"
    done = pick(client, second, "period_average").json()
    args = analysis_calls(done)[0]["args"]
    assert (args["start_date"], args["end_date"]) == ("2026-11-08", "2026-11-14")

    # The language-understanding fixture resolves this explicit latest-data reply.
    # It does not waive the backend's period requirement.
    first = ask(client, "Which sensor had the highest PM10 on average?")
    vague = pick(client, first, "other", text="whatever is newest").json()
    assert vague["type"] == "answer" and analysis_calls(vague)[0]["args"]["weeks_before_latest"] == 0


def test_date_range_option_checks_reversed_and_too_long_ranges(client):
    first = ask(client, QUESTION)
    reversed_ = pick(client, first, "date_range", start_date="2026-11-14", end_date="2026-11-08").json()
    assert reversed_["type"] == "clarification" and "before the start date" in reversed_["clarification"]["note"]
    assert reversed_["clarification"]["id"] != first["clarification"]["id"]
    assert pick(client, first, "latest_week").status_code == 409  # the old buttons are retired

    too_long = pick(client, reversed_, "date_range", start_date="2026-01-01", end_date="2026-11-21").json()
    assert "at most 62 days" in too_long["clarification"]["note"]
    outside = pick(client, too_long, "date_range", start_date="2027-01-01", end_date="2027-01-07").json()
    assert "data covers 2026-11-01 to 2026-11-21" in outside["clarification"]["note"]

    ok = pick(client, outside, "date_range", start_date="2026-11-08", end_date="2026-11-14").json()
    assert ok["clarification"]["slot"] == "metric"


def test_reversed_dates_in_the_question_are_reported_without_running_anything(client):
    body = ask(client, "Compare PM10 across all sensors from 2026-11-14 to 2026-11-08")
    assert body["type"] == "clarification" and body["clarification"]["slot"] == "period"
    assert "before the start date" in body["clarification"]["note"]


def test_stale_double_and_cross_session_replies_start_nothing(client):
    first = ask(client, QUESTION)
    assert pick(client, first, "latest_week").status_code == 200
    again = pick(client, first, "latest_week")  # double click / old button
    assert again.status_code == 409 and "no longer open" in again.json()["detail"]

    other = ask(client, QUESTION)
    foreign = client.post("/api/chat", json={"session_id": first["session_id"], "reply": {
        "clarification_id": other["clarification"]["id"], "option_id": "latest_week"}})
    assert foreign.status_code == 409
    assert pick(client, other, "latest_week").status_code == 200  # still open in its own session


def test_follow_up_keeps_choices_but_a_new_request_asks_again(client):
    first = ask(client, QUESTION)
    second = pick(client, first, "latest_week").json()
    done = pick(client, second, "highest_hourly").json()
    sid = done["session_id"]

    follow = ask(client, "And the week before that?", sid)
    assert follow["type"] == "answer"
    assert analysis_calls(follow)[0]["args"] == {"pollutant": "pm10", "weeks_before_latest": 1, "rank_by": "highest_hourly"}

    fresh = ask(client, "Which sensor had the highest NO2?", sid)
    assert fresh["type"] == "clarification" and fresh["clarification"]["slot"] == "period"


def test_new_question_typed_while_a_question_is_open_replaces_it(client):
    first = ask(client, QUESTION)
    body = ask(client, "What was the PM10 average at sensor 5401 in the most recent week?", first["session_id"])
    assert body["type"] == "answer" and analysis_calls(body)[0]["args"]["sensor_id"] == "5401"
    assert pick(client, first, "latest_week").status_code == 409


def test_backend_asks_before_analysis_when_a_detail_is_missing(client):
    client.app.state.model = FunctionModel(lambda m, i: ModelResponse(parts=[TextPart("Which week do you mean?")]))
    body = ask(client, QUESTION)
    assert body["type"] == "clarification" and body["clarification"]["slot"] == "period"
    assert not body["meta"].get("fallback")


def test_model_cannot_ask_about_a_settled_detail(client):
    def asks_period_first(messages, info):
        _, _, retries = current(messages)
        slot = "metric" if retries else "period"
        return ModelResponse(parts=[ToolCallPart("ask_user", {
            "slot": slot, "question": "Which measure?", "option_ids": ["highest_hourly", "period_average", "made_up"]})])

    client.app.state.model = FunctionModel(asks_period_first)
    body = ask(client, "Which sensor had the highest PM10 in the most recent week?")
    clar = body["clarification"]
    assert clar["slot"] == "metric" and "compare" in clar["question"]
    assert [o["id"] for o in clar["options"]] == ["period_average", "highest_hourly", "other"]  # invented id dropped


# ---- the pieces ---------------------------------------------------------------------------------


@pytest.fixture
def scope():
    settings = Settings(data_mode="sample", llm_provider="test")
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    return DataScope.load(AirQualityRepository(client, settings))


def test_parsing_periods_and_measures(scope):
    assert parse_period("in the most recent week", scope) == Period(weeks_back=0)
    assert parse_period("over the last 7 days", scope) == Period(weeks_back=0)
    assert parse_period("the week before that", scope, Period(weeks_back=1)) == Period(weeks_back=2)
    assert parse_period("2 weeks ago", scope) == Period(weeks_back=2)
    assert parse_period("Nov 8-14", scope) == Period(start=date(2026, 11, 8), end=date(2026, 11, 14))
    assert parse_period("between 2026-11-14 and 2026-11-08", scope) == Period(start=date(2026, 11, 14), end=date(2026, 11, 8))
    assert parse_period("recently", scope) is None
    assert parse_metric("Which sensor had the highest PM10?") is None
    assert parse_metric("highest PM10 average") == "period_average"
    assert parse_metric("the single highest reading") == "highest_hourly"
    assert period_problem(Period(start=date(2026, 11, 14), end=date(2026, 11, 8)), scope)
    assert period_problem(Period(weeks_back=1), scope) is None


def test_frames_know_what_is_missing(scope):
    assert Frame.from_text(QUESTION, scope).missing() == ["period", "metric"]
    assert Frame.from_text("Compare NO2 across all sensors in the most recent week", scope).missing() == []
    assert Frame.from_text("Was the air in Rakičan within EU limits recently?", scope).missing() == ["period", "pollutant"]
    assert Frame.from_text("Which air quality sensors are there?", scope).missing() == []
    assert Frame.from_text("Where was the air worst?", scope).missing() == ["period", "pollutant", "metric"]
    assert is_follow_up("And the week before that?") and not is_follow_up(QUESTION)


def test_options_only_offer_what_the_system_supports(scope):
    frame = Frame.from_text("Was the air in Rakičan within EU limits last week?", scope)
    assert [o.id for o in catalogue("pollutant", frame, scope)] == ["pm10", "no2", "o3", "other"]  # no PM1, no PM2.5 at Rakičan
    any_sensor = Frame.from_text("Where was the air worst last week?", scope)
    assert "pm1" not in [o.id for o in catalogue("pollutant", any_sensor, scope)]


def test_clarification_validation(scope):
    frame = Frame.from_text("Which sensor had the highest PM10 in the most recent week?", scope)
    with pytest.raises(ValueError, match="already settled"):
        build_clarification("period", frame, scope)
    with pytest.raises(ValueError, match="numbers"):
        build_clarification("metric", frame, scope, question="Is 88 the peak you mean?")
    with pytest.raises(ValueError, match="not needed"):
        build_clarification("sensor", frame, scope)
    clar = build_clarification("metric", frame, scope, option_labels={"period_average": "Durchschnitt", "highest_hourly": "Spitze 99"})
    assert [o.label for o in clar.options][:2] == ["Durchschnitt", "Single highest hourly reading"]  # no added numbers
    period = build_clarification("period", Frame.from_text(QUESTION, scope), scope, option_labels={"latest_week": "Letzte Woche"})
    assert period.options[0].label == "Letzte Woche (2026-11-15 to 2026-11-21)"  # computed dates are kept


def test_replies_are_checked(scope):
    frame = Frame.from_text(QUESTION, scope)
    pending = Pending(build_clarification("period", frame, scope), frame)
    with pytest.raises(ReplyProblem, match="does not belong"):
        apply_option(pending, "pm10", scope)
    with pytest.raises(ReplyProblem, match="type your answer"):
        apply_option(pending, "other", scope, text="  ")
    new_frame, shown = apply_option(pending, "previous_week", scope)
    assert new_frame.period == Period(weeks_back=1) and "2026-11-08 to 2026-11-14" in shown
    assert text_answers_pending(pending, "the latest week")
    assert not text_answers_pending(pending, "Which sensors measure ozone in Krog?")


def test_average_and_single_highest_rankings_are_computed_differently(scope):
    settings = Settings(data_mode="sample", llm_provider="test")
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    tools = AirQualityTools(AirQualityRepository(client, settings), settings, Evidence())
    avg = tools.compare_sensors("pm10", weeks_before_latest=0, rank_by="period_average")
    peak = tools.compare_sensors("pm10", weeks_before_latest=0, rank_by="highest_hourly")
    assert [r["sensor_id"] for r in avg["ranking_by_period_average"]] == ["5401", "5402", "5403", "5405", "5404"]
    assert [r["sensor_id"] for r in peak["ranking_by_highest_hourly"]][:2] == ["5404", "5401"]
    assert peak["ranking_by_highest_hourly"][0]["highest_hourly"] == {"value": 96.0, "time": "2026-11-19 19:00 UTC"}
    assert "Ranking by the single highest hourly value" in peak["facts"][0] and "not averages" in peak["facts"][1]
    assert "error" in tools.compare_sensors("pm10", rank_by="median")


def test_gate_refuses_before_fetching_measurements(scope):
    settings = Settings(data_mode="sample", llm_provider="test")
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    evidence = Evidence()
    tools = AirQualityTools(AirQualityRepository(client, settings), settings, evidence,
                            frame=Frame.from_text(QUESTION, scope), scope=scope)
    out = tools.compare_sensors("pm10", weeks_before_latest=0, rank_by="period_average")
    assert out["missing_information"] == ["period", "metric"] and not tools.analysis_ran
    assert not evidence.tool_calls and not evidence.sources and not evidence.charts


def test_answer_checks_read_the_single_highest_ranking():
    q = "Which sensor had the highest PM10?"
    names = ["Krog", "Centre", "East", "Rakican", "Bakovci"]
    result = {"ranked_by": "highest_hourly", "comparison_is_complete": False,
              "sensors_with_low_completeness": ["5"], "sensors_without_data": [],
              "ranking_by_highest_hourly": [{"sensor_id": str(i + 1), "sensor_name": n, "period_average": 20 - i,
                                             "completeness_percent": 71 if n == "Bakovci" else 99,
                                             "highest_hourly": {"value": 90 - i}} for i, n in enumerate(names)]}
    msgs = [main.ModelRequest(parts=[UserPromptPart(q)]), ModelResponse(parts=[ToolCallPart("t", {}, "c")]),
            main.ModelRequest(parts=[ToolReturnPart("t", result, "c")])]
    calls = [{"tool": "compare_sensors", "args": {"pollutant": "pm10"}}]
    wrong_order = "1. Krog 90\n2. East 88\n3. Centre 89\nBakovci has too few readings."
    assert any("single highest hourly" in p for p in check_answer(wrong_order, q, msgs, calls))
    silent = "1. Krog 90\n2. Centre 89\n3. East 88"
    assert any("not complete" in p for p in check_answer(silent, q, msgs, calls))
    good = "1. Krog 90\n2. Centre 89\n3. East 88. The comparison is incomplete: Bakovci has too few readings."
    assert check_answer(good, q, msgs, calls) == []


def test_unparsed_languages_never_waive_the_gate(scope):
    frame = Frame.from_text("Kateri senzor je imel najvišje povprečje PM10 v zadnjem tednu s podatki?", scope)
    assert "period" in frame.missing() and frame.pollutants == ["pm10"]
    assert "Still missing" in frame.prompt(scope)
    frame.free_text["period"] = "nejasno obdobje"
    assert "period" in frame.missing() and not frame.left_to_agent("period")
