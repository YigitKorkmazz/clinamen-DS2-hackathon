"""All runtime settings come from environment variables (or a local .env file).

The same variables are what the Helm chart sets at deployment time, so nothing
here may assume a laptop: no local paths outside the app folder, no localhost
services except the optional Ollama URL used during development.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent

# Dataset endpoints/tokens are read from os.environ by key (see datasets.py),
# so load .env into the process environment as well.
load_dotenv(ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # "sample" serves synthetic data from sample_data/ through the same HTTP
    # code path as the real Connector; "connector" calls the real endpoints.
    data_mode: Literal["sample", "connector"] = "sample"

    # LLM: "ollama" for local development, "anthropic" or "azure" for the demo and the
    # deployed agent, "test" for offline tests (no model at all).
    llm_provider: Literal["ollama", "anthropic", "azure", "test"] = "ollama"
    llm_model: str = "llama3.1:8b"
    ollama_base_url: str = "http://localhost:11434/v1"
    llm_max_tokens: int = 4000
    # Nothing may hang: one hosted model call, and one whole question, each have a time limit (0 = no limit
    # for the whole question).
    llm_timeout_seconds: float = 45.0
    request_deadline_seconds: float = 100.0
    # Optional smaller/faster model (same provider) for the request-understanding step; empty = LLM_MODEL.
    llm_extraction_model: str = ""
    # A question without a period is answered for the most recent 7 days with data, and the answer says
    # so, instead of stopping to ask. Everything else that is missing is still asked.
    assume_latest_week: bool = True


    # Azure OpenAI. The key and endpoint stay in the environment (AZURE_OPENAI_API_KEY,
    # AZURE_OPENAI_ENDPOINT); they are read by the provider and never stored here.
    azure_openai_deployment: str = ""
    azure_openai_api_version: str = "2025-04-01-preview"
    azure_openai_use_responses: bool = True
    azure_openai_reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] = "low"

    @property
    def model_name(self) -> str:
        """The model the app actually calls (for Azure: the deployment)."""
        if self.llm_provider == "test":
            return "test"
        if self.llm_provider == "azure":
            return self.azure_openai_deployment or self.llm_model
        return self.llm_model
    # Understand and answer in every language in localization.LANGUAGES (needs a capable model;
    # the local 8B model is unreliable outside English). False: English only.
    enable_multilingual: bool = True

    # Data access. The hackathon guide sends the token as-is ("Authorization: <token>");
    # set AUTH_SCHEME=Bearer only if an endpoint turns out to need it.
    auth_scheme: str = ""
    page_size: int = 1000  # the Connector refuses more than 1000 (HTTP 500); larger values are cut
    max_pages: int = 25
    request_timeout_seconds: float = 30.0
    cache_dir: Path = ROOT / ".cache" / "ds2"
    cache_ttl_seconds: int = 900
    measurements_time_filter: bool = True  # endpoint accepts fromTime/toTime
    default_window_days: int = 7
    fetch_workers: int = 3  # parallel page / day requests to the Connector
    scope_ttl_seconds: int = 300  # how long the dataset's first/latest timestamp is remembered

    # Optional official-reference lookup. Never used to replace sensor-calculation thresholds.
    tavily_api_key: SecretStr = Field(default=SecretStr(""), repr=False, exclude=True)
    tavily_timeout_seconds: float = Field(default=8.0, gt=0, le=20)
    standards_cache_ttl_seconds: int = Field(default=604800, ge=0)  # one week

    rate_limit_per_minute: int = 30  # questions per client per minute; 0 = unlimited
    # Proxies in front of the app that append the client's address to X-Forwarded-For. 0 = the header is
    # ignored (a client could send any value); 1 = one reverse proxy or ingress, as in the DS2 deployment.
    trusted_proxy_hops: int = 0

    sample_dir: Path = ROOT / "sample_data"
    knowledge_dir: Path = ROOT / "knowledge"


@lru_cache
def get_settings() -> Settings:
    return Settings()
