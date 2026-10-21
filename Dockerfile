# ── 1단계: 화면(React) 빌드 ──
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ── 2단계: 앱 실행 (FastAPI 가 API 와 화면을 함께 제공) ──
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/baton

COPY backend/requirements.txt backend/requirements-local-embed.txt backend/
RUN pip install -r backend/requirements.txt
# 선택: GPU 없는 서버에서 로컬(CPU) 임베딩을 쓰려면  docker compose build --build-arg LOCAL_EMBED=true
ARG LOCAL_EMBED=false
RUN if [ "$LOCAL_EMBED" = "true" ]; then pip install -r backend/requirements-local-embed.txt; fi

COPY config.yaml ./
COPY backend/app backend/app
COPY demo demo
COPY --from=web /web/dist frontend/dist

RUN useradd --create-home --uid 10001 baton && mkdir -p /data && chown -R baton /data
USER baton
WORKDIR /srv/baton/backend
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health').status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
