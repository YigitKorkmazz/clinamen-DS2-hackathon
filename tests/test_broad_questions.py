"""Questions that are not phrased as "pollutant, sensor, period": broad ones, ones about the data,
off-topic ones, "compare it with ...", replies that answer nothing, and requests that would hang."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from app import main
from app.agent import build_model
from app.clarify import DataScope, Frame, Period, for_follow_up, match_sensors
from app.config import Settings
from app.interpretation import Interpretation, resolve_interpretation
from app.provenance import Evidence
from app.repository import Sensor
from app.tools import AirQualityTools


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_MODE", "sample")
    monkeypatch.setenv("LLM_PROVIDER", "test")
    monkeypatch.setenv("ENABLE_MULTILINGUAL", "true")
    monkeypatch.setenv("ASSUME_LATEST_WEEK", "true")  # the app's default
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    main.get_settings.cache_clear()
    outputs, instructions = {}, []

    def model(messages, info):
        prompts = [str(p.content) for m in messages for p in getattr(m, "parts", []) if isinstance(p, UserPromptPart)]
        if any(t.name == "normalize_request" for t in info.output_tools):
            original = next(json.loads(p) for p in prompts if p.startswith('{"context_language":'))["message"]
            return ModelResponse(parts=[ToolCallPart("normalize_request", {
                "language": outputs[original].get("language", "en"),
                "english_message": outputs[original].get("english", original)})])
        if any(t.name == "interpret_request" for t in info.output_tools):
            english = next(json.loads(p) for p in prompts if p.startswith('{"message":'))["message"]
            script = next(v for k, v in outputs.items() if k == english or v.get("english") == english)
            return ModelResponse(parts=[ToolCallPart("interpret_request",
                                                     {k: v for k, v in script.items() if k != "english"})])
        if not info.function_tools and not info.output_tools:  # the small-talk reply
            instructions.append(info.instructions or "")
            return ModelResponse(parts=[TextPart("I can only help with the Murska Sobota pilot data.")])
        returns = [p for p in messages[-1].parts if isinstance(p, ToolReturnPart)]
        if returns:
            return ModelResponse(parts=[TextPart("\n".join(returns[-1].content["facts"]))])
        asked = prompts[-1]
        if "official air quality standards" in asked:
            return ModelResponse(parts=[ToolCallPart("get_air_quality_standards", {})])
        if "general overview" in asked:
            return ModelResponse(parts=[ToolCallPart("air_overview", {"weeks_before_latest": 0})])
        if "about the data itself" in asked:
            return ModelResponse(parts=[ToolCallPart("describe_data", {})])
        return ModelResponse(parts=[ToolCallPart("compare_sensors", {"pollutant": "pm10", "weeks_before_latest": 0})])

    with TestClient(main.app) as c:
        c.app.state.model = FunctionModel(model)
        yield c, outputs, instructions
    main.get_settings.cache_clear()


def post(client, message, session=None):
    r = client.post("/api/chat", json={"message": message, "session_id": session})
    assert r.status_code == 200, r.text
    return r.json()


def tools_used(body):
    return [c["tool"] for c in body["evidence"]["tool_calls"]]


@pytest.mark.parametrize("question, filed_as", [
    ("How is the air?", "single"),
    ("Is the air OK to go jogging in Murska Sobota today?", None),
    ("Can my kids play outside this afternoon?", "single"),
])
def test_a_broad_question_gets_an_overview_instead_of_questions(api, question, filed_as):
    c, outputs, _ = api
    outputs[question] = {"language": "en", "intent": filed_as}
    body = post(c, question)
    assert body["type"] == "answer"
    assert tools_used(body) == ["air_overview"]
    facts = " ".join(body["evidence"]["key_facts"])
    assert "PM10" in facts and "PM2.5" in facts
    assert "(" in body["settled"]["period"]  # the period was assumed, and is shown as such


def test_the_overview_intent_works_in_another_language_and_offers_next_steps(api):
    c, outputs, _ = api
    outputs["Kakšen je zrak?"] = {"language": "sl", "english": "How is it outside?", "intent": "overview"}
    body = post(c, "Kakšen je zrak?")
    assert body["type"] == "answer" and body["language"] == "sl"
    assert tools_used(body) == ["air_overview"]
    assert body["follow_ups"] and "PM10" in body["follow_ups"][0]["message"]


def test_a_reply_that_answers_nothing_does_not_bring_the_same_question_back(api):
    c, outputs, _ = api
    question = "What is the average at the sensors?"
    outputs[question] = {"language": "en", "intent": "single", "metric": "period_average",
                         "evidence": {"metric": "average"}}
    first = post(c, question)
    assert first["clarification"]["slot"] == "pollutant"
    unsure = "I don't know, whatever matters for health"
    outputs[unsure] = {"language": "en", "relation": "reply"}
    second = c.post("/api/chat", json={"session_id": first["session_id"], "reply": {
        "clarification_id": first["clarification"]["id"], "option_id": "other", "text": unsure}}).json()
    assert second["type"] == "answer"
    assert tools_used(second) == ["air_overview"]


@pytest.mark.parametrize("question, relation", [
    ("What datasets do you have?", "chat"), ("Where does this data come from and who owns it?", "new")])
def test_questions_about_the_data_are_answered_from_a_description(api, question, relation):
    c, outputs, _ = api
    outputs[question] = {"language": "en", "relation": relation}
    body = post(c, question)
    assert body["type"] == "answer" and tools_used(body) == ["describe_data"]
    facts = " ".join(body["evidence"]["key_facts"])
    assert "Air quality measurements" in facts and "Traffic counts" in facts


@pytest.mark.parametrize("question, language, english", [
    ("What is the EU PM2.5 daily limit?", "en", "What is the EU PM2.5 daily limit?"),
    ("PM2.5 için EU günlük sınırı nedir?", "tr", "What is the EU PM2.5 daily limit?"),
    ("PM2.5 için EU günlük sınırı nedir, 2030’da ne değişiyor?", "tr",
     "What is the EU daily limit for PM2.5, and what changes in 2030?"),
])
def test_standards_question_runs_without_sensor_or_period(api, question, language, english):
    c, outputs, _ = api
    outputs[question] = {"language": language, "english": english, "intent": "standards",
                         "pollutants": ["pm25"], "evidence": {"pollutant": "PM2.5"}}
    body = post(c, question)
    assert body["type"] == "answer" and tools_used(body) == ["get_air_quality_standards"]
    assert body["evidence"]["references"][0]["status"] == "bundled"
    assert body["evidence"]["sources"] == [] and "period" not in body["settled"]
    assert body["language"] == language and "2030" in body["answer"]


def test_standards_question_recovers_omitted_pollutant_and_misclassified_intent(api):
    c, outputs, _ = api
    question = "PM2.5 için EU günlük sınırı nedir, 2030’da ne değişiyor?"
    outputs[question] = {"language": "tr", "english": "What is the EU daily PM2.5 limit and what changes in 2030?",
                         "intent": "compare", "ranks_sensors": True}
    body = post(c, question)
    assert body["type"] == "answer" and tools_used(body) == ["get_air_quality_standards"]
    assert body["settled"]["pollutant"] == "PM2.5" and "period" not in body["settled"]


def test_an_off_topic_question_is_declined_politely_without_a_clarifying_question(api):
    c, outputs, instructions = api
    question = "Who won the 2022 football World Cup?"
    outputs[question] = {"language": "en", "intent": "off_topic"}
    body = post(c, question)
    assert body["type"] == "answer" and body["evidence"] is None and body["follow_ups"]
    assert "outside what the pilot covers" in instructions[-1]


def scope_and_repo():
    settings = Settings(data_mode="sample", llm_provider="test")
    from app.connector import ConnectorClient
    from app.repository import AirQualityRepository
    from app.sample_transport import SampleTransport
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    repo = AirQualityRepository(client, settings)
    return DataScope.load(repo), repo, settings


def compare_it(scope, previous, relation, other):
    text = f"Compare it with sensor {other}"
    value = Interpretation.model_validate({
        "language": "en", "relation": relation, "intent": "compare", "sensors": [other],
        "evidence": {"sensor": other, "relation": "Compare it"}})
    return resolve_interpretation(value, text, scope, previous)[0]


@pytest.mark.parametrize("relation", ["follow_up", "new"])
def test_compare_it_with_keeps_the_sensor_just_discussed(relation):
    scope, _, _ = scope_and_repo()
    one, other = scope.sensors[0].id, scope.sensors[1].id
    previous = Frame(question="q", intent="single", sensors=[one], pollutants=["pm10"], period=Period(weeks_back=0))
    frame = compare_it(scope, previous, relation, other)
    assert frame.intent == "compare" and frame.sensors == [one, other]
    assert frame.pollutants == ["pm10"] and frame.missing() == []


def test_compare_with_one_sensor_and_nothing_before_it_compares_all():
    scope, _, _ = scope_and_repo()
    previous = Frame(question="q", intent="compare", pollutants=["pm10"], period=Period(weeks_back=0))
    assert compare_it(scope, previous, "follow_up", scope.sensors[1].id).sensors == []


def test_compare_it_with_after_a_comparison_of_all_sensors_means_the_leader():
    scope, repo, settings = scope_and_repo()
    asked = Frame(question="q", intent="compare", pollutants=["pm10"], period=Period(weeks_back=0))
    evidence = Evidence()
    AirQualityTools(repo, settings, evidence, frame=asked, scope=scope).compare_sensors("pm10")
    leader = evidence.leading_sensor
    other = next(s.id for s in scope.sensors if s.id != leader)
    frame = compare_it(scope, for_follow_up(asked, leader), "follow_up", other)
    assert frame.sensors == [leader, other]


def test_the_overview_and_the_analysis_tools_keep_to_their_own_requests():
    scope, repo, settings = scope_and_repo()
    broad = Frame(question="q", intent="overview", period=Period(weeks_back=0))
    tools = AirQualityTools(repo, settings, Evidence(), frame=broad, scope=scope)
    assert "air_overview" in tools.compare_sensors("pm10")["error"] and not tools.refused
    result = tools.air_overview(pollutants=["o3"])  # the model's narrowing is not the user's choice
    assert [b["pollutant"] for b in result["pollutants"]] == ["PM10", "PM2.5"]
    limit = result["pollutants"][0]["limit"]
    assert {"sensors_above_count", "sensors_checked_and_not_above", "sensors_with_too_few_readings_to_check"} <= set(limit)
    narrow = Frame(question="q", intent="single", period=Period(weeks_back=0))
    assert "error" in AirQualityTools(repo, settings, Evidence(), frame=narrow, scope=scope).air_overview()


def test_a_request_that_hangs_is_stopped_and_the_open_question_stays(api, monkeypatch):
    c, outputs, _ = api
    question = "Which sensor had the highest PM10?"
    outputs[question] = {"language": "en", "intent": "compare", "ranks_sensors": True, "pollutants": ["pm10"],
                         "evidence": {"pollutant": "PM10"}}
    first = post(c, question)

    async def hang(*args, **kwargs):
        await asyncio.sleep(60)

    monkeypatch.setattr(main.agent, "run", hang)
    c.app.state.settings = c.app.state.settings.model_copy(update={"request_deadline_seconds": 0.3})
    reply = {"session_id": first["session_id"],
             "reply": {"clarification_id": first["clarification"]["id"], "option_id": "period_average"}}
    stopped = c.post("/api/chat", json=reply)
    assert stopped.status_code == 504 and "too long" in stopped.json()["detail"]
    assert c.post("/api/chat", json=reply).status_code == 504  # not 409: the question is still open


def filtered():
    """What the model adapters return when a provider's safety filter blocks the prompt."""
    return ModelResponse(parts=[], finish_reason="content_filter")


@pytest.mark.parametrize("blocked_at", ["interpretation", "analysis"])
@pytest.mark.parametrize("route", ["/api/chat", "/api/chat/stream"])
def test_a_message_the_content_filter_blocks_is_declined_politely(api, blocked_at, route):
    c, outputs, _ = api
    question = "Which sensor had the highest PM10 average?"
    outputs[question] = {"language": "en", "intent": "compare", "ranks_sensors": True, "pollutants": ["pm10"],
                         "metric": "period_average", "evidence": {"pollutant": "PM10", "metric": "average"}}
    scripted, calls = c.app.state.model.function, []

    def model(messages, info):
        analysing = bool(info.function_tools)
        if blocked_at == "interpretation" or analysing:
            calls.append(analysing)
            return filtered()
        return scripted(messages, info)

    c.app.state.model = FunctionModel(model)
    response = c.post(route, json={"message": question})
    assert response.status_code == 200, response.text
    body = response.json() if route == "/api/chat" else json.loads(response.text.splitlines()[-1])["data"]
    assert body["type"] == "answer" and "safety filter blocked" in body["answer"]
    assert body["meta"]["declined"] and body["evidence"] is None and body["follow_ups"]
    assert calls == [blocked_at == "analysis"]  # the blocked message is not sent again
    assert not main.app.state.sessions[body["session_id"]].messages


def test_hosted_model_calls_have_a_time_limit(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    _, settings = build_model(Settings(llm_provider="anthropic", llm_model="m", llm_timeout_seconds=12))
    assert settings["timeout"] == 12


@pytest.mark.parametrize("question, expected", [
    ("PM10 on Lendavska ulica last week", ["5415"]),
    ("How is the air in Rakičan?", ["5608", "5408"]),
    ("And at MS Rakičan?", ["5408"]),
    ("PM10 on Cankarjeva", ["5409"]),  # "MS" only marks the station on that street
    ("How is the air in Murska Sobota?", []),
])
def test_sensors_are_found_by_the_names_in_the_sensor_list(question, expected):
    sensors = [Sensor(sid, name, None, 46.6, 16.1) for sid, name in
               [("5415", "Lendavska ulica"), ("5608", "Rakičan"), ("5408", "MS Rakičan"), ("5409", "MS Cankarjeva")]]
    assert match_sensors(question, sensors) == expected
