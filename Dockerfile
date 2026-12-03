# Northstar Customer Commitment Checker — one image for the Streamlit app and the FastAPI service.
# Secrets are NOT baked in: pass them at runtime with --env-file .env (see README, "Docker").
FROM python:3.13-slim

# uv version matches [tool.uv] required-version in pyproject.toml.
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/opt/hf-cache \
    HF_HUB_DISABLE_TELEMETRY=1

WORKDIR /app

# 1) Locked dependencies first (cached layer). Note: torch on Linux pulls CUDA wheels,
#    so the image is several GB even though the app only uses the CPU.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-install-project

# 2) Application code and the fictional teaching data (local GitHub export = fallback).
COPY src ./src
COPY app.py ./
COPY pages ./pages
COPY data/raw ./data/raw
COPY data/evaluation ./data/evaluation
COPY deliverables/results ./deliverables/results
RUN uv sync --frozen \
 && uv run python -m company_assistant.database \
 && uv run python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

# 3) Non-root user; writable locations are the explicit persistent volumes.
RUN useradd --create-home --uid 10001 assistant \
 && mkdir -p data/index data/generated data/feedback \
 && chown -R assistant:assistant /app/data /opt/hf-cache
USER assistant

EXPOSE 8501 8000

# Default: the Streamlit app. docker-compose.yml starts the API from the same image.
CMD ["uv", "run", "--frozen", "--no-sync", "streamlit", "run", "app.py", \
     "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
