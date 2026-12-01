# syntax=docker/dockerfile:1
# ---------- stage 1: build the React PWA ----------
FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- stage 2: FastAPI runtime (serves API + WebSocket + static PWA) ----------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DP_MAPPING_PATH=/app/config/dp_mapping.yaml \
    TARIFF_PATH=/app/config/tariff.yaml \
    DATA_DIR=/app/data \
    FRONTEND_DIST=/app/frontend/dist

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend/app backend/app
COPY scripts scripts
COPY config config
COPY --from=web /web/dist frontend/dist

# Default non-root user. docker-compose overrides it with PUID:PGID (the host folder's owner),
# so the code must stay readable by any uid and /app/data writable by any uid.
RUN useradd --system --uid 10001 app \
    && mkdir -p /app/data \
    && chmod -R a+rX /app \
    && chmod 777 /app/data
USER app
WORKDIR /app/backend
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"

# single worker on purpose: the device accepts only ONE local TCP session
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]
