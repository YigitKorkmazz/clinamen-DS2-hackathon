"""Deterministic clarification labels; option ids and analysis keys never change with language."""

from typing import Literal

Language = Literal["en", "sl", "de", "it", "fr", "tr"]

# period question, metric question, pollutant question, sensor question,
# latest week, previous week, date range, average, peak, Other,
# From, To, Continue, Your answer, missing answer, missing dates, reversed dates
_TEXT = {
    "en": ("Which period should I look at?", "Should I compare period averages or the highest hourly readings?",
           "Which pollutant do you mean?", "Which sensor do you mean?", "Most recent 7 days in the data",
           "The 7 days before that", "A specific date range", "Average over the period", "Single highest hourly reading",
           "Other", "From", "To", "Continue", "Your answer", "Please type your answer.", "Please choose both dates.",
           "The end date is before the start date."),
    "sl": ("Katero obdobje naj pregledam?", "Naj primerjam povprečja v obdobju ali najvišje urne meritve?",
           "Katero onesnaževalo vas zanima?", "Kateri senzor vas zanima?", "Zadnjih 7 dni v podatkih",
           "Predhodnih 7 dni", "Določen datumski razpon", "Povprečje v obdobju", "Najvišja posamezna urna meritev",
           "Drugo", "Od", "Do", "Nadaljuj", "Vaš odgovor", "Vnesite odgovor.", "Izberite oba datuma.",
           "Končni datum je pred začetnim datumom."),
    "de": ("Welchen Zeitraum soll ich untersuchen?", "Soll ich die Mittelwerte oder die höchsten Stundenwerte vergleichen?",
           "Welchen Schadstoff meinen Sie?", "Welchen Sensor meinen Sie?", "Die letzten 7 Tage im Datensatz",
           "Die 7 Tage davor", "Ein bestimmter Datumsbereich", "Mittelwert im Zeitraum", "Höchster einzelner Stundenwert",
           "Andere", "Von", "Bis", "Weiter", "Ihre Antwort", "Bitte geben Sie Ihre Antwort ein.", "Bitte wählen Sie beide Daten.",
           "Das Enddatum liegt vor dem Startdatum."),
    "it": ("Quale periodo devo esaminare?", "Devo confrontare le medie del periodo o i valori orari massimi?",
           "Quale inquinante ti interessa?", "Quale sensore ti interessa?", "Gli ultimi 7 giorni nei dati",
           "I 7 giorni precedenti", "Un intervallo di date specifico", "Media nel periodo", "Valore orario singolo più alto",
           "Altro", "Dal", "Al", "Continua", "La tua risposta", "Scrivi la tua risposta.", "Seleziona entrambe le date.",
           "La data finale precede quella iniziale."),
    "fr": ("Quelle période dois-je examiner ?", "Dois-je comparer les moyennes ou les valeurs horaires maximales ?",
           "Quel polluant vous intéresse ?", "Quel capteur vous intéresse ?", "Les 7 derniers jours des données",
           "Les 7 jours précédents", "Une plage de dates précise", "Moyenne sur la période", "Valeur horaire individuelle la plus élevée",
           "Autre", "Du", "Au", "Continuer", "Votre réponse", "Saisissez votre réponse.", "Choisissez les deux dates.",
           "La date de fin précède la date de début."),
    "tr": ("Hangi dönemi inceleyeyim?", "Dönem ortalamalarını mı, en yüksek saatlik ölçümleri mi karşılaştırayım?",
           "Hangi kirleticiyi inceleyeyim?", "Hangi sensörü inceleyeyim?", "Verideki son 7 gün",
           "Ondan önceki 7 gün", "Belirli bir tarih aralığı", "Dönem ortalaması", "Tek en yüksek saatlik ölçüm",
           "Diğer", "Başlangıç", "Bitiş", "Devam et", "Cevabınız", "Lütfen cevabınızı yazın.", "Lütfen iki tarihi de seçin.",
           "Bitiş tarihi başlangıçtan önce olamaz."),
}
_KEYS = ("period", "metric", "pollutant", "sensor", "latest_week", "previous_week", "date_range",
         "period_average", "highest_hourly", "other", "from", "to", "continue", "your_answer",
         "missing_answer", "missing_dates", "reversed_dates")


def labels(language: str) -> dict[str, str]:
    result = dict(zip(_KEYS, _TEXT.get(language, _TEXT["en"]), strict=True))
    hints = {
        "en": ("Choose an option, or type your answer below.", "Available data"),
        "sl": ("Izberite možnost ali spodaj vnesite odgovor.", "Razpoložljivi podatki"),
        "de": ("Wählen Sie eine Option oder geben Sie unten Ihre Antwort ein.", "Verfügbare Daten"),
        "it": ("Scegli un'opzione o scrivi la tua risposta qui sotto.", "Dati disponibili"),
        "fr": ("Choisissez une option ou saisissez votre réponse ci-dessous.", "Données disponibles"),
        "tr": ("Bir seçenek seçin veya aşağıya cevabınızı yazın.", "Mevcut veriler"),
    }
    result["choose_hint"], result["data_range"] = hints.get(language, hints["en"])
    return result


def metric_note(language: str) -> str:
    return {
        "sl": "Podprta sta povprečje v obdobju in najvišja urna meritev. Izberite eno možnost.",
        "de": "Unterstützt werden der Mittelwert und der höchste Stundenwert. Bitte wählen Sie eine Option.",
        "it": "Sono supportati la media del periodo e il massimo orario. Scegli un'opzione.",
        "fr": "La moyenne et le maximum horaire sont disponibles. Choisissez une option.",
        "tr": "Dönem ortalaması ve en yüksek saatlik ölçüm destekleniyor. Birini seçin.",
    }.get(language, "Only the period average and highest hourly reading are supported. Please choose one.")


def period_note(language: str, original: str, scope=None) -> str:
    if language == "en":
        return original
    message = {
        "sl": "Izberite veljaven datumski razpon, dolg največ 62 dni.",
        "de": "Bitte wählen Sie einen gültigen Zeitraum von höchstens 62 Tagen.",
        "it": "Scegli un intervallo valido di massimo 62 giorni.",
        "fr": "Choisissez une période valide de 62 jours maximum.",
        "tr": "En fazla 62 günlük geçerli bir tarih aralığı seçin.",
    }.get(language, original)
    if scope and scope.first and scope.last:
        message += f" ({scope.first} → {scope.last})"
    return message
