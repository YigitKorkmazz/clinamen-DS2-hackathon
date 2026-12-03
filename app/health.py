"""Optional deep health check: GET /api/health?probe=true.

The plain /api/health stays instant and offline (it is safe as a Kubernetes probe). The probe
asks the real dependencies and returns a plain reason for each failure, never a token or key.
"""

import os

import httpx

from app.config import Settings
from app.connector import DataSourceError
from app.datasets import DatasetNotConfigured
from app.repository import AirQualityRepository

TIMEOUT = 5.0
AGENT_DATASETS = ("air_sensors", "air_measurements")
# Needed only for the traffic and district questions: reported, but the agent works without them.
OPTIONAL_DATASETS = ("traffic_counters", "traffic_counts", "city_districts")


def probe_data(repo: AirQualityRepository) -> dict:
    """One-record request to each dataset the agent uses."""
    out = {}
    for key in AGENT_DATASETS + OPTIONAL_DATASETS:
        optional = {"optional": True} if key in OPTIONAL_DATASETS else {}
        try:
            result = repo.client.fetch(key, all_pages=False, page_size=1, use_cache=False)
            out[key] = {"ok": True, "total_available": result.source.total_available, "origin": result.source.origin, **optional}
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
