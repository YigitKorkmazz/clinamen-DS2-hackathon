"""Readiness (GET /api/ready) and the optional deep health check (GET /api/health?probe=true).

Readiness is decided from local state only, so it is instant and safe to poll. The deep check
asks the real dependencies and returns a plain reason for each failure, never a token or key.
"""

import os

import httpx

from app.config import Settings, get_settings
from app.connector import DataSourceError
from app.datasets import DatasetNotConfigured, endpoint_for, is_configured
from app.repository import AirQualityRepository

TIMEOUT = 5.0
AGENT_DATASETS = ("air_measurements",)
# Needed only for traffic and place questions: reported, but the agent works without them.
OPTIONAL_DATASETS = ("traffic_counts", "city_districts", "settlements", "streets", "bike_stations", "geo")
# Used when configured; without them the sensor list is derived and traffic counters are added together.
LISTS_IF_CONFIGURED = ("air_sensors", "traffic_counters")
OUTLINE_PROBE_ID = "5410"  # a city district; the outline dataset answers only to ?id=


def not_ready(settings: Settings, model_ready: bool, model_error: str | None) -> list[str]:
    """Why questions cannot be answered yet, from configuration alone (nothing is contacted). Empty = ready.
    A Connector outage is not counted: it is reported in the answer, and no other pod would do better."""
    problems = [] if model_ready else [model_error or "The language model is not set up."]
    for key in AGENT_DATASETS:
        try:
            endpoint_for(key, settings)
        except DatasetNotConfigured as exc:  # names the settings, never their values
            problems.append(str(exc))
    return problems


def probe_data(repo: AirQualityRepository) -> dict:
    """One-record request to each dataset the agent uses."""
    out = {}
    settings = get_settings()
    listed = tuple(k for k in LISTS_IF_CONFIGURED if is_configured(k, settings))
    for key in listed + AGENT_DATASETS + OPTIONAL_DATASETS:
        optional = {"optional": True} if key in OPTIONAL_DATASETS else {}
        if key == "geo" and settings.data_mode == "sample":
            continue  # the sample districts carry their outlines
        if key in ("settlements", "streets", "bike_stations") and settings.data_mode == "sample":
            continue  # no sample data for these
        try:
            if key == "geo":
                endpoint_for(key, settings)
                body, source = repo.client.fetch_object(key, {"id": OUTLINE_PROBE_ID})
                if not body:
                    raise DataSourceError("'geo': the endpoint returned no outline.")
            else:
                source = repo.client.fetch(key, all_pages=False, page_size=1, use_cache=False).source
            out[key] = {"ok": True, "total_available": source.total_available, "origin": source.origin, **optional}
        except (DataSourceError, DatasetNotConfigured) as exc:
            out[key] = {"ok": False, "error": str(exc), **optional}
    return out


def _ollama_root(base_url: str) -> str:
    base = base_url.rstrip("/")
    return base[: -len("/v1")] if base.endswith("/v1") else base


def probe_model(settings: Settings, startup_error: str | None) -> dict:
    if startup_error:
        return {"ok": False, "provider": settings.llm_provider, "error": startup_error}
    provider, model = settings.llm_provider, settings.model_name
    if provider == "test":
        return {"ok": True, "provider": provider, "note": "test model"}
    try:
        if provider == "ollama":
            response = httpx.get(_ollama_root(settings.ollama_base_url) + "/api/tags", timeout=TIMEOUT)
            if response.status_code == 404:  # an OpenAI-compatible server without Ollama's own API
                response = httpx.get(settings.ollama_base_url.rstrip("/") + "/models", timeout=TIMEOUT)
                return {"ok": response.is_success, "provider": provider, "model": model,
                        **({} if response.is_success else {"error": f"The model server answered HTTP {response.status_code}."})}
            response.raise_for_status()
            names = {m.get("name", "") for m in response.json().get("models", [])}
            if model not in names and f"{model}:latest" not in names:
                return {"ok": False, "provider": provider, "model": model,
                        "error": f"The model server is running but '{model}' is not installed. Run `ollama pull {model}`."}
            return {"ok": True, "provider": provider, "model": model}
        if provider == "anthropic":  # listing models costs no tokens and checks the key
            response = httpx.get(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": os.environ.get("ANTHROPIC_API_KEY", ""), "anthropic-version": "2023-06-01"},
                timeout=TIMEOUT,
            )
            if response.status_code in (401, 403):
                return {"ok": False, "provider": provider, "model": model, "error": "The Anthropic API rejected ANTHROPIC_API_KEY."}
            response.raise_for_status()
            return {"ok": True, "provider": provider, "model": model}
        if provider == "azure":  # listing models costs no tokens and checks the key and the endpoint
            endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "").rstrip("/")
            if not endpoint or not os.environ.get("AZURE_OPENAI_API_KEY"):
                return {"ok": False, "provider": provider, "model": model,
                        "error": "AZURE_OPENAI_API_KEY or AZURE_OPENAI_ENDPOINT is not set."}
            response = httpx.get(f"{endpoint}/openai/models", params={"api-version": settings.azure_openai_api_version},
                                 headers={"api-key": os.environ["AZURE_OPENAI_API_KEY"]}, timeout=TIMEOUT)
            if response.status_code in (401, 403):
                return {"ok": False, "provider": provider, "model": model, "error": "Azure OpenAI rejected AZURE_OPENAI_API_KEY."}
            response.raise_for_status()
            return {"ok": True, "provider": provider, "model": model,
                    "note": "key and endpoint accepted; the deployment name is only checked on the first real request"}
    except httpx.HTTPStatusError as exc:
        return {"ok": False, "provider": provider, "model": model, "error": f"The model server answered HTTP {exc.response.status_code}."}
    except httpx.HTTPError as exc:
        where = {"ollama": settings.ollama_base_url, "azure": "Azure OpenAI"}.get(provider, "the Anthropic API")
        return {"ok": False, "provider": provider, "model": model,
                "error": f"Cannot reach {where} ({type(exc).__name__})."
                + (" Is `ollama serve` running?" if provider == "ollama" else "")}
    return {"ok": False, "provider": provider, "error": "Unknown LLM_PROVIDER."}
