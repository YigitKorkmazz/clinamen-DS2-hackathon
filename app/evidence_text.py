"""User-visible text that code (not the model) writes: evidence warnings, chart
titles, limit labels and follow-up suggestions, in the user's language.

Only presentation text lives here. Facts, tool results for the model, sensor
names, pollutant codes, ids, dates and numbers are inserted unchanged. Unknown
languages and missing keys fall back to English; English output is exactly the
text the app wrote before localization.
"""

from typing import Any

LANGS = ("en", "sl", "hu", "de", "it", "fr", "tr")


def lang_of(value: Any) -> str:
    """A supported language code from a Frame, a code or None ("en" otherwise)."""
    code = getattr(value, "language", value)
    return code if isinstance(code, str) and code in LANGS else "en"


def cap(text: str) -> str:
    """Upper-case only the first character (messages may start with a period phrase)."""
    return text[:1].upper() + text[1:]


# ---- evidence warnings and chart titles ---------------------------------------

WARNINGS: dict[str, dict[str, str]] = {
    "en": {
        "no_readings": "{sensor} has no {pollutant} readings in this period.",
        "incomplete_comparison": "Comparison is not complete: some sensors have too few readings ({sensors}).",
        "chart_top": "The chart shows the top {shown} sensors by the selected measure; the ranking includes all {total} sensors.",
        "not_retrieved": "Data could not be retrieved: {error}",
        "partial_read": "Only part of '{dataset}' was read ({records} of {total} records); results may be incomplete.",
        "partial_read_unknown": "Only part of '{dataset}' was read ({records} of unknown records); results may be incomplete.",
        "low_completeness": "{sensor} has readings for only {pct}% of the hours in the period.",
        "chart_hourly": "{name} - hourly values",
        "chart_daily": "{name} - daily averages",
        "traffic_chart_top": "The charts show {shown} of the {total} sensors checked against traffic; the results include all of them.",
        "district_incomplete": "District comparison is not complete: {sensors}.",
        "chart_traffic_hourly": "Traffic - vehicles per hour",
        "chart_traffic_daily": "Traffic - vehicles per day",
        "unit_vehicles": "vehicles",
    },
    "sl": {
        "no_readings": "{sensor}: v tem obdobju ni meritev za {pollutant}.",
        "incomplete_comparison": "Primerjava ni popolna: nekateri senzorji imajo premalo meritev ({sensors}).",
        "chart_top": "Graf prikazuje prvih {shown} senzorjev po izbranem merilu; razvrstitev vključuje vseh {total} senzorjev.",
        "not_retrieved": "Podatkov ni bilo mogoče pridobiti: {error}",
        "partial_read": "Prebran je bil le del nabora podatkov '{dataset}' ({records} od {total} zapisov); rezultati so morda nepopolni.",
        "partial_read_unknown": "Prebran je bil le del nabora podatkov '{dataset}' ({records} zapisov, skupno število ni znano); rezultati so morda nepopolni.",
        "low_completeness": "{sensor}: meritve so na voljo le za {pct} % ur v obdobju.",
        "chart_hourly": "{name} – urne vrednosti",
        "chart_daily": "{name} – dnevna povprečja",
        "traffic_chart_top": "Grafi prikazujejo {shown} od {total} senzorjev, primerjanih s prometom; rezultati vključujejo vse.",
        "district_incomplete": "Primerjava četrti ni popolna: {sensors}.",
        "chart_traffic_hourly": "Promet – vozila na uro",
        "chart_traffic_daily": "Promet – vozila na dan",
        "unit_vehicles": "vozila",
    },
    "hu": {
        "no_readings": "{sensor}: ebben az időszakban nincsenek mérési adatok ({pollutant}).",
        "incomplete_comparison": "Az összehasonlítás nem teljes: néhány szenzornál túl kevés a mérés ({sensors}).",
        "chart_top": "A grafikon a kiválasztott mérőszám szerinti első {shown} szenzort mutatja; a rangsor az összes ({total}) szenzort tartalmazza.",
        "not_retrieved": "Az adatokat nem sikerült lekérni: {error}",
        "partial_read": "Csak részben sikerült beolvasni ezt az adatkészletet: '{dataset}' ({records} / {total} rekord); az eredmények hiányosak lehetnek.",
        "partial_read_unknown": "Csak részben sikerült beolvasni ezt az adatkészletet: '{dataset}' ({records} rekord, az összes rekord száma ismeretlen); az eredmények hiányosak lehetnek.",
        "low_completeness": "{sensor}: az időszak óráinak csak {pct}%-ában van mérési adat.",
        "chart_hourly": "{name} – órás értékek",
        "chart_daily": "{name} – napi átlagok",
        "traffic_chart_top": "A grafikonok a forgalommal összevetett {total} szenzor közül {shown} szenzort mutatnak; az eredmények mindegyiket tartalmazzák.",
        "district_incomplete": "A városrészek összehasonlítása nem teljes: {sensors}.",
        "chart_traffic_hourly": "Forgalom – járművek óránként",
        "chart_traffic_daily": "Forgalom – járművek naponta",
        "unit_vehicles": "jármű",
    },
    "de": {
        "no_readings": "{sensor} hat in diesem Zeitraum keine Messwerte für {pollutant}.",
        "incomplete_comparison": "Der Vergleich ist unvollständig: Einige Sensoren haben zu wenige Messwerte ({sensors}).",
        "chart_top": "Das Diagramm zeigt die ersten {shown} Sensoren nach dem gewählten Maß; die Rangfolge umfasst alle {total} Sensoren.",
        "not_retrieved": "Die Daten konnten nicht abgerufen werden: {error}",
        "partial_read": "Von '{dataset}' wurde nur ein Teil gelesen ({records} von {total} Datensätzen); die Ergebnisse können unvollständig sein.",
        "partial_read_unknown": "Von '{dataset}' wurde nur ein Teil gelesen ({records} Datensätze, Gesamtzahl unbekannt); die Ergebnisse können unvollständig sein.",
        "low_completeness": "{sensor} hat nur für {pct} % der Stunden im Zeitraum Messwerte.",
        "chart_hourly": "{name} – Stundenwerte",
        "chart_daily": "{name} – Tagesmittelwerte",
        "traffic_chart_top": "Die Diagramme zeigen {shown} der {total} mit dem Verkehr verglichenen Sensoren; die Ergebnisse umfassen alle.",
        "district_incomplete": "Der Vergleich der Stadtteile ist unvollständig: {sensors}.",
        "chart_traffic_hourly": "Verkehr – Fahrzeuge pro Stunde",
        "chart_traffic_daily": "Verkehr – Fahrzeuge pro Tag",
        "unit_vehicles": "Fahrzeuge",
    },
    "it": {
        "no_readings": "{sensor}: nessuna misurazione di {pollutant} in questo periodo.",
        "incomplete_comparison": "Il confronto non è completo: alcuni sensori hanno troppo poche misurazioni ({sensors}).",
        "chart_top": "Il grafico mostra i primi {shown} sensori secondo la misura scelta; la classifica comprende tutti i sensori ({total}).",
        "not_retrieved": "Non è stato possibile recuperare i dati: {error}",
        "partial_read": "È stata letta solo una parte di '{dataset}' ({records} di {total} record); i risultati potrebbero essere incompleti.",
        "partial_read_unknown": "È stata letta solo una parte di '{dataset}' ({records} record, totale sconosciuto); i risultati potrebbero essere incompleti.",
        "low_completeness": "Completezza dei dati per {sensor}: solo {pct}% delle ore del periodo.",
        "chart_hourly": "{name} – valori orari",
        "chart_daily": "{name} – medie giornaliere",
        "traffic_chart_top": "I grafici mostrano {shown} dei {total} sensori confrontati con il traffico; i risultati li comprendono tutti.",
        "district_incomplete": "Il confronto tra quartieri non è completo: {sensors}.",
        "chart_traffic_hourly": "Traffico – veicoli all'ora",
        "chart_traffic_daily": "Traffico – veicoli al giorno",
        "unit_vehicles": "veicoli",
    },
    "fr": {
        "no_readings": "{sensor} : aucune mesure de {pollutant} sur cette période.",
        "incomplete_comparison": "La comparaison est incomplète : certains capteurs ont trop peu de mesures ({sensors}).",
        "chart_top": "Le graphique montre les {shown} premiers capteurs selon la mesure choisie ; le classement inclut les {total} capteurs.",
        "not_retrieved": "Les données n'ont pas pu être récupérées : {error}",
        "partial_read": "Seule une partie de '{dataset}' a été lue ({records} sur {total} enregistrements) ; les résultats peuvent être incomplets.",
        "partial_read_unknown": "Seule une partie de '{dataset}' a été lue ({records} enregistrements, total inconnu) ; les résultats peuvent être incomplets.",
        "low_completeness": "{sensor} : mesures disponibles pour seulement {pct} % des heures de la période.",
        "chart_hourly": "{name} – valeurs horaires",
        "chart_daily": "{name} – moyennes journalières",
        "traffic_chart_top": "Les graphiques montrent {shown} des {total} capteurs comparés au trafic ; les résultats les incluent tous.",
        "district_incomplete": "La comparaison des quartiers est incomplète : {sensors}.",
        "chart_traffic_hourly": "Trafic – véhicules par heure",
        "chart_traffic_daily": "Trafic – véhicules par jour",
        "unit_vehicles": "véhicules",
    },
    "tr": {
        "no_readings": "{sensor}: bu dönemde {pollutant} ölçümü yok.",
        "incomplete_comparison": "Karşılaştırma eksik: bazı sensörlerde ölçüm sayısı çok az ({sensors}).",
        "chart_top": "Grafik, seçilen ölçüte göre ilk {shown} sensörü gösteriyor; sıralama {total} sensörün tümünü içeriyor.",
        "not_retrieved": "Veriler alınamadı: {error}",
        "partial_read": "'{dataset}' veri kümesinin yalnızca bir kısmı okundu ({records}/{total} kayıt); sonuçlar eksik olabilir.",
        "partial_read_unknown": "'{dataset}' veri kümesinin yalnızca bir kısmı okundu ({records} kayıt, toplam sayı bilinmiyor); sonuçlar eksik olabilir.",
        "low_completeness": "{sensor}: dönemdeki saatlerin yalnızca %{pct} kadarında ölçüm var.",
        "chart_hourly": "{name} – saatlik değerler",
        "chart_daily": "{name} – günlük ortalamalar",
        "traffic_chart_top": "Grafikler, trafikle karşılaştırılan {total} sensörden {shown} tanesini gösteriyor; sonuçlar hepsini içeriyor.",
        "district_incomplete": "Semt karşılaştırması eksik: {sensors}.",
        "chart_traffic_hourly": "Trafik – saatlik araç sayısı",
        "chart_traffic_daily": "Trafik – günlük araç sayısı",
        "unit_vehicles": "araç",
    },
}


def text(language: Any, key: str, **values: Any) -> str:
    lang = lang_of(language)
    result = (WARNINGS[lang].get(key) or WARNINGS["en"][key]).format(**values)
    return result.replace(" de O3", " d'O3") if lang == "fr" else result  # French elision before a vowel


# Display names with a descriptive part; codes alone (PM10, PM2.5, PM1) never change.
POLLUTANT_NAMES: dict[str, dict[str, str]] = {
    "no2": {
        "sl": "NO2 (dušikov dioksid)", "hu": "NO2 (nitrogén-dioxid)", "de": "NO2 (Stickstoffdioxid)",
        "it": "NO2 (biossido di azoto)", "fr": "NO2 (dioxyde d'azote)", "tr": "NO2 (azot dioksit)",
    },
    "o3": {
        "sl": "O3 (ozon)", "hu": "O3 (ózon)", "de": "O3 (Ozon)", "it": "O3 (ozono)", "fr": "O3 (ozone)", "tr": "O3 (ozon)",
    },
}


def pollutant_name(language: Any, key: str, default: str) -> str:
    """The pollutant's display name; English (and codes without a description) stay as configured."""
    return POLLUTANT_NAMES.get(key, {}).get(lang_of(language), default)


# Chart limit labels from knowledge/air_quality_limits.json, keyed by the configured English label.
LIMIT_LABELS: dict[str, dict[str, str]] = {
    "EU daily limit 50 µg/m³, in force now (may be exceeded on at most 35 days a year)": {
        "sl": "Dnevna mejna vrednost EU 50 µg/m³, trenutno veljavna (presežena je lahko največ 35 dni na leto)",
        "hu": "EU napi határérték: 50 µg/m³, jelenleg hatályos (évente legfeljebb 35 napon léphető túl)",
        "de": "EU-Tagesgrenzwert 50 µg/m³, derzeit gültig (darf an höchstens 35 Tagen im Jahr überschritten werden)",
        "it": "Valore limite giornaliero UE 50 µg/m³, attualmente in vigore (superabile al massimo 35 giorni all'anno)",
        "fr": "Valeur limite journalière de l'UE 50 µg/m³, actuellement en vigueur (dépassement autorisé au plus 35 jours par an)",
        "tr": "AB günlük sınır değeri 50 µg/m³, şu anda yürürlükte (yılda en fazla 35 gün aşılabilir)",
    },
    "EU daily limit 45 µg/m³ from 2030 (at most 18 days a year)": {
        "sl": "Dnevna mejna vrednost EU 45 µg/m³ od leta 2030 (največ 18 dni na leto)",
        "hu": "EU napi határérték: 45 µg/m³ 2030-tól (évente legfeljebb 18 napon)",
        "de": "EU-Tagesgrenzwert 45 µg/m³ ab 2030 (höchstens 18 Tage im Jahr)",
        "it": "Valore limite giornaliero UE 45 µg/m³ dal 2030 (al massimo 18 giorni all'anno)",
        "fr": "Valeur limite journalière de l'UE 45 µg/m³ à partir de 2030 (au plus 18 jours par an)",
        "tr": "AB günlük sınır değeri 45 µg/m³, 2030'dan itibaren (yılda en fazla 18 gün)",
    },
    "EU daily limit 25 µg/m³ from 2030 (at most 18 days a year); not in force yet": {
        "sl": "Dnevna mejna vrednost EU 25 µg/m³ od leta 2030 (največ 18 dni na leto); še ne velja",
        "hu": "EU napi határérték: 25 µg/m³ 2030-tól (évente legfeljebb 18 napon); még nem hatályos",
        "de": "EU-Tagesgrenzwert 25 µg/m³ ab 2030 (höchstens 18 Tage im Jahr); noch nicht in Kraft",
        "it": "Valore limite giornaliero UE 25 µg/m³ dal 2030 (al massimo 18 giorni all'anno); non ancora in vigore",
        "fr": "Valeur limite journalière de l'UE 25 µg/m³ à partir de 2030 (au plus 18 jours par an) ; pas encore en vigueur",
        "tr": "AB günlük sınır değeri 25 µg/m³, 2030'dan itibaren (yılda en fazla 18 gün); henüz yürürlükte değil",
    },
    "EU hourly limit 200 µg/m³, in force now (at most 18 hours a year)": {
        "sl": "Urna mejna vrednost EU 200 µg/m³, trenutno veljavna (največ 18 ur na leto)",
        "hu": "EU órás határérték: 200 µg/m³, jelenleg hatályos (évente legfeljebb 18 órában)",
        "de": "EU-Stundengrenzwert 200 µg/m³, derzeit gültig (höchstens 18 Stunden im Jahr)",
        "it": "Valore limite orario UE 200 µg/m³, attualmente in vigore (al massimo 18 ore all'anno)",
        "fr": "Valeur limite horaire de l'UE 200 µg/m³, actuellement en vigueur (au plus 18 heures par an)",
        "tr": "AB saatlik sınır değeri 200 µg/m³, şu anda yürürlükte (yılda en fazla 18 saat)",
    },
    "EU daily limit 50 µg/m³ from 2030 (at most 18 days a year)": {
        "sl": "Dnevna mejna vrednost EU 50 µg/m³ od leta 2030 (največ 18 dni na leto)",
        "hu": "EU napi határérték: 50 µg/m³ 2030-tól (évente legfeljebb 18 napon)",
        "de": "EU-Tagesgrenzwert 50 µg/m³ ab 2030 (höchstens 18 Tage im Jahr)",
        "it": "Valore limite giornaliero UE 50 µg/m³ dal 2030 (al massimo 18 giorni all'anno)",
        "fr": "Valeur limite journalière de l'UE 50 µg/m³ à partir de 2030 (au plus 18 jours par an)",
        "tr": "AB günlük sınır değeri 50 µg/m³, 2030'dan itibaren (yılda en fazla 18 gün)",
    },
    "EU target value 120 µg/m³ for the highest 8-hour average of a day, in force now": {
        "sl": "Ciljna vrednost EU 120 µg/m³ za najvišje dnevno 8-urno povprečje, trenutno veljavna",
        "hu": "EU célérték: 120 µg/m³ a napi legmagasabb 8 órás átlagra, jelenleg hatályos",
        "de": "EU-Zielwert 120 µg/m³ für den höchsten 8-Stunden-Mittelwert eines Tages, derzeit gültig",
        "it": "Valore obiettivo UE 120 µg/m³ per la media massima giornaliera su 8 ore, attualmente in vigore",
        "fr": "Valeur cible de l'UE 120 µg/m³ pour la moyenne maximale journalière sur 8 heures, actuellement en vigueur",
        "tr": "AB hedef değeri 120 µg/m³ (günün en yüksek 8 saatlik ortalaması için), şu anda yürürlükte",
    },
}


def limit_label(language: Any, label: str | None) -> str | None:
    """Translate a configured limit label; an unknown label is shown as configured."""
    if label is None:
        return None
    return LIMIT_LABELS.get(label, {}).get(lang_of(language), label)


# ---- follow-up suggestions ------------------------------------------------------
# Messages are sent back through the normal language pipeline when clicked, so they
# spell out the pollutant code, sensor ids, ISO dates, the measure and "all sensors".
# Sensor phrases are chosen by count: "one", "two" (Slovenian dual) or "many".

FOLLOW_UPS: dict[str, dict[str, Any]] = {
    "en": {
        "period_latest": "in the most recent week with data",
        "period_range": "from {start} to {end}",
        "compare": "Compare {measure} across {sensors} {period}.",
        "measure_average": "{pollutant} averages",
        "measure_peak": "{pollutant} single highest hourly readings",
        "sensors_all": "all sensors",
        "sensors": {"one": "sensors {ids}", "many": "sensors {ids}"},
        "summarize": "Summarize {pollutant} for {sensors} {period}.",
        "summarize_sensors": {"one": "sensors {ids}", "many": "sensors {ids}"},
        "exceed_pm10": "On how many days was the {pollutant} current EU daily limit exceeded at sensor {sensor} {period}?",
        "exceed_pm25": "On how many days was the {pollutant} EU daily limit that applies from 2030 exceeded at sensor {sensor} {period}?",
        "exceed_o3": "On how many days was the {pollutant} EU daily maximum 8-hour target value exceeded at sensor {sensor} {period}?",
        "label_inventory": "Compare {pollutant} averages · latest week",
        "label_previous": "Look at the previous period",
        "label_peaks": "Compare hourly peaks",
        "label_averages": "Compare period averages",
        "label_all_averages": "Compare all sensor averages",
        "label_check_pm10": "Check daily limit exceedances",
        "label_check_pm25": "Check the 2030 daily limit",
        "label_check_o3": "Check the 8-hour target",
    },
    "sl": {
        "period_latest": "v zadnjem tednu s podatki",
        "period_range": "od {start} do {end}",
        "compare": "Primerjajte {measure} za {sensors} {period}.",
        "measure_average": "povprečja {pollutant}",
        "measure_peak": "najvišje posamezne urne meritve {pollutant}",
        "sensors_all": "vse senzorje",
        "sensors": {"one": "senzor {ids}", "two": "senzorja {ids}", "many": "senzorje {ids}"},
        "summarize": "Povzemite meritve {pollutant} za {sensors} {period}.",
        "summarize_sensors": {"one": "senzor {ids}", "two": "senzorja {ids}", "many": "senzorje {ids}"},
        "exceed_pm10": "Koliko dni je bila na senzorju {sensor} {period} presežena trenutno veljavna dnevna mejna vrednost EU za {pollutant}?",
        "exceed_pm25": "Koliko dni je bila na senzorju {sensor} {period} presežena dnevna mejna vrednost EU za {pollutant}, ki velja od leta 2030?",
        "exceed_o3": "Koliko dni je bila na senzorju {sensor} {period} presežena ciljna vrednost EU za najvišje dnevno 8-urno povprečje {pollutant}?",
        "label_inventory": "Primerjaj povprečja {pollutant} · zadnji teden",
        "label_previous": "Poglej prejšnje obdobje",
        "label_peaks": "Primerjaj urne vrhove",
        "label_averages": "Primerjaj povprečja v obdobju",
        "label_all_averages": "Primerjaj povprečja vseh senzorjev",
        "label_check_pm10": "Preveri preseganja dnevne mejne vrednosti",
        "label_check_pm25": "Preveri dnevno mejno vrednost od leta 2030",
        "label_check_o3": "Preveri 8-urno ciljno vrednost",
    },
    "hu": {
        "period_latest": "a legutóbbi, adatokat tartalmazó héten",
        "period_range": "{start} és {end} között",
        "compare": "{period} hasonlítsa össze {measure} {sensors}.",
        "measure_average": "az átlagos {pollutant}-értékeket",
        "measure_peak": "a legmagasabb egyedi órás {pollutant}-értékeket",
        "sensors_all": "az összes szenzornál",
        "sensors": {"one": "a következő szenzornál: {ids}", "many": "a következő szenzoroknál: {ids}"},
        "summarize": "{period} foglalja össze a mért {pollutant}-értékeket {sensors}.",
        "summarize_sensors": {"one": "a következő szenzornál: {ids}", "many": "a következő szenzoroknál: {ids}"},
        "exceed_pm10": "{period} hány napon haladta meg a {pollutant}-koncentráció a jelenleg hatályos uniós napi határértéket a következő szenzornál: {sensor}?",
        "exceed_pm25": "{period} hány napon haladta meg a {pollutant}-koncentráció a 2030-tól alkalmazandó uniós napi határértéket a következő szenzornál: {sensor}?",
        "exceed_o3": "{period} hány napon haladta meg az {pollutant} napi legmagasabb 8 órás átlaga az uniós célértéket a következő szenzornál: {sensor}?",
        "label_inventory": "Átlagos {pollutant}-értékek összehasonlítása · legutóbbi hét",
        "label_previous": "Az előző időszak megtekintése",
        "label_peaks": "Órás csúcsértékek összehasonlítása",
        "label_averages": "Időszaki átlagok összehasonlítása",
        "label_all_averages": "Az összes szenzor átlagának összehasonlítása",
        "label_check_pm10": "Napi határérték-túllépések ellenőrzése",
        "label_check_pm25": "A 2030-as napi határérték ellenőrzése",
        "label_check_o3": "A 8 órás célérték ellenőrzése",
    },
    "de": {
        "period_latest": "in der letzten Woche mit Daten",
        "period_range": "vom {start} bis {end}",
        "compare": "Vergleichen Sie {measure} {sensors} {period}.",
        "measure_average": "die {pollutant}-Mittelwerte",
        "measure_peak": "die höchsten einzelnen {pollutant}-Stundenwerte",
        "sensors_all": "aller Sensoren",
        "sensors": {"one": "des Sensors {ids}", "many": "der Sensoren {ids}"},
        "summarize": "Fassen Sie die {pollutant}-Messwerte {sensors} {period} zusammen.",
        "summarize_sensors": {"one": "des Sensors {ids}", "many": "der Sensoren {ids}"},
        "exceed_pm10": "An wie vielen Tagen wurde der derzeit geltende EU-Tagesgrenzwert für {pollutant} am Sensor {sensor} {period} überschritten?",
        "exceed_pm25": "An wie vielen Tagen wurde der ab 2030 geltende EU-Tagesgrenzwert für {pollutant} am Sensor {sensor} {period} überschritten?",
        "exceed_o3": "An wie vielen Tagen wurde der EU-Zielwert für den höchsten täglichen 8-Stunden-Mittelwert von {pollutant} am Sensor {sensor} {period} überschritten?",
        "label_inventory": "{pollutant}-Mittelwerte vergleichen · letzte Woche",
        "label_previous": "Vorherigen Zeitraum ansehen",
        "label_peaks": "Stündliche Spitzenwerte vergleichen",
        "label_averages": "Mittelwerte des Zeitraums vergleichen",
        "label_all_averages": "Mittelwerte aller Sensoren vergleichen",
        "label_check_pm10": "Überschreitungen des Tagesgrenzwerts prüfen",
        "label_check_pm25": "Tagesgrenzwert ab 2030 prüfen",
        "label_check_o3": "8-Stunden-Zielwert prüfen",
    },
    "it": {
        "period_latest": "nell'ultima settimana con dati",
        "period_range": "dal {start} al {end}",
        "compare": "Confronta {measure} tra {sensors} {period}.",
        "measure_average": "le medie di {pollutant}",
        "measure_peak": "i singoli valori orari più alti di {pollutant}",
        "sensors_all": "tutti i sensori",
        "sensors": {"one": "il sensore {ids}", "many": "i sensori {ids}"},
        "summarize": "Riassumi le misurazioni di {pollutant} per {sensors} {period}.",
        "summarize_sensors": {"one": "il sensore {ids}", "many": "i sensori {ids}"},
        "exceed_pm10": "Per il sensore {sensor}, {period}, in quanti giorni è stato superato il valore limite giornaliero UE per il {pollutant} attualmente in vigore?",
        "exceed_pm25": "Per il sensore {sensor}, {period}, in quanti giorni è stato superato il valore limite giornaliero UE per il {pollutant} applicabile dal 2030?",
        "exceed_o3": "Per il sensore {sensor}, {period}, in quanti giorni è stato superato il valore obiettivo UE per la media massima giornaliera su 8 ore dell'{pollutant}?",
        "label_inventory": "Confronta le medie di {pollutant} · ultima settimana",
        "label_previous": "Vedi il periodo precedente",
        "label_peaks": "Confronta i picchi orari",
        "label_averages": "Confronta le medie del periodo",
        "label_all_averages": "Confronta le medie di tutti i sensori",
        "label_check_pm10": "Verifica i superamenti del limite giornaliero",
        "label_check_pm25": "Verifica il limite giornaliero del 2030",
        "label_check_o3": "Verifica il valore obiettivo su 8 ore",
    },
    "fr": {
        "period_latest": "sur la dernière semaine avec des données",
        "period_range": "du {start} au {end}",
        "compare": "Comparez {measure} entre {sensors} {period}.",
        "measure_average": "les moyennes de {pollutant}",
        "measure_peak": "les valeurs horaires individuelles les plus élevées de {pollutant}",
        "sensors_all": "tous les capteurs",
        "sensors": {"one": "le capteur {ids}", "many": "les capteurs {ids}"},
        "summarize": "Résumez les mesures de {pollutant} pour {sensors} {period}.",
        "summarize_sensors": {"one": "le capteur {ids}", "many": "les capteurs {ids}"},
        "exceed_pm10": "Pour le capteur {sensor}, {period}, combien de jours la valeur limite journalière de l'UE actuellement en vigueur pour les {pollutant} a-t-elle été dépassée ?",
        "exceed_pm25": "Pour le capteur {sensor}, {period}, combien de jours la valeur limite journalière de l'UE applicable à partir de 2030 pour les {pollutant} a-t-elle été dépassée ?",
        "exceed_o3": "Pour le capteur {sensor}, {period}, combien de jours la valeur cible de l'UE pour la moyenne maximale journalière sur 8 heures de l'{pollutant} a-t-elle été dépassée ?",
        "label_inventory": "Comparer les moyennes de {pollutant} · dernière semaine",
        "label_previous": "Voir la période précédente",
        "label_peaks": "Comparer les pics horaires",
        "label_averages": "Comparer les moyennes de la période",
        "label_all_averages": "Comparer les moyennes de tous les capteurs",
        "label_check_pm10": "Vérifier les dépassements de la limite journalière",
        "label_check_pm25": "Vérifier la limite journalière de 2030",
        "label_check_o3": "Vérifier la valeur cible sur 8 heures",
    },
    "tr": {
        "period_latest": "verisi olan en son haftada",
        "period_range": "{start} ile {end} arasında",
        "compare": "{sensors} {measure} {period} karşılaştırın.",
        "measure_average": "{pollutant} ortalamalarını",
        "measure_peak": "en yüksek tekil saatlik {pollutant} ölçümlerini",
        "sensors_all": "tüm sensörlerin",
        "sensors": {"one": "{ids} numaralı sensörün", "many": "{ids} numaralı sensörlerin"},
        "summarize": "{sensors} {pollutant} ölçümlerini {period} özetleyin.",
        "summarize_sensors": {"one": "{ids} numaralı sensörün", "many": "{ids} numaralı sensörlerin"},
        "exceed_pm10": "{sensor} numaralı sensörde {period} şu anda yürürlükte olan AB günlük {pollutant} sınır değeri kaç gün aşıldı?",
        "exceed_pm25": "{sensor} numaralı sensörde {period} 2030'dan itibaren geçerli olacak AB günlük {pollutant} sınır değeri kaç gün aşıldı?",
        "exceed_o3": "{sensor} numaralı sensörde {period} {pollutant} için AB'nin günlük en yüksek 8 saatlik ortalama hedef değeri kaç gün aşıldı?",
        "label_inventory": "{pollutant} ortalamalarını karşılaştır · son hafta",
        "label_previous": "Önceki döneme bak",
        "label_peaks": "Saatlik zirveleri karşılaştır",
        "label_averages": "Dönem ortalamalarını karşılaştır",
        "label_all_averages": "Tüm sensörlerin ortalamalarını karşılaştır",
        "label_check_pm10": "Günlük sınır aşımlarını kontrol et",
        "label_check_pm25": "2030 günlük sınırını kontrol et",
        "label_check_o3": "8 saatlik hedef değeri kontrol et",
    },
}


def phrase(language: Any, key: str, **values: Any) -> str:
    """A follow-up fragment (period, measure) to be placed inside a sentence."""
    lang = lang_of(language)
    result = (FOLLOW_UPS[lang].get(key) or FOLLOW_UPS["en"][key]).format(**values)
    return result.replace(" de O3", " d'O3") if lang == "fr" else result  # French elision before a vowel


def sentence(language: Any, key: str, **values: Any) -> str:
    """A complete follow-up message or button label, starting with a capital letter."""
    return cap(phrase(language, key, **values))


def sensors_phrase(language: Any, key: str, ids: list[str]) -> str:
    """A sensor list in the grammatical number the language needs; ids are kept verbatim."""
    forms = FOLLOW_UPS[lang_of(language)].get(key) or FOLLOW_UPS["en"][key]
    n = len(ids)
    form = "one" if n == 1 else "two" if n == 2 and "two" in forms else "many"
    return forms[form].format(ids=", ".join(ids))
