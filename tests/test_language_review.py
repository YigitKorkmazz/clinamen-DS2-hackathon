"""Regressions from the language review (answer checks, notes and small talk in every language)."""

import json

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart

from app.answer_check import check_answer, requested_pollutants, unsupported_cause_claims
from app.clarify import Period, period_problem
from app.evidence_text import CHECK_NOTES, LANGS, check_note
from app.interpretation import NormalizedMessage, validate_normalization
from app.localization import LANGUAGES, ReplyText, ui_text, period_note, reply_note
from app.smalltalk import is_small_talk
from app.translate import keeps_numbers
from tests.test_answer_check import CALL, SUMMARY, history
from tests.test_multilingual import QUESTIONS, ambiguous, api, choose, post  # noqa: F401 - api is a fixture

NOT_TRAFFIC = {"no_link_found"}
BLAMES = {
    "en": "The pollution was caused by traffic.",
    "sl": "Onesnaženje je povzročil promet.",
    "hu": "A szennyezést a forgalom okozta.",
    "de": "Der Verkehr ist die Ursache.",
    "it": "Il traffico è la causa.",
    "fr": "Le trafic est la cause.",
    "tr": "Kirliliğin nedeni trafik.",
    "el": "Η ρύπανση προκλήθηκε από την κυκλοφορία.",
    "ro": "Poluarea a fost provocată de trafic.",
}
DENIES = {
    "en": "Traffic is not the cause.",
    "sl": "Ne, promet ni vzrok.",
    "hu": "Nem a forgalom okozta.",
    "de": "Der Verkehr ist nicht die Ursache.",
    "it": "Il traffico non è la causa.",
    "fr": "Le trafic n’est pas la cause.",
    "tr": "Trafik bunun nedeni değil.",
    "el": "Η κυκλοφορία δεν είναι η αιτία.",
    "ro": "Traficul nu este cauza.",
}
INCOMPLETE = {
    "en": "The data is incomplete.", "sl": "Podatki so nepopolni.", "hu": "Az adatok hiányosak.",
    "de": "Die Daten sind unvollständig.", "it": "I dati sono incompleti.", "fr": "Les données sont incomplètes.",
    "tr": "Veriler eksik.", "el": "Τα δεδομένα είναι ελλιπή.", "ro": "Datele sunt incomplete.",
}
DAILY_25 = {
    "en": "The daily limit of 25 was not exceeded.", "sl": "Dnevna meja 25 ni bila presežena.",
    "hu": "A napi 25-ös határértéket nem lépte túl.", "de": "Der Tagesgrenzwert von 25 wurde nicht überschritten.",
    "it": "Il limite giornaliero di 25 non è stato superato.", "fr": "La limite journalière de 25 n'a pas été dépassée.",
    "tr": "Günlük 25 sınırı aşılmadı.", "el": "Το ημερήσιο όριο των 25 δεν ξεπεράστηκε.",
    "ro": "Limita zilnică de 25 nu a fost depășită.",
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_false_traffic_cause_is_caught_and_a_denial_passes(language):
    assert unsupported_cause_claims(BLAMES[language], NOT_TRAFFIC, language)
    assert unsupported_cause_claims(DENIES[language], NOT_TRAFFIC, language) == []


READ_IN_PART = {
    "en": "Only part of the data could be read.",
    "sl": "Prebrati je bilo mogoče le del podatkov.",
    "hu": "Az adatoknak csak egy részét sikerült beolvasni.",
    "de": "Es konnte nur ein Teil der Daten abgerufen werden.",
    "it": "È stato possibile leggere solo una parte dei dati.",
    "fr": "Seule une partie des données a pu être récupérée.",
    "tr": "Verilerin yalnızca bir kısmı okunabildi.",
    "el": "Μόνο μέρος των δεδομένων μπόρεσε να διαβαστεί.",
    "ro": "Doar o parte din date a putut fi citită.",
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_partial_read_may_be_admitted_in_any_language(language):
    result = {"data_read_incomplete": True, "facts": ["WARNING: only part was read."]}
    problems = check_answer(READ_IN_PART[language], "PM10?", history("PM10?", result), CALL("pm10"), language=language)
    assert not any(p.code == "partial_read" for p in problems)
    # "the data is incomplete" could as well be a sensor that sent little: it does not say the read stopped
    problems = check_answer(INCOMPLETE[language], "PM10?", history("PM10?", result), CALL("pm10"), language=language)
    assert any(p.code == "partial_read" for p in problems)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_2030_pm25_rule_applies_in_every_language(language):
    result = {"facts": ["EU daily limit 25 µg/m³ from 2030"]}
    problems = check_answer(DAILY_25[language], "PM2.5?", history("PM2.5?", result), CALL("pm25"), language=language)
    assert any(p.code == "pm25_2030" for p in problems)


@pytest.mark.parametrize("text", ["ultimi 2 o 3 giorni", "Povej mi o 3 senzorjih", "o 3 sensör", "there are no 2 alike"])
def test_ordinary_words_are_not_pollutants(text):
    assert requested_pollutants(text) == set()
    assert requested_pollutants("NO2, NO 2, no₂, O3 and O 3") == {"no2", "o3"}


def test_the_settled_pollutants_replace_a_rescan_of_the_question():
    q = "O 3 sensors: PM10?"
    answer = "The PM10 average is 27.4."
    assert check_answer(answer, q, history(q, SUMMARY), CALL("pm10"), asked_pollutants={"pm10"}) == []


def test_french_spaced_thousands_are_one_number():
    q = "PM10?"
    result = {"records": 1732}
    for answer in ("1 732 mesures.", "1\u202f732 mesures.", "1\u00a0732 mesures."):
        assert check_answer(answer, q, history(q, result), CALL("pm10"), language="fr") == []
    assert check_answer("9 999 mesures.", q, history(q, result), CALL("pm10"), language="fr")


@pytest.mark.parametrize("original, english", [
    ("PM2,5 v Rakičanu", "PM2.5 in Rakičan"),
    ("PM10 od 8.11. do 14.11.", "PM10 from 8 November to 14 November"),
    ("PM10 am 8.11.2026", "PM10 on 8 November 2026"),
    ("PM10 vom 8.–14.11.", "PM10 from 8–14 November"),
    ("PM10 8.11.", "PM10 8.11."),
])
def test_natural_translations_of_numbers_are_accepted(original, english):
    validate_normalization(NormalizedMessage(language="de", english_message=english), original)


@pytest.mark.parametrize("original, english", [
    ("PM10 od 8.11.", "PM10 from 9 November"), ("PM10 od 8.11.", "PM10 from 8 October"),
])
def test_changed_dates_are_still_refused(original, english):
    with pytest.raises(ValueError):
        validate_normalization(NormalizedMessage(language="sl", english_message=english), original)


@pytest.mark.parametrize("language", [code for code in LANGUAGES if code != "en"])
def test_notes_say_what_is_wrong_in_the_users_language(language):
    reversed_dates = period_problem(Period(start="2026-11-14", end="2026-11-08"), None)
    note = period_note(language, reversed_dates)
    assert note != str(reversed_dates) and "2026-11-08" in note and "62" not in note
    wrong = Exception(ReplyText("wrong_option", "That option does not belong to this question."))
    assert reply_note(language, wrong) == ui_text(language, "wrong_option") != str(wrong)
    assert "3" in Period(weeks_back=3).describe(None, language)
    assert "week" not in Period(weeks_back=3).describe(None, language)


def test_answer_check_notes_are_translated():
    assert all(set(notes) == set(LANGS) - {"en"} for notes in CHECK_NOTES.values())
    q = "PM10?"
    problem = check_answer("The value was 999.", q, history(q, SUMMARY), CALL("pm10"))[0]
    assert check_note("en", problem) == str(problem)
    assert check_note("sl", problem) == "Teh številk ni v podatkih: 999."


def test_translated_facts_must_keep_every_number():
    assert keeps_numbers(["Average 27.4 µg/m³ over 7 days."], ["Povprečje 27,4 µg/m³ v 7 dneh."])
    assert not keeps_numbers(["Average 27.4."], ["Povprečje 24,7."])
    assert not keeps_numbers(["Average 27.4.", "Peak 41."], ["Povprečje 27,4."])


@pytest.mark.parametrize("translated", [True, False])
def test_the_fallback_answer_shows_facts_in_the_users_language(api, translated):
    c, outputs = api
    outputs[QUESTIONS["sl"]] = ambiguous("sl")
    model = c.app.state.model.function

    def stubborn(messages, info):
        if any(t.name == "translate_lines" for t in info.output_tools):
            lines = json.loads(messages[0].parts[-1].content.split("\n", 1)[1])
            return ModelResponse(parts=[ToolCallPart("translate_lines",
                                 {"translated_lines": [f"SL ni {line}" if translated else "brez številk" for line in lines]})])
        reply = model(messages, info)
        if info.function_tools and isinstance(reply.parts[0], TextPart):
            return ModelResponse(parts=[TextPart("Povprečje je bilo 987654.")])  # never passes the checks
        return reply

    c.app.state.model.function = stubborn
    body = choose(c, choose(c, post(c, QUESTIONS["sl"]), "latest_week").json(), "highest_hourly").json()
    assert body["meta"]["fallback"] and body["answer"].startswith(ui_text("sl", "fallback_intro"))
    assert ("\n- SL ni " in body["answer"]) is translated
    assert body["evidence"]["key_facts"][0] in body["answer"]


@pytest.mark.parametrize("message", ["Thanks, you're the best! Where are you from?", "hi there"])
def test_small_talk_with_comparing_words_in_separate_sentences(message):
    assert is_small_talk(message)


@pytest.mark.parametrize("message", ["Where is the dirtiest air?", "Is it polluted?"])
def test_pollution_questions_are_never_small_talk(message):
    assert not is_small_talk(message)


def test_a_lone_question_mark_gets_help(api):
    c, outputs = api
    body = c.post("/api/chat", json={"message": "?", "language": "sl"}).json()
    assert body["type"] == "answer" and body["language"] == "sl" and body["evidence"] is None


def test_a_short_english_reply_keeps_the_conversation_language(api):
    c, outputs = api
    outputs[QUESTIONS["tr"]] = ambiguous("tr")
    outputs["last week"] = {"language": "en", "relation": "reply", "period": {"kind": "latest_week"},
                            "evidence": {"period": "last week"}}
    first = post(c, QUESTIONS["tr"])
    second = choose(c, first, "other", text="last week").json()
    assert second["language"] == "tr" and second["clarification"]["language"] == "tr"


def test_progress_steps_end_in_the_conversation_language(api):
    c, outputs = api
    outputs[QUESTIONS["hu"]] = ambiguous("hu")
    r = c.post("/api/chat/stream", json={"message": QUESTIONS["hu"], "language": "en"})
    events = [json.loads(line) for line in r.text.splitlines()]
    shown = {e["id"]: e["label"] for e in events if e["type"] == "step"}
    assert shown["scope"] == "Az elérhető adatok ellenőrzése" and shown["understanding"] == "A kérdés értelmezése"


def test_stream_errors_are_english_in_english_only_mode(api, monkeypatch):
    from app import main
    c, _ = api
    c.app.state.settings.enable_multilingual = False

    async def broken(*args, **kwargs):
        raise RuntimeError("boom")
    monkeypatch.setattr(main, "_chat", broken)
    r = c.post("/api/chat/stream", json={"message": "PM10?", "language": "sl"})
    assert json.loads(r.text.splitlines()[-1])["detail"] == ui_text("en", "failed")


@pytest.mark.parametrize("answer", ["Od 8.11.2026 do 14. 11. 2026.", "Od 8. 11. do 14.11.", "Am 08.11.2026."])
def test_dates_written_the_local_way_are_dates(answer):
    q = "PM10 from 2026-11-08 to 2026-11-14"
    calls = [{"tool": "summarize_air_quality", "args": {"pollutant": "pm10", "start_date": "2026-11-08", "end_date": "2026-11-14"}}]
    assert check_answer(answer, q, history(q, SUMMARY), calls, language="sl") == []
    assert check_answer("Od 3.9.2026.", q, history(q, SUMMARY), calls, language="sl")
