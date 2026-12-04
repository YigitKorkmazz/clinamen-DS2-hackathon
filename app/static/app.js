// clinamen — chat UI. Conversations are kept in localStorage on this device;
// the server keeps the model's context per session_id.
(() => {
  const STORE = "clinamen.chats.v1";
  const SERIES = ["#1e5f66", "#b5601c", "#6d5ba8", "#c0507a", "#3f78b5", "#6b8e3a", "#2c9aa8", "#a27a12"];
  const LIMIT = "#a33a2a";
  const $ = (id) => document.getElementById(id);
  const app = $("app");

  // ---- interface language ------------------------------------------------------
  // Every user-visible interface string lives here, for every supported language.
  // A value is a string, or {one, two, few, many, other} chosen by Intl.PluralRules
  // with vars.n. {name} placeholders are filled by i18n(); callers escape the result.
  // Answers, follow-ups and clarification texts come localized from the server.
  const LANGS = ["en", "sl", "hu", "de", "it", "fr", "tr", "el", "ro"];
  const NATIVE = { en: "English", sl: "Slovenščina", hu: "Magyar", de: "Deutsch", it: "Italiano", fr: "Français", tr: "Türkçe", el: "Ελληνικά", ro: "Română" };
  const LANG_STORE = "clinamen.language.v1";
  const STRINGS = {
    en: {
      langLabel: "Language",
      sidebar: "Chats",
      closeHistory: "Close chat history",
      openHistory: "Open chat history",
      newChat: "New chat",
      historyNav: "Chat history",
      recent: "Recent",
      historyEmpty: "Your conversations will be kept here, on this device.",
      newConversation: "New conversation",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "What is the air like<br><em>where you live?</em>",
      ledeMany: "Ask in your own words, in any of these languages: {languages}.",
      ledeOne: "Ask in {language}, in your own words.",
      ledeAny: "Ask in your own words, in your language.",
      ledeTail: "Every answer is computed from the pilot's sensor data and shows where its numbers came from.",
      suggestions: [
        "Which sensor had the highest PM10 in the most recent week?",
        "Was the air in Rakičan within EU limits recently?",
        "Compare NO2 across all sensors between 2026-11-08 and 2026-11-14",
        "Where was the air worst in the most recent week?",
      ],
      suggestionsLive: [
        "Which sensor had the highest PM10 in the most recent week?",
        "Which sensors have data problems?",
        "How busy was the traffic from 2026-10-26 to 2026-11-01?",
        "Which bike stations are in Murska Sobota?",
      ],
      inputLabel: "Your question",
      placeholder: "Ask about air quality…",
      placeholderChoose: "Choose an option above, or type your answer…",
      send: "Send",
      deleteChat: "Delete chat",
      deleteNamed: "Delete “{title}”",
      confirmDelete: "Delete “{title}”? This cannot be undone.",
      from: "From",
      to: "To",
      continue: "Continue",
      yourAnswer: "Your answer",
      chooseHint: "Choose an option, or type your answer below.",
      dataRange: "Available data",
      missingDates: "Please choose both dates.",
      reversedDates: "The end date is before the start date.",
      missingAnswer: "Please type your answer.",
      dateRangeShown: "{start} to {end}",
      dataNotes: "Data notes",
      suggestedNext: "Suggested next questions",
      exploreFurther: "Explore further",
      choicePeriod: "Period",
      choiceMetric: "Ranked by",
      choicePollutant: "Pollutant",
      choiceSensor: "Sensor",
      thinking: "Thinking",
      agentActivity: "Agent activity",
      stepDone: "Done",
      stepError: "Needs attention",
      stepStopped: "Stopped",
      stepRunning: "Running",
      noValues: "No values to plot.",
      chartLabel: { one: "{title} for {n} sensor", other: "{title} for {n} sensors" },
      analysisDetails: "Analysis details",
      computedFacts: "Computed facts",
      sensors: "Sensors",
      colId: "ID",
      colName: "Name",
      colArea: "Area",
      dataSources: "Data sources",
      colDataset: "Dataset",
      colRecords: "Records",
      recordsOf: "{records} of {total}",
      partial: "partial",
      answerChecks: "Answer checks",
      answerChecksNote: "The first draft of this answer failed these checks and was rewritten:",
      agentSteps: "Agent steps",
      activity: "Activity",
      dataBehind: "Data behind the answer",
      detailsSummary: { one: "Data & agent details · {n} source", other: "Data & agent details · {n} sources" },
      noSources: "No data sources were used.",
      errServerStatus: "The server answered {status}.",
      errRequestFailed: "The request failed.",
      errConnectionEnded: "The connection ended before an answer arrived.",
      errWrapped: "Something went wrong: {message} You can try again.",
      mapUnavailable: "Sensor locations are unavailable: no valid coordinates were provided.",
      mapOpenStreet: "{name} — open street map in a new tab",
      mapTitle: "Sensor locations",
      mapCaption: "Select a marker for details. Sensor links open the street map in a new tab.",
      mapRegion: { one: "Street map with {n} sensor", other: "Street map with {n} sensors" },
      mapLegend: "Sensors on the map",
      mapMissing: {
        one: "{n} sensor has no valid coordinates and is not plotted.",
        other: "{n} sensors have no valid coordinates and are not plotted.",
      },
      mapLoadFailed: "The street map could not load. You can still open sensors using the links below.",
      mapMarker: "{name} — sensor details",
      mapOpenOsm: "Open in OpenStreetMap",
      mapAttribution: "{osm} contributors",
      contextLost: "The earlier conversation is no longer available on the server, so this answer does not use it.",
    },
    sl: {
      langLabel: "Jezik",
      sidebar: "Pogovori",
      closeHistory: "Zapri zgodovino pogovorov",
      openHistory: "Odpri zgodovino pogovorov",
      newChat: "Nov pogovor",
      historyNav: "Zgodovina pogovorov",
      recent: "Nedavno",
      historyEmpty: "Vaši pogovori bodo shranjeni tukaj, v tej napravi.",
      newConversation: "Nov pogovor",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Kakšen je zrak<br><em>tam, kjer živite?</em>",
      ledeMany: "Vprašajte s svojimi besedami v enem od teh jezikov: {languages}.",
      ledeOne: "Vprašajte s svojimi besedami (jezik: {language}).",
      ledeAny: "Vprašajte s svojimi besedami, v svojem jeziku.",
      ledeTail: "Vsak odgovor je izračunan iz podatkov senzorjev pilotnega projekta in pokaže, od kod izvirajo njegove številke.",
      suggestions: [
        "Kateri senzor je v zadnjem tednu izmeril najvišjo vrednost PM10?",
        "Ali je bil zrak v kraju Rakičan v zadnjem času znotraj mejnih vrednosti EU?",
        "Primerjajte vrednosti NO2 na vseh senzorjih med 2026-11-08 in 2026-11-14",
        "Kje je bil zrak v zadnjem tednu najslabši?",
      ],
      suggestionsLive: [
        "Kateri senzor je v zadnjem tednu izmeril najvišjo vrednost PM10?",
        "Pri katerih senzorjih so težave s podatki?",
        "Kako gost je bil promet od 2026-10-26 do 2026-11-01?",
        "Katere postaje za izposojo koles so v Murski Soboti?",
      ],
      inputLabel: "Vaše vprašanje",
      placeholder: "Vprašajte o kakovosti zraka…",
      placeholderChoose: "Izberite možnost zgoraj ali vnesite svoj odgovor…",
      send: "Pošlji",
      deleteChat: "Izbriši pogovor",
      deleteNamed: "Izbriši »{title}«",
      confirmDelete: "Želite izbrisati pogovor »{title}«? Tega dejanja ni mogoče razveljaviti.",
      from: "Od",
      to: "Do",
      continue: "Nadaljuj",
      yourAnswer: "Vaš odgovor",
      chooseHint: "Izberite možnost ali spodaj vnesite odgovor.",
      dataRange: "Razpoložljivi podatki",
      missingDates: "Izberite oba datuma.",
      reversedDates: "Končni datum je pred začetnim datumom.",
      missingAnswer: "Vnesite odgovor.",
      dateRangeShown: "od {start} do {end}",
      dataNotes: "Opombe k podatkom",
      suggestedNext: "Predlagana nadaljnja vprašanja",
      exploreFurther: "Raziščite naprej",
      choicePeriod: "Obdobje",
      choiceMetric: "Razvrščeno po",
      choicePollutant: "Onesnaževalo",
      choiceSensor: "Senzor",
      thinking: "Razmišljam",
      agentActivity: "Dejavnost agenta",
      stepDone: "Končano",
      stepError: "Potrebna je pozornost",
      stepStopped: "Ustavljeno",
      stepRunning: "V teku",
      noValues: "Ni vrednosti za prikaz.",
      chartLabel: {
        one: "{title} za {n} senzor", two: "{title} za {n} senzorja",
        few: "{title} za {n} senzorje", other: "{title} za {n} senzorjev",
      },
      analysisDetails: "Podrobnosti analize",
      computedFacts: "Izračunana dejstva",
      sensors: "Senzorji",
      colId: "ID",
      colName: "Ime",
      colArea: "Območje",
      dataSources: "Viri podatkov",
      colDataset: "Podatkovni niz",
      colRecords: "Zapisi",
      recordsOf: "{records} od {total}",
      partial: "delno",
      answerChecks: "Preverjanje odgovora",
      answerChecksNote: "Prvi osnutek tega odgovora ni prestal teh preverjanj, zato je bil napisan na novo:",
      agentSteps: "Koraki agenta",
      activity: "Dejavnost",
      dataBehind: "Podatki, na katerih temelji odgovor",
      detailsSummary: {
        one: "Podrobnosti o podatkih in agentu · {n} vir", two: "Podrobnosti o podatkih in agentu · {n} vira",
        few: "Podrobnosti o podatkih in agentu · {n} viri", other: "Podrobnosti o podatkih in agentu · {n} virov",
      },
      noSources: "Uporabljen ni bil noben vir podatkov.",
      errServerStatus: "Strežnik je vrnil kodo {status}.",
      errRequestFailed: "Zahteva ni uspela.",
      errConnectionEnded: "Povezava se je prekinila, preden je prispel odgovor.",
      errWrapped: "Prišlo je do napake: {message} Poskusite znova.",
      mapUnavailable: "Lokacije senzorjev niso na voljo, ker ni veljavnih koordinat.",
      mapOpenStreet: "{name} – odpri ulični zemljevid v novem zavihku",
      mapTitle: "Lokacije senzorjev",
      mapCaption: "Za podrobnosti izberite oznako. Povezave senzorjev odprejo ulični zemljevid v novem zavihku.",
      mapRegion: {
        one: "Ulični zemljevid z {n} senzorjem", two: "Ulični zemljevid z {n} senzorjema",
        few: "Ulični zemljevid z {n} senzorji", other: "Ulični zemljevid z {n} senzorji",
      },
      mapLegend: "Senzorji na zemljevidu",
      mapMissing: {
        one: "{n} senzor nima veljavnih koordinat, zato ga ni na zemljevidu.",
        two: "{n} senzorja nimata veljavnih koordinat, zato ju ni na zemljevidu.",
        few: "{n} senzorji nimajo veljavnih koordinat, zato jih ni na zemljevidu.",
        other: "{n} senzorjev nima veljavnih koordinat, zato jih ni na zemljevidu.",
      },
      mapLoadFailed: "Uličnega zemljevida ni bilo mogoče naložiti. Senzorje lahko še vedno odprete prek spodnjih povezav.",
      mapMarker: "{name} – podrobnosti senzorja",
      mapOpenOsm: "Odpri v OpenStreetMap",
      mapAttribution: "sodelujoči pri {osm}",
      contextLost: "Prejšnji pogovor na strežniku ni več na voljo, zato ga ta odgovor ne upošteva.",
    },
    hu: {
      langLabel: "Nyelv",
      sidebar: "Beszélgetések",
      closeHistory: "Beszélgetési előzmények bezárása",
      openHistory: "Beszélgetési előzmények megnyitása",
      newChat: "Új beszélgetés",
      historyNav: "Beszélgetési előzmények",
      recent: "Legutóbbiak",
      historyEmpty: "Beszélgetéseit itt, ezen az eszközön tároljuk.",
      newConversation: "Új beszélgetés",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Milyen a levegő<br><em>ott, ahol Ön él?</em>",
      ledeMany: "Kérdezzen saját szavaival, a következő nyelvek egyikén: {languages}.",
      ledeOne: "Kérdezzen saját szavaival (nyelv: {language}).",
      ledeAny: "Kérdezzen saját szavaival, a saját nyelvén.",
      ledeTail: "Minden válasz a kísérleti projekt szenzoradataiból készül, és megmutatja, honnan származnak a benne szereplő számok.",
      suggestions: [
        "Melyik szenzor mérte a legmagasabb PM10-értéket a legutóbbi héten?",
        "Az utóbbi időben az EU-határértékeken belül maradt a levegő Rakičan területén?",
        "Hasonlítsa össze az összes szenzor NO2-értékeit 2026-11-08 és 2026-11-14 között",
        "Hol volt a legrosszabb a levegő a legutóbbi héten?",
      ],
      suggestionsLive: [
        "Melyik szenzor mérte a legmagasabb PM10-értéket a legutóbbi héten?",
        "Mely szenzoroknál vannak adatproblémák?",
        "Mekkora volt a forgalom 2026-10-26 és 2026-11-01 között?",
        "Milyen kerékpárkölcsönző állomások vannak Muraszombatban?",
      ],
      inputLabel: "Az Ön kérdése",
      placeholder: "Kérdezzen a levegőminőségről…",
      placeholderChoose: "Válasszon egy lehetőséget fent, vagy írja be a válaszát…",
      send: "Küldés",
      deleteChat: "Beszélgetés törlése",
      deleteNamed: "„{title}” törlése",
      confirmDelete: "Törli ezt a beszélgetést: „{title}”? Ez a művelet nem vonható vissza.",
      from: "Kezdő dátum",
      to: "Záró dátum",
      continue: "Tovább",
      yourAnswer: "Az Ön válasza",
      chooseHint: "Válasszon egy lehetőséget, vagy írja be lent a válaszát.",
      dataRange: "Elérhető adatok",
      missingDates: "Kérjük, válassza ki mindkét dátumot.",
      reversedDates: "A záró dátum korábbi, mint a kezdő dátum.",
      missingAnswer: "Kérjük, írja be a válaszát.",
      dateRangeShown: "{start} – {end}",
      dataNotes: "Megjegyzések az adatokhoz",
      suggestedNext: "Javasolt további kérdések",
      exploreFurther: "Kérdezzen tovább",
      choicePeriod: "Időszak",
      choiceMetric: "Rangsorolás alapja",
      choicePollutant: "Szennyezőanyag",
      choiceSensor: "Szenzor",
      thinking: "Gondolkodom",
      agentActivity: "Az ügynök tevékenysége",
      stepDone: "Kész",
      stepError: "Figyelmet igényel",
      stepStopped: "Leállítva",
      stepRunning: "Folyamatban",
      noValues: "Nincs megjeleníthető érték.",
      chartLabel: "{title} – {n} szenzor",
      analysisDetails: "Az elemzés részletei",
      computedFacts: "Kiszámított tények",
      sensors: "Szenzorok",
      colId: "Azonosító",
      colName: "Név",
      colArea: "Terület",
      dataSources: "Adatforrások",
      colDataset: "Adatkészlet",
      colRecords: "Rekordok",
      recordsOf: "{records} / {total}",
      partial: "részleges",
      answerChecks: "Válaszellenőrzés",
      answerChecksNote: "A válasz első változata nem felelt meg ezeknek az ellenőrzéseknek, ezért újraírtuk:",
      agentSteps: "Az ügynök lépései",
      activity: "Tevékenység",
      dataBehind: "A válasz mögötti adatok",
      detailsSummary: "Adatok és az ügynök részletei · {n} forrás",
      noSources: "Nem használtunk adatforrást.",
      errServerStatus: "A szerver válaszkódja: {status}.",
      errRequestFailed: "A kérés sikertelen volt.",
      errConnectionEnded: "A kapcsolat megszakadt, mielőtt a válasz megérkezett.",
      errWrapped: "Hiba történt: {message} Kérjük, próbálja újra.",
      mapUnavailable: "A szenzorok helye nem jeleníthető meg: nincsenek érvényes koordináták.",
      mapOpenStreet: "{name} – utcatérkép megnyitása új lapon",
      mapTitle: "Szenzorok helye",
      mapCaption: "A részletekért válasszon egy jelölőt. A szenzorlinkek új lapon nyitják meg az utcatérképet.",
      mapRegion: "Utcatérkép {n} szenzorral",
      mapLegend: "Szenzorok a térképen",
      mapMissing: "{n} szenzor nem jelenik meg a térképen, mert nincsenek érvényes koordinátái.",
      mapLoadFailed: "Az utcatérképet nem sikerült betölteni. A szenzorokat az alábbi linkeken továbbra is megnyithatja.",
      mapMarker: "{name} – szenzor részletei",
      mapOpenOsm: "Megnyitás az OpenStreetMapen",
      mapAttribution: "{osm} közreműködők",
      contextLost: "A korábbi beszélgetés már nem érhető el a szerveren, ezért ez a válasz nem veszi figyelembe.",
    },
    de: {
      langLabel: "Sprache",
      sidebar: "Unterhaltungen",
      closeHistory: "Chatverlauf schließen",
      openHistory: "Chatverlauf öffnen",
      newChat: "Neuer Chat",
      historyNav: "Chatverlauf",
      recent: "Zuletzt",
      historyEmpty: "Ihre Unterhaltungen werden hier auf diesem Gerät gespeichert.",
      newConversation: "Neue Unterhaltung",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Wie ist die Luft<br><em>dort, wo Sie leben?</em>",
      ledeMany: "Fragen Sie in eigenen Worten, in einer dieser Sprachen: {languages}.",
      ledeOne: "Fragen Sie in eigenen Worten (Sprache: {language}).",
      ledeAny: "Fragen Sie in eigenen Worten, in Ihrer Sprache.",
      ledeTail: "Jede Antwort wird aus den Sensordaten des Pilotprojekts berechnet und zeigt, woher ihre Zahlen stammen.",
      suggestions: [
        "Welcher Sensor hatte in der letzten Woche den höchsten PM10-Wert?",
        "Lag die Luft in Rakičan zuletzt innerhalb der EU-Grenzwerte?",
        "Vergleichen Sie NO2 an allen Sensoren zwischen 2026-11-08 und 2026-11-14",
        "Wo war die Luft in der letzten Woche am schlechtesten?",
      ],
      suggestionsLive: [
        "Welcher Sensor hatte in der letzten Woche den höchsten PM10-Wert?",
        "Bei welchen Sensoren gibt es Datenprobleme?",
        "Wie stark war der Verkehr von 2026-10-26 bis 2026-11-01?",
        "Welche Fahrradverleihstationen gibt es in Murska Sobota?",
      ],
      inputLabel: "Ihre Frage",
      placeholder: "Fragen Sie zur Luftqualität…",
      placeholderChoose: "Wählen Sie oben eine Option oder geben Sie Ihre Antwort ein…",
      send: "Senden",
      deleteChat: "Chat löschen",
      deleteNamed: "„{title}“ löschen",
      confirmDelete: "„{title}“ löschen? Dies kann nicht rückgängig gemacht werden.",
      from: "Von",
      to: "Bis",
      continue: "Weiter",
      yourAnswer: "Ihre Antwort",
      chooseHint: "Wählen Sie eine Option oder geben Sie unten Ihre Antwort ein.",
      dataRange: "Verfügbare Daten",
      missingDates: "Bitte wählen Sie beide Daten.",
      reversedDates: "Das Enddatum liegt vor dem Startdatum.",
      missingAnswer: "Bitte geben Sie Ihre Antwort ein.",
      dateRangeShown: "{start} bis {end}",
      dataNotes: "Hinweise zu den Daten",
      suggestedNext: "Vorgeschlagene Folgefragen",
      exploreFurther: "Weiter erkunden",
      choicePeriod: "Zeitraum",
      choiceMetric: "Sortiert nach",
      choicePollutant: "Schadstoff",
      choiceSensor: "Sensor",
      thinking: "Denke nach",
      agentActivity: "Aktivität des Agenten",
      stepDone: "Erledigt",
      stepError: "Erfordert Aufmerksamkeit",
      stepStopped: "Gestoppt",
      stepRunning: "Läuft",
      noValues: "Keine Werte zum Darstellen.",
      chartLabel: { one: "{title} für {n} Sensor", other: "{title} für {n} Sensoren" },
      analysisDetails: "Analysedetails",
      computedFacts: "Berechnete Fakten",
      sensors: "Sensoren",
      colId: "ID",
      colName: "Name",
      colArea: "Gebiet",
      dataSources: "Datenquellen",
      colDataset: "Datensatz",
      colRecords: "Einträge",
      recordsOf: "{records} von {total}",
      partial: "unvollständig",
      answerChecks: "Antwortprüfungen",
      answerChecksNote: "Der erste Entwurf dieser Antwort hat diese Prüfungen nicht bestanden und wurde neu geschrieben:",
      agentSteps: "Schritte des Agenten",
      activity: "Aktivität",
      dataBehind: "Daten hinter der Antwort",
      detailsSummary: { one: "Daten- und Agentendetails · {n} Quelle", other: "Daten- und Agentendetails · {n} Quellen" },
      noSources: "Es wurden keine Datenquellen verwendet.",
      errServerStatus: "Der Server antwortete mit dem Status {status}.",
      errRequestFailed: "Die Anfrage ist fehlgeschlagen.",
      errConnectionEnded: "Die Verbindung wurde beendet, bevor eine Antwort eintraf.",
      errWrapped: "Etwas ist schiefgelaufen: {message} Bitte versuchen Sie es erneut.",
      mapUnavailable: "Sensorstandorte sind nicht verfügbar: Es wurden keine gültigen Koordinaten übermittelt.",
      mapOpenStreet: "{name} – Straßenkarte in neuem Tab öffnen",
      mapTitle: "Sensorstandorte",
      mapCaption: "Wählen Sie eine Markierung für Details. Sensor-Links öffnen die Straßenkarte in einem neuen Tab.",
      mapRegion: { one: "Straßenkarte mit {n} Sensor", other: "Straßenkarte mit {n} Sensoren" },
      mapLegend: "Sensoren auf der Karte",
      mapMissing: {
        one: "{n} Sensor hat keine gültigen Koordinaten und wird nicht angezeigt.",
        other: "{n} Sensoren haben keine gültigen Koordinaten und werden nicht angezeigt.",
      },
      mapLoadFailed: "Die Straßenkarte konnte nicht geladen werden. Sie können die Sensoren weiterhin über die Links unten öffnen.",
      mapMarker: "{name} – Sensordetails",
      mapOpenOsm: "In OpenStreetMap öffnen",
      mapAttribution: "{osm}-Mitwirkende",
      contextLost: "Das bisherige Gespräch ist auf dem Server nicht mehr verfügbar, daher berücksichtigt diese Antwort es nicht.",
    },
    it: {
      langLabel: "Lingua",
      sidebar: "Conversazioni",
      closeHistory: "Chiudi la cronologia delle conversazioni",
      openHistory: "Apri la cronologia delle conversazioni",
      newChat: "Nuova conversazione",
      historyNav: "Cronologia delle conversazioni",
      recent: "Recenti",
      historyEmpty: "Le conversazioni vengono salvate qui, su questo dispositivo.",
      newConversation: "Nuova conversazione",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Com'è l'aria<br><em>là dove vive?</em>",
      ledeMany: "Faccia la sua domanda con parole proprie, in una di queste lingue: {languages}.",
      ledeOne: "Faccia la sua domanda con parole proprie (lingua: {language}).",
      ledeAny: "Faccia la sua domanda con parole proprie, nella sua lingua.",
      ledeTail: "Ogni risposta è calcolata dai dati dei sensori del progetto pilota e mostra da dove provengono i suoi numeri.",
      suggestions: [
        "Quale sensore ha registrato il valore di PM10 più alto nella settimana più recente?",
        "Di recente l'aria a Rakičan è rimasta entro i limiti UE?",
        "Confronta l'NO2 di tutti i sensori tra il 2026-11-08 e il 2026-11-14",
        "Dove è stata peggiore l'aria nella settimana più recente?",
      ],
      suggestionsLive: [
        "Quale sensore ha registrato il valore di PM10 più alto nella settimana più recente?",
        "Quali sensori hanno problemi nei dati?",
        "Quanto era intenso il traffico dal 2026-10-26 al 2026-11-01?",
        "Quali stazioni di bike sharing ci sono a Murska Sobota?",
      ],
      inputLabel: "La sua domanda",
      placeholder: "Una domanda sulla qualità dell'aria…",
      placeholderChoose: "Scelga un'opzione qui sopra o scriva la risposta…",
      send: "Invia",
      deleteChat: "Elimina la conversazione",
      deleteNamed: "Elimina «{title}»",
      confirmDelete: "Eliminare «{title}»? L'operazione non può essere annullata.",
      from: "Dal",
      to: "Al",
      continue: "Continua",
      yourAnswer: "La sua risposta",
      chooseHint: "Scelga un'opzione o scriva la risposta qui sotto.",
      dataRange: "Dati disponibili",
      missingDates: "Selezionare entrambe le date.",
      reversedDates: "La data finale precede quella iniziale.",
      missingAnswer: "Scrivere una risposta.",
      dateRangeShown: "dal {start} al {end}",
      dataNotes: "Note sui dati",
      suggestedNext: "Domande successive suggerite",
      exploreFurther: "Per approfondire",
      choicePeriod: "Periodo",
      choiceMetric: "Classificato per",
      choicePollutant: "Inquinante",
      choiceSensor: "Sensore",
      thinking: "Elaborazione in corso",
      agentActivity: "Attività dell'agente",
      stepDone: "Completato",
      stepError: "Richiede attenzione",
      stepStopped: "Interrotto",
      stepRunning: "In corso",
      noValues: "Nessun valore da rappresentare.",
      chartLabel: { one: "{title} per {n} sensore", other: "{title} per {n} sensori" },
      analysisDetails: "Dettagli dell'analisi",
      computedFacts: "Dati calcolati",
      sensors: "Sensori",
      colId: "ID",
      colName: "Nome",
      colArea: "Zona",
      dataSources: "Fonti dei dati",
      colDataset: "Dataset",
      colRecords: "Record",
      recordsOf: "{records} su {total}",
      partial: "parziale",
      answerChecks: "Verifiche della risposta",
      answerChecksNote: "La prima bozza di questa risposta non ha superato queste verifiche ed è stata riscritta:",
      agentSteps: "Passaggi dell'agente",
      activity: "Attività",
      dataBehind: "Dati alla base della risposta",
      detailsSummary: { one: "Dettagli su dati e agente · {n} fonte", other: "Dettagli su dati e agente · {n} fonti" },
      noSources: "Non è stata utilizzata alcuna fonte di dati.",
      errServerStatus: "Il server ha risposto con il codice {status}.",
      errRequestFailed: "La richiesta non è andata a buon fine.",
      errConnectionEnded: "La connessione si è interrotta prima dell'arrivo della risposta.",
      errWrapped: "Si è verificato un problema: {message} È possibile riprovare.",
      mapUnavailable: "Posizioni dei sensori non disponibili: non sono state fornite coordinate valide.",
      mapOpenStreet: "{name} – apri la mappa stradale in una nuova scheda",
      mapTitle: "Posizioni dei sensori",
      mapCaption: "Selezionare un indicatore per i dettagli. I link dei sensori aprono la mappa stradale in una nuova scheda.",
      mapRegion: { one: "Mappa stradale con {n} sensore", other: "Mappa stradale con {n} sensori" },
      mapLegend: "Sensori sulla mappa",
      mapMissing: {
        one: "{n} sensore non ha coordinate valide e non è mostrato sulla mappa.",
        other: "{n} sensori non hanno coordinate valide e non sono mostrati sulla mappa.",
      },
      mapLoadFailed: "Impossibile caricare la mappa stradale. È comunque possibile aprire i sensori tramite i link qui sotto.",
      mapMarker: "{name} – dettagli del sensore",
      mapOpenOsm: "Apri in OpenStreetMap",
      mapAttribution: "contributori di {osm}",
      contextLost: "La conversazione precedente non è più disponibile sul server, quindi questa risposta non ne tiene conto.",
    },
    fr: {
      langLabel: "Langue",
      sidebar: "Conversations",
      closeHistory: "Fermer l'historique des conversations",
      openHistory: "Ouvrir l'historique des conversations",
      newChat: "Nouvelle conversation",
      historyNav: "Historique des conversations",
      recent: "Récentes",
      historyEmpty: "Vos conversations sont conservées ici, sur cet appareil.",
      newConversation: "Nouvelle conversation",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Quelle est la qualité de l'air<br><em>là où vous vivez&nbsp;?</em>",
      ledeMany: "Posez vos questions avec vos propres mots, dans l'une de ces langues : {languages}.",
      ledeOne: "Posez vos questions avec vos propres mots (langue : {language}).",
      ledeAny: "Posez vos questions avec vos propres mots, dans votre langue.",
      ledeTail: "Chaque réponse est calculée à partir des données des capteurs du projet pilote et indique d'où viennent ses chiffres.",
      suggestions: [
        "Quel capteur a mesuré le PM10 le plus élevé au cours de la semaine la plus récente ?",
        "L'air à Rakičan est-il resté récemment dans les limites de l'UE ?",
        "Comparez le NO2 de tous les capteurs entre le 2026-11-08 et le 2026-11-14",
        "Où l'air était-il le plus pollué au cours de la semaine la plus récente ?",
      ],
      suggestionsLive: [
        "Quel capteur a mesuré le PM10 le plus élevé au cours de la semaine la plus récente ?",
        "Quels capteurs ont des problèmes de données ?",
        "Quelle a été l'intensité du trafic du 2026-10-26 au 2026-11-01 ?",
        "Quelles stations de vélos en libre-service y a-t-il à Murska Sobota ?",
      ],
      inputLabel: "Votre question",
      placeholder: "Posez une question sur la qualité de l'air…",
      placeholderChoose: "Choisissez une option ci-dessus ou saisissez votre réponse…",
      send: "Envoyer",
      deleteChat: "Supprimer la conversation",
      deleteNamed: "Supprimer « {title} »",
      confirmDelete: "Supprimer « {title} » ? Cette action est irréversible.",
      from: "Du",
      to: "Au",
      continue: "Continuer",
      yourAnswer: "Votre réponse",
      chooseHint: "Choisissez une option ou saisissez votre réponse ci-dessous.",
      dataRange: "Données disponibles",
      missingDates: "Choisissez les deux dates.",
      reversedDates: "La date de fin précède la date de début.",
      missingAnswer: "Saisissez votre réponse.",
      dateRangeShown: "du {start} au {end}",
      dataNotes: "Remarques sur les données",
      suggestedNext: "Questions suivantes suggérées",
      exploreFurther: "Pour aller plus loin",
      choicePeriod: "Période",
      choiceMetric: "Classement selon",
      choicePollutant: "Polluant",
      choiceSensor: "Capteur",
      thinking: "Réflexion en cours",
      agentActivity: "Activité de l'agent",
      stepDone: "Terminé",
      stepError: "À vérifier",
      stepStopped: "Arrêté",
      stepRunning: "En cours",
      noValues: "Aucune valeur à afficher.",
      chartLabel: { one: "{title} pour {n} capteur", other: "{title} pour {n} capteurs" },
      analysisDetails: "Détails de l'analyse",
      computedFacts: "Faits calculés",
      sensors: "Capteurs",
      colId: "ID",
      colName: "Nom",
      colArea: "Zone",
      dataSources: "Sources de données",
      colDataset: "Jeu de données",
      colRecords: "Enregistrements",
      recordsOf: "{records} sur {total}",
      partial: "partiel",
      answerChecks: "Vérifications de la réponse",
      answerChecksNote: "La première version de cette réponse n'a pas passé ces vérifications et a été réécrite :",
      agentSteps: "Étapes de l'agent",
      activity: "Activité",
      dataBehind: "Données à l'appui de la réponse",
      detailsSummary: {
        one: "Détails des données et de l'agent · {n} source", other: "Détails des données et de l'agent · {n} sources",
      },
      noSources: "Aucune source de données n'a été utilisée.",
      errServerStatus: "Le serveur a renvoyé le code {status}.",
      errRequestFailed: "La requête a échoué.",
      errConnectionEnded: "La connexion s'est interrompue avant l'arrivée d'une réponse.",
      errWrapped: "Une erreur s'est produite : {message} Vous pouvez réessayer.",
      mapUnavailable: "Emplacements des capteurs indisponibles : aucune coordonnée valide n'a été fournie.",
      mapOpenStreet: "{name} – ouvrir le plan dans un nouvel onglet",
      mapTitle: "Emplacements des capteurs",
      mapCaption: "Sélectionnez un repère pour afficher les détails. Les liens des capteurs ouvrent le plan dans un nouvel onglet.",
      mapRegion: { one: "Plan avec {n} capteur", other: "Plan avec {n} capteurs" },
      mapLegend: "Capteurs sur la carte",
      mapMissing: {
        one: "{n} capteur n'a pas de coordonnées valides et n'est pas affiché.",
        other: "{n} capteurs n'ont pas de coordonnées valides et ne sont pas affichés.",
      },
      mapLoadFailed: "Le plan n'a pas pu être chargé. Vous pouvez toujours ouvrir les capteurs à l'aide des liens ci-dessous.",
      mapMarker: "{name} – détails du capteur",
      mapOpenOsm: "Ouvrir dans OpenStreetMap",
      mapAttribution: "les contributeurs d'{osm}",
      contextLost: "La conversation précédente n'est plus disponible sur le serveur ; cette réponse n'en tient donc pas compte.",
    },
    tr: {
      langLabel: "Dil",
      sidebar: "Sohbetler",
      closeHistory: "Sohbet geçmişini kapat",
      openHistory: "Sohbet geçmişini aç",
      newChat: "Yeni sohbet",
      historyNav: "Sohbet geçmişi",
      recent: "Son sohbetler",
      historyEmpty: "Sohbetleriniz burada, bu cihazda saklanır.",
      newConversation: "Yeni sohbet",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Yaşadığınız yerde<br><em>hava nasıl?</em>",
      ledeMany: "Kendi cümlelerinizle, şu dillerden birinde sorun: {languages}.",
      ledeOne: "Kendi cümlelerinizle sorun (dil: {language}).",
      ledeAny: "Kendi cümlelerinizle, kendi dilinizde sorun.",
      ledeTail: "Her yanıt, pilot projenin sensör verilerinden hesaplanır ve sayıların nereden geldiğini gösterir.",
      suggestions: [
        "En son haftada en yüksek PM10 değerini hangi sensör ölçtü?",
        "Rakičan'da hava son zamanlarda AB sınır değerleri içinde miydi?",
        "Tüm sensörlerdeki NO2 değerlerini 2026-11-08 ile 2026-11-14 arasında karşılaştırın",
        "En son haftada hava en çok nerede kirliydi?",
      ],
      suggestionsLive: [
        "En son haftada en yüksek PM10 değerini hangi sensör ölçtü?",
        "Hangi sensörlerde veri sorunu var?",
        "2026-10-26 ile 2026-11-01 arasında trafik ne kadar yoğundu?",
        "Murska Sobota'da hangi bisiklet kiralama istasyonları var?",
      ],
      inputLabel: "Sorunuz",
      placeholder: "Hava kalitesi hakkında sorun…",
      placeholderChoose: "Yukarıdan bir seçenek seçin veya cevabınızı yazın…",
      send: "Gönder",
      deleteChat: "Sohbeti sil",
      deleteNamed: "“{title}” sohbetini sil",
      confirmDelete: "“{title}” sohbeti silinsin mi? Bu işlem geri alınamaz.",
      from: "Başlangıç",
      to: "Bitiş",
      continue: "Devam et",
      yourAnswer: "Cevabınız",
      chooseHint: "Bir seçenek seçin veya aşağıya cevabınızı yazın.",
      dataRange: "Mevcut veriler",
      missingDates: "Lütfen iki tarihi de seçin.",
      reversedDates: "Bitiş tarihi başlangıç tarihinden önce olamaz.",
      missingAnswer: "Lütfen cevabınızı yazın.",
      dateRangeShown: "{start} – {end}",
      dataNotes: "Veri notları",
      suggestedNext: "Önerilen sonraki sorular",
      exploreFurther: "Daha fazlasını keşfedin",
      choicePeriod: "Dönem",
      choiceMetric: "Sıralama ölçütü",
      choicePollutant: "Kirletici",
      choiceSensor: "Sensör",
      thinking: "Düşünüyorum",
      agentActivity: "Ajan etkinliği",
      stepDone: "Tamamlandı",
      stepError: "İlgilenilmesi gerekiyor",
      stepStopped: "Durduruldu",
      stepRunning: "Çalışıyor",
      noValues: "Çizilecek değer yok.",
      chartLabel: "{n} sensör için {title}",
      analysisDetails: "Analiz ayrıntıları",
      computedFacts: "Hesaplanan bulgular",
      sensors: "Sensörler",
      colId: "Kimlik",
      colName: "Ad",
      colArea: "Bölge",
      dataSources: "Veri kaynakları",
      colDataset: "Veri kümesi",
      colRecords: "Kayıtlar",
      recordsOf: "{records} / {total}",
      partial: "kısmi",
      answerChecks: "Yanıt kontrolleri",
      answerChecksNote: "Bu yanıtın ilk taslağı aşağıdaki kontrollerden geçemedi ve yeniden yazıldı:",
      agentSteps: "Ajan adımları",
      activity: "Etkinlik",
      dataBehind: "Yanıtın dayandığı veriler",
      detailsSummary: "Veri ve ajan ayrıntıları · {n} kaynak",
      noSources: "Hiçbir veri kaynağı kullanılmadı.",
      errServerStatus: "Sunucu {status} koduyla yanıt verdi.",
      errRequestFailed: "İstek başarısız oldu.",
      errConnectionEnded: "Yanıt gelmeden bağlantı kesildi.",
      errWrapped: "Bir sorun oluştu: {message} Tekrar deneyebilirsiniz.",
      mapUnavailable: "Sensör konumları gösterilemiyor: geçerli koordinat sağlanmadı.",
      mapOpenStreet: "{name} – sokak haritasını yeni sekmede aç",
      mapTitle: "Sensör konumları",
      mapCaption: "Ayrıntılar için bir işaretçi seçin. Sensör bağlantıları sokak haritasını yeni sekmede açar.",
      mapRegion: "{n} sensörlü sokak haritası",
      mapLegend: "Haritadaki sensörler",
      mapMissing: "{n} sensörün geçerli koordinatı yok, bu nedenle haritada gösterilmiyor.",
      mapLoadFailed: "Sokak haritası yüklenemedi. Sensörleri aşağıdaki bağlantılardan yine de açabilirsiniz.",
      mapMarker: "{name} – sensör ayrıntıları",
      mapOpenOsm: "OpenStreetMap'te aç",
      mapAttribution: "{osm} katkıda bulunanlar",
      contextLost: "Önceki konuşma artık sunucuda mevcut değil, bu nedenle bu yanıt onu dikkate almıyor.",
    },
    el: {
      langLabel: "Γλώσσα",
      sidebar: "Συνομιλίες",
      closeHistory: "Κλείσιμο ιστορικού συνομιλιών",
      openHistory: "Άνοιγμα ιστορικού συνομιλιών",
      newChat: "Νέα συνομιλία",
      historyNav: "Ιστορικό συνομιλιών",
      recent: "Πρόσφατες",
      historyEmpty: "Οι συνομιλίες σας θα αποθηκεύονται εδώ, σε αυτή τη συσκευή.",
      newConversation: "Νέα συνομιλία",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Πώς είναι ο αέρας<br><em>εκεί που ζείτε;</em>",
      ledeMany: "Ρωτήστε με δικά σας λόγια, σε μία από αυτές τις γλώσσες: {languages}.",
      ledeOne: "Ρωτήστε με δικά σας λόγια (γλώσσα: {language}).",
      ledeAny: "Ρωτήστε με δικά σας λόγια, στη γλώσσα σας.",
      ledeTail: "Κάθε απάντηση υπολογίζεται από τα δεδομένα των αισθητήρων του πιλοτικού έργου και δείχνει από πού προέρχονται οι αριθμοί της.",
      suggestions: [
        "Ποιος αισθητήρας είχε το υψηλότερο PM10 την πιο πρόσφατη εβδομάδα;",
        "Ήταν πρόσφατα ο αέρας στη Rakičan εντός των ορίων της ΕΕ;",
        "Συγκρίνετε το NO2 σε όλους τους αισθητήρες από 2026-11-08 έως 2026-11-14",
        "Πού ήταν χειρότερος ο αέρας την πιο πρόσφατη εβδομάδα;",
      ],
      suggestionsLive: [
        "Ποιος αισθητήρας είχε το υψηλότερο PM10 την πιο πρόσφατη εβδομάδα;",
        "Ποιοι αισθητήρες έχουν προβλήματα στα δεδομένα;",
        "Πόση ήταν η κυκλοφορία από 2026-10-26 έως 2026-11-01;",
        "Ποιοι σταθμοί ενοικίασης ποδηλάτων υπάρχουν στη Murska Sobota;",
      ],
      inputLabel: "Η ερώτησή σας",
      placeholder: "Ρωτήστε για την ποιότητα του αέρα…",
      placeholderChoose: "Διαλέξτε μια επιλογή παραπάνω ή γράψτε την απάντησή σας…",
      send: "Αποστολή",
      deleteChat: "Διαγραφή συνομιλίας",
      deleteNamed: "Διαγραφή «{title}»",
      confirmDelete: "Να διαγραφεί η συνομιλία «{title}»; Η ενέργεια δεν αναιρείται.",
      from: "Από",
      to: "Έως",
      continue: "Συνέχεια",
      yourAnswer: "Η απάντησή σας",
      chooseHint: "Διαλέξτε μια επιλογή ή γράψτε την απάντησή σας παρακάτω.",
      dataRange: "Διαθέσιμα δεδομένα",
      missingDates: "Επιλέξτε και τις δύο ημερομηνίες.",
      reversedDates: "Η ημερομηνία λήξης είναι πριν από την ημερομηνία έναρξης.",
      missingAnswer: "Πληκτρολογήστε την απάντησή σας.",
      dateRangeShown: "{start} – {end}",
      dataNotes: "Σημειώσεις για τα δεδομένα",
      suggestedNext: "Προτεινόμενες επόμενες ερωτήσεις",
      exploreFurther: "Εξερευνήστε περισσότερο",
      choicePeriod: "Περίοδος",
      choiceMetric: "Κατάταξη κατά",
      choicePollutant: "Ρύπος",
      choiceSensor: "Αισθητήρας",
      thinking: "Σκέφτομαι",
      agentActivity: "Δραστηριότητα του βοηθού",
      stepDone: "Ολοκληρώθηκε",
      stepError: "Χρειάζεται προσοχή",
      stepStopped: "Διακόπηκε",
      stepRunning: "Σε εξέλιξη",
      noValues: "Δεν υπάρχουν τιμές για γράφημα.",
      chartLabel: { one: "{title} για {n} αισθητήρα", other: "{title} για {n} αισθητήρες" },
      analysisDetails: "Λεπτομέρειες ανάλυσης",
      computedFacts: "Υπολογισμένα στοιχεία",
      sensors: "Αισθητήρες",
      colId: "Κωδικός",
      colName: "Όνομα",
      colArea: "Περιοχή",
      dataSources: "Πηγές δεδομένων",
      colDataset: "Σύνολο δεδομένων",
      colRecords: "Εγγραφές",
      recordsOf: "{records} από {total}",
      partial: "μερικό",
      answerChecks: "Έλεγχοι απάντησης",
      answerChecksNote: "Το πρώτο προσχέδιο αυτής της απάντησης δεν πέρασε αυτούς τους ελέγχους και ξαναγράφτηκε:",
      agentSteps: "Βήματα του βοηθού",
      activity: "Δραστηριότητα",
      dataBehind: "Τα δεδομένα πίσω από την απάντηση",
      detailsSummary: { one: "Λεπτομέρειες δεδομένων και βοηθού · {n} πηγή", other: "Λεπτομέρειες δεδομένων και βοηθού · {n} πηγές" },
      noSources: "Δεν χρησιμοποιήθηκαν πηγές δεδομένων.",
      errServerStatus: "Ο διακομιστής απάντησε με κωδικό {status}.",
      errRequestFailed: "Το αίτημα απέτυχε.",
      errConnectionEnded: "Η σύνδεση διακόπηκε πριν φτάσει απάντηση.",
      errWrapped: "Κάτι πήγε στραβά: {message} Μπορείτε να δοκιμάσετε ξανά.",
      mapUnavailable: "Οι θέσεις των αισθητήρων δεν είναι διαθέσιμες: δεν δόθηκαν έγκυρες συντεταγμένες.",
      mapOpenStreet: "{name} – άνοιγμα του οδικού χάρτη σε νέα καρτέλα",
      mapTitle: "Θέσεις αισθητήρων",
      mapCaption: "Επιλέξτε έναν δείκτη για λεπτομέρειες. Οι σύνδεσμοι των αισθητήρων ανοίγουν τον οδικό χάρτη σε νέα καρτέλα.",
      mapRegion: { one: "Οδικός χάρτης με {n} αισθητήρα", other: "Οδικός χάρτης με {n} αισθητήρες" },
      mapLegend: "Αισθητήρες στον χάρτη",
      mapMissing: {
        one: "{n} αισθητήρας δεν έχει έγκυρες συντεταγμένες και δεν εμφανίζεται στον χάρτη.",
        other: "{n} αισθητήρες δεν έχουν έγκυρες συντεταγμένες και δεν εμφανίζονται στον χάρτη.",
      },
      mapLoadFailed: "Ο οδικός χάρτης δεν φορτώθηκε. Μπορείτε ακόμη να ανοίξετε τους αισθητήρες από τους συνδέσμους παρακάτω.",
      mapMarker: "{name} – λεπτομέρειες αισθητήρα",
      mapOpenOsm: "Άνοιγμα στο OpenStreetMap",
      mapAttribution: "συντελεστές του {osm}",
      contextLost: "Η προηγούμενη συνομιλία δεν είναι πλέον διαθέσιμη στον διακομιστή, οπότε αυτή η απάντηση δεν τη λαμβάνει υπόψη.",
    },
    ro: {
      langLabel: "Limbă",
      sidebar: "Conversații",
      closeHistory: "Închide istoricul conversațiilor",
      openHistory: "Deschide istoricul conversațiilor",
      newChat: "Conversație nouă",
      historyNav: "Istoricul conversațiilor",
      recent: "Recente",
      historyEmpty: "Conversațiile dumneavoastră vor fi păstrate aici, pe acest dispozitiv.",
      newConversation: "Conversație nouă",
      eyebrow: "Murska Sobota · Pomurje",
      welcomeTitle: "Cum este aerul<br><em>acolo unde locuiți?</em>",
      ledeMany: "Întrebați cu propriile cuvinte, în oricare dintre aceste limbi: {languages}.",
      ledeOne: "Întrebați cu propriile cuvinte (limba: {language}).",
      ledeAny: "Întrebați cu propriile cuvinte, în limba dumneavoastră.",
      ledeTail: "Fiecare răspuns este calculat din datele senzorilor proiectului-pilot și arată de unde provin cifrele.",
      suggestions: [
        "Care senzor a avut cel mai mare PM10 în cea mai recentă săptămână?",
        "A fost recent aerul din Rakičan în limitele UE?",
        "Comparați NO2 la toți senzorii între 2026-11-08 și 2026-11-14",
        "Unde a fost aerul cel mai poluat în cea mai recentă săptămână?",
      ],
      suggestionsLive: [
        "Care senzor a avut cel mai mare PM10 în cea mai recentă săptămână?",
        "Ce senzori au probleme cu datele?",
        "Cât de aglomerat a fost traficul de la 2026-10-26 până la 2026-11-01?",
        "Ce stații de închiriere de biciclete există în Murska Sobota?",
      ],
      inputLabel: "Întrebarea dumneavoastră",
      placeholder: "Întrebați despre calitatea aerului…",
      placeholderChoose: "Alegeți o opțiune de mai sus sau scrieți răspunsul…",
      send: "Trimite",
      deleteChat: "Șterge conversația",
      deleteNamed: "Șterge „{title}”",
      confirmDelete: "Ștergeți „{title}”? Acțiunea nu poate fi anulată.",
      from: "De la",
      to: "Până la",
      continue: "Continuă",
      yourAnswer: "Răspunsul dumneavoastră",
      chooseHint: "Alegeți o opțiune sau scrieți răspunsul mai jos.",
      dataRange: "Date disponibile",
      missingDates: "Alegeți ambele date.",
      reversedDates: "Data de sfârșit este înaintea datei de început.",
      missingAnswer: "Scrieți răspunsul.",
      dateRangeShown: "{start} – {end}",
      dataNotes: "Note despre date",
      suggestedNext: "Întrebări sugerate în continuare",
      exploreFurther: "Explorați mai departe",
      choicePeriod: "Perioada",
      choiceMetric: "Ordonat după",
      choicePollutant: "Poluant",
      choiceSensor: "Senzor",
      thinking: "Mă gândesc",
      agentActivity: "Activitatea asistentului",
      stepDone: "Gata",
      stepError: "Necesită atenție",
      stepStopped: "Oprit",
      stepRunning: "În curs",
      noValues: "Nu există valori de reprezentat.",
      chartLabel: { one: "{title} pentru {n} senzor", few: "{title} pentru {n} senzori", other: "{title} pentru {n} de senzori" },
      analysisDetails: "Detaliile analizei",
      computedFacts: "Date calculate",
      sensors: "Senzori",
      colId: "ID",
      colName: "Nume",
      colArea: "Zonă",
      dataSources: "Surse de date",
      colDataset: "Set de date",
      colRecords: "Înregistrări",
      recordsOf: "{records} din {total}",
      partial: "parțial",
      answerChecks: "Verificări ale răspunsului",
      answerChecksNote: "Prima variantă a acestui răspuns nu a trecut aceste verificări și a fost rescrisă:",
      agentSteps: "Pașii asistentului",
      activity: "Activitate",
      dataBehind: "Datele din spatele răspunsului",
      detailsSummary: {
        one: "Detalii despre date și asistent · {n} sursă",
        few: "Detalii despre date și asistent · {n} surse",
        other: "Detalii despre date și asistent · {n} de surse",
      },
      noSources: "Nu au fost folosite surse de date.",
      errServerStatus: "Serverul a răspuns cu codul {status}.",
      errRequestFailed: "Cererea a eșuat.",
      errConnectionEnded: "Conexiunea s-a închis înainte să sosească un răspuns.",
      errWrapped: "Ceva nu a mers bine: {message} Puteți încerca din nou.",
      mapUnavailable: "Pozițiile senzorilor nu sunt disponibile: nu s-au furnizat coordonate valide.",
      mapOpenStreet: "{name} – deschide harta stradală într-o filă nouă",
      mapTitle: "Pozițiile senzorilor",
      mapCaption: "Selectați un marcator pentru detalii. Linkurile senzorilor deschid harta stradală într-o filă nouă.",
      mapRegion: { one: "Hartă stradală cu {n} senzor", few: "Hartă stradală cu {n} senzori", other: "Hartă stradală cu {n} de senzori" },
      mapLegend: "Senzorii de pe hartă",
      mapMissing: {
        one: "{n} senzor nu are coordonate valide și nu apare pe hartă.",
        few: "{n} senzori nu au coordonate valide și nu apar pe hartă.",
        other: "{n} de senzori nu au coordonate valide și nu apar pe hartă.",
      },
      mapLoadFailed: "Harta stradală nu s-a putut încărca. Puteți deschide totuși senzorii prin linkurile de mai jos.",
      mapMarker: "{name} – detalii despre senzor",
      mapOpenOsm: "Deschide în OpenStreetMap",
      mapAttribution: "contributorii {osm}",
      contextLost: "Conversația anterioară nu mai este disponibilă pe server, așa că acest răspuns nu ține cont de ea.",
    },
  };

  const referenceLabels = {
    en: ["Reference sources", "Retrieved", "Retrieved from the web", "Saved web reference", "Refresh unavailable; saved reference", "Bundled reference; no live verification"],
    sl: ["Referenčni viri", "Pridobljeno", "Pridobljeno s spleta", "Shranjena spletna referenca", "Osvežitev ni na voljo; shranjena referenca", "Priložena referenca; brez sprotnega preverjanja"],
    hu: ["Hivatkozási források", "Lekérve", "Internetről lekérve", "Mentett webes hivatkozás", "Frissítés nem érhető el; mentett hivatkozás", "Mellékelt referencia; élő ellenőrzés nélkül"],
    de: ["Referenzquellen", "Abgerufen", "Aus dem Web abgerufen", "Gespeicherte Webreferenz", "Aktualisierung nicht verfügbar; gespeicherte Referenz", "Mitgelieferte Referenz; keine Live-Prüfung"],
    it: ["Fonti di riferimento", "Recuperato", "Recuperato dal web", "Riferimento web salvato", "Aggiornamento non disponibile; riferimento salvato", "Riferimento incluso; nessuna verifica in tempo reale"],
    fr: ["Sources de référence", "Récupéré", "Récupéré sur le web", "Référence web enregistrée", "Actualisation indisponible ; référence enregistrée", "Référence intégrée ; aucune vérification en direct"],
    tr: ["Referans kaynakları", "Alınma tarihi", "Web’den alındı", "Kaydedilmiş web referansı", "Güncelleme yapılamadı; kayıtlı referans", "Yerel referans; canlı doğrulama yapılmadı"],
    el: ["Πηγές αναφοράς", "Ανακτήθηκε", "Ανακτήθηκε από τον ιστό", "Αποθηκευμένη αναφορά ιστού", "Μη διαθέσιμη ενημέρωση· αποθηκευμένη αναφορά", "Ενσωματωμένη αναφορά· χωρίς ζωντανή επαλήθευση"],
    ro: ["Surse de referință", "Preluat", "Preluat de pe web", "Referință web salvată", "Actualizare indisponibilă; referință salvată", "Referință inclusă; fără verificare în timp real"],
  };
  for (const code of LANGS) ["referenceSources", "referenceDate", "referenceLive", "referenceCache", "referenceStale", "referenceBundled"]
    .forEach((key, index) => { STRINGS[code][key] = referenceLabels[code][index]; });

  let available = LANGS.slice(); // provisional until api/health answers
  let liveData = false; // the sample data's sensor ids do not fit the live catalogue
  let lang = "en";
  const pluralRules = {};
  function plural(n) {
    try { return (pluralRules[lang] ||= new Intl.PluralRules(lang)).select(Number(n)); } catch { return Number(n) === 1 ? "one" : "other"; }
  }
  // Callers escape the result; table strings are trusted (only *Title / mapAttribution carry markup).
  function i18n(key, vars = {}) {
    let s = STRINGS[lang]?.[key] ?? STRINGS.en[key] ?? key;
    if (s && typeof s === "object" && !Array.isArray(s)) s = s[plural(vars.n)] ?? s.other;
    return typeof s === "string" ? s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m)) : s;
  }
  window.I18n = Object.freeze({ t: i18n, language: () => lang });

  function preferredLanguage(list) {
    let stored = null;
    try { stored = localStorage.getItem(LANG_STORE); } catch { /* storage blocked */ }
    if (stored && list.includes(stored)) return stored;
    for (const tag of navigator.languages || [navigator.language || ""]) {
      const code = String(tag).toLowerCase().split("-")[0];
      if (list.includes(code)) return code;
    }
    return list.includes("en") ? "en" : list[0];
  }

  // Names of the offered languages in the interface language ("angleščina, madžarščina …").
  function languageList() {
    try {
      const names = new Intl.DisplayNames([lang], { type: "language" });
      const list = available.map((code) => names.of(code) || NATIVE[code]);
      return available.length > 1 ? new Intl.ListFormat(lang, { type: "conjunction" }).format(list) : list[0];
    } catch { return null; }
  }

  function applyStatic() {
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = i18n(el.dataset.i18n); });
    document.querySelectorAll("[data-i18n-html]").forEach((el) => { el.innerHTML = i18n(el.dataset.i18nHtml); });
    document.querySelectorAll("[data-i18n-attr]").forEach((el) => {
      for (const pair of el.dataset.i18nAttr.split(",")) {
        const [attr, key] = pair.split(":");
        el.setAttribute(attr.trim(), i18n(key.trim()));
      }
    });
    const names = languageList();
    const intro = !names ? i18n("ledeAny") : available.length > 1 ? i18n("ledeMany", { languages: names }) : i18n("ledeOne", { language: names });
    $("lede").textContent = `${intro} ${i18n("ledeTail")}`;
    $("suggestions").innerHTML = i18n(liveData ? "suggestionsLive" : "suggestions").map((q) => `<button type="button">${esc(q)}</button>`).join("");
  }

  function buildPicker() {
    const picker = $("language");
    picker.innerHTML = available.map((code) => `<option value="${code}" lang="${code}">${NATIVE[code]}</option>`).join("");
    picker.value = lang;
    picker.hidden = available.length < 2;
  }

  function setLanguage(code) {
    lang = available.includes(code) ? code : (available.includes("en") ? "en" : available[0]);
    applyStatic();
    if ($("language").options.length) $("language").value = lang;
  }

  // Only languages the server reports are offered; without a usable answer, English only.
  const ready = fetch("api/health")
    .then((res) => (res.ok ? res.json() : Promise.reject(new Error(String(res.status)))))
    .then((health) => {
      liveData = health.data_mode === "connector";
      const list = Array.isArray(health.languages) ? [...new Set(health.languages)].filter((code) => LANGS.includes(code)) : [];
      return list.length ? list : ["en"];
    })
    .catch(() => ["en"])
    .then((list) => {
      const before = lang;
      available = list;
      setLanguage(preferredLanguage(list));
      buildPicker();
      if (lang !== before) render();
    });

  let chats = load();
  let activeId = null;
  let busy = false;
  let openForm = null; // {turn, option}: the "Other" / date-range field shown under a question
  let shown = { chat: null, turns: 0 }; // what is already on screen: only newer messages animate in

  // ---- storage --------------------------------------------------------------
  function load() {
    try { return JSON.parse(localStorage.getItem(STORE)) || []; } catch { return []; }
  }
  // The 50 most recently used chats: new chats are appended, so the first 50 would drop the newest.
  const newestChats = (list) => [...list].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0)).slice(0, 50);
  function save() {
    try { localStorage.setItem(STORE, JSON.stringify(newestChats(chats))); } catch { /* storage full: keep in memory */ }
  }
  const active = () => chats.find((c) => c.id === activeId) || null;

  // ---- helpers --------------------------------------------------------------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icon = {
    swerve: '<svg viewBox="0 0 32 24" aria-hidden="true" class="swerve"><path d="M2 20 C 12 20, 14 5, 27 5"/><circle cx="27" cy="5" r="3"/></svg>',
    trash: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 6h10M8 6V4h4v2M6.5 6l.7 10h5.6l.7-10"/></svg>',
    layers: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3l7 4-7 4-7-4 7-4zM3 11l7 4 7-4"/></svg>',
    info: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5a7.500 7.500 0 1 0 0.010 0M10 9v5M10 6v.5"/></svg>',
    alert: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 3l8 14H2L10 3zM10 8v4M10 14.5v.5"/></svg>',
  };

  function renderText(text) {
    const out = []; let list = [];
    const flush = () => { if (list.length) { out.push("<ul>" + list.join("") + "</ul>"); list = []; } };
    for (const raw of String(text).split("\n")) {
      const line = esc(raw).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
      if (/^\s*[-*•]\s+/.test(raw)) { list.push("<li>" + line.replace(/^\s*[-*•]\s+/, "") + "</li>"); continue; }
      flush();
      if (line.trim()) out.push("<p>" + line + "</p>");
    }
    flush();
    return out.join("");
  }
  function shortTitle(text) {
    const full = String(text || i18n("newConversation")).trim().replace(/\s+/g, " ");
    const words = full.split(" ").slice(0, 5).join(" ");
    const title = words.length > 32 ? words.slice(0, 32).trimEnd() : words;
    return title + (title.length < full.length ? "…" : "");
  }

  // ---- sidebar ----------------------------------------------------------------
  function renderHistory() {
    const sorted = [...chats].sort((a, b) => b.updatedAt - a.updatedAt);
    $("history").innerHTML = sorted.map((c) => {
      const prompt = c.turns[0]?.q || c.title;
      const title = shortTitle(prompt);
      return `
      <li>
        <button class="history-item" type="button" data-id="${esc(c.id)}" title="${esc(prompt)}" aria-current="${c.id === activeId}">${esc(title)}</button>
        <button class="history-delete" type="button" data-delete="${esc(c.id)}" title="${esc(i18n("deleteChat"))}" aria-label="${esc(i18n("deleteNamed", { title }))}">${icon.trash}</button>
      </li>`;
    }).join("");
    $("historyEmpty").hidden = sorted.length > 0;
  }

  // ---- clarifying questions ----------------------------------------------------------
  // A question is open until it is answered, replaced by a newer turn, or closed by the server.
  const isOpen = (t) => t && t.clar && !t.answered && !t.closed;
  function openQuestionIndex(chat) {
    if (!chat) return -1;
    for (let i = chat.turns.length - 1; i >= 0; i--) {
      const t = chat.turns[i];
      if (t.clar) return isOpen(t) ? i : -1;
      if (t.a !== undefined) return -1; // answered later: older questions are stale
    }
    return -1;
  }

  function renderQuestion(t, i, live) {
    const c = t.clar;
    const ui = { from: i18n("from"), to: i18n("to"), continue: i18n("continue"), your_answer: i18n("yourAnswer"),
      choose_hint: i18n("chooseHint"), data_range: i18n("dataRange"), ...c.ui };
    const qid = `q-${i}`;
    const note = c.note ? `<p class="clarify-note" role="alert">${icon.alert}<span>${esc(c.note)}</span></p>` : "";
    const buttons = c.options.map((o) => {
      const chosen = t.answered === o.id;
      const expanded = o.input !== "none" ? ` aria-expanded="${!!(openForm && openForm.turn === i && openForm.option === o.id)}"` : "";
      return `<button type="button" class="choice${chosen ? " chosen" : ""}" data-q="${i}" data-option="${esc(o.id)}"
        aria-pressed="${chosen}"${expanded}${live ? "" : " disabled"}>${esc(o.label)}</button>`;
    }).join("");
    let form = "";
    if (live && openForm && openForm.turn === i) {
      const o = c.options.find((x) => x.id === openForm.option);
      if (o && o.input === "date_range") {
        const lim = `${c.date_min ? ` min="${esc(c.date_min)}"` : ""}${c.date_max ? ` max="${esc(c.date_max)}"` : ""}`;
        form = `<form class="choice-form" data-q="${i}" data-option="${esc(o.id)}" novalidate>
          <label>${esc(ui.from)}<input type="date" name="start" required${lim}></label>
          <label>${esc(ui.to)}<input type="date" name="end" required${lim}></label>
          <button type="submit" class="choice-submit">${esc(ui.continue)}</button>
          ${c.date_min && c.date_max ? `<p class="form-hint">${esc(ui.data_range)}: ${esc(c.date_min)} → ${esc(c.date_max)}</p>` : ""}
          <p class="form-error" role="alert"></p></form>`;
      } else if (o) {
        form = `<form class="choice-form" data-q="${i}" data-option="${esc(o.id)}" novalidate>
          <label class="sr-only" for="other-${i}">${esc(ui.your_answer)}</label>
          <input id="other-${i}" type="text" name="text" maxlength="500" autocomplete="off" placeholder="${esc(ui.your_answer)}…" required>
          <button type="submit" class="choice-submit">${esc(ui.continue)}</button>
          <p class="form-error" role="alert"></p></form>`;
      }
    }
    const status = t.notice ? `<p class="clarify-hint">${esc(t.notice)}</p>`
      : live ? `<p class="clarify-hint">${esc(ui.choose_hint)}</p>` : "";
    return `${note}<p class="clarify-q" id="${qid}">${esc(c.question)}</p>
      <div class="choices" role="group" aria-labelledby="${qid}">${buttons}</div>${form}${status}`;
  }

  // ---- conversation -------------------------------------------------------------
  function renderChat() {
    const chat = active();
    const turns = chat ? chat.turns : [];
    const open = openQuestionIndex(chat);
    $("welcome").hidden = turns.length > 0;
    $("chatTitle").textContent = chat ? chat.title : i18n("newConversation");
    $("input").placeholder = open >= 0 ? (turns[open].clar.ui?.choose_hint || i18n("placeholderChoose")) : i18n("placeholder");
    const seen = shown.chat === activeId ? shown.turns : turns.length; // opening a saved chat: no animation
    shown = { chat: activeId, turns: turns.length };
    window.SensorMap?.destroy($("messages"));
    $("messages").innerHTML = turns.map((t, i) => {
      const fresh = i >= seen ? " new" : "";
      const user = `<li class="msg user${fresh}">${esc(t.q)}</li>`;
      let body;
      if (t.pending) body = `<div class="live-progress">${renderProgress(t)}</div>`;
      else if (t.error) body = `<p>${esc(t.error)}</p>`;
      else if (t.clar) body = renderQuestion(t, i, i === open && !busy);
      else body = renderText(t.a);
      // Text the server wrote is in the conversation's language, which may differ from the page's.
      const said = t.pending || t.error ? null : t.clar?.language || t.lang;
      const mark = said ? ` lang="${esc(said)}"` : "";
      if (mark) body = `<div${mark}>${body}</div>`;
      // The server restarted or dropped this conversation: earlier turns are only on this device now.
      if (t.contextLost && !t.pending && !t.error) body = `<p class="context-note" role="note">${icon.info}${esc(i18n("contextLost"))}</p>${body}`;
      const ev = t.evidence;
      // Data notes are written by the code that fetched the data, not by the model.
      const notes = ev && !t.pending && ev.warnings.length
        ? `<section class="answer-notes" aria-label="${esc(i18n("dataNotes"))}"><p>${icon.info}${esc(i18n("dataNotes"))}</p><ul>${ev.warnings.map((w) => `<li${mark}>${esc(w)}</li>`).join("")}</ul></section>` : "";
      const data = ev && !t.pending ? renderEvidence(t) : "";
      const agentFresh = fresh || (t.arrived ? " new" : "");
      const followUps = !t.pending && !t.error && !t.clar && t.followUps?.length
        ? `<div class="follow-ups" role="group" aria-label="${esc(i18n("suggestedNext"))}"><p>${esc(i18n("exploreFurther"))}</p>${t.followUps.map((q, j) =>
          `<button type="button" class="follow-up" data-follow-turn="${i}" data-follow-index="${j}" title="${esc(q.message)}"${mark}${busy ? " disabled" : ""}>${esc(q.label)}<span aria-hidden="true">↗</span></button>`).join("")}</div>` : "";
      return user + `<li class="msg agent${agentFresh}${t.error ? " error" : ""}${t.clar ? " clarify" : ""}"><div class="avatar" aria-hidden="true">${icon.swerve}</div><div class="answer">${body}${notes}${data}${followUps}</div></li>`;
    }).join("");
    window.SensorMap?.mount($("messages"));
    const scroller = $("scroller");
    if (!turns.length) scroller.scrollTop = 0;
    else if (turns.at(-1).pending) scroller.scrollTop = scroller.scrollHeight;
    else {
      // A chart and map can make a reply tall: start at its question so the
      // actual answer is visible first, with supporting visuals directly below.
      const question = $("messages").lastElementChild?.previousElementSibling;
      if (question) scroller.scrollTop += question.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 20;
    }
  }

  function render() { renderHistory(); renderChat(); }

  // ---- evidence -------------------------------------------------------------------
  const CHOICE = { period: "choicePeriod", metric: "choiceMetric", pollutant: "choicePollutant", sensor: "choiceSensor" };

  function renderProgress(turn) {
    const steps = turn.steps || [];
    const live = steps.filter((s) => s.state === "running");
    const label = live.filter((s) => s.tool).at(-1)?.label || live.at(-1)?.label || i18n("thinking");
    return `<div class="progress-heading"><span class="progress-spinner" aria-hidden="true"></span><span role="status">${esc(label)}…</span></div>${stepList(steps)}`;
  }

  function stepList(steps) {
    return `<ol class="progress-steps" aria-label="${esc(i18n("agentActivity"))}">${steps.map((s) => `<li class="step-${esc(s.state)}">
      <span class="step-mark" aria-hidden="true">${s.state === "completed" ? "✓" : s.state === "error" ? "!" : s.state === "stopped" ? "–" : "·"}</span>
      <span>${esc(s.label)}${s.tool ? ` <code>${esc(s.tool)}</code>` : ""}</span>
      <span class="step-state">${esc(i18n(s.state === "completed" ? "stepDone" : s.state === "error" ? "stepError" : s.state === "stopped" ? "stepStopped" : "stepRunning"))}</span></li>`).join("")}</ol>`;
  }

  function chartSVG(chart) {
    const W = 380, H = 200, L = 34, R = 8, T = 10, B = 26;
    const labels = [...new Set(chart.series.flatMap((s) => s.points.map((p) => p[0])))].sort();
    const values = chart.series.flatMap((s) => s.points.map((p) => p[1])).filter((v) => v !== null);
    if (!labels.length || !values.length) return `<p class="fine">${esc(i18n("noValues"))}</p>`;
    const maxV = Math.max(1, ...values, chart.limit_value || 0) * 1.12;
    const x = (i) => L + (labels.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (labels.length - 1));
    const y = (v) => T + (H - T - B) * (1 - v / maxV);
    let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(i18n("chartLabel", { title: chart.title, n: chart.series.length }))}">`;
    for (let k = 0; k <= 4; k++) {
      const v = (maxV * k) / 4;
      svg += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="#eee7dc"/><text x="${L - 6}" y="${y(v) + 3.5}" font-size="10" text-anchor="end" fill="#6b6258">${Math.round(v)}</text>`;
    }
    const step = Math.max(1, Math.ceil(labels.length / 6));
    labels.forEach((lab, i) => {
      if (i % step === 0) {
        const t = chart.granularity === "hour" ? lab.slice(5, 13).replace("T", " ") + "h" : lab.slice(5);
        svg += `<text x="${x(i)}" y="${H - 7}" font-size="10" text-anchor="${i === labels.length - 1 ? "end" : "middle"}" fill="#6b6258">${esc(t)}</text>`;
      }
    });
    if (chart.limit_value) {
      svg += `<line x1="${L}" x2="${W - R}" y1="${y(chart.limit_value)}" y2="${y(chart.limit_value)}" stroke="${LIMIT}" stroke-width="1.4" stroke-dasharray="5 4"/>`;
    }
    chart.series.forEach((s, si) => {
      const color = SERIES[si % SERIES.length];
      const idx = new Map(s.points.map((p) => [p[0], p[1]]));
      let d = "", pen = false, dots = "";
      labels.forEach((lab, i) => {
        const v = idx.get(lab);
        if (v === undefined || v === null) { pen = false; return; }
        d += (pen ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1) + " "; pen = true;
        if (chart.granularity === "day") dots += `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="2.6" fill="${color}"><title>${esc(s.name)} · ${esc(lab)}: ${v} ${esc(chart.unit)}</title></circle>`;
      });
      svg += `<path d="${d}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>${dots}`;
    });
    svg += "</svg>";
    const legend = chart.series.map((s, si) => `<span><i style="--c:${SERIES[si % SERIES.length]}"></i>${esc(s.name)}</span>`).join("")
      + (chart.limit_value ? `<span><i class="dash" style="--c:${LIMIT}"></i>${esc(chart.limit_label)}</span>` : "");
    return svg + `<div class="legend">${legend}</div>`;
  }

  function renderEvidence(turn) {
    const ev = turn.evidence;
    const datasets = [...new Map(ev.sources.map((s) => [s.dataset, s])).values()];
    const sourceSummary = datasets.length
      ? `<section class="answer-sources" aria-label="${esc(i18n("dataSources"))}"><h3>${esc(i18n("dataSources"))}</h3><ul>${datasets.map((s) => `<li>${esc(s.title || s.catalog_id || s.dataset)}</li>`).join("")}</ul></section>` : "";
    const referenceRows = (ev.references || []).filter((r) => r.url === "https://environment.ec.europa.eu/topics/air/air-quality/eu-air-quality-standards_en");
    const references = referenceRows.length ? `<section class="answer-sources"><h3>${esc(i18n("referenceSources"))}</h3><ul>${referenceRows.map((r) => {
      const state = {live: "referenceLive", cache: "referenceCache", stale: "referenceStale", bundled: "referenceBundled"}[r.status] || "referenceBundled";
      const date = r.checked_at ? ` · ${esc(i18n("referenceDate"))}: ${esc(String(r.checked_at).slice(0, 10))}` : "";
      return `<li><a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.title)}</a><br><small>${esc(i18n(state))}${date}</small></li>`;
    }).join("")}</ul></section>` : "";
    const parts = [];
    const choices = { ...turn.settled };
    if (!choices.period && ev.periods.length) choices.period = ev.periods.map((p) => `${p.start} → ${p.end}`).join("; ");
    if (ev.sensors.length) choices.sensor = ev.sensors.map((s) => s.name || s.id).join(", ");
    const summary = `<dl class="answer-context" aria-label="${esc(i18n("analysisDetails"))}">${Object.entries(choices).map(([k, v]) =>
      `<div class="context-${esc(k)}"><dt>${esc(CHOICE[k] ? i18n(CHOICE[k]) : k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
    // A model retry can record the same chart twice. Keep every call in the details,
    // but display an identical chart only once.
    const uniqueCharts = [...new Map(ev.charts.map((c) => [JSON.stringify(c), c])).values()];
    const charts = uniqueCharts.map((c) => `<figure class="inline-chart"><figcaption>${esc(c.title)} <small>${esc(c.unit)}</small></figcaption><div class="chart-card">${chartSVG(c)}</div></figure>`).join("");
    const map = window.SensorMap?.render(ev.sensors) || "";
    if (ev.key_facts && ev.key_facts.length) parts.push(`<div class="ev-block"><h3>${esc(i18n("computedFacts"))}</h3><ul class="facts">${ev.key_facts.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>`);
    if (ev.sensors.length) parts.push(`<div class="ev-block"><h3>${esc(i18n("sensors"))}</h3><table class="ev-table"><tr><th>${esc(i18n("colId"))}</th><th>${esc(i18n("colName"))}</th><th>${esc(i18n("colArea"))}</th></tr>${
      ev.sensors.map((s) => `<tr><td>${esc(s.id)}</td><td>${esc(s.name)}</td><td>${esc(s.area)}</td></tr>`).join("")}</table></div>`);
    if (ev.sources.length) parts.push(`<div class="ev-block"><h3>${esc(i18n("dataSources"))}</h3><table class="ev-table"><tr><th>${esc(i18n("colDataset"))}</th><th>${esc(i18n("colRecords"))}</th></tr>${
      ev.sources.map((s) => `<tr>
        <td>${esc(s.catalog_id)}<br><code>${esc(s.endpoint)}</code>${Object.keys(s.params).length ? `<br><code>${esc(JSON.stringify(s.params))}</code>` : ""}</td>
        <td>${esc(s.total_available != null ? i18n("recordsOf", { records: s.records, total: s.total_available }) : s.records)}${s.truncated ? `<br><strong>${esc(i18n("partial"))}</strong>` : ""}</td></tr>`).join("")}</table></div>`);
    if (ev.answer_checks && ev.answer_checks.length) parts.push(`<div class="ev-block"><h3>${esc(i18n("answerChecks"))}</h3><p class="fine">${esc(i18n("answerChecksNote"))}</p><ul class="facts">${ev.answer_checks.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>`);
    if (ev.tool_calls.length) parts.push(`<div class="ev-block steps"><h3>${esc(i18n("agentSteps"))}</h3>${ev.tool_calls.map((t) => `<code>${esc(t.tool)}(${esc(JSON.stringify(t.args))})</code>`).join("")}</div>`);
    if (turn.steps?.length) parts.push(`<div class="ev-block"><h3>${esc(i18n("activity"))}</h3>${stepList(turn.steps)}</div>`);
    return `<section class="answer-data" aria-label="${esc(i18n("dataBehind"))}">${sourceSummary}${references}${summary}${charts}${map}
      <details class="answer-details"><summary>${icon.layers}${esc(i18n("detailsSummary", { n: datasets.length }))}</summary><div class="details-body">${parts.join("") || esc(i18n("noSources"))}</div></details></section>`;
  }

  // ---- actions ------------------------------------------------------------------------
  function newChat() {
    activeId = null;
    closeDrawers(); render(); $("input").focus();
  }

  function openChat(id) {
    activeId = id;
    closeDrawers(); render();
  }

  function deleteChat(id) {
    const chat = chats.find((c) => c.id === id);
    if (!chat || !confirm(i18n("confirmDelete", { title: chat.title }))) return;
    chats = chats.filter((c) => c.id !== id); save();
    if (activeId === id) { activeId = null; }
    render();
  }

  // One request at a time: `busy` blocks the composer and every option button until the server answers.
  async function post(payload, shown, from) {
    if (busy) return;
    busy = true; $("send").disabled = true; openForm = null;
    let chat = active();
    if (!chat) {
      chat = { id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now()), sessionId: null, title: shortTitle(shown), updatedAt: Date.now(), turns: [] };
      chats.push(chat); activeId = chat.id;
    }
    const source = from !== undefined ? chat.turns[from] : null;
    const turn = { q: shown, pending: true, steps: [] };
    chat.turns.push(turn); chat.updatedAt = Date.now();
    render();
    let stale = false;
    try {
      await ready; // the language list from api/health decides which language may be sent
      const res = await fetch("api/chat/stream", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, session_id: chat.sessionId, language: lang }) });
      if (!res.ok) {
        const error = await res.json().catch(() => ({}));
        stale = res.status === 409;
        throw new Error(typeof error.detail === "string" ? error.detail : i18n("errServerStatus", { status: res.status }));
      }
      let body;
      await readEvents(res, (event) => {
        if (event.type === "session") chat.sessionId = event.session_id;
        if (event.type === "step") {
          const previous = turn.steps.findIndex((s) => s.id === event.id);
          if (previous < 0) turn.steps.push(event); else turn.steps[previous] = event;
          if (activeId === chat.id) {
            const progress = $("messages").querySelector(".live-progress");
            if (progress) {
              const scroller = $("scroller");
              const atBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 100;
              progress.innerHTML = renderProgress(turn);
              if (atBottom) scroller.scrollTop = scroller.scrollHeight;
            }
          }
        }
        if (event.type === "error") {
          stale = event.status === 409;
          throw new Error(event.detail || i18n("errRequestFailed"));
        }
        if (event.type === "result") body = event.data;
      });
      if (!body) throw new Error(i18n("errConnectionEnded"));
      chat.sessionId = body.session_id;
      chat.turns.forEach((t) => { if (t !== turn && isOpen(t)) t.closed = true; }); // the server keeps one open question
      if (body.meta && body.meta.context_lost) turn.contextLost = true;
      if (body.type === "clarification") turn.clar = body.clarification;
      else { turn.a = body.answer; turn.lang = body.language || null; turn.evidence = body.evidence; turn.settled = body.settled || null; turn.fallback = !!(body.meta && body.meta.fallback); turn.followUps = body.follow_ups || []; }
    } catch (err) {
      if (stale && source) { // an old option: nothing was run, so do not leave a turn for it
        chat.turns.splice(chat.turns.indexOf(turn), 1);
        source.closed = true; source.notice = err.message;
      } else {
        if (source) delete source.answered; // the server keeps the question open after a failed run
        turn.error = i18n("errWrapped", { message: err.message });
      }
    } finally {
      turn.steps.forEach((s) => { if (s.state === "running") s.state = turn.error ? "stopped" : "completed"; });
      delete turn.pending; chat.updatedAt = Date.now();
      busy = false; $("send").disabled = false;
      turn.arrived = true; render(); delete turn.arrived; // animate the reply once, not on later redraws
      save();
    }
  }

  // Fetch can split JSON and UTF-8 characters anywhere, including the final line.
  async function readEvents(response, onEvent) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        let end;
        while ((end = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, end).trim(); buffer = buffer.slice(end + 1);
          if (line) onEvent(JSON.parse(line));
        }
        if (done) break;
      }
      if (buffer.trim()) onEvent(JSON.parse(buffer));
    } finally {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }

  const send = (text) => post({ message: text }, text);

  function answerQuestion(i, optionId, extra = {}, shown) {
    const chat = active();
    const t = chat && chat.turns[i];
    if (busy || !isOpen(t) || i !== openQuestionIndex(chat)) return;
    const option = t.clar.options.find((o) => o.id === optionId);
    if (!option) return;
    t.answered = optionId; // marks the question answered at once: a second click does nothing
    post({ reply: { clarification_id: t.clar.id, option_id: optionId, ...extra } }, shown || option.label, i);
  }

  // ---- chat history drawer (narrow screens) --------------------------------------------
  const sidebarDrawerMode = matchMedia("(max-width: 820px)");
  function setDrawer(name, open) {
    app.classList.toggle(name + "-open", open);
    $("scrim").hidden = !app.classList.contains("sidebar-open");
  }
  function closeDrawers() { setDrawer("sidebar", false); }

  function showSidebar(open) {
    if (sidebarDrawerMode.matches) setDrawer("sidebar", open);
    else app.classList.toggle("sidebar-collapsed", !open);
    (open ? $("closeSidebar") : $("openSidebar")).focus({ preventScroll: true });
  }

  // ---- events -------------------------------------------------------------------------------
  const input = $("input");
  const autosize = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 180) + "px"; };
  input.addEventListener("input", autosize);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("form").requestSubmit(); } });
  $("form").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || busy) return;
    input.value = ""; autosize(); send(text);
  });
  $("suggestions").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) send(b.textContent.trim()); });
  $("newChat").addEventListener("click", newChat);
  $("history").addEventListener("click", (e) => {
    const del = e.target.closest("[data-delete]");
    if (del) return deleteChat(del.dataset.delete);
    const item = e.target.closest("[data-id]");
    if (item) openChat(item.dataset.id);
  });
  $("messages").addEventListener("click", (e) => {
    const follow = e.target.closest("[data-follow-turn]");
    if (follow) {
      if (busy || follow.disabled) return;
      const question = active()?.turns[Number(follow.dataset.followTurn)]?.followUps?.[Number(follow.dataset.followIndex)];
      if (question) send(question.message);
      return;
    }
    const choice = e.target.closest(".choice");
    if (choice) {
      if (choice.disabled || busy) return;
      const i = Number(choice.dataset.q);
      const option = active().turns[i].clar.options.find((o) => o.id === choice.dataset.option);
      if (option.input === "none") return answerQuestion(i, option.id);
      openForm = openForm && openForm.turn === i && openForm.option === option.id ? null : { turn: i, option: option.id };
      renderChat();
      const field = document.querySelector(`.choice-form[data-q="${i}"] input`);
      if (field) field.focus();
      return;
    }
  });
  $("messages").addEventListener("submit", (e) => {
    const form = e.target.closest(".choice-form");
    if (!form) return;
    e.preventDefault();
    const i = Number(form.dataset.q), option = form.dataset.option;
    const ui = active().turns[i].clar.ui || {};
    const error = (msg) => { form.querySelector(".form-error").textContent = msg; };
    if (option === "date_range") {
      const start = form.start.value, end = form.end.value;
      if (!start || !end) return error(ui.missing_dates || i18n("missingDates"));
      if (end < start) return error(ui.reversed_dates || i18n("reversedDates"));
      if ((form.start.min && start < form.start.min) || (form.end.max && end > form.end.max)) return error(`${ui.data_range || i18n("dataRange")}: ${form.start.min} → ${form.end.max}`);
      return answerQuestion(i, option, { start_date: start, end_date: end }, i18n("dateRangeShown", { start, end }));
    }
    const text = form.text.value.trim();
    if (!text) return error(ui.missing_answer || i18n("missingAnswer"));
    answerQuestion(i, option, { text }, text);
  });
  $("messages").addEventListener("keydown", (e) => {
    const choice = e.target.closest(".choice");
    if (choice && ["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(e.key)) { // move between options
      const all = [...choice.parentElement.querySelectorAll(".choice:not([disabled])")];
      const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
      all[(all.indexOf(choice) + step + all.length) % all.length].focus();
      e.preventDefault();
    } else if (e.key === "Escape" && e.target.closest(".choice-form")) {
      const i = openForm && openForm.turn, opt = openForm && openForm.option;
      openForm = null; renderChat();
      const back = document.querySelector(`.choice[data-q="${i}"][data-option="${opt}"]`);
      if (back) back.focus();
      e.stopPropagation();
    }
  });
  $("openSidebar").addEventListener("click", () => showSidebar(true));
  $("closeSidebar").addEventListener("click", () => showSidebar(false));
  $("scrim").addEventListener("click", closeDrawers);
  $("language").addEventListener("change", (e) => {
    if (!available.includes(e.target.value)) return;
    try { localStorage.setItem(LANG_STORE, e.target.value); } catch { /* storage blocked: keep for this visit */ }
    setLanguage(e.target.value);
    render(); // interface text only: earlier answers keep the language they were written in
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawers(); });

  setLanguage(preferredLanguage(LANGS));
  render();
})();
