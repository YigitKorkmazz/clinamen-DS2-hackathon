"""Regressions from the second review of the language work: dated and multi-sentence answers in every language."""

import json

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.answer_check import asks_sensor_comparison, asks_sensor_ranking, check_answer, unsupported_cause_claims
from app.config import Settings
from app.connector import ConnectorClient
from app.interpretation import NormalizedMessage, validate_normalization
from app.localization import LANGUAGES
from app.provenance import Evidence
from app.repository import AirQualityRepository
from app.sample_transport import SampleTransport
from app.smalltalk import is_small_talk
from app.tools import AirQualityTools
from app.translate import lost_negations, renamed, translate_lines
from tests.test_answer_check import CALL, history
from tests.test_language_review import DAILY_25, INCOMPLETE
from tests.test_multilingual import QUESTIONS, ambiguous, api, choose, post  # noqa: F401 - api is a fixture

NOT_TRAFFIC = {"no_link_found"}
DATES = [f"2026-11-{day:02d}" for day in range(8, 26)]
RESULT = {"facts": ["PM10 average 27.4 µg/m³, highest at 08:00 on " + ", ".join(DATES)]}


def codes(answer, language, result=RESULT, calls=None, pollutant="pm10"):
    q = "PM10?"
    problems = check_answer(answer, q, history(q, result), calls or CALL(pollutant), language=language,
                            asked_pollutants={pollutant})
    return [p.code for p in problems]


# ---- 1. a partial read next to a complete ranking ---------------------------------------------

PARTIAL = {"comparison_is_complete": True, "data_read_incomplete": True,
           "facts": ["WARNING: only part of the data was read.", "PM10, " + ", ".join(DATES)]}
DATED_PARTIAL = {
    "en": "Only part of the data was read. The results from 8 November to 14 November may be incomplete.",
    "sl": "Prebran je bil le del podatkov. Rezultati od 8. 11. do 14. 11. so morda nepopolni.",
    "hu": "Az adatoknak csak egy részét olvastuk be. A 2026. november 8-14. közötti eredmények hiányosak lehetnek.",
    "de": "Nur ein Teil der Daten wurde gelesen. Die Ergebnisse vom 8. bis 14. November sind eventuell unvollständig.",
    "it": "È stata letta solo una parte dei dati. I risultati dall'8 al 14 novembre possono essere incompleti.",
    "fr": "Seule une partie des données a été lue. Les résultats du 8 au 14 novembre sont peut-être incomplets.",
    "tr": "Verilerin yalnızca bir kısmı okundu. 8-14 Kasım sonuçları eksik olabilir.",
    "el": "Διαβάστηκε μόνο μέρος των δεδομένων. Τα αποτελέσματα από 8 έως 14 Νοεμβρίου ίσως είναι ελλιπή.",
    "ro": "S-a citit doar o parte din date. Rezultatele din 8 până la 14 noiembrie pot fi incomplete.",
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_partial_read_may_be_called_incomplete_even_when_the_ranking_is_complete(language):
    found = codes(DATED_PARTIAL[language], language, PARTIAL)
    assert "complete" not in found and "partial_read" not in found


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_fully_read_complete_ranking_still_may_not_be_called_incomplete(language):
    whole = {"comparison_is_complete": True, "facts": RESULT["facts"]}
    claim = "Karşılaştırma tam değil." if language == "tr" else INCOMPLETE[language]  # "eksik" alone is weaker
    assert "complete" in codes(claim, language, whole)


@pytest.mark.parametrize("paging, complete", [({"page_size": 119, "max_pages": 1}, False), ({}, True)])
@pytest.mark.parametrize("tool, flag", [("compare_sensors", "comparison_is_complete"),
                                        ("compare_districts", "district_comparison_complete")])
def test_the_tools_claim_no_complete_comparison_after_a_partial_read(tmp_path, tool, flag, paging, complete):
    # up to 120 rows a day for five sensors: one page of 119 cuts some days but leaves every sensor above 75% of hours
    settings = Settings(data_mode="sample", cache_dir=tmp_path, llm_provider="test", **paging)
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample",
                             use_cache=False)
    tools = AirQualityTools(AirQualityRepository(client, settings), settings, Evidence())
    result = getattr(tools, tool)("pm10", weeks_before_latest=1)  # the week every sensor covers
    said = any(f.startswith("The comparison is complete") for f in result["facts"])
    assert result.get("data_read_incomplete", False) is not complete
    if complete:
        assert said and result[flag] is True
    else:
        assert not said and result.get(flag) is not True


# ---- 2. dates do not split a sentence, and real sentence ends still do --------------------------

DATED = {  # (a dated denial, a dated false claim, a denial ending in a number followed by a claim)
    "en": ("Traffic did not cause the high value on 14 November.",
           "On 14 November the high value was caused by traffic.",
           "The value was not above 41. Traffic caused it."),
    "sl": ("Zaradi prometa 14. 11. vrednosti niso bile višje.",
           "Dne 14. 11. je visoke vrednosti povzročil promet.",
           "Vrednost ni presegla 41. Vzrok je promet."),
    "hu": ("A forgalom miatt 2026. november 14-én nem emelkedett az érték.",
           "2026. november 14-én a forgalom okozta a magas értéket.",
           "Az érték nem haladta meg a 41. A forgalom okozta."),
    "de": ("Der Verkehr erklärt den hohen Wert am 14. November nicht.",
           "Am 14. November war der Verkehr die Ursache.",
           "Der Wert lag nicht über 41. Der Verkehr ist die Ursache."),
    "it": ("Il 14.11. il traffico non è stato la causa.",
           "Il 14.11. il traffico è stato la causa.",
           "Il valore non superava 41. Il traffico è la causa."),
    "fr": ("Le 14.11. le trafic n'a pas été la cause.",
           "Le 14.11. le trafic a été la cause.",
           "La valeur n'a pas dépassé 41. Le trafic est la cause."),
    "tr": ("14. 11. tarihinde yüksek değerin nedeni trafik değil.",
           "14. 11. tarihinde yüksek değerin nedeni trafikti.",
           "Değer yüksek değil, en fazla 41. Nedeni trafik."),
    "el": ("Στις 14.11. η κυκλοφορία δεν ήταν η αιτία.",
           "Στις 14.11. η αιτία ήταν η κυκλοφορία.",
           "Η τιμή δεν ξεπέρασε το 41. Η αιτία είναι η κυκλοφορία."),
    "ro": ("Pe 14. 11. traficul nu a fost cauza.",
           "Pe 14. 11. cauza a fost traficul.",
           "Valoarea nu a depășit 41. Cauza este traficul."),
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_dated_and_multi_sentence_traffic_answers(language):
    denial, claim, number_then_claim = DATED[language]
    assert unsupported_cause_claims(denial, NOT_TRAFFIC, language) == []
    assert unsupported_cause_claims(claim, NOT_TRAFFIC, language) == [claim]
    assert unsupported_cause_claims(f"{denial} {claim}", NOT_TRAFFIC, language) == [claim]
    assert unsupported_cause_claims(f"- {denial}\n- {claim}", NOT_TRAFFIC, language) == [f"- {claim}"]
    assert unsupported_cause_claims(number_then_claim, NOT_TRAFFIC, language)


@pytest.mark.parametrize("language, answer", [
    ("de", "Der Verkehr erklärt den Wert vom 14. Nov. nicht."),
    ("de", "Der Verkehr erklärt den Wert am **14.** November nicht."),
    ("hu", "A forgalom miatt 2026. 11. 14-én nem emelkedett az érték."),
])
def test_more_date_shapes_stay_in_one_sentence(language, answer):
    assert unsupported_cause_claims(answer, NOT_TRAFFIC, language) == []


# ---- 3. words that only look like traffic, a cause or a negation --------------------------------

@pytest.mark.parametrize("language, answer", [
    ("hu", "A forgalom fokozatosan csökkent. A magas napokon fokozott forgalmat sem mértek."),
    ("hu", "A forgalom fokozatosan csökkent a héten."),
    ("fr", "La pollution du 14 novembre est due à une faible circulation de l'air."),
    ("el", "Στις 14.11. η ρύπανση οφείλεται στην κακή κυκλοφορία του αέρα."),
    ("de", "Der Verkehr war am 14. November normal. Er erklärt die Werte kaum."),
    ("de", "Der Verkehr war am 14. November normal und erklärt die Werte kaum."),
    ("de", "Der Verkehr war normal; aus diesem Grund lohnt ein Blick auf andere Tage."),
    ("sl", "Krivulja prometa 14. 11. je bila podobna kot običajno."),
    ("it", "Né il traffico né altro risulta la causa."),
])
def test_correct_sentences_are_not_traffic_claims(language, answer):
    assert unsupported_cause_claims(answer, NOT_TRAFFIC, language) == []


@pytest.mark.parametrize("language, answer", [
    ("ro", "Pe 14. 11. valorile ridicate se datorează traficului."),
    ("ro", "Valorile sunt datorate traficului."),
    ("ro", "Poluarea din afară este cauzată de trafic."),
    ("ro", "Zilele puternic poluate au fost cauzate de trafic."),
    ("it", "Il 14.11. il traffico ne è la causa."),
    ("de", "Am 14. November war es hoch. Der Grund ist der Verkehr."),
    ("de", "Der Hauptgrund ist der Verkehr."),
    ("hu", "2026. november 14-én a forgalom volt a fő ok."),
    ("hu", "A szennyezést a forgalom is okozhatta."),
])
def test_missed_traffic_claims_are_caught(language, answer):
    assert unsupported_cause_claims(answer, NOT_TRAFFIC, language)


# ---- 4. only real admissions count after a partial read ------------------------------------------

READ_PARTLY = {"data_read_incomplete": True, "facts": ["WARNING: only part was read.", ", ".join(DATES)]}


@pytest.mark.parametrize("language, answer", [
    ("de", "Am 14. November war es ruhig. Ich empfehle, heute drinnen zu bleiben."),
    ("hu", "2026. november 14-én a forgalom kevesebb volt. Kevésbé volt szennyezett."),
    ("ro", "Pe 14. 11. graficul are formă de elipsă."),
    ("el", "Στις 14.11. ξεκίνησε ένας τριήμερος περίοδος."),
    # few or missing readings are what a sensor sent, not what the read got
    ("de", "Am 14. November fehlen Werte."),
    ("de", "Ein paar Werte fehlen. Der 14. November ist betroffen."),
    ("hu", "2026. november 14-én kevés adat áll rendelkezésre."),
    ("hu", "Az órák kevesebb mint 75%-ában van mérés."),
    ("ro", "Pe 14. 11. lipsesc câteva măsurători."),
    ("el", "Στις 14.11. λείπουν τιμές."),
    ("el", "Υπάρχει έλλειψη μετρήσεων στις 14.11."),
    ("it", "Il 14.11. le letture sono parziali."),
])
def test_unrelated_words_do_not_admit_a_partial_read(language, answer):
    assert "partial_read" in codes(answer, language, READ_PARTLY)


@pytest.mark.parametrize("language, answer", [
    ("de", "Am 14. November konnte nur ein Teil der Werte gelesen werden."),
    ("de", "Ein paar Werte fehlen. Für den 14. November wurden die Daten nur teilweise abgerufen."),
    ("hu", "2026. november 14-én az adatoknak csak egy részét sikerült beolvasni."),
    ("hu", "Az adatokat csak részben sikerült letölteni."),
    ("ro", "Pe 14. 11. doar o parte din date a putut fi citită."),
    ("el", "Στις 14.11. διαβάστηκε μόνο μέρος των δεδομένων."),
    ("el", "Διαβάστηκε μόνο μέρος των δεδομένων."),
])
def test_real_admissions_of_a_partial_read_pass(language, answer):
    assert "partial_read" not in codes(answer, language, READ_PARTLY)


# ---- 5. and 7. "8.11." is a date only where it reads as one ---------------------------------------

@pytest.mark.parametrize("language, answer", [
    (None, "The PM10 average was 8.11."),
    ("en", "The PM10 average was 8.11."),
    ("en", "Good air. The PM10 average on 14 November was 8.11."),
    ("sl", "Povprečje PM10 je bilo 8.11. Zrak je bil dober."),
    ("hu", "A PM10 átlaga 11.8. volt. Ez jó."),
    ("de", "Der PM10-Mittelwert war 8.11. Das ist gut."),
    ("it", "La media del PM10 era 8.11."),
    ("fr", "La moyenne de PM10 était de 8.11."),
    ("tr", "PM10 ortalaması 8.11. Bu iyi."),
    ("el", "Ο μέσος όρος PM10 ήταν 8.11."),
    ("ro", "O medie PM10 de 8.11. Este bine."),
    ("ro", "Media PM10 a fost 08.11 în total."),
])
def test_an_invented_decimal_is_not_hidden_as_a_date(language, answer):
    assert "numbers" in codes(answer, language)


@pytest.mark.parametrize("language, answer", [
    ("sl", "Od 8.11. do 14.11. Povprečje je bilo 27,4."),
    ("sl", "Visoki dnevi: 8.11., 9.11. in 10.11. Povprečje je bilo 27,4."),
    ("sl", "V soboto, 14.11., je bilo mirno. Najvišja vrednost je bila 9.11. ob 08:00."),
    ("de", "Am 8.11. war es ruhig. Vom 9.11. bis 14.11. lag der Mittelwert bei 27,4."),
    ("de", "Rakičan (8.11.) lag bei 27,4."),
    ("it", "Il 8.11. e il 9.11. la media era 27,4."),
    ("fr", "Le 8.11. et le 9.11. la moyenne était de 27,4."),
    ("tr", "8.11. - 14.11. arasında ortalama 27,4."),
    ("el", "Από 8.11. έως 14.11. ο μέσος όρος ήταν 27,4."),
    ("ro", "În perioada 08.11 - 14.11 media a fost 27,4."),
    ("ro", "Pe 09.11 și 10.11 media a fost 27,4."),
    ("ro", "De la 08.11 la 14.11. Media a fost 27,4."),
    ("hu", "11.8. és 11.14. között az átlag 27,4 volt."),
    ("hu", "2026.11.08. és 2026.11.14. között az átlag 27,4 volt."),
    ("hu", "Az időszak: 2026. 11. 08-14. Az átlag 27,4."),
    ("sl", "| 8.11. | 27,4 |"),
])
def test_local_dates_in_answers_are_read_as_dates(language, answer):
    assert codes(answer, language) == []


@pytest.mark.parametrize("language, answer", [
    ("sl", "Od 3.9. do 14.11."), ("ro", "În perioada 03.09 - 14.11."), ("hu", "2026.09.03. és 2026.11.14. között."),
])
def test_a_local_date_outside_the_data_is_still_refused(language, answer):
    assert codes(answer, language)


# ---- 7. the 25th of a month is not the 25 µg/m³ limit ----------------------------------------------

DAILY_TO_THE_25TH = {
    "en": "Daily averages from 19 to 25 November were low.",
    "sl": "Dnevna povprečja od 19. do 25. novembra so bila nizka.",
    "hu": "A napi átlagok november 19. és november 25. között alacsonyak voltak.",
    "de": "Die Tagesmittel vom 19. bis 25. November waren niedrig.",
    "it": "Le medie giornaliere dal 19 al 25 novembre erano basse.",
    "fr": "Les moyennes journalières du 19 au 25 novembre étaient basses.",
    "tr": "19-25 Kasım günlük ortalamaları düşüktü.",
    "el": "Οι ημερήσιοι μέσοι όροι από 19 έως 25 Νοεμβρίου ήταν χαμηλοί.",
    "ro": "Mediile zilnice din 19 până la 25 noiembrie au fost mici.",
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_date_on_the_25th_does_not_demand_the_2030_note(language):
    result = {"facts": ["PM2.5 daily averages " + ", ".join(DATES)]}
    dated = DAILY_TO_THE_25TH[language]
    assert "pm25_2030" not in codes(dated, language, result, pollutant="pm25")
    # ...but the limit itself, in a later sentence, still does
    assert "pm25_2030" in codes(f"{dated} {DAILY_25[language]}", language, result, pollutant="pm25")


@pytest.mark.parametrize("answer", [
    "The daily limit may be 25 µg/m³.", "In November 25 µg/m³ is the daily limit.", "A daily limit of 25 may apply.",
])
def test_the_limit_next_to_month_like_words_still_counts(answer):
    result = {"facts": ["PM2.5 daily"]}
    assert "pm25_2030" in codes(answer, "en", result, pollutant="pm25")


# ---- 6. a translation may not move a day to another month ------------------------------------------

@pytest.mark.parametrize("original, english", [
    ("PM10 od 8.11. do 14.10.", "PM10 from 8 October to 14 November"),
    ("PM10 od 8.11. do 14.10.", "PM10 from October 8 to November 14"),
    ("Ali lahko vidim PM10 za 8.5.", "May I see PM10 for 8"),
    ("PM10 8.11. in 9.12.", "PM10 on 8 December and 9 November"),
])
def test_swapped_or_dropped_months_are_refused(original, english):
    with pytest.raises(ValueError):
        validate_normalization(NormalizedMessage(language="sl", english_message=english), original)


@pytest.mark.parametrize("original, english", [
    ("PM10 od 8.11. do 14.10.", "PM10 from 8 November to 14 October"),
    ("PM10 od 8.11. do 14.11.", "PM10 from November 8 to November 14"),
    ("PM10 od 8.11. do 14.11.", "PM10 from November 8 to 14"),
    ("PM10 od 8. do 14. 11.", "PM10 from 8 to 14 November"),
    ("PM10 vom 8.11. bis 14.11.", "PM10 from the 8th to the 14th of November"),
    ("PM10 8.11. in 9.11.", "PM10 on 8 and 9 Nov."),
    ("PM10 za 8.5.", "PM10 for May 8"),
])
def test_correctly_spelled_out_dates_are_accepted(original, english):
    validate_normalization(NormalizedMessage(language="sl", english_message=english), original)


# ---- 8. "polluted" alone is not a superlative -------------------------------------------------------

@pytest.mark.parametrize("question", ["Is the air polluted around the sensors?", "Show where sensors are in polluted areas."])
def test_polluted_alone_asks_for_no_ranking(question):
    assert not asks_sensor_comparison(question) and not asks_sensor_ranking(question)
    assert not is_small_talk(question)


@pytest.mark.parametrize("question", ["Where is the most polluted air?", "Which sensor is least polluted?",
                                      "Where is the dirtiest air?"])
def test_superlatives_still_rank_sensors(question):
    assert asks_sensor_ranking(question)


# ---- 10. translated facts keep names and negations ----------------------------------------------------

NAMES = ["Sample sensor 5 - Bakovci"]
ENGLISH = ["The comparison is NOT complete: Sample sensor 5 - Bakovci has readings for 71% of the hours."]
NEGATED = {
    "sl": "Primerjava NI popolna: Sample sensor 5 - Bakovci ima meritve za 71 % ur.",
    "hu": "Az összehasonlítás NEM teljes: Sample sensor 5 - Bakovci az órák 71%-ában mért.",
    "de": "Der Vergleich ist NICHT vollständig: Sample sensor 5 - Bakovci hat Werte für 71 % der Stunden.",
    "it": "Il confronto NON è completo: Sample sensor 5 - Bakovci ha misure per il 71% delle ore.",
    "fr": "La comparaison n'est PAS complète : Sample sensor 5 - Bakovci a des mesures pour 71 % des heures.",
    "tr": "Karşılaştırma tam DEĞİL: Sample sensor 5 - Bakovci saatlerin %71'inde ölçüm yaptı.",
    "el": "Η σύγκριση ΔΕΝ είναι πλήρης: Sample sensor 5 - Bakovci έχει τιμές για το 71% των ωρών.",
    "ro": "Comparația NU este completă: Sample sensor 5 - Bakovci are măsurători pentru 71% din ore.",
}
FLIPPED = {
    "sl": "Primerjava je popolna: Sample sensor 5 - Bakovci ima meritve za 71 % ur.",
    "hu": "Az összehasonlítás teljes: Sample sensor 5 - Bakovci az órák 71%-ában mért.",
    "de": "Der Vergleich ist vollständig: Sample sensor 5 - Bakovci hat Werte für 71 % der Stunden.",
    "it": "Il confronto è completo: Sample sensor 5 - Bakovci ha misure per il 71% delle ore.",
    "fr": "La comparaison est complète : Sample sensor 5 - Bakovci a des mesures pour 71 % des heures.",
    "tr": "Karşılaştırma tam: Sample sensor 5 - Bakovci saatlerin %71'inde ölçüm yaptı.",
    "el": "Η σύγκριση είναι πλήρης: Sample sensor 5 - Bakovci έχει τιμές για το 71% των ωρών.",
    "ro": "Comparația este completă: Sample sensor 5 - Bakovci are măsurători pentru 71% din ore.",
}


@pytest.mark.parametrize("language", [code for code in LANGUAGES if code != "en"])
def test_a_translation_that_drops_a_negation_is_noticed(language):
    assert lost_negations(ENGLISH, [NEGATED[language]], language) == []
    assert lost_negations(ENGLISH, [FLIPPED[language]], language) == ENGLISH


@pytest.mark.parametrize("first, accepted", [
    (NEGATED["sl"].replace("Sample sensor 5 - Bakovci", "Vzorčni senzor 5 - Bakovci"), NEGATED["sl"]),
    (FLIPPED["sl"], NEGATED["sl"]),
])
async def test_the_translator_is_asked_again_until_names_and_negations_hold(first, accepted):
    replies = [first, accepted]
    prompts = []

    def model(messages, info):
        prompts.append(messages[0].parts[-1].content)
        return ModelResponse(parts=[ToolCallPart("translate_lines", {"translated_lines": [replies.pop(0)]})])

    assert await translate_lines(ENGLISH, "sl", FunctionModel(model), {}, NAMES) == [accepted]
    assert "Sample sensor 5 - Bakovci" in prompts[0].split("\n")[0] and not replies


async def test_a_translator_that_keeps_renaming_leaves_the_english_line():
    wrong = NEGATED["sl"].replace("Sample sensor", "Vzorčni senzor")

    def model(messages, info):
        return ModelResponse(parts=[ToolCallPart("translate_lines", {"translated_lines": [wrong]})])

    assert renamed(ENGLISH, [wrong], NAMES) == NAMES
    assert await translate_lines(ENGLISH, "sl", FunctionModel(model), {}, NAMES) == ENGLISH


def test_the_fallback_answer_keeps_sensor_names(api):
    c, outputs = api
    outputs[QUESTIONS["sl"]] = ambiguous("sl")
    model = c.app.state.model.function

    def renaming(messages, info):
        if any(t.name == "translate_lines" for t in info.output_tools):
            lines = json.loads(messages[0].parts[-1].content.split("\n", 1)[1])
            return ModelResponse(parts=[ToolCallPart("translate_lines",
                                 {"translated_lines": [f"SL ni {line.replace('Sample sensor', 'Senzor')}" for line in lines]})])
        reply = model(messages, info)
        if info.function_tools and isinstance(reply.parts[0], TextPart):
            return ModelResponse(parts=[TextPart("Povprečje je bilo 987654.")])
        return reply

    c.app.state.model.function = renaming
    body = choose(c, choose(c, post(c, QUESTIONS["sl"]), "latest_week").json(), "highest_hourly").json()
    assert body["meta"]["fallback"] and "SL ni" not in body["answer"]
    assert body["evidence"]["key_facts"][0] in body["answer"]
