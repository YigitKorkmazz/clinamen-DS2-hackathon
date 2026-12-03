"""Small, explicit next questions based on the analysis the user just ran.

These are suggestions, not agent actions. Only a click sends the full question
through the ordinary interpretation and validation pipeline.
"""

from datetime import date

from app.clarify import DataScope, Frame, Period
from app.provenance import Evidence

POLLUTANTS = {"pm10": "PM10", "pm25": "PM2.5", "no2": "NO2", "o3": "O3", "pm1": "PM1"}


def follow_ups(frame: Frame, scope: DataScope | None, evidence: Evidence) -> list[dict[str, str]]:
    if frame.language != "en" or scope is None:
        return []
    suggestions: list[dict[str, str]] = []

    def add(label: str, message: str) -> None:
        if len(message) <= 2000:
            suggestions.append({"label": label, "message": message})

    def period_text(period: Period) -> str:
        if period.weeks_back == 0:
            return "in the most recent week with data"
        span = period.dates(scope)
        return f"from {span[0]} to {span[1]}"

    def comparison(pollutant: str, metric: str, period: Period, *, all_sensors: bool = False) -> str:
        sensors = "all sensors" if all_sensors or not frame.sensors else "sensors " + ", ".join(frame.sensors)
        measure = "averages" if metric == "period_average" else "single highest hourly readings"
        return f"Compare {pollutant} {measure} across {sensors} {period_text(period)}."

    if frame.intent == "inventory":
        measured = scope.measured()
        if scope.latest_week and "pm10" in measured and len([s for s in scope.sensors if not s.pollutants or "pm10" in s.pollutants]) >= 2:
            add("Compare PM10 averages · latest week", comparison("PM10", "period_average", Period(weeks_back=0), all_sensors=True))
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
            message = f"Summarize {pollutant} for sensors {', '.join(frame.sensors)} {period_text(previous)}."
        else:  # e.g. a traffic check across all sensors: there is no sensor to name
            message = ""
        if message:
            add("Look at the previous period", message)

    if frame.intent == "compare":
        other_metric = "highest_hourly" if metric == "period_average" else "period_average"
        label = "Compare hourly peaks" if other_metric == "highest_hourly" else "Compare period averages"
        add(label, comparison(pollutant, other_metric, selected_period))
    elif len([s for s in scope.sensors if not s.pollutants or frame.pollutants[0] in s.pollutants]) >= 2:
        add("Compare all sensor averages", comparison(pollutant, "period_average", selected_period, all_sensors=True))

    # These checks already exist in the tools; don't offer unsupported daily NO2/PM1 checks.
    if frame.intent == "single" and len(frame.sensors) == 1 and frame.pollutants[0] in ("pm10", "pm25", "o3"):
        if frame.pollutants[0] == "pm10":
            label, rule = "Check daily limit exceedances", "current EU daily limit"
        elif frame.pollutants[0] == "pm25":
            label, rule = "Check the 2030 daily limit", "EU daily limit that applies from 2030"
        else:
            label, rule = "Check the 8-hour target", "EU daily maximum 8-hour target value"
        add(label, f"On how many days was the {pollutant} {rule} exceeded at sensor {frame.sensors[0]} {period_text(selected_period)}?")
    return suggestions[:3]
