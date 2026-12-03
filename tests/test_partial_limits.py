"""After a read that stopped early, no limit result may be stated as settled."""

import json

import pytest

from app.analysis import limit_verdicts
from app.answer_check import check_answer, settled_limit_claims
from app.config import Settings
from app.connector import ConnectorClient
from app.localization import LANGUAGES
from app.provenance import Evidence
from app.repository import AirQualityRepository
from app.sample_transport import SampleTransport
from app.tools import UNCERTAIN_LIMIT, AirQualityTools
from app.translate import SOURCE_NEGATION
from tests.test_answer_check import CALL, history

CUT = {"page_size": 119, "max_pages": 1}  # up to 120 rows a day: some days are cut, no sensor drops below 75%


def build_tools(tmp_path, paging):
    settings = Settings(data_mode="sample", cache_dir=tmp_path, llm_provider="test", **paging)
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample",
                             use_cache=False)
    evidence = Evidence()
    return AirQualityTools(AirQualityRepository(client, settings), settings, evidence), evidence


def run(tools, tool):
    if tool == "summarize_air_quality":
        return tools.summarize_air_quality("5401", "pm10", weeks_before_latest=1)
    return getattr(tools, tool)("pm10", weeks_before_latest=1)


ANALYSES = ("summarize_air_quality", "compare_sensors", "compare_districts")


@pytest.mark.parametrize("tool", ANALYSES)
def test_after_a_partial_read_the_model_gets_verdict_fields_and_no_flat_limit_sentence(tmp_path, tool):
    tools, evidence = build_tools(tmp_path, CUT)
    result = run(tools, tool)
    assert result["data_read_incomplete"]
    assert not any("daily average was above" in f for f in result["facts"])
    sent = json.dumps(result)
    for settled in ('"limit_checks"', '"days_above"', '"days_evaluated"', '"dates_above"'):
        assert settled not in sent
    assert '"certain": false' in sent and '"days_above_in_records_read"' in sent and '"certain": true' not in sent
    shown = [f for f in evidence.key_facts if "daily average was above" in f]
    assert shown and all(f.startswith(UNCERTAIN_LIMIT) for f in shown)  # the fallback answer says so too


@pytest.mark.parametrize("tool", ANALYSES)
def test_a_full_read_keeps_the_limit_facts_as_they_were(tmp_path, tool):
    tools, evidence = build_tools(tmp_path, {})
    result = run(tools, tool)
    assert any(f.startswith("EU daily limit") and "daily average was above" in f for f in result["facts"])
    assert "limit_verdicts" not in json.dumps(result)
    assert not any(f.startswith(UNCERTAIN_LIMIT) for f in evidence.key_facts)


def test_verdict_fields_cover_each_outcome():
    checks = [{"rule": "r", "in_force": "now", "limit": 50, "days_evaluated": 7, "days_above": 0, "dates_above": []},
              {"rule": "r", "in_force": "now", "limit": 50, "days_evaluated": 7, "days_above": 2, "dates_above": ["a"]},
              {"rule": "r", "in_force": "now", "limit": 200, "hours_evaluated": 0, "hours_above": 0}]
    out = limit_verdicts(checks)
    assert [v["verdict"] for v in out] == ["none_above_limit_in_records_read", "above_limit_in_records_read",
                                           "nothing_to_check_in_records_read"]
    assert all(v["certain"] is False and "days_above" not in v and "hours_above" not in v for v in out)


def test_the_uncertainty_mark_needs_no_negation_in_translation():
    assert not SOURCE_NEGATION.search(UNCERTAIN_LIMIT)


FLAT = {
    "en": "In this 7-day period, the daily average did not go above the current EU daily limit of 50 µg/m³.",
    "sl": "V teh 7 dneh dnevno povprečje na nobenem senzorju ni preseglo meje 50 µg/m³.",
    "hu": "Ebben a 7 napban a napi átlag egyszer sem haladta meg az 50 µg/m³ határértéket.",
    "de": "In diesen 7 Tagen lag der Tagesmittelwert an keinem Tag über dem EU-Tagesgrenzwert von 50 µg/m³.",
    "it": "In questi 7 giorni la media giornaliera non è mai stata sopra il limite UE di 50 µg/m³.",
    "fr": "Pendant ces 7 jours, la moyenne journalière n'a jamais dépassé la limite de 50 µg/m³.",
    "tr": "Bu 7 günde günlük ortalama 50 µg/m³ AB sınırını hiç aşmadı.",
    "el": "Σε αυτές τις 7 ημέρες ο ημερήσιος μέσος όρος δεν ξεπέρασε το όριο των 50 µg/m³.",
    "ro": "În aceste 7 zile media zilnică nu a depășit limita UE de 50 µg/m³.",
}
SCOPED = {
    "en": "In the records that were read, no daily average was above the 50 µg/m³ limit; this cannot be confirmed.",
    "sl": "V prebranih podatkih dnevno povprečje ni preseglo meje 50 µg/m³.",
    "hu": "A beolvasott adatokban a napi átlag nem haladta meg az 50 µg/m³ határértéket.",
    "de": "In den gelesenen Daten lag kein Tagesmittelwert über dem Grenzwert von 50 µg/m³.",
    "it": "Nei dati letti la media giornaliera non risulta sopra il limite di 50 µg/m³.",
    "fr": "Dans les données lues, aucune moyenne journalière n'a dépassé la limite de 50 µg/m³.",
    "tr": "Okunan kayıtlarda günlük ortalama 50 µg/m³ sınırını aşmadı.",
    "el": "Στα δεδομένα που διαβάστηκαν, ο ημερήσιος μέσος όρος δεν ξεπέρασε το όριο των 50 µg/m³.",
    "ro": "În datele citite, media zilnică nu a depășit limita de 50 µg/m³.",
}
VERDICTS = limit_verdicts([
    {"rule": "EU daily limit 50 µg/m³, in force now", "in_force": "now", "limit": 50, "days_evaluated": 7,
     "days_above": 0, "dates_above": []}])
PARTIAL = {"data_read_incomplete": True, "facts": ["WARNING: only 787 of 792 records could be read."],
           "summary": {"period_average": 27.4, "limit_verdicts": VERDICTS}}


def codes(answer, language, result=PARTIAL):
    q = "PM10?"
    return [p.code for p in check_answer(answer, q, history(q, result), CALL("pm10"), language=language,
                                         asked_pollutants={"pm10"})]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_flat_limit_result_is_sent_back_even_under_a_warning(language):
    warning = "787 / 792.\n\n"
    assert "settled_limit" in codes(warning + FLAT[language], language)
    assert "settled_limit" not in codes(warning + SCOPED[language], language)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_same_statement_is_fine_after_a_full_read(language):
    whole = {"facts": ["x"], "summary": {"period_average": 27.4, "limit_checks": [
        {"rule": "EU daily limit", "in_force": "now", "limit": 50, "days_evaluated": 7, "days_above": 0}]}}
    assert "settled_limit" not in codes(FLAT[language], language, whole)


@pytest.mark.parametrize("answer", [
    "There is no daily PM2.5 limit in force now.",
    "The daily limit of 45 µg/m³ applies only from 2030.",
    "PM10 was higher at sensor 5401 than at 5402: 27.4 µg/m³ on average.",
    "Was any day above the limit?",
])
def test_sentences_without_a_limit_result_are_left_alone(answer):
    assert settled_limit_claims(answer, {50.0, 45.0}, "en") == []


@pytest.mark.parametrize("answer", [
    "The current EU daily limit is 50 µg/m³. No day went above it.",
    "No day exceeded the limit.",
    "- Days above 50 µg/m³: 0 of 7",
    "The week was clean. Both sensors stayed below the EU limit.",
])
def test_flat_limit_results_in_other_shapes(answer):
    assert settled_limit_claims(answer, {50.0}, "en")


def test_an_exceedance_seen_in_a_partial_read_must_still_be_reported():
    above = limit_verdicts([{"rule": "EU daily limit", "in_force": "now", "limit": 50, "days_evaluated": 7,
                             "days_above": 3, "dates_above": []}])
    result = {**PARTIAL, "summary": {"period_average": 27.4, "limit_verdicts": above}}
    assert "exceedance" in codes("787 / 792. The air was fine.", "en", result)
    assert codes("787 / 792. In the records read, 3 days were above the limit.", "en", result) == []
