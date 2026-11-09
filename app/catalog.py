"""관리자 화면의 기능 지도 · 기술 스택(DB catalog_items).

기본 목록(SEED)은 이 파일 한 곳에 두고, 앱이 시작할 때 DB 에 맞춘다.
  · 새 기본 항목은 추가하고, 화면에서 고치지 않은 기본 항목은 이 파일 내용으로 갱신한다.
  · 화면에서 고친 항목(source=user)은 그대로 둔다([기본값으로 되돌리기]로 이 파일 내용으로 돌릴 수 있다).
  · 화면에서 추가한 항목은 이 파일에 없어도 지우지 않는다.

기능 상태: todo(예정) · ready(구현 준비: 조사·설계 끝, 착수 가능) · doing(구현 중) · done(구현 완료) · skip(채택 안 함)
"""
from __future__ import annotations

import hashlib
import json
import platform
from importlib import metadata

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CatalogItem
from .settings import ROOT_DIR, get_settings

FEATURE_STATUS = {"todo": "예정", "ready": "구현 준비", "doing": "구현 중", "done": "구현 완료", "skip": "채택 안 함"}
STACK_STATUS = {"using": "사용 중", "planned": "도입 예정", "dev": "개발용"}
KINDS = {"stack": STACK_STATUS, "ref": {}, "feature": FEATURE_STATUS}
REF_CATEGORIES = ["참고 사례", "인수인계 사례", "오픈소스·도구", "표준·지침", "모델·벤치마크", "논문·기법"]
STACK_CATEGORIES = ["실행 환경", "웹·API", "DB·검색", "문서 추출·생성", "임베딩", "개인정보", "화면", "배포", "LLM", "개발·품질"]


# ───────────────────────── 기능 지도 ─────────────────────────
# 관리자 [기능 지도]: 자료가 흘러가는 단계마다 하는 일 · 도는 곳 · 쓰는 기술(STACK 의 stages) · 관련 화면(프로젝트 경로).
FLOW = [
    {"key": "ingest", "title": "자료 투입", "icon": "upload", "runs": "이 PC", "ai": "",
     "does": ["폴더째·ZIP·USB 에서 올리기 — 지원하는 형식만 보내고 나머지는 목록에만", "원본은 읽기 전용(SHA-256 으로 바뀌지 않았음을 확인)",
              "프로젝트 총량·디스크 여유 한도"], "screens": [["", "자료"]]},
    {"key": "extract", "title": "추출·변환", "icon": "doc", "runs": "이 PC CPU", "ai": "문서 요약 · AI 분류는 누를 때만",
     "does": ["HWP → HWPX 변환 후 문단·표·칸 단위로 추출", "PDF·엑셀·워드·ODT·PPTX·메일(첨부 포함)", "스캔 PDF·그림은 OCR(PP-OCRv5)",
              "공식문서·개인메모·메일 성격 분류(규칙)"], "screens": [["", "자료"]]},
    {"key": "pii", "title": "개인정보", "icon": "shield", "runs": "이 PC", "ai": "",
     "does": ["15종 탐지(주민번호·전화·계좌·이름 …)", "사람이 검토 · 항상 가릴 값/예외", "가림·가명·삭제 비식별본(엑셀·PDF·한글 형식 유지)",
              "외부 AI 로는 가명처리한 글만"], "screens": [["/pii", "개인정보"]]},
    {"key": "index", "title": "검색 준비", "icon": "search", "runs": "이 PC CPU", "ai": "",
     "does": ["제목 경로를 살린 검색 단위(청크)", "의미 벡터(임베딩, ONNX) + 2글자 전문 검색", "키워드·벡터 순위 합치기(RRF) · 검색 연산자"],
     "screens": [["/search", "검색"]]},
    {"key": "draft", "title": "초안·출처", "icon": "spark", "runs": "규칙: 이 PC · AI: 고른 곳", "ai": "초안 다듬기(선택)",
     "does": ["'사무 인계·인수서' 표준 서식대로 규칙 초안", "AI 가 문장을 다듬되 모든 항목에 출처(파일·위치)", "출처 대조로 근거 없는 문장은 [검증 필요]",
              "상용 API: 경량 모델이 넓게 읽어 사실표 → 원문 대조 → 플래그십이 작성 · 같은 요청은 저장한 응답으로", "누락·충돌·불확실 표시"], "screens": [["/handover", "인수인계서"]]},
    {"key": "review", "title": "검토·승인", "icon": "check", "runs": "이 PC", "ai": "초안 AI 검토(선택)",
     "does": ["전임자가 고치고 버전으로 저장 · 버전 비교", "승인 전 점검(남은 확인 표시)", "전임자 질문함"],
     "screens": [["/handover", "인수인계서"], ["/questions", "질문함"]]},
    {"key": "use", "title": "후임자 활용", "icon": "chat", "runs": "이 PC · AI: 고른 곳", "ai": "질의응답 · 업무매뉴얼(선택)",
     "does": ["근거와 함께 답하는 질의응답", "업무 달력(ICS) · 연락망(엑셀)", "한글(HWPX) 인수인계서 · 업무매뉴얼 · 완료 보고 · 결과물 묶음", "버전 비교: 모델·버전마다 결과가 어떻게 다른지 나란히",
              "Brain(지식 그래프): 폴더·문서·주제·업무·관계자의 연결을 출처 기준으로 탐색"],
     "screens": [["/home", "후임자 홈"], ["/calendar", "업무 달력"], ["/qa", "질의응답"], ["/manual", "업무매뉴얼"], ["/brain", "Brain"], ["/versions", "버전 비교"]]},
    {"key": "base", "title": "공통 기반", "icon": "server", "runs": "이 PC · 서버", "ai": "AI 연결 계층(교체는 설정만)",
     "does": ["명령 한 줄 실행 · 내장 DB(PostgreSQL+pgvector)", "AI 연결: 외부 API 3종 · LLM 서버 · 이 PC 바로 실행", "배포·품질 검사"],
     "screens": []},
]
# 기술 → 쓰이는 단계(여러 개 가능). 적지 않은 기술은 '공통 기반'.
STACK_STAGES = {
    "fastapi": ("ingest", "base"), "postgres": ("ingest", "index", "base"), "pgserver": ("ingest", "base"),
    "olefile": ("extract",), "defusedxml": ("extract",), "charset": ("extract",), "python-docx": ("extract",), "ppocr": ("extract",),
    "pdfplumber": ("extract", "pii"), "pypdfium2": ("extract", "pii"), "pillow": ("extract", "pii"), "openpyxl": ("extract", "pii", "use"),
    "python-hwpx": ("extract", "pii", "use"), "onnxruntime": ("extract", "index"), "numpy": ("extract", "index"),
    "pii-rules": ("pii",), "pseudonym": ("pii", "draft"),
    "tokenizers": ("index",), "embed-models": ("index",), "pgvector": ("index",), "bigram": ("index",), "rrf": ("index",), "rerank": ("index", "use"),
    "search-ops": ("index",), "handover": ("draft", "review", "use"), "difflib": ("review",), "markdown": ("use",),
    "llm-layer": ("draft", "use", "base"), "anthropic": ("draft",), "openai-api": ("draft",), "gemini": ("draft",),
    "capabilities": ("draft",), "baton-llm-server": ("draft",), "local-llm": ("draft",), "ollama": ("draft",), "onnxruntime-gpu": ("draft",),
}


# ───────────────────────── 기본 목록 ─────────────────────────

def _stack(key, category, title, role, *, package="", license="", where="", why="", status="using", url=""):
    return {"id": f"stack.{key}", "kind": "stack", "category": category, "title": title, "status": status,
            "data": {"role": role, "package": package, "license": license, "where": where, "why": why, "url": url,
                     "stages": list(STACK_STAGES.get(key, ("base",)))}}


STACK = [
    _stack("python", "실행 환경", "Python 3.12", "서버 전체(추출·검색·개인정보·API)", package="python", license="PSF",
           why="공공 정보화사업에서 흔히 쓰고, 문서 처리·AI 라이브러리가 많다."),
    _stack("uv", "실행 환경", "uv", "파이썬·패키지 설치와 실행을 명령 한 줄로(`uv run baton`)", license="MIT/Apache-2.0",
           where="pyproject.toml · uv.lock", url="https://docs.astral.sh/uv/",
           why="일반 업무 PC 에 파이썬을 따로 설치하지 않아도 같은 버전으로 재현된다."),
    _stack("fastapi", "웹·API", "FastAPI", "API(/api)와 화면 파일 제공", package="fastapi", license="MIT",
           where="app/main.py · app/api/", url="https://fastapi.tiangolo.com/"),
    _stack("uvicorn", "웹·API", "Uvicorn", "웹 서버(ASGI)", package="uvicorn", license="BSD-3-Clause", where="app/__main__.py"),
    _stack("pydantic", "웹·API", "Pydantic", "설정(config.yaml)·요청 검증", package="pydantic", license="MIT",
           where="app/settings.py"),
    _stack("httpx", "웹·API", "httpx", "모델 내려받기 · 외부 임베딩 API · ChatGPT·OpenAI 호환 LLM 호출", package="httpx",
           license="BSD-3-Clause", where="app/hf.py · app/embed.py · app/llm/openai_compat.py"),
    _stack("postgres", "DB·검색", "PostgreSQL 16", "원본 파일·추출 결과·벡터·검토 상태·관리자 목록을 한 DB 에", license="PostgreSQL",
           where="app/db.py · app/models.py", why="메타데이터·벡터·전문 검색을 한 DB 로 운영(OpenSearch 불필요)."),
    _stack("pgvector", "DB·검색", "pgvector", "벡터 코사인 거리 검색", package="pgvector", license="PostgreSQL",
           where="app/search.py", url="https://github.com/pgvector/pgvector"),
    _stack("pgserver", "DB·검색", "pgserver", "PostgreSQL+pgvector 를 설치 없이 내장 실행(data/pg)", package="pgserver",
           license="Apache-2.0", where="app/db.py", why="일반 업무 PC 에 DB 를 따로 설치하지 않아도 된다."),
    _stack("sqlalchemy", "DB·검색", "SQLAlchemy 2", "DB 테이블·질의", package="sqlalchemy", license="MIT", where="app/models.py"),
    _stack("psycopg", "DB·검색", "psycopg 3", "PostgreSQL 연결", package="psycopg", license="LGPL-3.0",
           why="동적 링크로만 쓰고 수정하지 않는다."),
    _stack("bigram", "DB·검색", "한국어 2글자(bi-gram) 전문 검색", "형태소 분석기 없이 '회신대기'·'회신을'이 '회신'으로 만나게",
           where="app/search.py", why="형태소 분석기보다 설치가 가볍고 신조어·고유명사에 강하다."),
    _stack("rrf", "DB·검색", "RRF 하이브리드 결합", "키워드·벡터 순위를 합침", where="app/search.py"),
    _stack("rerank", "DB·검색", "검색 순위 다시 매기기(KURE-Reranker-nano)",
           "하이브리드 상위 20개를 질문과 함께 읽어 다시 매김 — 질의응답 근거·자료 찾기. CPU int8 약 0.9초",
           license="Apache-2.0", where="app/rerank.py",
           why="데모 질문 1위 적중 61% → 94%(MRR 0.76 → 0.95), 메모리 +300MB. 받은 모델을 이 PC 에서 int8 로 줄임(onnx). 모델이 없으면 원래 순위."),
    _stack("search-ops", "DB·검색", "검색 연산자", '"구문" · -제외 · 형식:pdf · 폴더:회의', where="app/search.py"),
    _stack("olefile", "문서 추출·생성", "olefile + 자체 HWP 5.0 해석기", "HWP 문단·표·병합 셀 추출", package="olefile",
           license="BSD-2-Clause", where="app/extract/hwp.py", why="AGPL 인 pyhwp 를 쓰지 않으려고 공개 형식 문서로 직접 구현."),
    _stack("defusedxml", "문서 추출·생성", "defusedxml", "HWPX(OWPML) · ODT(공문 본문) · PPTX 의 XML 을 안전하게 읽기(외부 개체 차단)",
           package="defusedxml", license="PSF", where="app/extract/hwpx.py · odt.py · pptx.py"),
    _stack("pdfplumber", "문서 추출·생성", "pdfplumber", "PDF 쪽·표 추출, 비식별 PDF 의 글자 위치 찾기", package="pdfplumber",
           license="MIT", where="app/extract/pdf.py · app/pii/pdf.py", why="AGPL 인 PyMuPDF 를 쓰지 않는다."),
    _stack("pypdfium2", "문서 추출·생성", "pypdfium2", "PDF 쪽을 그림으로 그려 비식별 PDF 만들기", package="pypdfium2",
           license="Apache-2.0/BSD-3-Clause", where="app/pii/pdf.py"),
    _stack("pillow", "문서 추출·생성", "Pillow", "가림 상자 그리기·그림 PDF 저장", package="pillow", license="MIT-CMU",
           where="app/pii/pdf.py"),
    _stack("openpyxl", "문서 추출·생성", "openpyxl · xlrd", "엑셀(XLSX·XLS) 추출·서식 유지 비식별", package="openpyxl",
           license="MIT / BSD-3-Clause", where="app/extract/excel.py · app/pii/service.py"),
    _stack("python-docx", "문서 추출·생성", "python-docx", "워드(DOCX) 추출", package="python-docx", license="MIT",
           where="app/extract/word.py"),
    _stack("charset", "문서 추출·생성", "charset-normalizer", "TXT·CSV 인코딩(CP949·UTF-8) 판별", package="charset-normalizer",
           license="MIT", where="app/extract/text.py"),
    _stack("python-hwpx", "문서 추출·생성", "python-hwpx", "HWPX 문서 만들기(비식별본·인수인계서·HWP→HWPX 변환), 모의데이터 생성",
           package="python-hwpx", license="Apache-2.0", where="app/export.py · app/convert/hwp2hwpx.py · scripts/make_mock_data.py",
           url="https://github.com/airmang/python-hwpx"),
    _stack("markdown", "문서 추출·생성", "구조 보존 마크다운 변환", "문서를 표·제목을 살린 마크다운으로(외부 AI·후임자용)",
           where="app/export.py"),
    _stack("difflib", "문서 추출·생성", "문서 비교(신구대조)", "블록·표 셀 단위 비교, 글자 단위 강조(파이썬 difflib)",
           where="app/diff.py"),
    _stack("onnxruntime", "임베딩", "ONNX Runtime", "임베딩 모델과 오픈모델 LLM 을 CPU 로 계산(GPU·PyTorch 불필요)",
           package="onnxruntime", license="MIT", where="app/embed.py · app/llm/local.py"),
    _stack("tokenizers", "임베딩", "tokenizers", "모델 입력 토큰화(임베딩·LLM)", package="tokenizers", license="Apache-2.0",
           where="app/embed.py · app/llm/local.py"),
    _stack("numpy", "임베딩", "NumPy", "풀링·정규화 계산", package="numpy", license="BSD-3-Clause", where="app/embed.py"),
    _stack("psutil", "임베딩", "psutil", "PC 메모리 확인 → 임베딩 모델 추천, 모델 메모리 실측", package="psutil",
           license="BSD-3-Clause", where="app/embed_catalog.py · app/embed.py"),
    _stack("ppocr", "문서 추출·생성", "PP-OCRv5(PaddlePaddle 공식 ONNX)", "스캔 PDF·그림의 글자 읽기 — 검출 + 한국어 인식, CPU 쪽당 약 1초",
           license="Apache-2.0", where="app/ocr/"),
    _stack("embed-models", "임베딩", "임베딩 모델 카탈로그", "e5 · KoSimCSE · KURE · bge-m3 · EmbeddingGemma 등(관리자 [임베딩 모델])",
           where="config.yaml(embedding.profiles)"),
    _stack("pii-rules", "개인정보", "규칙·검증번호 기반 탐지", "15종(주민번호 검증번호·카드 Luhn 등) + 이름 재탐지",
           where="app/pii/", why="모델 없이 빠르고 결과가 같아 검토 흐름에 맞다."),
    _stack("web", "화면", "빌드 없는 ES 모듈 + 자체 CSS", "화면(web/) — 외부 CDN·글꼴 없이 동작", where="web/",
           why="폐쇄망·일반 업무 PC 에서 빌드 도구 없이 바로 열린다."),
    _stack("docker", "배포", "Docker · docker compose", "컨테이너 실행(pgvector/pgvector:pg16)", where="Dockerfile · docker-compose.yml"),
    _stack("launcher", "배포", "더블클릭 실행(run.bat · run.sh)", "uv 설치 → 실행 → 브라우저 열기(단일 실행파일 대신)",
           where="run.bat · run.sh", why="서명 없는 실행파일은 업무 PC 보안 프로그램이 막고 600MB 를 넘는다. 소스 그대로 실행해 저장소 코드와 같다."),
    _stack("cloudrun", "배포", "Google Cloud Run + Neon PostgreSQL", "웹 체험판(무료 한도 · 접근 코드 · 관리자 코드 · 처리 한도)", status="planned",
           where="deploy/cloudrun.sh",
           why="HF Docker Space 는 유료, Render 무료는 512MB, Supabase 무료는 1주 비활성 시 정지 → 컨테이너 그대로 도는 Cloud Run + 정지 없는 Neon"),
    _stack("caddy", "배포", "Caddy (서버 한 대 HTTPS)", "VM 에서 docker compose 앞단 자동 인증서", status="planned",
           where="deploy/compose.web.yml · deploy/Caddyfile", license="Apache-2.0"),
    _stack("llm-layer", "LLM", "LLM 연결 계층(app/llm)", "설정 한 줄(LLM_ACTIVE)로 상용 API·오픈모델 교체 · 폴백 · 호출 기록",
           where="app/llm/__init__.py · config.yaml(llm)", why="모델 비종속: 업무 코드는 generate() 하나만 부른다."),
    _stack("anthropic", "LLM", "Anthropic SDK — Claude", "Claude Opus 5.5 호출(스트리밍 · JSON 형식 · 거절 시 서버 대체 모델)",
           package="anthropic", license="MIT", where="app/llm/claude.py", url="https://platform.claude.com/docs"),
    _stack("openai-api", "LLM", "ChatGPT · OpenAI 호환 API", "gpt-6-luna 등 · Ollama·vLLM 같은 로컬 서버도 같은 형식으로",
           where="app/llm/openai_compat.py", url="https://developers.openai.com/api/docs/models/all"),
    _stack("gemini", "LLM", "Gemini — OpenAI 호환 엔드포인트", "gemini-3.8-flash 등 · 새 SDK 없이 같은 어댑터(json_schema · reasoning_effort)",
           where="app/llm/openai_compat.py · config.yaml(gemini)", url="https://ai.google.dev/gemini-api/docs/openai",
           why="상용 API 3종(Claude·ChatGPT·Gemini)을 .env 의 키 하나로 고르게 한다."),
    _stack("capabilities", "LLM", "AI 기능 사용 가능 판정(app/llm/capabilities.py)", "키·서버 응답·모델 파일로 기능별 판정 → 쓸 AI 가 없으면 화면이 '제한'으로 막고 API 는 409",
           where="app/llm/capabilities.py · web/js/ai.js(aiLock)", why="AI 없는 PC 에서 조용히 대신 쓰지 않고, 무엇이 막혔고 무엇은 되는지 분명히 보인다."),
    _stack("baton-llm-server", "LLM", "Baton LLM 서버(llm-server/)", "내 PC GPU 의 오픈모델을 OpenAI 호환 API 로 — API 키 · 16GB VRAM 적합성 판정 · 동시 실행 제한 · 상태 화면",
           where="llm-server/ · config.yaml(mypc)", license="MIT",
           why="EXAONE 3.5 7.8B · Gemma 4 12B 를 RTX 4070 Ti SUPER 로 돌린다 · 웹 체험판·다른 PC 가 같은 모델을 쓴다."),
    _stack("local-llm", "LLM", "오픈모델 직접 실행 — Gemma 3 1B · EXAONE 3.5 2.4B", "설치 없이 ONNX Runtime 으로 이 PC 에서 생성(KV 캐시) · NVIDIA GPU 면 CUDA",
           where="app/llm/local.py", why="일반 업무 PC 에 Ollama 등을 따로 깔지 않아도 오픈모델이 돈다. 모델 파일만 처음 한 번 자동으로 받음."),
    _stack("onnxruntime-gpu", "LLM", "ONNX Runtime GPU (선택)", "GPU PC 에서 이 PC 모델을 CUDA 로(EXAONE 2.4B 초당 약 84토큰, CPU 의 7배)",
           where="run.bat · app/llm/local.py", license="MIT",
           why="프로젝트 의존성은 CPU 판 그대로 두고 `uv run --with onnxruntime-gpu[cuda,cudnn]` 로 덧씌운다(충돌 없음)."),
    _stack("handover", "인수인계서", "초안·출처 대조·검토·버전(app/handover)", "규칙 단서(일정·현안·연락처·R&R) + AI 문장, 근거 번호 → 출처, 숫자·날짜·금액·이름 대조, 버전 비교·복원",
           where="app/handover/ · config.yaml(handover.sections · optional_sections)", why="모든 항목에 출처, 전임자 검토·승인 뒤 후임자에게 게시"),
    _stack("pseudonym", "LLM", "외부 LLM 전송 가명처리", "[인물1] 같은 가명으로 바꿔 보내고 응답에서 되돌림",
           where="app/pii/deidentify.py(Pseudonymizer) · app/llm/__init__.py"),
    _stack("ollama", "LLM", "Ollama (내 PC LLM 서버 엔진)", "양자화 GGUF · GPU 자동 분배 · 모델 받기 — Baton LLM 서버가 앞단에서 문맥 길이·JSON 스키마·사고 수준을 정해 부른다",
           where="llm-server/server/engines.py · config.yaml(local-server)", license="MIT", url="https://ollama.com"),
    _stack("pytest", "개발·품질", "pytest", "전체 흐름 시험(내장 DB)", package="pytest", license="MIT", status="dev", where="tests/"),
    _stack("reportlab", "개발·품질", "reportlab", "모의데이터 PDF 생성", package="reportlab", license="BSD", status="dev",
           where="scripts/make_mock_data.py"),
    _stack("security", "개발·품질", "GitLab 보안 검사 5종", "Gitleaks · Semgrep · OSV-Scanner · Trivy · Syft(푸시 때)",
           status="dev", why="비밀값·취약 의존성이 있으면 푸시가 거부된다."),
]


def _dev_items() -> list[dict]:
    """개발 관리 항목(DEV_DOCS_DIR/catalog_seed.json — 있을 때만). 배포본에는 없다."""
    folder = get_settings().app.dev_docs_dir
    path = ROOT_DIR / folder / "catalog_seed.json" if folder else None
    if not path or not path.exists():
        return []
    extra = json.loads(path.read_text(encoding="utf-8"))
    for item in STACK:
        refs = extra.get("stack_refs", {}).get(item["id"])
        if refs:
            item["data"]["refs"] = refs
    return extra.get("items", [])


SEED = STACK + _dev_items()


# ───────────────────────── DB 맞추기·조회·수정 ─────────────────────────

def _hash(item: dict) -> str:
    return hashlib.sha256(json.dumps(item, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _apply(row: CatalogItem, item: dict, sort: int) -> None:
    row.kind, row.parent, row.category = item["kind"], item.get("parent", ""), item.get("category", "")
    row.title, row.status, row.data, row.sort = item["title"], item.get("status", ""), dict(item.get("data", {})), sort
    row.source, row.seed_hash = "seed", _hash(item)


def sync(db: Session) -> dict:
    """기본 목록을 DB 에 맞춘다. 화면에서 고친 항목은 건드리지 않는다."""
    seed_ids = {item["id"] for item in SEED}
    rows = {r.id: r for r in db.scalars(select(CatalogItem))}
    added = updated = removed = 0
    for sort, item in enumerate(SEED):
        row = rows.get(item["id"])
        if row is None:
            row = CatalogItem(id=item["id"])
            _apply(row, item, sort)
            db.add(row)
            added += 1
        elif row.source == "seed" and (row.seed_hash != _hash(item) or row.sort != sort):
            _apply(row, item, sort)
            updated += 1
    for rid, row in rows.items():
        kept_child = any(r.parent == rid and r.source != "seed" for r in rows.values())
        if rid not in seed_ids and row.source == "seed" and not kept_child:  # 목록에서 뺀 기본 항목
            db.delete(row)
            removed += 1
    db.commit()
    return {"added": added, "updated": updated, "removed": removed}


def _version(package: str) -> str:
    if package == "python":
        return platform.python_version()
    if not package:
        return ""
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return ""


def item_out(row: CatalogItem) -> dict:
    out = {"id": row.id, "kind": row.kind, "parent": row.parent, "category": row.category, "title": row.title,
           "status": row.status, "data": row.data or {}, "source": row.source, "updated_at": row.updated_at,
           "seed": row.id in _SEED_BY_ID}
    if row.kind == "stack":
        out["version"] = _version((row.data or {}).get("package", ""))
    return out


def list_all(db: Session) -> dict:
    rows = db.scalars(select(CatalogItem).order_by(CatalogItem.sort, CatalogItem.updated_at)).all()
    items = [item_out(r) for r in rows]
    features = [i for i in items if i["kind"] == "feature"]
    counts = {k: sum(1 for f in features if f["status"] == k) for k in FEATURE_STATUS}
    active = [f for f in features if f["status"] != "skip"]
    return {
        "stack": [i for i in items if i["kind"] == "stack"],
        "refs": [i for i in items if i["kind"] == "ref"],
        "features": features,
        "feature_status": FEATURE_STATUS, "stack_status": STACK_STATUS,
        "ref_categories": REF_CATEGORIES, "stack_categories": STACK_CATEGORIES, "flow": FLOW,
        "summary": {"counts": counts, "total": len(active),
                    "percent": round(100 * counts["done"] / len(active)) if active else 0},
    }


_SEED_BY_ID = {item["id"]: item for item in SEED}


class CatalogError(ValueError):
    pass


def _check(kind: str, status: str, parent: str, db: Session) -> None:
    if kind not in KINDS:
        raise CatalogError("kind 는 stack · ref · feature 중 하나입니다.")
    if KINDS[kind] and status not in KINDS[kind]:
        raise CatalogError(f"알 수 없는 상태입니다: {status}")
    if kind == "feature":
        ref = db.get(CatalogItem, parent)
        if ref is None or ref.kind != "ref":
            raise CatalogError("기능은 참고 자료(사례)에 딸려야 합니다.")


def create(db: Session, kind: str, title: str, *, parent: str = "", category: str = "", status: str = "",
           data: dict | None = None) -> CatalogItem:
    """화면에서 항목을 더한다(id 는 종류와 순번으로 만든다)."""
    title = title.strip()
    if not title:
        raise CatalogError("제목을 입력하세요.")
    status = status or {"stack": "using", "feature": "todo"}.get(kind, "")
    _check(kind, status, parent, db)
    prefix = {"stack": "stack.user", "ref": "ref.user", "feature": f"feat.{parent.removeprefix('ref.')}.user"}[kind]
    n = 1
    while db.get(CatalogItem, f"{prefix}{n}"):
        n += 1
    last = db.scalar(select(CatalogItem.sort).order_by(CatalogItem.sort.desc()).limit(1)) or 0
    row = CatalogItem(id=f"{prefix}{n}", kind=kind, parent=parent if kind == "feature" else "", category=category.strip(),
                      title=title[:300], status=status, data=dict(data or {}), sort=last + 1, source="user")
    db.add(row)
    db.commit()
    return row


def update(db: Session, row: CatalogItem, *, title: str | None = None, category: str | None = None,
           status: str | None = None, data: dict | None = None) -> CatalogItem:
    if status is not None:
        _check(row.kind, status, row.parent, db)
        row.status = status
    if title is not None:
        if not title.strip():
            raise CatalogError("제목을 입력하세요.")
        row.title = title.strip()[:300]
    if category is not None:
        row.category = category.strip()[:100]
    if data is not None:
        row.data = {**(row.data or {}), **data}
    row.source = "user"
    db.commit()
    return row


def reset(db: Session, row: CatalogItem) -> CatalogItem:
    """화면에서 고친 기본 항목을 이 파일의 내용으로 되돌린다."""
    item = _SEED_BY_ID.get(row.id)
    if item is None:
        raise CatalogError("화면에서 추가한 항목이라 되돌릴 기본값이 없습니다.")
    _apply(row, item, SEED.index(item))
    db.commit()
    return row


def delete(db: Session, row: CatalogItem) -> None:
    if row.id in _SEED_BY_ID:
        raise CatalogError("기본 목록 항목은 지울 수 없습니다(상태를 '채택 안 함'으로 바꾸세요).")
    for child in db.scalars(select(CatalogItem).where(CatalogItem.parent == row.id)):
        db.delete(child)
    db.delete(row)
    db.commit()
