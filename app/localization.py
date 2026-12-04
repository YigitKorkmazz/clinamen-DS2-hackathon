"""Deterministic clarification labels; option ids and analysis keys never change with language."""

from typing import Literal

Language = Literal["en", "sl", "hu", "de", "it", "fr", "tr", "el", "ro"]
LANGUAGES: tuple[str, ...] = ("en", "sl", "hu", "de", "it", "fr", "tr", "el", "ro")
LANGUAGE_NAMES = {"en": "English", "sl": "Slovenian", "hu": "Hungarian", "de": "German", "it": "Italian",
                  "fr": "French", "tr": "Turkish",
                  "el": "Greek", "ro": "Romanian"}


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
           "Quale inquinante Le interessa?", "Quale sensore Le interessa?", "Gli ultimi 7 giorni nei dati",
           "I 7 giorni precedenti", "Un intervallo di date specifico", "Media nel periodo", "Valore orario singolo più alto",
           "Altro", "Dal", "Al", "Continua", "La sua risposta", "Scriva la sua risposta.", "Selezioni entrambe le date.",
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
    "el": ("Ποια περίοδο να εξετάσω;", "Να συγκρίνω τους μέσους όρους της περιόδου ή τις υψηλότερες ωριαίες τιμές;",
           "Ποιον ρύπο εννοείτε;", "Ποιον αισθητήρα εννοείτε;", "Οι πιο πρόσφατες 7 ημέρες των δεδομένων",
           "Οι 7 ημέρες πριν από αυτές", "Συγκεκριμένο εύρος ημερομηνιών", "Μέσος όρος της περιόδου", "Υψηλότερη μεμονωμένη ωριαία τιμή",
           "Άλλο", "Από", "Έως", "Συνέχεια", "Η απάντησή σας", "Πληκτρολογήστε την απάντησή σας.", "Επιλέξτε και τις δύο ημερομηνίες.",
           "Η ημερομηνία λήξης είναι πριν από την ημερομηνία έναρξης."),
    "ro": ("Ce perioadă să analizez?", "Să compar mediile pe perioadă sau cele mai mari valori orare?",
           "La ce poluant vă referiți?", "La ce senzor vă referiți?", "Cele mai recente 7 zile din date",
           "Cele 7 zile dinaintea lor", "Un interval de date anume", "Media pe perioadă", "Cea mai mare valoare orară",
           "Altceva", "De la", "Până la", "Continuă", "Răspunsul dumneavoastră", "Scrieți răspunsul.", "Alegeți ambele date.",
           "Data de sfârșit este înaintea datei de început."),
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
        "it": ("Scelga un'opzione o scriva la sua risposta qui sotto.", "Dati disponibili"),
        "fr": ("Choisissez une option ou saisissez votre réponse ci-dessous.", "Données disponibles"),
        "tr": ("Bir seçenek seçin veya aşağıya cevabınızı yazın.", "Mevcut veriler"),
        "el": ("Διαλέξτε μια επιλογή ή γράψτε την απάντησή σας παρακάτω.", "Διαθέσιμα δεδομένα"),
        "ro": ("Alegeți o opțiune sau scrieți răspunsul mai jos.", "Date disponibile"),
    }
    result["choose_hint"], result["data_range"] = hints.get(language, hints["en"])
    return result


def metric_note(language: str) -> str:
    return {
        "sl": "Podprta sta povprečje v obdobju in najvišja urna meritev. Izberite eno možnost.",
        "hu": "Az időszak átlaga és a legmagasabb órás érték támogatott. Kérjük, válasszon egyet.",
        "de": "Unterstützt werden der Mittelwert und der höchste Stundenwert. Bitte wählen Sie eine Option.",
        "it": "Sono supportati la media del periodo e il massimo orario. Scelga un'opzione.",
        "fr": "La moyenne et le maximum horaire sont disponibles. Choisissez une option.",
        "tr": "Dönem ortalaması ve en yüksek saatlik ölçüm destekleniyor. Birini seçin.",
        "el": "Υποστηρίζονται ο μέσος όρος της περιόδου και η υψηλότερη ωριαία τιμή. Επιλέξτε ένα από τα δύο.",
        "ro": "Sunt disponibile media pe perioadă și cea mai mare valoare orară. Alegeți una.",
    }.get(language, "Only the period average and highest hourly reading are supported. Please choose one.")


class ReplyText(str):
    """A server-written note in English, with the key and values to show it in another language."""

    def __new__(cls, key: str, text: str, **values):
        self = super().__new__(cls, text)
        self.key, self.values = key, {k: str(v) for k, v in values.items()}
        return self


class PeriodProblem(ReplyText):
    """Why a period cannot be analysed."""


def period_note(language: str, original: str, scope=None) -> str:
    if language == "en":
        return original
    if isinstance(original, ReplyText):  # says what is actually wrong
        return ui_text(language, original.key, **original.values)
    message = {
        "sl": "Izberite veljaven datumski razpon, dolg največ 62 dni.",
        "hu": "Kérjük, válasszon egy legfeljebb 62 napos érvényes dátumtartományt.",
        "de": "Bitte wählen Sie einen gültigen Zeitraum von höchstens 62 Tagen.",
        "it": "Scelga un intervallo valido di massimo 62 giorni.",
        "fr": "Choisissez une période valide de 62 jours maximum.",
        "tr": "En fazla 62 günlük geçerli bir tarih aralığı seçin.",
        "el": "Επιλέξτε ένα έγκυρο εύρος ημερομηνιών έως 62 ημέρες.",
        "ro": "Alegeți un interval de date valid de cel mult 62 de zile.",
    }.get(language, original)
    if scope and scope.first and scope.last:
        message += f" ({scope.first} → {scope.last})"
    return message


def reply_note(language: str, problem: Exception) -> str:
    """The note shown with a repeated question, from a ReplyProblem."""
    note = problem.args[0]
    if language == "en" or not isinstance(note, ReplyText):
        return str(note)
    if note.key in ("missing_answer", "missing_dates"):
        return labels(language)[note.key]
    return ui_text(language, note.key, **note.values)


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
    "check_traffic": {"en": "Checking traffic", "sl": "Preverjam promet", "hu": "A forgalom ellenőrzése",
                      "de": "Verkehr wird geprüft", "it": "Controllo del traffico", "fr": "Vérification du trafic",
                      "tr": "Trafik kontrol ediliyor"},
    "compare_districts": {"en": "Comparing districts", "sl": "Primerjam četrti", "hu": "Városrészek összehasonlítása",
                          "de": "Stadtteile werden verglichen", "it": "Confronto dei quartieri",
                          "fr": "Comparaison des quartiers", "tr": "Semtler karşılaştırılıyor"},
    "check_data_quality": {"en": 'Checking data quality', "sl": 'Preverjam kakovost podatkov', "hu": 'Az adatminőség ellenőrzése', "de": 'Datenqualität wird geprüft', "it": 'Controllo della qualità dei dati', "fr": 'Vérification de la qualité des données', "tr": 'Veri kalitesi kontrol ediliyor', "el": 'Έλεγχος ποιότητας δεδομένων', "ro": 'Verific calitatea datelor'},
    "summarize_traffic": {"en": 'Summarizing traffic', "sl": 'Povzemam promet', "hu": 'A forgalom összegzése', "de": 'Verkehr wird zusammengefasst', "it": 'Riepilogo del traffico', "fr": 'Synthèse du trafic', "tr": 'Trafik özetleniyor', "el": 'Σύνοψη κυκλοφορίας', "ro": 'Rezum traficul'},
    "describe_places": {"en": 'Looking up places', "sl": 'Iščem kraje', "hu": 'Helyek keresése', "de": 'Orte werden nachgeschlagen', "it": 'Ricerca dei luoghi', "fr": 'Recherche des lieux', "tr": 'Yerler aranıyor', "el": 'Αναζήτηση τοποθεσιών', "ro": 'Caut locurile'},
    "air_overview": {"en": "Reviewing the air overall", "sl": "Pregledujem zrak na splošno", "hu": "A levegő általános áttekintése",
                     "de": "Luft wird insgesamt geprüft", "it": "Panoramica dell'aria", "fr": "Vue d'ensemble de l'air",
                     "tr": "Havaya genel bakış"},
    "describe_data": {"en": "Describing the data", "sl": "Opisujem podatke", "hu": "Az adatok leírása", "de": "Daten werden beschrieben",
                      "it": "Descrizione dei dati", "fr": "Description des données", "tr": "Veriler açıklanıyor"},
    "declined": {
        "en": "The language model's safety filter blocked that message, so I can't answer it. Please put it another way, "
              "or ask me about the air, traffic, places or datasets in Murska Sobota.",
        "sl": "Varnostni filter jezikovnega modela je to sporočilo blokiral, zato nanj ne morem odgovoriti. Vprašajte "
              "drugače ali me vprašajte o zraku, prometu, krajih ali podatkovnih zbirkah v Murski Soboti.",
        "hu": "A nyelvi modell biztonsági szűrője blokkolta ezt az üzenetet, ezért nem tudok rá válaszolni. Kérjük, "
              "fogalmazza meg másképp, vagy kérdezzen a muraszombati levegőről, forgalomról, helyekről vagy adatkészletekről.",
        "de": "Der Sicherheitsfilter des Sprachmodells hat diese Nachricht blockiert, deshalb kann ich sie nicht "
              "beantworten. Bitte formulieren Sie sie anders oder fragen Sie mich nach Luft, Verkehr, Orten oder "
              "Datensätzen in Murska Sobota.",
        "it": "Il filtro di sicurezza del modello linguistico ha bloccato questo messaggio, quindi non posso "
              "rispondere. Lo riformuli, per favore, oppure mi chieda dell'aria, del traffico, dei luoghi o dei dati "
              "di Murska Sobota.",
        "fr": "Le filtre de sécurité du modèle de langue a bloqué ce message, je ne peux donc pas y répondre. Veuillez "
              "le reformuler, ou interrogez-moi sur l'air, la circulation, les lieux ou les données de Murska Sobota.",
        "tr": "Dil modelinin güvenlik filtresi bu mesajı engelledi, bu yüzden yanıtlayamıyorum. Lütfen farklı bir "
              "şekilde sorun ya da Murska Sobota'daki hava, trafik, yerler veya veri kümeleri hakkında soru sorun."},
    "timed_out": {"en": "That took too long, so I stopped. Please try again.",
                  "sl": "To je trajalo predolgo, zato sem prekinil. Poskusite znova.",
                  "hu": "Ez túl sokáig tartott, ezért leállítottam. Kérjük, próbálja újra.",
                  "de": "Das hat zu lange gedauert, deshalb habe ich abgebrochen. Bitte versuchen Sie es erneut.",
                  "it": "Ci è voluto troppo tempo, quindi ho interrotto. Riprovi.",
                  "fr": "La réponse prenait trop de temps, j'ai donc arrêté. Veuillez réessayer.",
                  "tr": "Çok uzun sürdü, bu yüzden durdurdum. Lütfen tekrar deneyin."},
    "preparing": {"en": "Preparing answer", "sl": "Pripravljam odgovor", "hu": "A válasz elkészítése",
                  "de": "Antwort wird vorbereitet", "it": "Preparazione della risposta", "fr": "Préparation de la réponse",
                  "tr": "Yanıt hazırlanıyor"},
    "not_understood": {
        "en": "The request could not be understood reliably. Please rephrase it.",
        "sl": "Vprašanja ni bilo mogoče zanesljivo razumeti. Prosimo, preoblikujte ga.",
        "hu": "A kérdést nem sikerült megbízhatóan értelmezni. Kérjük, fogalmazza meg másképp.",
        "de": "Die Anfrage konnte nicht zuverlässig verstanden werden. Bitte formulieren Sie sie um.",
        "it": "Non è stato possibile comprendere la richiesta in modo affidabile. La riformuli, per favore.",
        "fr": "La demande n'a pas pu être comprise de manière fiable. Veuillez la reformuler.",
        "tr": "Soru güvenilir şekilde anlaşılamadı. Lütfen farklı bir şekilde sorun."},
    "no_answer": {
        "en": "The agent could not answer this reliably. Try a more specific question.",
        "sl": "Agent na to ni mogel zanesljivo odgovoriti. Poskusite z bolj natančnim vprašanjem.",
        "hu": "Az asszisztens erre nem tudott megbízhatóan válaszolni. Próbáljon pontosabb kérdést feltenni.",
        "de": "Der Agent konnte das nicht zuverlässig beantworten. Versuchen Sie eine genauere Frage.",
        "it": "L'agente non è riuscito a rispondere in modo affidabile. Provi con una domanda più precisa.",
        "fr": "L'agent n'a pas pu répondre de manière fiable. Essayez une question plus précise.",
        "tr": "Asistan buna güvenilir bir yanıt veremedi. Daha belirli bir soru deneyin."},
    "model_problem": {
        "en": "{detail}",
        "sl": "Jezikovni model ni na voljo. Podrobnosti: {detail}",
        "hu": "A nyelvi modell nem érhető el. Részletek: {detail}",
        "de": "Das Sprachmodell ist nicht verfügbar. Details: {detail}",
        "it": "Il modello linguistico non è disponibile. Dettagli: {detail}",
        "fr": "Le modèle de langage n'est pas disponible. Détails : {detail}",
        "tr": "Dil modeli kullanılamıyor. Ayrıntılar: {detail}"},
    "model_not_set_up": {
        "en": "The language model is not set up.", "sl": "Jezikovni model ni nastavljen.",
        "hu": "A nyelvi modell nincs beállítva.", "de": "Das Sprachmodell ist nicht eingerichtet.",
        "it": "Il modello linguistico non è configurato.", "fr": "Le modèle de langage n'est pas configuré.",
        "tr": "Dil modeli ayarlanmamış."},
    "rate_limited": {
        "en": "Too many questions in a short time. Please wait {seconds} seconds.",
        "sl": "Preveč vprašanj v kratkem času. Počakajte {seconds} s.",
        "hu": "Túl sok kérdés rövid idő alatt. Kérjük, várjon {seconds} másodpercet.",
        "de": "Zu viele Fragen in kurzer Zeit. Bitte warten Sie {seconds} Sekunden.",
        "it": "Troppe domande in poco tempo. Attenda {seconds} secondi.",
        "fr": "Trop de questions en peu de temps. Veuillez patienter {seconds} secondes.",
        "tr": "Kısa sürede çok fazla soru soruldu. Lütfen {seconds} saniye bekleyin."},
    "assumed": {"en": "(assumed)", "sl": "(privzeto)", "hu": "(feltételezett)", "de": "(angenommen)",
                "it": "(presunto)", "fr": "(supposée)", "tr": "(varsayıldı)"},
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
               "it": "La richiesta non è riuscita. Riprovi.", "fr": "La demande a échoué. Veuillez réessayer.",
               "tr": "İstek başarısız oldu. Lütfen tekrar deneyin."},
    "english_only": {lang: "This demo currently supports English. Please ask your question in English." for lang in LANGUAGES},
    "unsupported_language": {
        "en": "I can chat in English, Slovenian, Hungarian, German, Italian, French, Turkish, Greek and Romanian. Please ask in one of these.",
        "sl": "Pogovarjam se lahko v angleščini, slovenščini, madžarščini, nemščini, italijanščini, francoščini, turščini, grščini in romunščini.",
        "hu": "Angolul, szlovénul, magyarul, németül, olaszul, franciául, törökül, görögül és románul tudok beszélgetni.",
        "de": "Ich kann auf Englisch, Slowenisch, Ungarisch, Deutsch, Italienisch, Französisch, Türkisch, Griechisch und Rumänisch antworten.",
        "it": "Posso conversare in inglese, sloveno, ungherese, tedesco, italiano, francese, turco, greco e rumeno.",
        "fr": "Je peux discuter en anglais, slovène, hongrois, allemand, italien, français, turc, grec et roumain.",
        "tr": "İngilizce, Slovence, Macarca, Almanca, İtalyanca, Fransızca, Türkçe, Yunanca ve Romence konuşabilirim.",
        "el": "Μπορώ να συνομιλήσω στα αγγλικά, σλοβενικά, ουγγρικά, γερμανικά, ιταλικά, γαλλικά, τουρκικά, ελληνικά και ρουμανικά.",
        "ro": "Pot conversa în engleză, slovenă, maghiară, germană, italiană, franceză, turcă, greacă și română."},
    "week_range": {
        "en": "Please choose a week within the last year of data.",
        "sl": "Izberite teden v zadnjem letu podatkov.",
        "hu": "Válasszon egy hetet az adatok utolsó évéből.",
        "de": "Bitte wählen Sie eine Woche aus dem letzten Jahr der Daten.",
        "it": "Scelga una settimana dell'ultimo anno di dati.",
        "fr": "Choisissez une semaine dans la dernière année de données.",
        "tr": "Verinin son bir yılından bir hafta seçin.",
        "el": "Επιλέξτε μια εβδομάδα μέσα στον τελευταίο χρόνο των δεδομένων.",
        "ro": "Alegeți o săptămână din ultimul an de date.",
    },
    "too_far_back": {
        "en": "There are no readings that far back: the data covers {first} to {last}.",
        "sl": "Tako daleč nazaj ni meritev: podatki zajemajo obdobje {first} – {last}.",
        "hu": "Ilyen régről nincsenek mérések: az adatok időszaka {first} – {last}.",
        "de": "So weit zurück gibt es keine Messwerte: Die Daten reichen von {first} bis {last}.",
        "it": "Non ci sono misure così indietro nel tempo: i dati vanno dal {first} al {last}.",
        "fr": "Il n'y a pas de mesures aussi anciennes : les données vont du {first} au {last}.",
        "tr": "O kadar eski ölçüm yok: veriler {first} – {last} aralığını kapsıyor.",
        "el": "Δεν υπάρχουν μετρήσεις τόσο παλιά: τα δεδομένα καλύπτουν το διάστημα {first} – {last}.",
        "ro": "Nu există măsurători atât de vechi: datele acoperă intervalul {first} – {last}.",
    },
    "both_dates": {
        "en": "Please give both a start date and an end date.",
        "sl": "Navedite začetni in končni datum.",
        "hu": "Adja meg a kezdő és a záró dátumot is.",
        "de": "Bitte geben Sie Start- und Enddatum an.",
        "it": "Indichi sia la data iniziale sia quella finale.",
        "fr": "Indiquez la date de début et la date de fin.",
        "tr": "Lütfen hem başlangıç hem bitiş tarihini verin.",
        "el": "Δώστε και ημερομηνία έναρξης και ημερομηνία λήξης.",
        "ro": "Indicați atât data de început, cât și data de sfârșit.",
    },
    "reversed": {
        "en": "The end date ({end}) is before the start date ({start}). Please choose the dates again.",
        "sl": "Končni datum ({end}) je pred začetnim ({start}). Ponovno izberite datuma.",
        "hu": "A záró dátum ({end}) a kezdő dátum ({start}) előtt van. Válassza ki újra a dátumokat.",
        "de": "Das Enddatum ({end}) liegt vor dem Startdatum ({start}). Bitte wählen Sie die Daten neu.",
        "it": "La data finale ({end}) precede quella iniziale ({start}). Selezioni di nuovo le date.",
        "fr": "La date de fin ({end}) précède la date de début ({start}). Choisissez à nouveau les dates.",
        "tr": "Bitiş tarihi ({end}) başlangıç tarihinden ({start}) önce. Lütfen tarihleri yeniden seçin.",
        "el": "Η ημερομηνία λήξης ({end}) είναι πριν από την ημερομηνία έναρξης ({start}). Επιλέξτε ξανά τις ημερομηνίες.",
        "ro": "Data de sfârșit ({end}) este înaintea datei de început ({start}). Alegeți din nou datele.",
    },
    "too_long": {
        "en": "That range has {days} days; I can analyse at most {max} days at a time. Please choose a shorter range.",
        "sl": "Ta razpon obsega {days} dni; hkrati lahko analiziram največ {max} dni. Izberite krajši razpon.",
        "hu": "Ez a tartomány {days} napos; egyszerre legfeljebb {max} napot tudok elemezni. Válasszon rövidebbet.",
        "de": "Dieser Zeitraum umfasst {days} Tage; ich kann höchstens {max} Tage auf einmal auswerten. Bitte wählen Sie einen kürzeren.",
        "it": "L'intervallo è di {days} giorni; posso analizzarne al massimo {max} alla volta. Scelga un intervallo più breve.",
        "fr": "Cette période compte {days} jours ; je peux en analyser au maximum {max} à la fois. Choisissez une période plus courte.",
        "tr": "Bu aralık {days} gün; bir seferde en fazla {max} gün analiz edebilirim. Daha kısa bir aralık seçin.",
        "el": "Το διάστημα έχει {days} ημέρες· μπορώ να αναλύσω το πολύ {max} ημέρες κάθε φορά. Επιλέξτε μικρότερο διάστημα.",
        "ro": "Intervalul are {days} zile; pot analiza cel mult {max} zile o dată. Alegeți un interval mai scurt.",
    },
    "outside": {
        "en": "There are no readings in that range: the data covers {first} to {last}.",
        "sl": "V tem razponu ni meritev: podatki zajemajo obdobje {first} – {last}.",
        "hu": "Ebben a tartományban nincsenek mérések: az adatok időszaka {first} – {last}.",
        "de": "In diesem Zeitraum gibt es keine Messwerte: Die Daten reichen von {first} bis {last}.",
        "it": "Non ci sono misure in questo intervallo: i dati vanno dal {first} al {last}.",
        "fr": "Il n'y a pas de mesures sur cette période : les données vont du {first} au {last}.",
        "tr": "Bu aralıkta ölçüm yok: veriler {first} – {last} aralığını kapsıyor.",
        "el": "Δεν υπάρχουν μετρήσεις σε αυτό το διάστημα: τα δεδομένα καλύπτουν το διάστημα {first} – {last}.",
        "ro": "Nu există măsurători în acest interval: datele acoperă intervalul {first} – {last}.",
    },
    "wrong_option": {
        "en": "That option does not belong to this question.",
        "sl": "Ta možnost ne spada k temu vprašanju.",
        "hu": "Ez a lehetőség nem ehhez a kérdéshez tartozik.",
        "de": "Diese Option gehört nicht zu dieser Frage.",
        "it": "Questa opzione non appartiene a questa domanda.",
        "fr": "Cette option ne correspond pas à cette question.",
        "tr": "Bu seçenek bu soruya ait değil.",
        "el": "Αυτή η επιλογή δεν ανήκει σε αυτή την ερώτηση.",
        "ro": "Această opțiune nu aparține acestei întrebări.",
    },
    "weeks_ago": {
        "en": "the 7-day week {weeks} weeks before the most recent 7 days with data",
        "sl": "7-dnevni teden, {weeks} tednov pred zadnjimi 7 dnevi s podatki",
        "hu": "a legutóbbi 7 adatnap előtti {weeks}. hét",
        "de": "die 7-Tage-Woche {weeks} Wochen vor den letzten 7 Tagen mit Daten",
        "it": "la settimana di 7 giorni {weeks} settimane prima degli ultimi 7 giorni con dati",
        "fr": "la semaine de 7 jours située {weeks} semaines avant les 7 derniers jours de données",
        "tr": "verideki son 7 günden {weeks} hafta önceki 7 günlük dönem",
        "el": "η εβδομάδα 7 ημερών, {weeks} εβδομάδες πριν από τις πιο πρόσφατες 7 ημέρες με δεδομένα",
        "ro": "săptămâna de 7 zile cu {weeks} săptămâni înaintea celor mai recente 7 zile cu date",
    },
}

# Greek and Romanian, kept together so each message above stays readable.
_UI_EL_RO = {
    "scope": ("Έλεγχος διαθέσιμων δεδομένων", "Verific datele disponibile"),
    "understanding": ("Κατανόηση του ερωτήματός σας", "Înțeleg întrebarea dumneavoastră"),
    "thinking": ("Σκέφτομαι", "Mă gândesc"),
    "replying": ("Απαντώ", "Răspund"),
    "find_sensors": ("Αναζήτηση αισθητήρων", "Caut senzori"),
    "summarize_air_quality": ("Σύνοψη ποιότητας αέρα", "Rezum calitatea aerului"),
    "compare_sensors": ("Σύγκριση αισθητήρων", "Compar senzorii"),
    "check_traffic": ("Έλεγχος κυκλοφορίας", "Verific traficul"),
    "compare_districts": ("Σύγκριση συνοικιών", "Compar cartierele"),
    "preparing": ("Προετοιμασία απάντησης", "Pregătesc răspunsul"),
    "air_overview": ("Γενική εικόνα του αέρα", "Privire de ansamblu asupra aerului"),
    "describe_data": ("Περιγραφή των δεδομένων", "Descriu datele"),
    "declined": ("Το φίλτρο ασφαλείας του γλωσσικού μοντέλου μπλόκαρε αυτό το μήνυμα, οπότε δεν μπορώ να απαντήσω. "
                 "Διατυπώστε το διαφορετικά ή ρωτήστε με για τον αέρα, την κυκλοφορία, τα μέρη ή τα σύνολα δεδομένων "
                 "στη Murska Sobota.",
                 "Filtrul de siguranță al modelului lingvistic a blocat acest mesaj, așa că nu pot răspunde. "
                 "Reformulați-l, vă rog, sau întrebați-mă despre aer, trafic, locuri sau seturile de date din "
                 "Murska Sobota."),
    "timed_out": ("Πήρε πολύ χρόνο και διέκοψα. Δοκιμάστε ξανά.",
                  "A durat prea mult, așa că am oprit. Încercați din nou."),
    "not_understood": ("Δεν ήταν δυνατό να κατανοηθεί αξιόπιστα το ερώτημα. Διατυπώστε το διαφορετικά.",
                       "Întrebarea nu a putut fi înțeleasă în mod sigur. Reformulați-o, vă rog."),
    "no_answer": ("Ο βοηθός δεν μπόρεσε να απαντήσει αξιόπιστα. Δοκιμάστε μια πιο συγκεκριμένη ερώτηση.",
                  "Asistentul nu a putut răspunde în mod sigur. Încercați o întrebare mai precisă."),
    "model_problem": ("Το γλωσσικό μοντέλο δεν είναι διαθέσιμο. Λεπτομέρειες: {detail}",
                      "Modelul lingvistic nu este disponibil. Detalii: {detail}"),
    "model_not_set_up": ("Το γλωσσικό μοντέλο δεν έχει ρυθμιστεί.", "Modelul lingvistic nu este configurat."),
    "rate_limited": ("Πάρα πολλές ερωτήσεις σε μικρό διάστημα. Περιμένετε {seconds} δευτερόλεπτα.",
                     "Prea multe întrebări într-un timp scurt. Așteptați {seconds} secunde."),
    "assumed": ("(υποτέθηκε)", "(presupusă)"),
    "agent_failed": ("Ο βοηθός απέτυχε: {error}.", "Asistentul a eșuat: {error}."),
    "stale_reply": ("Αυτή η ερώτηση δεν είναι πια ανοιχτή (έχει ήδη απαντηθεί ή αντικατασταθεί), οπότε δεν εκτελέστηκε τίποτα.",
                    "Această întrebare nu mai este deschisă (a primit deja răspuns sau a fost înlocuită), așa că nu s-a executat nimic."),
    "fallback_intro": ("Δεν μπόρεσα να διατυπώσω αξιόπιστη απάντηση, οπότε ακολουθούν τα αποτελέσματα που υπολογίστηκαν από τα δεδομένα:",
                       "Nu am putut formula un răspuns sigur, așa că iată rezultatele calculate din date:"),
    "failed": ("Το αίτημα απέτυχε. Δοκιμάστε ξανά.", "Cererea a eșuat. Încercați din nou."),
}
for _key, (_el, _ro) in _UI_EL_RO.items():
    _UI[_key].update(el=_el, ro=_ro)

_UI["get_air_quality_standards"] = {
    "en": "Checking official air quality standards", "sl": "Preverjam uradne standarde kakovosti zraka",
    "hu": "Hivatalos levegőminőségi előírások ellenőrzése", "de": "Offizielle Luftqualitätsstandards prüfen",
    "it": "Verifica degli standard ufficiali di qualità dell'aria", "fr": "Vérification des normes officielles de qualité de l'air",
    "tr": "Resmî hava kalitesi standartları kontrol ediliyor", "el": "Έλεγχος επίσημων προτύπων ποιότητας αέρα",
    "ro": "Verificarea standardelor oficiale de calitate a aerului",
}


def ui_text(language: str | None, key: str, **values: str) -> str:
    """Server-written text in the page/answer language; English when the language or the key is unknown
    (an unknown key, e.g. a newly registered tool without a label yet, is shown as the key itself)."""
    table = _UI.get(key)
    if table is None:
        return key
    return table.get(language or "en", table["en"]).format(**values)
