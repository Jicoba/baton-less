#!/bin/sh
# ─────────────────────────────────────────────────────────────
# 웹 체험판 배포: Google Cloud Run(도쿄, 무료 한도 지역) + pgvector PostgreSQL(Neon 무료 등)
#  · 미리 할 일: gcloud 설치·로그인(gcloud auth login), 프로젝트 만들고 결제 계정 연결(무료 한도 안이면 0원 —
#    예산 알림 1달러를 걸어 두세요), Neon(https://neon.com)에서 DB 를 만들고 연결 주소(postgresql://…)를 복사.
#  · 비밀값(DB 주소·API 키·관리자 코드)은 Secret Manager 에 넣는다. 저장소·이 파일에 적지 않는다.
#  · 사용(Git Bash · macOS · Linux):
#      PROJECT_ID=내프로젝트 DATABASE_URL='postgresql://…' ANTHROPIC_API_KEY='sk-ant-…' APP_ADMIN_CODE='…' \
#      APP_ACCESS_CODE='심사위원에게 알릴 코드' sh deploy/cloudrun.sh
#    ChatGPT 를 쓰려면 ANTHROPIC_API_KEY 대신 OPENAI_API_KEY 와 LLM_ACTIVE=openai.
#  · 한도(웹 체험판): 프로젝트 30개 · 프로젝트당 파일 200개 · 한 번에 100MB · 외부 API 시간당 100회 · 보관 7일. 아래 값으로 바꾼다.
#  · 접근 코드가 있으면 브라우저마다 작업공간을 나눈다(ISOLATE_PROJECTS=auto) — 다른 접속자의 자료가 보이지 않고 데모는 사본.
# ─────────────────────────────────────────────────────────────
set -e
: "${PROJECT_ID:?PROJECT_ID(gcloud 프로젝트 ID)를 지정하세요}"
: "${DATABASE_URL:?DATABASE_URL(pgvector 가 있는 PostgreSQL 주소)를 지정하세요}"
REGION="${REGION:-asia-northeast1}"          # 도쿄(무료 한도 지역, 한국에서 가까움)
SERVICE="${SERVICE:-baton-less}"
LLM_ACTIVE="${LLM_ACTIVE:-claude}"
MEMORY="${MEMORY:-2Gi}"                      # 이미지에 이 PC 모델(PRELOAD_LLM)을 넣었으면 4Gi

gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com --project "$PROJECT_ID"

secret() {  # 이름 값 — 없으면 만들고 있으면 새 판을 더한다
  [ -n "$2" ] || return 0
  if gcloud secrets describe "$1" --project "$PROJECT_ID" >/dev/null 2>&1; then
    printf '%s' "$2" | gcloud secrets versions add "$1" --project "$PROJECT_ID" --data-file=- >/dev/null
  else
    printf '%s' "$2" | gcloud secrets create "$1" --project "$PROJECT_ID" --data-file=- >/dev/null
  fi
  SECRETS="${SECRETS:+$SECRETS,}$3=$1:latest"
}
if [ -z "${APP_ADMIN_CODE:-}" ] || [ "${APP_ADMIN_CODE:-}" = "admin" ]; then
  echo "[주의] 관리자 코드가 기본값(admin)입니다. 공개 주소에서는 누구나 관리자 화면에 들어올 수 있으니 APP_ADMIN_CODE 를 정하세요." >&2
fi
SECRETS=""
secret baton-database-url "$DATABASE_URL" DATABASE_URL
secret baton-anthropic-key "${ANTHROPIC_API_KEY:-}" ANTHROPIC_API_KEY
secret baton-openai-key "${OPENAI_API_KEY:-}" OPENAI_API_KEY
secret baton-admin-code "${APP_ADMIN_CODE:-}" APP_ADMIN_CODE
secret baton-access-code "${APP_ACCESS_CODE:-}" APP_ACCESS_CODE

# Cloud Run 이 비밀값을 읽을 수 있게(기본 서비스 계정)
NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
gcloud projects add-iam-policy-binding "$PROJECT_ID" --quiet \
  --member "serviceAccount:${NUMBER}-compute@developer.gserviceaccount.com" --role roles/secretmanager.secretAccessor >/dev/null

NOTICE="${APP_NOTICE:-웹 체험판입니다. 올린 자료는 이 브라우저에서만 보이고 ${PROJECT_TTL_DAYS:-7}일 뒤 지워집니다. 실제 업무자료·개인정보는 올리지 마세요(합성 데모 자료로 체험). 처리 한도: 파일 200개·한 번에 100MB.}"

# --no-cpu-throttling: 자료 처리·초안 만들기는 응답 뒤 백그라운드로 돈다(CPU 를 계속 준다).
# --max-instances 1: 작업 상태·모델을 한 인스턴스에 둔다. --min-instances 0: 쓰지 않으면 꺼져 무료 한도 안에 둔다
#   (첫 접속은 10~20초 걸릴 수 있다).
gcloud run deploy "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --source . --quiet \
  --allow-unauthenticated --memory "$MEMORY" --cpu 1 --no-cpu-throttling \
  --min-instances 0 --max-instances 1 --concurrency 40 --timeout 900 \
  --set-secrets "$SECRETS" \
  --set-env-vars "^|^LOAD_DEMO=true|LLM_ACTIVE=${LLM_ACTIVE}|LLM_CALLS_PER_HOUR=${LLM_CALLS_PER_HOUR:-100}|MAX_FILES=${MAX_FILES:-200}|MAX_UPLOAD_MB=${MAX_UPLOAD_MB:-100}|MAX_PROJECTS=${MAX_PROJECTS:-30}|PROJECT_TTL_DAYS=${PROJECT_TTL_DAYS:-7}|APP_NOTICE=${NOTICE}"

gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --format='value(status.url)'
