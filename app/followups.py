"""Small, explicit next questions based on the analysis the user just ran.

These are suggestions, not agent actions. Only a click sends the full question
through the ordinary interpretation and validation pipeline. Labels and messages
are written in the request's language; pollutant codes, sensor ids and ISO dates
are kept verbatim so the message parses back to the same request.
"""

from datetime import date

from app.clarify import DataScope, Frame, Period
from app.evidence_text import lang_of, phrase, sensors_phrase, sentence
from app.provenance import Evidence

POLLUTANTS = {"pm10": "PM10", "pm25": "PM2.5", "no2": "NO2", "o3": "O3", "pm1": "PM1"}


def follow_ups(frame: Frame, scope: DataScope | None, evidence: Evidence) -> list[dict[str, str]]:
    if scope is None:
        return []
    lang = lang_of(frame)
    suggestions: list[dict[str, str]] = []

    def add(label: str, message: str) -> None:
        if len(message) <= 2000:
            suggestions.append({"label": label, "message": message})

    def period_text(period: Period) -> str:
        if period.weeks_back == 0:
            return phrase(lang, "period_latest")
        span = period.dates(scope)
        return phrase(lang, "period_range", start=span[0], end=span[1])

    def comparison(pollutant: str, metric: str, period: Period, *, all_sensors: bool = False) -> str:
        if all_sensors or not frame.sensors:
            sensors = phrase(lang, "sensors_all")
        else:
            sensors = sensors_phrase(lang, "sensors", frame.sensors)
        measure = phrase(lang, "measure_average" if metric == "period_average" else "measure_peak", pollutant=pollutant)
        return sentence(lang, "compare", measure=measure, sensors=sensors, period=period_text(period))

    if frame.intent == "inventory":
        measured = scope.measured()
        if scope.latest_week and "pm10" in measured and len([s for s in scope.sensors if not s.pollutants or "pm10" in s.pollutants]) >= 2:
            add(sentence(lang, "label_inventory", pollutant="PM10"),
                comparison("PM10", "period_average", Period(weeks_back=0), all_sensors=True))
        return suggestions

    if evidence.traffic_overlap_week and len(frame.pollutants) == 1 and frame.pollutants[0] in POLLUTANTS:
        # the days asked about have no traffic counts: offer the latest week that has them
        span = phrase(lang, "period_range", **evidence.traffic_overlap_week)
        name = POLLUTANTS[frame.pollutants[0]]
        message = (sentence(lang, "traffic_week_sensor", pollutant=name, sensor=frame.sensors[0], period=span)
                   if len(frame.sensors) == 1 else sentence(lang, "traffic_week", pollutant=name, period=span))
        add(sentence(lang, "label_traffic_week"), message)
        return suggestions

    if frame.intent == "overview":
        if evidence.periods:
            try:
                used = Period(start=date.fromisoformat(evidence.periods[0]["start"][:10]),
                              end=date.fromisoformat(evidence.periods[0]["end"][:10]))
            except (KeyError, ValueError):
                return []
            keys = [k for k in (frame.pollutants or ["pm10", "pm25"]) if k in POLLUTANTS][:2]
            for key in keys:
                label = sentence(lang, "label_inventory", pollutant=POLLUTANTS[key])
                add(label, comparison(POLLUTANTS[key], "period_average", used, all_sensors=True))
        return suggestions

    # Tool errors and unavailable measurements should not create misleading next steps.
    if not evidence.periods or not frame.period or not frame.period.dates(scope) or len(frame.pollutants) != 1:
        return []
    pollutant = POLLUTANTS.get(frame.pollutants[0])
    if not pollutant:
        return []
    # Anchor suggestions to the dates actually analysed. A relative "latest"
    # request from a saved answer must not drift when new measurements arrive.
    try:
        selected_period = Period(start=date.fromisoformat(evidence.periods[0]["start"][:10]),
                                 end=date.fromisoformat(evidence.periods[0]["end"][:10]))
    except (KeyError, ValueError):
        return []
    metric = frame.metric or "period_average"
    previous = selected_period.preceding()
    span = previous.dates(scope)
    if span and scope.first and scope.last and scope.first <= span[0] <= span[1] <= scope.last:
        if frame.intent == "compare":
            message = comparison(pollutant, metric, previous)
        elif frame.sensors:
            message = sentence(lang, "summarize", pollutant=pollutant,
                               sensors=sensors_phrase(lang, "summarize_sensors", frame.sensors),
                               period=period_text(previous))
        else:  # e.g. a traffic check across all sensors: there is no sensor to name
            message = ""
        if message:
            add(sentence(lang, "label_previous"), message)

    if frame.intent == "compare":
        other_metric = "highest_hourly" if metric == "period_average" else "period_average"
        label = sentence(lang, "label_peaks" if other_metric == "highest_hourly" else "label_averages")
        add(label, comparison(pollutant, other_metric, selected_period))
    elif len([s for s in scope.sensors if not s.pollutants or frame.pollutants[0] in s.pollutants]) >= 2:
        add(sentence(lang, "label_all_averages"), comparison(pollutant, "period_average", selected_period, all_sensors=True))

    # These checks already exist in the tools; don't offer unsupported daily NO2/PM1 checks.
    key = frame.pollutants[0]
    if frame.intent == "single" and len(frame.sensors) == 1 and key in ("pm10", "pm25", "o3"):
        add(sentence(lang, f"label_check_{key}"),
            sentence(lang, f"exceed_{key}", pollutant=pollutant, sensor=frame.sensors[0],
                     period=period_text(selected_period)))
    return suggestions[:3]
