FROM node:22-alpine AS frontend_v2_builder

WORKDIR /fe
COPY frontend-v2/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend-v2/ ./
RUN npm run build

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    WEB_CONCURRENCY=1 \
    DATABASE_PATH=/app/data/bimer_legacy.db

WORKDIR /app

RUN groupadd --system appgroup && useradd --system --gid appgroup appuser

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-por \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=appuser:appgroup backend/ .
COPY --chown=appuser:appgroup frontend/ ./frontend/
COPY --chown=appuser:appgroup brocollis/landing-page-brocollis.html brocollis/ajuda-brocollis.html brocollis/logo-brocollis.webp ./brocollis/
COPY --chown=appuser:appgroup brocollis/img/ ./brocollis/img/
COPY --from=frontend_v2_builder --chown=appuser:appgroup /fe/dist ./frontend-v2/dist
RUN mkdir -p /app/data && chown -R appuser:appgroup /app/data

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/health', timeout=3)" || exit 1

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-2}"]
