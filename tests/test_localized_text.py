"""Text written by code (warnings, chart labels, follow-ups) follows frame.language."""

import json
import re
from datetime import date

import pytest

from app import evidence_text
from app.clarify import DataScope, Frame, Period
from app.config import Settings
from app.connector import ConnectorClient
from app.evidence_text import FOLLOW_UPS, LANGS, LIMIT_LABELS, POLLUTANT_NAMES, WARNINGS
from app.followups import follow_ups
from app.provenance import Evidence
from app.repository import AirQualityRepository, Sensor
from app.sample_transport import SampleTransport
from app.tools import AirQualityTools

NON_EN = [lang for lang in LANGS if lang != "en"]


def make_frame(language: str, **fields) -> Frame:
    frame = Frame(question=fields.pop("question", "q"), **fields)
    frame.language = language  # assigned after validation: works while "hu" is being added to Language
    return frame


def scope():
    return DataScope([Sensor("5401", "Centre", None, None, None, ["pm10", "pm25", "o3"]),
                      Sensor("5402", "East", None, None, None, ["pm10", "pm25", "o3"]),
                      Sensor("5403", "North", None, None, None, ["pm10", "pm25", "o3"])],
                     date(2026, 11, 1), date(2026, 11, 21), (date(2026, 11, 15), date(2026, 11, 21)))


def evidence():
    return Evidence(periods=[{"start": "2026-11-15 00:00 UTC", "end": "2026-11-21 23:59 UTC"}])


# ---- tables -------------------------------------------------------------------------

@pytest.mark.parametrize("language", LANGS)
def test_every_language_has_every_key(language):
    assert set(WARNINGS[language]) == set(WARNINGS["en"])
    assert set(FOLLOW_UPS[language]) == set(FOLLOW_UPS["en"])
    for key, value in FOLLOW_UPS[language].items():
        if isinstance(value, dict):
            assert {"one", "many"} <= set(value), key
    for translations in LIMIT_LABELS.values():
        assert language == "en" or language in translations
    for names in POLLUTANT_NAMES.values():
        assert language == "en" or language in names


@pytest.mark.parametrize("language", LANGS)
def test_placeholders_match_english(language):
    def fields(text):
        return set(re.findall(r"{(\w+)}", text))

    for key, value in WARNINGS[language].items():
        assert fields(value) == fields(WARNINGS["en"][key]), key
    for key, value in FOLLOW_UPS[language].items():
        english = FOLLOW_UPS["en"][key]
        if isinstance(value, dict):
            for form, text in value.items():
                assert fields(text) == fields(english["many"]), (key, form)
        else:
            assert fields(value) == fields(english), key


def test_every_configured_limit_label_is_translated():
    limits = json.loads((Settings().knowledge_dir / "air_quality_limits.json").read_text())
    labels = {c["label"] for p in limits["pollutants"].values() for c in p.get("checks", [])}
    assert labels <= set(LIMIT_LABELS)
    for label, translations in LIMIT_LABELS.items():
        numbers = re.findall(r"\d+", label)
        for language in NON_EN:
            assert re.findall(r"\d+", translations[language]) == numbers, (label, language)


def test_unknown_language_and_unknown_label_fall_back():
    assert evidence_text.lang_of(None) == "en" and evidence_text.lang_of("xx") == "en"
    assert evidence_text.limit_label("sl", "Some new label") == "Some new label"
    assert evidence_text.text("xx", "chart_daily", name="PM10") == "PM10 - daily averages"


# ---- follow-ups ---------------------------------------------------------------------

@pytest.mark.parametrize("language", ["tr", "sl", "hu"])
def test_localized_follow_ups_keep_codes_dates_and_ids(language):
    frame = make_frame(language, intent="compare", pollutants=["pm25"], sensors=["5401", "5402"],
                       period=Period(weeks_back=0), metric="highest_hourly")
    english = follow_ups(make_frame("en", intent="compare", pollutants=["pm25"], sensors=["5401", "5402"],
                                    period=Period(weeks_back=0), metric="highest_hourly"), scope(), evidence())
    choices = follow_ups(frame, scope(), evidence())
    assert len(choices) == len(english) == 2
    previous, other = choices
    assert "2026-11-08" in previous["message"] and "2026-11-14" in previous["message"]
    assert "2026-11-15" in other["message"] and "2026-11-21" in other["message"]
    for choice, original in zip(choices, english):
        assert "PM2.5" in choice["message"] and "5401, 5402" in choice["message"]
        assert choice["label"] != original["label"] and choice["message"] != original["message"]
        assert choice["message"][0].isupper() or choice["message"][0].isdigit()
    # the measure stays explicit: single highest hourly first, then averages
    peak, average = FOLLOW_UPS[language]["measure_peak"], FOLLOW_UPS[language]["measure_average"]
    assert peak.format(pollutant="PM2.5") in previous["message"]
    assert average.format(pollutant="PM2.5") in other["message"]


@pytest.mark.parametrize("language", NON_EN)
def test_inventory_and_single_sensor_follow_ups_are_localized(language):
    inventory = follow_ups(make_frame(language, intent="inventory"), scope(), Evidence())
    assert len(inventory) == 1 and "PM10" in inventory[0]["label"] and "PM10" in inventory[0]["message"]
    message = inventory[0]["message"].lower()  # a phrase may open the sentence
    assert evidence_text.phrase(language, "sensors_all").lower() in message
    assert evidence_text.phrase(language, "period_latest").lower() in message

    for pollutant, code in (("pm10", "PM10"), ("pm25", "PM2.5"), ("o3", "O3")):
        frame = make_frame(language, intent="single", sensors=["5403"], pollutants=[pollutant],
                           period=Period(start=date(2026, 11, 15), end=date(2026, 11, 21)))
        choices = follow_ups(frame, scope(), evidence())
        labels = [c["label"] for c in choices]
        assert labels == [FOLLOW_UPS[language][k] for k in ("label_previous", "label_all_averages", f"label_check_{pollutant}")]
        summary, everyone, check = (c["message"] for c in choices)
        assert code in summary and "5403" in summary and "2026-11-08" in summary
        assert evidence_text.phrase(language, "sensors_all").lower() in everyone.lower()
        assert code in check and "5403" in check and "2026-11-15" in check and "2026-11-21" in check
        if pollutant == "pm25":
            assert "2030" in check


def test_slovenian_uses_dual_and_plural_sensor_forms():
    def compare(ids):
        frame = make_frame("sl", intent="compare", pollutants=["pm10"], sensors=ids, period=Period(weeks_back=0),
                           metric="period_average")
        return follow_ups(frame, scope(), evidence())[1]["message"]

    assert "za senzorja 5401, 5402 " in compare(["5401", "5402"])
    assert "za senzorje 5401, 5402, 5403 " in compare(["5401", "5402", "5403"])


def test_english_follow_ups_are_unchanged():
    frame = make_frame("en", intent="compare", pollutants=["pm10"], sensors=["5401", "5402"],
                       period=Period(weeks_back=0), metric="highest_hourly")
    assert follow_ups(frame, scope(), evidence()) == [
        {"label": "Look at the previous period",
         "message": "Compare PM10 single highest hourly readings across sensors 5401, 5402 from 2026-11-08 to 2026-11-14."},
        {"label": "Compare period averages",
         "message": "Compare PM10 averages across sensors 5401, 5402 from 2026-11-15 to 2026-11-21."},
    ]
    single = make_frame("en", intent="single", sensors=["5401"], pollutants=["o3"], period=Period(weeks_back=0))
    assert follow_ups(single, scope(), evidence()) == [
        {"label": "Look at the previous period",
         "message": "Summarize O3 for sensors 5401 from 2026-11-08 to 2026-11-14."},
        {"label": "Compare all sensor averages",
         "message": "Compare O3 averages across all sensors from 2026-11-15 to 2026-11-21."},
        {"label": "Check the 8-hour target",
         "message": "On how many days was the O3 EU daily maximum 8-hour target value exceeded at sensor 5401 "
                    "from 2026-11-15 to 2026-11-21?"},
    ]
    inventory = follow_ups(make_frame("en", intent="inventory"), scope(), Evidence())
    assert inventory == [{"label": "Compare PM10 averages · latest week",
                          "message": "Compare PM10 averages across all sensors in the most recent week with data."}]


# ---- warnings and charts ------------------------------------------------------------

@pytest.fixture
def sample_settings(tmp_path):
    return Settings(data_mode="sample", cache_dir=tmp_path / "cache", llm_provider="test")


def run_tools(settings, language, call):
    client = ConnectorClient(settings, transport=SampleTransport(settings.sample_dir), origin_label="sample", use_cache=False)
    evidence = Evidence()
    frame = make_frame(language, intent="compare", pollutants=["pm10"], period=Period(
        start=date(2026, 11, 14), end=date(2026, 11, 18)), metric="period_average")
    tools = AirQualityTools(AirQualityRepository(client, settings), settings, evidence, frame=frame)
    result = call(tools)
    return result, evidence


@pytest.mark.parametrize("language", ["sl", "hu", "tr", "de"])
def test_warnings_and_chart_labels_follow_the_frame_language(sample_settings, language):
    result, ev = run_tools(sample_settings, language, lambda t: t.compare_sensors("pm10"))
    _, english = run_tools(sample_settings, "en", lambda t: t.compare_sensors("pm10"))
    assert not result["comparison_is_complete"]
    assert english.warnings and len(ev.warnings) == len(english.warnings)
    assert all(w not in english.warnings for w in ev.warnings)
    assert any("Bakovci" in w for w in ev.warnings)  # sensor names are kept
    incomplete = WARNINGS[language]["incomplete_comparison"].split("{")[0]
    assert any(w.startswith(incomplete) for w in ev.warnings)
    # facts for the model and the answer check stay English
    assert ev.key_facts == english.key_facts

    chart, en_chart = ev.charts[-1], english.charts[-1]
    assert chart.title == WARNINGS[language]["chart_daily"].format(name="PM10")
    assert en_chart.title == "PM10 - daily averages"
    assert chart.limit_label == LIMIT_LABELS[en_chart.limit_label][language]
    assert chart.limit_value == en_chart.limit_value == 50
    assert [s.name for s in chart.series] == [s.name for s in en_chart.series]


def test_hourly_chart_title_and_pollutant_name_are_localized(sample_settings):
    def summarize(t):
        t.frame.intent, t.frame.sensors, t.frame.pollutants = "single", ["5401"], ["no2"]
        t.frame.period = Period(start=date(2026, 11, 20), end=date(2026, 11, 21))
        return t.summarize_air_quality("5401", "no2")

    _, ev = run_tools(sample_settings, "sl", summarize)
    _, english = run_tools(sample_settings, "en", summarize)
    assert ev.charts[-1].title == "NO2 (dušikov dioksid) – urne vrednosti"
    assert english.charts[-1].title == "NO2 (nitrogen dioxide) - hourly values"
    assert ev.charts[-1].limit_label.startswith("Urna mejna vrednost EU 200 µg/m³")
    assert english.charts[-1].limit_label == "EU hourly limit 200 µg/m³, in force now (at most 18 hours a year)"


def test_warning_texts_keep_numbers_and_names_exactly():
    for language in LANGS:
        low = evidence_text.text(language, "low_completeness", sensor="Rakičan šola", pct=62.5)
        assert "Rakičan šola" in low and "62.5" in low
        top = evidence_text.text(language, "chart_top", shown=8, total=9)
        assert "8" in top and "9" in top
        part = evidence_text.text(language, "partial_read", dataset="air-measurements", records=5000, total=12000)
        assert "'air-measurements'" in part and "5000" in part and "12000" in part
        error = evidence_text.text(language, "not_retrieved", error="HTTP 503")
        assert error.endswith("HTTP 503")
    assert evidence_text.text("en", "partial_read_unknown", dataset="d", records=3) == \
        "Only part of 'd' was read (3 of unknown records); results may be incomplete."
