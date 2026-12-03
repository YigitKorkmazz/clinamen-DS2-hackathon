"""The real structured interpreter and HTTP flow, with scripted model outputs.

These test the trust boundary independently of translation quality. The same
missing-field and tool-argument checks apply to every language and to Other.
"""

import json
from datetime import date
from unittest.mock import Mock

import pytest
import httpx
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.providers.ollama import OllamaProvider

from app import main
from app.clarify import Frame, Period
from app.interpretation import (Interpretation, NormalizedMessage, interpret_request, resolve_interpretation,
                                validate_normalization)
from app.config import Settings
from app.provenance import Evidence
from app.tools import AirQualityTools

QUESTIONS = {
    "en": "Which sensor had the highest PM10?",
    "sl": "Kateri senzor je imel najvišji PM10?",
    "hu": "Melyik szenzornál volt a legmagasabb a PM10?",
    "de": "Welcher Sensor hatte den höchsten PM10-Wert?",
    "it": "Quale sensore ha registrato il PM10 più alto?",
    "fr": "Quel capteur a mesuré le PM10 le plus élevé ?",
    "tr": "En yüksek PM10 hangi sensörde?",
    "el": "Ποιος αισθητήρας είχε το υψηλότερο PM10;",
    "ro": "Care senzor a avut cel mai mare PM10?",
}
FOLLOW = {"en": "And NO2?", "sl": "Kaj pa NO2?", "hu": "És a NO2?", "de": "Und NO2?", "it": "E per NO2?",
          "fr": "Et pour le NO2 ?", "tr": "Peki NO2?", "el": "Και το NO2;", "ro": "Și NO2?"}
OTHER = {"en": "on average", "sl": "povprečje", "hu": "átlag", "de": "Durchschnitt", "it": "media",
         "fr": "moyenne", "tr": "ortalama", "el": "μέσος όρος", "ro": "medie"}
CHAT_REPLY = object()  # key in the scripted outputs for the small-talk reply
OTHER_LABEL = {"en": "Other", "sl": "Drugo", "hu": "Egyéb", "de": "Andere", "it": "Altro", "fr": "Autre", "tr": "Diğer", "el": "Άλλο", "ro": "Altceva"}


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_MODE", "sample")
    monkeypatch.setenv("LLM_PROVIDER", "test")
    monkeypatch.setenv("ENABLE_MULTILINGUAL", "true")
    monkeypatch.setenv("CACHE_DIR", str(tmp_path))
    main.get_settings.cache_clear()
    outputs = {}

    def model(messages, info):
        if any(t.name == "normalize_request" for t in info.output_tools):
            prompts = [p.content for m in messages for p in getattr(m, "parts", []) if isinstance(p, UserPromptPart)]
            request = next(json.loads(p) for p in prompts if str(p).startswith('{"context_language":'))
            original = request["message"]
            return ModelResponse(parts=[ToolCallPart("normalize_request", {
                "language": outputs[original].get("language", "en"), "english_message": original})])
        if any(t.name == "interpret_request" for t in info.output_tools):
            prompts = [p.content for m in messages for p in getattr(m, "parts", []) if isinstance(p, UserPromptPart)]
            request = next(json.loads(p) for p in prompts if str(p).startswith('{"message":'))
            return ModelResponse(parts=[ToolCallPart("interpret_request", outputs[request["message"]])])
        if not info.function_tools and not info.output_tools:  # the small-talk reply: plain text, no tools
            return ModelResponse(parts=[TextPart(outputs.get(CHAT_REPLY, "Hi! I'm clinamen, an air-quality chatbot."))])
        last = max(i for i, m in enumerate(messages) if any(isinstance(p, UserPromptPart)
                   and "<pyai:retry_feedback>" not in str(p.content) for p in getattr(m, "parts", [])))
        returns = [p for m in messages[last:] for p in getattr(m, "parts", []) if isinstance(p, ToolReturnPart)]
        if not returns:
            # Deliberately wrong defaults: the common gate must replace them with settled choices.
            return ModelResponse(parts=[ToolCallPart("compare_sensors", {
                "pollutant": "pm10", "weeks_before_latest": 0, "rank_by": "period_average"})])
        return ModelResponse(parts=[TextPart("\n".join(returns[-1].content["facts"]))])

    with TestClient(main.app) as c:
        c.app.state.model = FunctionModel(model)
        yield c, outputs
    main.get_settings.cache_clear()


def post(client, message, session=None):
    r = client.post("/api/chat", json={"message": message, "session_id": session})
    assert r.status_code == 200, r.text
    return r.json()


def choose(client, body, option, **extra):
    return client.post("/api/chat", json={"session_id": body["session_id"], "reply": {
        "clarification_id": body["clarification"]["id"], "option_id": option, **extra}})


def ambiguous(language):
    return {"language": language, "intent": "compare", "ranks_sensors": True,
            "pollutants": ["pm10"], "evidence": {"pollutant": "PM10"}}


@pytest.mark.parametrize("language", QUESTIONS)
def test_all_languages_need_period_and_metric_before_analysis(api, language, monkeypatch):
    c, outputs = api
    outputs[QUESTIONS[language]] = ambiguous(language)
    fetch = Mock(side_effect=AssertionError("Measurements must not be fetched while a detail is missing"))
    monkeypatch.setattr(c.app.state.repo, "measurements", fetch)
    first = post(c, QUESTIONS[language])
    assert first["type"] == "clarification" and first["evidence"] is None
    assert first["clarification"]["slot"] == "period"
    assert first["clarification"]["language"] == language
    assert first["clarification"]["options"][-1]["label"] == OTHER_LABEL[language]
    second = choose(c, first, "latest_week").json()
    assert second["clarification"]["slot"] == "metric"
    fetch.assert_not_called()


@pytest.mark.parametrize("language", QUESTIONS)
def test_choices_and_followups_are_validated_in_all_languages(api, language):
    c, outputs = api
    outputs[QUESTIONS[language]] = ambiguous(language)
    first = post(c, QUESTIONS[language])
    second = choose(c, first, "latest_week").json()
    done = choose(c, second, "highest_hourly").json()
    assert done["type"] == "answer"
    assert done["evidence"]["tool_calls"][0]["args"] == {
        "pollutant": "pm10", "weeks_before_latest": 0, "rank_by": "highest_hourly"}
    assert "Krog" in done["answer"]

    text = FOLLOW[language]
    outputs[text] = {"language": language, "relation": "follow_up", "pollutants": ["no2"],
                     "evidence": {"pollutant": "NO2", "relation": text}}
    follow = post(c, text, done["session_id"])
    assert follow["type"] == "answer"
    args = follow["evidence"]["tool_calls"][0]["args"]
    assert args == {"pollutant": "no2", "weeks_before_latest": 0, "rank_by": "highest_hourly"}
    # The very same full question starts fresh; no old period or metric leaks in.
    fresh = post(c, QUESTIONS[language], done["session_id"])
    assert fresh["clarification"]["slot"] == "period"


@pytest.mark.parametrize("language", QUESTIONS)
def test_other_uses_the_interpreter_and_unclear_text_stays_missing(api, language, monkeypatch):
    c, outputs = api
    outputs[QUESTIONS[language]] = ambiguous(language)
    first = post(c, QUESTIONS[language])
    second = choose(c, first, "latest_week").json()
    unclear = "...?"
    outputs[unclear] = {"language": language, "relation": "reply"}
    repeated = choose(c, second, "other", text=unclear).json()
    assert repeated["type"] == "clarification" and repeated["clarification"]["slot"] == "metric"
    assert repeated["evidence"] is None
    outputs[OTHER[language]] = {"language": language, "relation": "reply", "metric": "period_average",
                                "evidence": {"metric": OTHER[language]}}
    done = choose(c, repeated, "other", text=OTHER[language]).json()
    assert done["type"] == "answer"
    assert done["evidence"]["tool_calls"][0]["args"]["rank_by"] == "period_average"


@pytest.mark.parametrize("language", QUESTIONS)
def test_invalid_dates_are_rejected_before_analysis_in_every_language(api, language):
    c, outputs = api
    text = QUESTIONS[language] + " 2026-11-14 → 2026-11-08"
    outputs[text] = {**ambiguous(language), "period": {
        "kind": "date_range", "start": "2026-11-14", "end": "2026-11-08"},
        "evidence": {"pollutant": "PM10", "period": "2026-11-14 → 2026-11-08"}}
    body = post(c, text)
    assert body["type"] == "clarification" and body["clarification"]["slot"] == "period"
    assert body["clarification"]["note"] and body["evidence"] is None


def test_fully_specified_slovenian_request_does_not_ask_again(api):
    c, outputs = api
    text = "Primerjaj povprečje PM10 od 2026-11-08 do 2026-11-14."
    outputs[text] = {"language": "sl", "intent": "compare", "metric": "period_average", "pollutants": ["pm10"],
                     "period": {"kind": "date_range", "start": "2026-11-08", "end": "2026-11-14"},
                     "evidence": {"metric": "povprečje", "pollutant": "PM10", "period": "2026-11-08 do 2026-11-14"}}
    body = post(c, text)
    assert body["type"] == "answer"
    args = body["evidence"]["tool_calls"][0]["args"]
    assert args == {"pollutant": "pm10", "start_date": "2026-11-08", "end_date": "2026-11-14", "rank_by": "period_average"}


def test_new_request_replaces_pending_even_in_another_language(api):
    c, outputs = api
    outputs[QUESTIONS["sl"]] = ambiguous("sl")
    first = post(c, QUESTIONS["sl"])
    text = "Welcher Sensor hatte den höchsten NO2-Wert?"
    outputs[text] = {"language": "de", "relation": "new", "intent": "compare", "ranks_sensors": True,
                     "pollutants": ["no2"], "evidence": {"pollutant": "NO2"}}
    changed = post(c, text, first["session_id"])
    assert changed["clarification"]["language"] == "de"
    assert choose(c, first, "latest_week").status_code == 409
    pending = c.app.state.sessions[first["session_id"]].pending
    assert pending.frame.pollutants == ["no2"]


def test_unsupported_metric_asks_for_supported_alternatives(api):
    c, outputs = api
    text = "Vergleiche den höchsten Tagesmittelwert von PM10 in der letzten Woche."
    outputs[text] = {"language": "de", "intent": "compare", "ranks_sensors": True, "unsupported_metric": True,
                     "pollutants": ["pm10"], "period": {"kind": "latest_week"},
                     "evidence": {"pollutant": "PM10", "period": "in der letzten Woche"}}
    body = post(c, text)
    assert body["clarification"]["slot"] == "metric" and body["clarification"]["note"]
    assert [o["id"] for o in body["clarification"]["options"]] == ["period_average", "highest_hourly", "other"]


def test_extraction_failure_preserves_pending_question(api):
    c, outputs = api
    outputs[QUESTIONS["sl"]] = ambiguous("sl")
    first = post(c, QUESTIONS["sl"])
    outputs["bad"] = {"language": "unknown"}
    failure = choose(c, first, "other", text="bad")
    assert failure.status_code == 502
    assert choose(c, first, "latest_week").json()["clarification"]["slot"] == "metric"


def test_english_demo_rejects_foreign_language_before_any_analysis(api, monkeypatch):
    c, outputs = api
    c.app.state.settings.enable_multilingual = False
    outputs[QUESTIONS["fr"]] = ambiguous("fr")
    measurements = Mock(side_effect=AssertionError("An unsupported-language request must not analyse data"))
    monkeypatch.setattr(c.app.state.repo, "measurements", measurements)
    r = c.post("/api/chat", json={"message": QUESTIONS["fr"]})
    assert r.status_code == 422 and "English" in r.json()["detail"]
    measurements.assert_not_called()


def test_english_demo_still_asks_and_applies_choices(api):
    c, outputs = api
    c.app.state.settings.enable_multilingual = False
    outputs[QUESTIONS["en"]] = ambiguous("en")
    first = post(c, QUESTIONS["en"])
    assert first["clarification"]["language"] == "en"
    second = choose(c, first, "latest_week").json()
    done = choose(c, second, "period_average").json()
    assert done["type"] == "answer"
    assert done["evidence"]["tool_calls"][0]["args"]["rank_by"] == "period_average"


def test_hallucinated_evidence_and_changed_iso_dates_are_rejected():
    with pytest.raises(ValueError, match="verbatim"):
        resolve_interpretation(Interpretation(language="en", metric="period_average", evidence={"metric": "average"}),
                               "Kateri senzor?", None)
    with pytest.raises(ValueError, match="ISO dates"):
        resolve_interpretation(Interpretation(language="en", period={"kind": "date_range", "start": "2026-11-01", "end": "2026-11-14"},
                                             evidence={"period": "2026-11-08 to 2026-11-14"}),
                               "2026-11-08 to 2026-11-14", None)


def test_relative_period_dates_are_calculated_by_python():
    previous = Frame(question="earlier", intent="compare", ranks_sensors=True, metric="highest_hourly",
                     pollutants=["pm10"], period=Period(start=date(2026, 11, 8), end=date(2026, 11, 14)))
    text = "In der Woche davor?"
    frame, _ = resolve_interpretation(Interpretation(language="de", relation="follow_up",
        period={"kind": "previous_period"}, evidence={"period": text, "relation": text}), text, None, previous)
    assert frame.period == Period(start=date(2026, 11, 1), end=date(2026, 11, 7))
    assert frame.metric == "highest_hourly"



@pytest.mark.parametrize("intent", [None, "single"])
def test_where_was_the_air_worst_ranks_sensors_instead_of_asking_for_one(intent):
    # llama3.1:8b returned intent=single for this suggested question, so the app asked "Which sensor?".
    text = "Where was the air worst in the most recent week?"
    frame, _ = resolve_interpretation(Interpretation(language="en", intent=intent, ranks_sensors=False,
        period={"kind": "latest_week"}, evidence={"period": "the most recent week"}), text, None)
    assert (frame.intent, frame.ranks_sensors) == ("compare", True)
    assert frame.missing() == ["pollutant", "metric"]



def test_plain_comparison_is_compare_without_asking_for_a_ranking_measure():
    text = "Compare NO2 across all sensors between 2026-11-08 and 2026-11-14"
    frame, _ = resolve_interpretation(Interpretation(language="en", intent="single", ranks_sensors=False,
        pollutants=["no2"], period={"kind": "date_range", "start": "2026-11-08", "end": "2026-11-14"},
        evidence={"pollutant": "NO2", "period": "between 2026-11-08 and 2026-11-14"}), text, None)
    assert (frame.intent, frame.ranks_sensors) == ("compare", False)
    assert frame.missing() == []

def test_ranking_override_never_applies_to_a_follow_up_or_named_sensor():
    previous = Frame(question="PM10 at the centre", intent="single", sensors=["5401"], pollutants=["pm10"],
                     period=Period(weeks_back=0))
    text = "And where was it worst the week before?"
    frame, _ = resolve_interpretation(Interpretation(language="en", relation="follow_up",
        period={"kind": "previous_period"}, evidence={"period": "the week before", "relation": "And"}), text, None, previous)
    assert frame.intent == "single" and frame.sensors == ["5401"]

@pytest.mark.parametrize(("previous", "expected"), [
    (Period(start=date(2026, 11, 1), end=date(2026, 11, 20)), Period(start=date(2026, 10, 12), end=date(2026, 10, 31))),
    (Period(start=date(2026, 11, 10), end=date(2026, 11, 10)), Period(start=date(2026, 11, 9), end=date(2026, 11, 9))),
    (Period(weeks_back=2), Period(weeks_back=3)),
])
def test_previous_period_has_the_same_length_and_does_not_overlap(previous, expected):
    base = Frame(question="earlier", intent="compare", pollutants=["pm10"], metric="period_average", period=previous)
    text = "And the week before that?"
    frame, _ = resolve_interpretation(Interpretation(language="en", relation="follow_up",
        period={"kind": "previous_period"}, evidence={"period": "the week before that", "relation": "And"}),
        text, None, base)
    assert frame.period == expected
    assert Frame.from_text(text, None, base).period == expected  # the legacy parser agrees


@pytest.mark.parametrize(("original", "english"), [
    ("od 14. do 8. novembra", "from 8 to 14 November"),  # a reversed range must stay reversed
    ("14-8 Kasım", "8-14 November"),
    ("senzor 10 in senzor 10", "sensor 10"),  # repeated numbers must not collapse
])
def test_translation_cannot_reorder_ranges_or_drop_repeated_numbers(original, english):
    with pytest.raises(ValueError):
        validate_normalization(NormalizedMessage(language="sl", english_message=english), original)


@pytest.mark.parametrize(("original", "english"), [
    ("od 14. do 8. novembra", "from 14 to 8 November"),
    ("3 numaralı sensörde PM10 ortalaması", "PM10 average at sensor 3"),  # word order may change
    ("Primerjaj PM2.5 med 2026-11-14 in 2026-11-08", "Compare PM2.5 between 2026-11-14 and 2026-11-08"),
])
def test_faithful_translations_pass_the_number_check(original, english):
    validate_normalization(NormalizedMessage(language="sl", english_message=english), original)


@pytest.mark.parametrize("language", QUESTIONS)
def test_tool_gate_itself_cannot_be_bypassed_by_language_or_free_text(language):
    frame = Frame(question=QUESTIONS[language], language=language, intent="compare", ranks_sensors=True,
                  pollutants=["pm10"], free_text={"period": "unresolved", "metric": "unresolved"})
    repo = Mock()
    evidence = Evidence()
    tools = AirQualityTools(repo, Settings(data_mode="sample", llm_provider="test"), evidence, frame=frame)
    result = tools.compare_sensors("pm10", weeks_before_latest=0, rank_by="period_average")
    assert result["missing_information"] == ["period", "metric"]
    assert not tools.analysis_ran and not evidence.tool_calls
    repo.measurements.assert_not_called()


async def test_local_ollama_uses_native_json_schema_not_output_tool_calls():
    seen = []

    def serve(request):
        body = json.loads(request.content)
        seen.append(body)
        normalizing = "english_message" in body["response_format"]["json_schema"]["schema"]["properties"]
        content = {"language": "sl", "english_message": QUESTIONS["en"]} if normalizing else ambiguous("sl")
        return httpx.Response(200, json={"id": "test", "object": "chat.completion", "created": 0,
            "model": "llama3.1:8b", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(content)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        model = OllamaModel("llama3.1:8b", provider=OllamaProvider(base_url="http://ollama.test/v1", http_client=client))
        frame, _ = await interpret_request(QUESTIONS["sl"], None, model, {}, multilingual=True)
    assert frame.language == "sl" and frame.pollutants == ["pm10"]
    assert frame.missing() == ["period", "metric"]
    assert seen[0]["response_format"]["type"] == "json_schema"
    assert not seen[0].get("tools")


def test_greeting_gets_a_chat_reply_without_any_analysis(api, monkeypatch):
    c, outputs = api
    c.app.state.settings.enable_multilingual = False
    outputs["hi"] = {"language": "en", "relation": "chat"}
    outputs["who are you?"] = {"language": "en", "relation": "chat"}
    fetch = Mock(side_effect=AssertionError("Small talk must not read data"))
    monkeypatch.setattr(c.app.state.repo, "measurements", fetch)
    first = post(c, "hi")
    assert first["type"] == "answer" and first["evidence"] is None and first["meta"]["small_talk"]
    assert "chatbot" in first["answer"] and first["follow_ups"]
    second = post(c, "who are you?", first["session_id"])
    assert second["type"] == "answer"
    assert len(c.app.state.sessions[first["session_id"]].small_talk) == 2
    fetch.assert_not_called()


def test_chat_reply_cannot_state_a_measurement(api):
    c, outputs = api
    c.app.state.settings.enable_multilingual = False
    outputs["hi"] = {"language": "en", "relation": "chat"}
    outputs[CHAT_REPLY] = "Hi! PM10 was 42 µg/m³ today."
    body = post(c, "hi")
    assert body["type"] == "answer" and "42" not in body["answer"] and "clinamen" in body["answer"]


@pytest.mark.parametrize("message, output", [
    ("hi, which sensor had the highest PM10?", {"language": "en", "relation": "chat"}),
    ("hello PM10", {"language": "en", "relation": "chat", "pollutants": ["pm10"], "evidence": {"pollutant": "PM10"}}),
])
def test_chat_label_never_skips_a_data_request(api, message, output):
    c, outputs = api
    c.app.state.settings.enable_multilingual = False
    outputs[message] = output
    body = post(c, message)
    assert body["type"] == "clarification"


def test_small_talk_replaces_an_open_question(api):
    c, outputs = api
    c.app.state.settings.enable_multilingual = False
    outputs[QUESTIONS["en"]] = ambiguous("en")
    outputs["thanks"] = {"language": "en", "relation": "chat"}
    first = post(c, QUESTIONS["en"])
    assert post(c, "thanks", first["session_id"])["type"] == "answer"
    assert choose(c, first, "latest_week").status_code == 409


@pytest.mark.parametrize("reply, claims", [
    ("Ask me about PM10, PM2.5, NO2 or O3!", False),
    ("PM 2.5 and PM1 are both tracked.", False),
    ("It was 3 times higher yesterday.", True),
    ("NO2 reached 40.", True),
])
def test_chat_reply_number_check(reply, claims):
    from app.smalltalk import states_a_number
    assert states_a_number(reply) is claims


def test_health_lists_the_supported_languages(api):
    c, _ = api
    assert c.get("/api/health").json()["languages"] == ["en", "sl", "hu", "de", "it", "fr", "tr", "el", "ro"]
    c.app.state.settings.enable_multilingual = False
    assert c.get("/api/health").json()["languages"] == ["en"]


@pytest.mark.parametrize("language, text", [("tr", "merhaba, nasılsın?"), ("hu", "Szia!"), ("sl", "Živjo!")])
def test_small_talk_in_any_supported_language(api, monkeypatch, language, text):
    from app.smalltalk import SUGGESTIONS
    c, outputs = api
    outputs[text] = {"language": language, "relation": "chat"}
    seen = []
    model = c.app.state.model.function

    def spy(messages, info):
        if not info.function_tools and not info.output_tools:
            seen.append(str(messages[-1].parts[-1].content))
        return model(messages, info)
    c.app.state.model.function = spy
    body = post(c, text)
    assert body["type"] == "answer" and body["language"] == language
    assert [f["message"] for f in body["follow_ups"]] == SUGGESTIONS[language]
    from app.localization import LANGUAGE_NAMES
    assert f"Reply language: {LANGUAGE_NAMES[language]}" in seen[0]


def test_a_language_without_labels_is_refused_politely(api, monkeypatch):
    c, outputs = api
    outputs["¿Qué sensor tuvo el PM10 más alto?"] = {"language": "other"}
    fetch = Mock(side_effect=AssertionError("An unsupported language must not analyse data"))
    monkeypatch.setattr(c.app.state.repo, "measurements", fetch)
    r = c.post("/api/chat", json={"message": "¿Qué sensor tuvo el PM10 más alto?", "language": "tr"})
    assert r.status_code == 422 and "Türkçe" in r.json()["detail"]
    fetch.assert_not_called()


def test_progress_and_questions_follow_the_language(api):
    c, outputs = api
    outputs[QUESTIONS["hu"]] = ambiguous("hu")
    r = c.post("/api/chat/stream", json={"message": QUESTIONS["hu"], "language": "hu"})
    events = [json.loads(line) for line in r.text.splitlines()]
    labels = [e["label"] for e in events if e["type"] == "step"]
    assert "Az elérhető adatok ellenőrzése" in labels and "A kérdés értelmezése" in labels
    result = next(e["data"] for e in events if e["type"] == "result")
    assert result["language"] == "hu" and result["clarification"]["question"] == "Melyik időszakot vizsgáljam?"


def test_stale_reply_error_uses_the_page_language(api):
    c, _ = api
    r = c.post("/api/chat", json={"language": "sl", "reply": {"clarification_id": "gone", "option_id": "latest_week"}})
    assert r.status_code == 409 and "vprašanje" in r.json()["detail"]


def test_pollutant_options_and_periods_have_no_english_words_in_other_languages():
    from app.clarify import catalogue, pollutant_label
    frame = Frame(question="Hol volt a legrosszabb a levegő?", language="hu")
    assert pollutant_label("no2", "hu") == "NO₂ (nitrogén-dioxid)" and pollutant_label("no2") == "NO₂ (nitrogen dioxide)"
    assert [o.label for o in catalogue("pollutant", frame, None)][2] == "NO₂ (nitrogén-dioxid)"
    period = Period(start=date(2026, 11, 8), end=date(2026, 11, 14))
    frame.period, frame.intent = period, "single"
    assert " to " not in frame.settled_summary(None)["period"]


def test_translator_gets_the_sensor_places_to_undo_inflection(api):
    c, outputs = api
    text = "Mennyi volt a PM10 a rakičani szenzornál?"
    outputs[text] = ambiguous("hu")
    seen = []
    model = c.app.state.model.function

    def spy(messages, info):
        if any(t.name == "normalize_request" for t in info.output_tools):
            seen.append(json.loads(messages[-1].parts[-1].content))
        return model(messages, info)
    c.app.state.model.function = spy
    post(c, text)
    assert "Rakičan" in seen[0]["sensor_places"]
