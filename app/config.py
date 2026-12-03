"""All runtime settings come from environment variables (or a local .env file).

The same variables are what the Helm chart sets at deployment time, so nothing
here may assume a laptop: no local paths outside the app folder, no localhost
services except the optional Ollama URL used during development.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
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

    # LLM: "ollama" for local development, "anthropic" for the demo and the
    # deployed agent, "test" for offline tests (no model at all).
    llm_provider: Literal["ollama", "anthropic", "test"] = "ollama"
    llm_model: str = "llama3.1:8b"
    ollama_base_url: str = "http://localhost:11434/v1"
    llm_max_tokens: int = 4000
    # Optional smaller/faster model (same provider) for the request-understanding step; empty = LLM_MODEL.
    llm_extraction_model: str = ""
    # A question without a period is answered for the most recent 7 days with data, and the answer says
    # so, instead of stopping to ask. Everything else that is missing is still asked.
    assume_latest_week: bool = True
    enable_multilingual: bool = False  # experimental; the supported hackathon demo is English

    # Data access. The hackathon guide sends the token as-is ("Authorization: <token>");
    # set AUTH_SCHEME=Bearer only if an endpoint turns out to need it.
    auth_scheme: str = ""
    page_size: int = 200
    max_pages: int = 25
    request_timeout_seconds: float = 30.0
    cache_dir: Path = ROOT / ".cache" / "ds2"
    cache_ttl_seconds: int = 900
    measurements_time_filter: bool = True  # endpoint accepts fromTime/toTime
    default_window_days: int = 7
    fetch_workers: int = 3  # parallel page / day requests to the Connector
    scope_ttl_seconds: int = 300  # how long the dataset's first/latest timestamp is remembered

    rate_limit_per_minute: int = 30  # questions per client per minute; 0 = unlimited

    sample_dir: Path = ROOT / "sample_data"
    knowledge_dir: Path = ROOT / "knowledge"


@lru_cache
def get_settings() -> Settings:
    return Settings()
