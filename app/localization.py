"""Deterministic clarification labels; option ids and analysis keys never change with language."""

from typing import Literal

Language = Literal["en", "sl", "hu", "de", "it", "fr", "tr"]
LANGUAGES: tuple[str, ...] = ("en", "sl", "hu", "de", "it", "fr", "tr")
LANGUAGE_NAMES = {"en": "English", "sl": "Slovenian", "hu": "Hungarian", "de": "German", "it": "Italian",
                  "fr": "French", "tr": "Turkish"}


def language_or_default(code: str | None) -> str:
    return code if code in LANGUAGES else "en"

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
    "hu": ("Melyik időszakot vizsgáljam?", "Az időszaki átlagokat vagy a legmagasabb órás értékeket hasonlítsam össze?",
           "Melyik szennyezőanyagra gondol?", "Melyik szenzorra gondol?", "Az adatok legutóbbi 7 napja",
           "Az azt megelőző 7 nap", "Egy adott dátumtartomány", "Az időszak átlaga", "A legmagasabb egyedi órás érték",
           "Egyéb", "Ettől", "Eddig", "Tovább", "Az Ön válasza", "Kérjük, írja be a válaszát.", "Kérjük, válassza ki mindkét dátumot.",
           "A záró dátum a kezdő dátum előtt van."),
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
        "hu": ("Válasszon egy lehetőséget, vagy írja be lent a válaszát.", "Elérhető adatok"),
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
        "hu": "Az időszak átlaga és a legmagasabb órás érték támogatott. Kérjük, válasszon egyet.",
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
        "hu": "Kérjük, válasszon egy legfeljebb 62 napos érvényes dátumtartományt.",
        "de": "Bitte wählen Sie einen gültigen Zeitraum von höchstens 62 Tagen.",
        "it": "Scegli un intervallo valido di massimo 62 giorni.",
        "fr": "Choisissez une période valide de 62 jours maximum.",
        "tr": "En fazla 62 günlük geçerli bir tarih aralığı seçin.",
    }.get(language, original)
    if scope and scope.first and scope.last:
        message += f" ({scope.first} → {scope.last})"
    return message


# Text the server writes itself: progress steps, errors and the fallback answer.
_UI = {
    "scope": {"en": "Checking available data", "sl": "Preverjam razpoložljive podatke", "hu": "Az elérhető adatok ellenőrzése",
              "de": "Verfügbare Daten werden geprüft", "it": "Controllo dei dati disponibili",
              "fr": "Vérification des données disponibles", "tr": "Mevcut veriler kontrol ediliyor"},
    "understanding": {"en": "Understanding your request", "sl": "Razumevanje vašega vprašanja", "hu": "A kérdés értelmezése",
                      "de": "Ihre Anfrage wird verstanden", "it": "Comprensione della richiesta",
                      "fr": "Compréhension de votre demande", "tr": "Sorunuz anlaşılıyor"},
    "thinking": {"en": "Thinking", "sl": "Razmišljam", "hu": "Gondolkodom", "de": "Denke nach", "it": "Sto pensando",
                 "fr": "Réflexion", "tr": "Düşünüyorum"},
    "replying": {"en": "Replying", "sl": "Odgovarjam", "hu": "Válaszolok", "de": "Antworte", "it": "Sto rispondendo",
                 "fr": "Réponse en cours", "tr": "Yanıtlıyorum"},
    "find_sensors": {"en": "Finding sensors", "sl": "Iščem senzorje", "hu": "Szenzorok keresése", "de": "Sensoren werden gesucht",
                     "it": "Ricerca dei sensori", "fr": "Recherche des capteurs", "tr": "Sensörler bulunuyor"},
    "summarize_air_quality": {"en": "Summarizing air quality", "sl": "Povzemam kakovost zraka", "hu": "A levegőminőség összegzése",
                              "de": "Luftqualität wird zusammengefasst", "it": "Riepilogo della qualità dell'aria",
                              "fr": "Synthèse de la qualité de l'air", "tr": "Hava kalitesi özetleniyor"},
    "compare_sensors": {"en": "Comparing sensors", "sl": "Primerjam senzorje", "hu": "Szenzorok összehasonlítása",
                        "de": "Sensoren werden verglichen", "it": "Confronto dei sensori", "fr": "Comparaison des capteurs",
                        "tr": "Sensörler karşılaştırılıyor"},
    "preparing": {"en": "Preparing answer", "sl": "Pripravljam odgovor", "hu": "A válasz elkészítése",
                  "de": "Antwort wird vorbereitet", "it": "Preparazione della risposta", "fr": "Préparation de la réponse",
                  "tr": "Yanıt hazırlanıyor"},
    "not_understood": {
        "en": "The request could not be understood reliably. Please rephrase it.",
        "sl": "Vprašanja ni bilo mogoče zanesljivo razumeti. Prosimo, preoblikujte ga.",
        "hu": "A kérdést nem sikerült megbízhatóan értelmezni. Kérjük, fogalmazza meg másképp.",
        "de": "Die Anfrage konnte nicht zuverlässig verstanden werden. Bitte formulieren Sie sie um.",
        "it": "Non è stato possibile comprendere la richiesta in modo affidabile. Riformulala, per favore.",
        "fr": "La demande n'a pas pu être comprise de manière fiable. Veuillez la reformuler.",
        "tr": "Soru güvenilir şekilde anlaşılamadı. Lütfen farklı bir şekilde sorun."},
    "no_answer": {
        "en": "The agent could not answer this reliably. Try a more specific question.",
        "sl": "Agent na to ni mogel zanesljivo odgovoriti. Poskusite z bolj natančnim vprašanjem.",
        "hu": "Az asszisztens erre nem tudott megbízhatóan válaszolni. Próbáljon pontosabb kérdést feltenni.",
        "de": "Der Agent konnte das nicht zuverlässig beantworten. Versuchen Sie eine genauere Frage.",
        "it": "L'agente non è riuscito a rispondere in modo affidabile. Prova con una domanda più precisa.",
        "fr": "L'agent n'a pas pu répondre de manière fiable. Essayez une question plus précise.",
        "tr": "Asistan buna güvenilir bir yanıt veremedi. Daha belirli bir soru deneyin."},
    "model_unreachable": {
        "en": "The language model could not be reached ({error}).",
        "sl": "Jezikovnega modela ni bilo mogoče doseči ({error}).",
        "hu": "A nyelvi modell nem érhető el ({error}).",
        "de": "Das Sprachmodell ist nicht erreichbar ({error}).",
        "it": "Impossibile raggiungere il modello linguistico ({error}).",
        "fr": "Le modèle de langage est injoignable ({error}).",
        "tr": "Dil modeline ulaşılamadı ({error})."},
    "agent_failed": {
        "en": "The agent failed: {error}.", "sl": "Agent ni uspel: {error}.", "hu": "Az asszisztens hibát jelzett: {error}.",
        "de": "Der Agent ist fehlgeschlagen: {error}.", "it": "L'agente ha avuto un errore: {error}.",
        "fr": "L'agent a échoué : {error}.", "tr": "Asistan başarısız oldu: {error}."},
    "stale_reply": {
        "en": "This question is no longer open (it was already answered or replaced), so nothing was run.",
        "sl": "To vprašanje ni več odprto (nanj je bil že odgovor ali pa je bilo zamenjano), zato se ni nič izvedlo.",
        "hu": "Ez a kérdés már nincs nyitva (már megválaszolták vagy lecserélték), ezért semmi sem futott le.",
        "de": "Diese Frage ist nicht mehr offen (sie wurde bereits beantwortet oder ersetzt), daher wurde nichts ausgeführt.",
        "it": "Questa domanda non è più aperta (ha già una risposta o è stata sostituita), quindi non è stato eseguito nulla.",
        "fr": "Cette question n'est plus ouverte (elle a déjà reçu une réponse ou a été remplacée), rien n'a donc été exécuté.",
        "tr": "Bu soru artık açık değil (zaten cevaplandı ya da yerini başka soru aldı), bu yüzden hiçbir şey çalıştırılmadı."},
    "fallback_intro": {
        "en": "I could not phrase a reliable answer, so here are the results computed from the data:",
        "sl": "Zanesljivega odgovora nisem mogel oblikovati, zato so tu rezultati, izračunani iz podatkov:",
        "hu": "Nem tudtam megbízható választ megfogalmazni, ezért itt vannak az adatokból számított eredmények:",
        "de": "Ich konnte keine zuverlässige Antwort formulieren, daher hier die aus den Daten berechneten Ergebnisse:",
        "it": "Non sono riuscito a formulare una risposta affidabile, quindi ecco i risultati calcolati dai dati:",
        "fr": "Je n'ai pas pu formuler de réponse fiable ; voici donc les résultats calculés à partir des données :",
        "tr": "Güvenilir bir yanıt oluşturamadım, bu yüzden verilerden hesaplanan sonuçlar şunlar:"},
    "failed": {"en": "The request failed. Please try again.", "sl": "Zahteva ni uspela. Poskusite znova.",
               "hu": "A kérés nem sikerült. Kérjük, próbálja újra.", "de": "Die Anfrage ist fehlgeschlagen. Bitte versuchen Sie es erneut.",
               "it": "La richiesta non è riuscita. Riprova.", "fr": "La demande a échoué. Veuillez réessayer.",
               "tr": "İstek başarısız oldu. Lütfen tekrar deneyin."},
    "english_only": {lang: "This demo currently supports English. Please ask your question in English." for lang in LANGUAGES},
    "unsupported_language": {
        "en": "I can chat in English, Slovenian, Hungarian, German, Italian, French and Turkish. Please ask in one of these.",
        "sl": "Pogovarjam se lahko v angleščini, slovenščini, madžarščini, nemščini, italijanščini, francoščini in turščini.",
        "hu": "Angolul, szlovénul, magyarul, németül, olaszul, franciául és törökül tudok beszélgetni.",
        "de": "Ich kann auf Englisch, Slowenisch, Ungarisch, Deutsch, Italienisch, Französisch und Türkisch antworten.",
        "it": "Posso conversare in inglese, sloveno, ungherese, tedesco, italiano, francese e turco.",
        "fr": "Je peux discuter en anglais, slovène, hongrois, allemand, italien, français et turc.",
        "tr": "İngilizce, Slovence, Macarca, Almanca, İtalyanca, Fransızca ve Türkçe konuşabilirim."},
}


def ui_text(language: str | None, key: str, **values: str) -> str:
    table = _UI[key]
    return table.get(language or "en", table["en"]).format(**values)
