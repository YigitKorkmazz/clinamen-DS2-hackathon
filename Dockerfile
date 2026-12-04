# The DS2 sandbox runs on linux/amd64. On an Apple Silicon Mac build with:
#   docker build --platform linux/amd64 -t msairagent:0.1.0 .
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.15 /uv /bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY knowledge ./knowledge
COPY sample_data ./sample_data

# Defaults for the deployed agent; the chart's values override them.
ENV PATH="/app/.venv/bin:$PATH" \
    DATA_MODE=connector \
    LLM_PROVIDER=azure \
    LLM_MODEL=gpt-5.4 \
    AZURE_OPENAI_DEPLOYMENT=gpt-5.4 \
    AZURE_OPENAI_API_VERSION=2025-04-01-preview \
    AZURE_OPENAI_USE_RESPONSES=true \
    AZURE_OPENAI_REASONING_EFFORT=low \
    CACHE_DIR=/tmp/ds2cache

EXPOSE 8080
# One worker: conversations are kept in this process's memory, a second worker would not see them.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
