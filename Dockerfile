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
    LLM_PROVIDER=anthropic \
    LLM_MODEL=claude-opus-5-5 \
    CACHE_DIR=/tmp/ds2cache

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
