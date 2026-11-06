# Baton-less 컨테이너 이미지 — 화면(web/)은 빌드가 필요 없어 파이썬 단계 하나로 끝난다.
#   docker compose up -d --build        (PostgreSQL+pgvector 컨테이너와 함께 실행)
#   Cloud Run 등: 이 이미지 + DATABASE_URL(pgvector 확장이 있는 PostgreSQL)
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.4 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/srv/baton/.venv \
    DATA_DIR=/data \
    APP_HOST=0.0.0.0
WORKDIR /srv/baton

# 의존성 먼저 설치(소스가 바뀌어도 이 층은 다시 쓰인다). 컨테이너는 외부 DB 를 쓰므로 내장 DB(pgserver)는 뺀다.
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-dev --no-install-project --no-install-package pgserver

COPY app ./app
COPY web ./web
COPY config.yaml 사용안내.html ./
COPY docs/roadmap.yaml ./docs/roadmap.yaml
COPY demo ./demo
RUN uv sync --frozen --no-dev --no-install-package pgserver

# 임베딩 모델을 이미지에 넣어 두면 첫 실행 때 내려받지 않는다(폐쇄망·Cloud Run 시작 시간 단축).
# 빼려면: docker compose build --build-arg PRELOAD_MODEL=
ARG PRELOAD_MODEL=e5-small
# 웹 배포에서 공통기반 모델도 보여 주려면 이 PC(CPU) 모델을 이미지에 넣는다(예: --build-arg PRELOAD_LLM=gemma3-1b, +0.8GB,
# 메모리 4GiB 권장). 비우면 넣지 않는다(상용 API 또는 규칙만).
ARG PRELOAD_LLM=
RUN useradd --create-home --uid 10001 baton && mkdir -p /data && chown -R baton /data
USER baton
RUN if [ -n "$PRELOAD_MODEL" ]; then /srv/baton/.venv/bin/baton download-model "$PRELOAD_MODEL"; fi
RUN if [ -n "$PRELOAD_LLM" ]; then /srv/baton/.venv/bin/baton download-llm "$PRELOAD_LLM"; fi

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=40s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health').status==200 else 1)"
CMD ["/srv/baton/.venv/bin/baton"]
