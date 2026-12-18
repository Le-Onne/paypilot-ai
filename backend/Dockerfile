# PayPilot API image. Build from the paypilot-ai/ folder (docker compose does this):
#   docker build -f backend/Dockerfile -t paypilot-api .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first: this layer is cached until requirements.txt changes.
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

# Run as a normal user, not root.
RUN useradd --create-home --uid 1000 app && chown app /app
USER app

# Bake the embedding model (~80 MB) into the image, so containers never download it.
# Set PRELOAD_EMBEDDING_MODEL=false to skip (then use EMBEDDING_MODEL=hashing).
ARG PRELOAD_EMBEDDING_MODEL=true
COPY --chown=app scripts/preload_embedding_model.py scripts/preload_embedding_model.py
RUN if [ "$PRELOAD_EMBEDDING_MODEL" = "true" ]; then python scripts/preload_embedding_model.py; fi

COPY --chown=app backend backend
COPY --chown=app scripts scripts
COPY --chown=app data/documentation data/documentation
COPY --chown=app data/transactions data/transactions
COPY --chown=app data/logs data/logs
COPY --chown=app docker/api-entrypoint.sh /app/docker/api-entrypoint.sh
# Windows checkouts may turn the script's line endings into CRLF, which sh can't run.
RUN sed -i 's/\r$//' docker/api-entrypoint.sh && chmod +x docker/api-entrypoint.sh \
    && mkdir -p data/evaluation/runs

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=60s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"

ENTRYPOINT ["/app/docker/api-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
