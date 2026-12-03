"""Say what is actually wrong when the language model cannot be used.

The same words work for a local Ollama server and for a hosted API: the message names the
provider that is configured and the one setting to look at. Nothing here contains a key.
"""

import os
from urllib.parse import urlparse

from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelHTTPError,
    ModelNotFoundError,
    ModelOverloadedError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
    UserError,
)

from app.config import Settings


def where(settings: Settings) -> str:
    if settings.llm_provider == "ollama":
        return f"the local model server (Ollama) at {settings.ollama_base_url}"
    if settings.llm_provider == "anthropic":
        return "the Anthropic API"
    if settings.llm_provider == "azure":
        host = urlparse(os.environ.get("AZURE_OPENAI_ENDPOINT", "")).netloc
        return f"Azure OpenAI ({host})" if host else "Azure OpenAI"
    return "the language model"


def describe_model_failure(exc: BaseException, settings: Settings) -> str:
    """One plain sentence for the user: what failed and what to check."""
    place, provider, model = where(settings), settings.llm_provider, settings.model_name
    status = exc.status_code if isinstance(exc, ModelHTTPError) else None
    if isinstance(exc, ModelAuthenticationError) or status in (401, 403):
        fix = {"anthropic": "Check ANTHROPIC_API_KEY.",
               "azure": "Check AZURE_OPENAI_API_KEY and AZURE_OPENAI_ENDPOINT."}.get(provider, "Check the server's access settings.")
        return f"The language model was not accepted by {place} (authentication failed). {fix}"
    if isinstance(exc, ModelNotFoundError) or status == 404:
        fix = {"ollama": f"Install it with `ollama pull {model}`.",
               "azure": "Check AZURE_OPENAI_DEPLOYMENT (the deployment name, not the model family)."}.get(provider, "Check LLM_MODEL.")
        return f"The model '{model}' was not found on {place}. {fix}"
    if isinstance(exc, ModelQuotaExceededError) or status == 402:
        return f"The quota or billing limit of {place} is used up. Add credit or switch LLM_PROVIDER / LLM_MODEL."
    if isinstance(exc, ModelRateLimitError) or status == 429:
        return f"{place[0].upper() + place[1:]} is rate-limiting requests. Wait a moment and try again."
    if isinstance(exc, (ModelRequestTimeout, ModelTimeoutError)):
        return f"{place[0].upper() + place[1:]} did not answer in time. A local model may still be loading; try again shortly."
    if isinstance(exc, (ModelOverloadedError, ModelUnavailableError, ModelServerError)) or (status or 0) >= 500:
        return f"{place[0].upper() + place[1:]} reported an error or is overloaded. Try again shortly."
    if isinstance(exc, ModelConnectionError):
        fix = {"ollama": "Is `ollama serve` running? Check OLLAMA_BASE_URL.",
               "azure": "Check AZURE_OPENAI_ENDPOINT and the network connection."}.get(provider, "Check the network connection.")
        return f"Cannot reach {place}. {fix}"
    if isinstance(exc, ModelAPIError):
        return f"The language model request to {place} failed ({type(exc).__name__}). Check the server log."
    return f"The language model could not be set up for {place}: {exc}"


def describe_startup_failure(exc: BaseException, settings: Settings) -> str:
    """Why build_model failed at startup (typically a missing API key)."""
    if settings.llm_provider == "anthropic" and isinstance(exc, UserError):
        return "LLM_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set (or empty). Set it, or switch LLM_PROVIDER."
    if settings.llm_provider == "azure" and isinstance(exc, (UserError, ValueError)):
        return f"LLM_PROVIDER=azure is not set up: {exc} (needs AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_DEPLOYMENT)."
    return f"The language model could not be set up ({type(exc).__name__}): {exc}"
