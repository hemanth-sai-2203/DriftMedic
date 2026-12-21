FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --upgrade pip && pip install -r backend/requirements.txt \
    "sqlglot==30.41.0" \
    "mcp>=2.0.0" \
    "langgraph>=0.2.0" \
    "langgraph-checkpoint-postgres>=2.0.0" \
    "psycopg[binary]>=3.2.0" \
    "google-genai>=1.0.0" \
    "prometheus-client>=0.20.0" \
    "cryptography>=42.0.0"

COPY analytics ./analytics
COPY backend ./backend

RUN adduser --disabled-password --gecos "" driftmedic \
    && chown -R driftmedic:driftmedic /app
USER driftmedic

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health/live', timeout=3)"

CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
