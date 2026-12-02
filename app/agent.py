"""One Pydantic AI agent with three tools. The model picks tools and explains
results; numbers, sources and timestamps come from the tools (see tools.py)."""

from dataclasses import dataclass

from pydantic_ai import Agent, RunContext
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from app.config import Settings
from app.tools import AirQualityTools

INSTRUCTIONS = """\
You help residents and city officers of Murska Sobota (Slovenia) understand air quality data
from the DS2 data space. Users are not experts.

How to work:
- Always get numbers from the tools. Never invent, estimate or recalculate numbers yourself.
- Use find_sensors to see which sensors exist and where they are. Use summarize_air_quality for
  one sensor and compare_sensors to compare several sensors.
- Pollutant codes are pm10, pm25, no2 and o3. If the user does not say which pollutant, use pm10
  and say that you chose it.
- Dates are YYYY-MM-DD. Leave dates out to use the most recent week that has data. The data can
  be older than today, so speak about "the most recent data", not "today", unless the dates say so.
- If a tool returns an error, fix the arguments and try again, or explain the problem.
- If the question is unclear (which place, which period), ask one short question instead of guessing.

How to answer:
- Answer in the language of the user's question.
- Start with the direct answer in one or two sentences, then explain what the numbers mean
  for health, comparing them with the limit values the tools return. Keep it short.
- Mention data gaps or incomplete comparisons the tools report. Do not hide them.
- Do not list URLs, endpoints or fetch times: the app shows the data sources next to your answer.
"""


@dataclass
class AgentDeps:
    tools: AirQualityTools


agent = Agent(deps_type=AgentDeps, output_type=str, instructions=INSTRUCTIONS, retries=2)


@agent.instructions
def data_context(ctx: RunContext[AgentDeps]) -> str:
    """Give the model the sensor list up front so small models need fewer tool hops."""
    try:
        sensors, _ = ctx.deps.tools.repo.sensors()
    except Exception:  # noqa: BLE001 - the tools will report the data problem properly
        return "The sensor list could not be loaded; call find_sensors to see the error."
    lines = [
        f"- {s.id}: {s.name} (area: {s.area or 'unknown'}; measures: {', '.join(s.pollutants) or 'unknown'})"
        for s in sensors
    ]
    return "Available air quality sensors:\n" + "\n".join(lines)


@agent.tool
def find_sensors(ctx: RunContext[AgentDeps], pollutant: str | None = None, place: str | None = None) -> dict:
    """List air quality sensors, optionally only those measuring a pollutant or matching a place.

    Args:
        pollutant: Optional pollutant code: pm10, pm25, no2 or o3.
        place: Optional part of a sensor name or area, for example "Rakičan" or "centre".
    """
    return ctx.deps.tools.find_sensors(pollutant, place)


@agent.tool
def summarize_air_quality(
    ctx: RunContext[AgentDeps],
    sensor_id: str,
    pollutant: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Summarize one sensor's readings for one pollutant: average, highest, latest and limit checks.

    Args:
        sensor_id: The sensor id from find_sensors, for example "5401".
        pollutant: Pollutant code: pm10, pm25, no2 or o3.
        start_date: Optional first day, YYYY-MM-DD. Omit for the most recent week with data.
        end_date: Optional last day, YYYY-MM-DD.
    """
    return ctx.deps.tools.summarize_air_quality(sensor_id, pollutant, start_date, end_date)


@agent.tool
def compare_sensors(
    ctx: RunContext[AgentDeps],
    pollutant: str,
    sensor_ids: list[str] | str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Compare sensors for one pollutant over the same period and rank them by average.

    Args:
        pollutant: Pollutant code: pm10, pm25, no2 or o3.
        sensor_ids: Optional list of sensor ids. Omit to compare all sensors that measure the pollutant.
        start_date: Optional first day, YYYY-MM-DD. Omit for the most recent week with data.
        end_date: Optional last day, YYYY-MM-DD.
    """
    return ctx.deps.tools.compare_sensors(pollutant, sensor_ids, start_date, end_date)


def build_model(settings: Settings) -> tuple[Model, ModelSettings]:
    if settings.llm_provider == "anthropic":
        from pydantic_ai.models.anthropic import AnthropicModel

        # Reads ANTHROPIC_API_KEY. No temperature: current Claude models reject sampling params.
        return AnthropicModel(settings.llm_model), ModelSettings(max_tokens=settings.llm_max_tokens)
    if settings.llm_provider == "ollama":
        from pydantic_ai.models.ollama import OllamaModel
        from pydantic_ai.providers.ollama import OllamaProvider

        model = OllamaModel(settings.llm_model, provider=OllamaProvider(base_url=settings.ollama_base_url))
        return model, ModelSettings(max_tokens=settings.llm_max_tokens, temperature=0.1)
    from pydantic_ai.models.test import TestModel

    return TestModel(), ModelSettings()
