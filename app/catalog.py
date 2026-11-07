"""관리자 화면의 기술 스택 · 참고 자료 · 참고 사례 기능 적용 현황(DB catalog_items).

기본 목록(SEED)은 이 파일 한 곳에 두고, 앱이 시작할 때 DB 에 맞춘다.
  · 새 기본 항목은 추가하고, 화면에서 고치지 않은 기본 항목은 이 파일 내용으로 갱신한다.
  · 화면에서 고친 항목(source=user)은 그대로 둔다([기본값으로 되돌리기]로 이 파일 내용으로 돌릴 수 있다).
  · 화면에서 추가한 항목은 이 파일에 없어도 지우지 않는다.
기능을 구현하면 여기 status 와 docs/roadmap.yaml 을 함께 고친다.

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
     "does": ["14종 탐지(주민번호·전화·계좌·이름 …)", "사람이 검토 · 항상 가릴 값/예외", "가림·가명·삭제 비식별본(엑셀·PDF·한글 형식 유지)",
              "외부 AI 로는 가명처리한 글만"], "screens": [["/pii", "개인정보"]]},
    {"key": "index", "title": "검색 준비", "icon": "search", "runs": "이 PC CPU", "ai": "",
     "does": ["제목 경로를 살린 검색 단위(청크)", "의미 벡터(임베딩, ONNX) + 2글자 전문 검색", "키워드·벡터 순위 합치기(RRF) · 검색 연산자"],
     "screens": [["/search", "검색"]]},
    {"key": "draft", "title": "초안·출처", "icon": "spark", "runs": "규칙: 이 PC · AI: 고른 곳", "ai": "초안 다듬기(선택)",
     "does": ["'사무 인계·인수서' 표준 서식대로 규칙 초안", "AI 가 문장을 다듬되 모든 항목에 출처(파일·위치)", "출처 대조로 근거 없는 문장은 [검증 필요]",
              "상용 API: 경량 모델이 넓게 읽어 사실표 → 원문 대조 → 플래그십이 작성 · 같은 요청은 저장한 응답으로", "누락·충돌·불확실 표시"], "screens": [["/handover", "인수인계서"]]},
    {"key": "review", "title": "검토·승인", "icon": "check", "runs": "이 PC", "ai": "초안 AI 검토(선택)",
     "does": ["전임자가 고치고 판으로 저장 · 판 비교", "승인 전 점검(남은 확인 표시)", "전임자 질문함"],
     "screens": [["/handover", "인수인계서"], ["/questions", "질문함"]]},
    {"key": "use", "title": "후임자 활용", "icon": "chat", "runs": "이 PC · AI: 고른 곳", "ai": "질의응답 · 업무매뉴얼(선택)",
     "does": ["근거와 함께 답하는 질의응답", "업무 달력(ICS) · 연락망(엑셀)", "한글(HWPX) 인수인계서 · 완료 보고 · 결과물 묶음",
              "Brain(지식 그래프): 폴더·문서·주제·업무·관계자의 연결을 출처 기준으로 탐색"],
     "screens": [["/home", "후임자 홈"], ["/calendar", "업무 달력"], ["/qa", "질의응답"], ["/manual", "업무매뉴얼"], ["/brain", "Brain"]]},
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
    "tokenizers": ("index",), "embed-models": ("index",), "pgvector": ("index",), "bigram": ("index",), "rrf": ("index",),
    "search-ops": ("index",), "handover": ("draft", "review", "use"), "difflib": ("review",), "markdown": ("use",),
    "llm-layer": ("draft", "use", "base"), "anthropic": ("draft",), "openai-api": ("draft",), "gemini": ("draft",),
    "capabilities": ("draft",), "baton-llm-server": ("draft",), "local-llm": ("draft",), "ollama": ("draft",), "onnxruntime-gpu": ("draft",),
}


# ───────────────────────── 기본 목록 ─────────────────────────

def _stack(key, category, title, role, *, package="", license="", where="", why="", status="using", url="", refs=()):
    return {"id": f"stack.{key}", "kind": "stack", "category": category, "title": title, "status": status,
            "data": {"role": role, "package": package, "license": license, "where": where, "why": why, "url": url,
                     "refs": [f"ref.{r}" for r in refs], "stages": list(STACK_STAGES.get(key, ("base",)))}}


def _ref(key, category, title, summary, *, url="", links=(), org="", license="", takeaway="", no=""):
    data = {"summary": summary, "url": url, "links": list(links), "org": org, "license": license, "takeaway": takeaway}
    if no:
        data["no"] = no  # 사용자가 지정한 참고 사례 번호(사례1~7)
    return {"id": f"ref.{key}", "kind": "ref", "category": category, "title": title, "status": "", "data": data}


def _feat(ref, key, title, how, status, *, roadmap="", better="", note=""):
    return {"id": f"feat.{ref}.{key}", "kind": "feature", "parent": f"ref.{ref}", "category": "", "title": title,
            "status": status, "data": {"how": how, "roadmap": roadmap, "better": better, "note": note}}


STACK = [
    _stack("python", "실행 환경", "Python 3.12", "서버 전체(추출·검색·개인정보·API)", package="python", license="PSF",
           why="공공 정보화사업에서 흔히 쓰고, 문서 처리·AI 라이브러리가 많다."),
    _stack("uv", "실행 환경", "uv", "파이썬·패키지 설치와 실행을 명령 한 줄로(`uv run baton`)", license="MIT/Apache-2.0",
           where="pyproject.toml · uv.lock", url="https://docs.astral.sh/uv/",
           why="심사위원 PC 에 파이썬을 따로 설치하지 않아도 같은 버전으로 재현된다."),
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
           where="app/search.py", url="https://github.com/pgvector/pgvector", refs=("pgvector",)),
    _stack("pgserver", "DB·검색", "pgserver", "PostgreSQL+pgvector 를 설치 없이 내장 실행(data/pg)", package="pgserver",
           license="Apache-2.0", where="app/db.py", why="심사위원 PC 에 DB 를 따로 설치하지 않아도 된다."),
    _stack("sqlalchemy", "DB·검색", "SQLAlchemy 2", "DB 테이블·질의", package="sqlalchemy", license="MIT", where="app/models.py"),
    _stack("psycopg", "DB·검색", "psycopg 3", "PostgreSQL 연결", package="psycopg", license="LGPL-3.0",
           why="동적 링크로만 쓰고 수정하지 않는다."),
    _stack("bigram", "DB·검색", "한국어 2글자(bi-gram) 전문 검색", "형태소 분석기 없이 '회신대기'·'회신을'이 '회신'으로 만나게",
           where="app/search.py", why="형태소 분석기(사례5 Lindera 등)보다 설치가 가볍고 신조어·고유명사에 강하다.",
           refs=("docufinder",)),
    _stack("rrf", "DB·검색", "RRF 하이브리드 결합", "키워드·벡터 순위를 합침", where="app/search.py", refs=("rrf", "docufinder")),
    _stack("search-ops", "DB·검색", "검색 연산자", '"구문" · -제외 · 형식:pdf · 폴더:회의', where="app/search.py",
           refs=("docufinder",)),
    _stack("olefile", "문서 추출·생성", "olefile + 자체 HWP 5.0 해석기", "HWP 문단·표·병합 셀 추출", package="olefile",
           license="BSD-2-Clause", where="app/extract/hwp.py", why="AGPL 인 pyhwp 를 쓰지 않으려고 공개 형식 문서로 직접 구현.",
           refs=("hwp-spec",)),
    _stack("defusedxml", "문서 추출·생성", "defusedxml", "HWPX(OWPML) · ODT(공문 본문) · PPTX 의 XML 을 안전하게 읽기(외부 개체 차단)",
           package="defusedxml", license="PSF", where="app/extract/hwpx.py · odt.py · pptx.py", refs=("owpml",)),
    _stack("pdfplumber", "문서 추출·생성", "pdfplumber", "PDF 쪽·표 추출, 비식별 PDF 의 글자 위치 찾기", package="pdfplumber",
           license="MIT", where="app/extract/pdf.py · app/pii/pdf.py", why="AGPL 인 PyMuPDF 를 쓰지 않는다."),
    _stack("pypdfium2", "문서 추출·생성", "pypdfium2", "PDF 쪽을 그림으로 그려 비식별 PDF 만들기", package="pypdfium2",
           license="Apache-2.0/BSD-3-Clause", where="app/pii/pdf.py", refs=("nothing",)),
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
           url="https://github.com/airmang/python-hwpx", refs=("python-hwpx", "kordoc")),
    _stack("markdown", "문서 추출·생성", "구조 보존 마크다운 변환", "문서를 표·제목을 살린 마크다운으로(외부 AI·후임자용)",
           where="app/export.py", refs=("kordoc",)),
    _stack("difflib", "문서 추출·생성", "문서 비교(신구대조)", "블록·표 셀 단위 비교, 글자 단위 강조(파이썬 difflib)",
           where="app/diff.py", refs=("kordoc",)),
    _stack("onnxruntime", "임베딩", "ONNX Runtime", "임베딩 모델과 공통기반 LLM 을 CPU 로 계산(GPU·PyTorch 불필요)",
           package="onnxruntime", license="MIT", where="app/embed.py · app/llm/local.py", refs=("docufinder",)),
    _stack("tokenizers", "임베딩", "tokenizers", "모델 입력 토큰화(임베딩·LLM)", package="tokenizers", license="Apache-2.0",
           where="app/embed.py · app/llm/local.py"),
    _stack("numpy", "임베딩", "NumPy", "풀링·정규화 계산", package="numpy", license="BSD-3-Clause", where="app/embed.py"),
    _stack("psutil", "임베딩", "psutil", "PC 메모리 확인 → 임베딩 모델 추천, 모델 메모리 실측", package="psutil",
           license="BSD-3-Clause", where="app/embed_catalog.py · app/embed.py"),
    _stack("ppocr", "문서 추출·생성", "PP-OCRv5(PaddlePaddle 공식 ONNX)", "스캔 PDF·그림의 글자 읽기 — 검출 + 한국어 인식, CPU 쪽당 약 1초",
           license="Apache-2.0", where="app/ocr/", refs=("kordoc",)),
    _stack("embed-models", "임베딩", "임베딩 모델 카탈로그", "e5 · KoSimCSE · KURE · bge-m3 · EmbeddingGemma 등(관리자 [임베딩 모델])",
           where="config.yaml(embedding.profiles)", refs=("e5", "kosimcse", "kure", "bge-m3", "ko-retrieval-bench")),
    _stack("pii-rules", "개인정보", "규칙·검증번호 기반 탐지", "14종(주민번호 검증번호·카드 Luhn 등) + 이름 재탐지",
           where="app/pii/", why="모델 없이 빠르고 결과가 같아 검토 흐름에 맞다.", refs=("pseudonym-guide",)),
    _stack("web", "화면", "빌드 없는 ES 모듈 + 자체 CSS", "화면(web/) — 외부 CDN·글꼴 없이 동작", where="web/",
           why="폐쇄망·심사 PC 에서 빌드 도구 없이 바로 열린다."),
    _stack("docker", "배포", "Docker · docker compose", "컨테이너 실행(pgvector/pgvector:pg16)", where="Dockerfile · docker-compose.yml"),
    _stack("launcher", "배포", "더블클릭 실행(run.bat · run.sh)", "uv 설치 → 실행 → 브라우저 열기(단일 실행파일 대신)",
           where="run.bat · run.sh", why="서명 없는 실행파일은 업무 PC 보안 프로그램이 막고 600MB 를 넘는다. 소스 그대로 실행해 심사 코드와 같다."),
    _stack("cloudrun", "배포", "Google Cloud Run + Neon PostgreSQL", "웹 체험판(무료 한도 · 접근 코드 · 관리자 코드 · 처리 한도)", status="planned",
           where="deploy/cloudrun.sh · docs/03_배포_및_실행환경.md",
           why="HF Docker Space 는 유료, Render 무료는 512MB, Supabase 무료는 1주 비활성 시 정지 → 컨테이너 그대로 도는 Cloud Run + 정지 없는 Neon"),
    _stack("caddy", "배포", "Caddy (서버 한 대 HTTPS)", "VM 에서 docker compose 앞단 자동 인증서", status="planned",
           where="deploy/compose.web.yml · deploy/Caddyfile", license="Apache-2.0"),
    _stack("llm-layer", "LLM", "LLM 연결 계층(app/llm)", "설정 한 줄(LLM_ACTIVE)로 상용 API·공통기반 모델 교체 · 폴백 · 호출 기록",
           where="app/llm/__init__.py · config.yaml(llm)", why="확산용이성(모델 비종속): 업무 코드는 generate() 하나만 부른다.",
           refs=("privacy-ws",)),
    _stack("anthropic", "LLM", "Anthropic SDK — Claude", "Claude Opus 5.5 호출(스트리밍 · JSON 형식 · 거절 시 서버 대체 모델)",
           package="anthropic", license="MIT", where="app/llm/claude.py", url="https://platform.claude.com/docs"),
    _stack("openai-api", "LLM", "ChatGPT · OpenAI 호환 API", "gpt-6-luna 등 · Ollama·vLLM 같은 로컬 서버도 같은 형식으로",
           where="app/llm/openai_compat.py", url="https://developers.openai.com/api/docs/models/all"),
    _stack("gemini", "LLM", "Gemini — OpenAI 호환 엔드포인트", "gemini-3.8-flash 등 · 새 SDK 없이 같은 어댑터(json_schema · reasoning_effort)",
           where="app/llm/openai_compat.py · config.yaml(gemini)", url="https://ai.google.dev/gemini-api/docs/openai",
           why="상용 API 3종(Claude·ChatGPT·Gemini)을 .env 의 키 하나로 고르게 한다."),
    _stack("capabilities", "LLM", "AI 기능 사용 가능 판정(app/llm/capabilities.py)", "키·서버 응답·모델 파일로 기능별 판정 → 쓸 AI 가 없으면 화면이 '제한'으로 막고 API 는 409",
           where="app/llm/capabilities.py · web/js/ai.js(aiLock)", why="AI 없는 PC 에서 조용히 대신 쓰지 않고, 무엇이 막혔고 무엇은 되는지 분명히 보인다."),
    _stack("baton-llm-server", "LLM", "Baton LLM 서버(llm-server/)", "내 PC GPU 의 공통기반 모델을 OpenAI 호환 API 로 — API 키 · 16GB VRAM 적합성 판정 · 동시 실행 제한 · 상태 화면",
           where="llm-server/ · config.yaml(mypc)", license="MIT",
           why="2종 모델 입증(EXAONE 3.5 7.8B · Gemma 4 12B, RTX 4070 Ti SUPER) · 웹 체험판·다른 PC 가 같은 모델을 쓴다."),
    _stack("local-llm", "LLM", "공통기반 모델 직접 실행 — Gemma 3 1B · EXAONE 3.5 2.4B", "설치 없이 ONNX Runtime 으로 이 PC 에서 생성(KV 캐시) · NVIDIA GPU 면 CUDA",
           where="app/llm/local.py", why="심사 PC 에 Ollama 등을 따로 깔지 않아도 공통기반 모델이 돈다. 모델 파일만 처음 한 번 자동으로 받음.",
           refs=("gemma", "exaone")),
    _stack("onnxruntime-gpu", "LLM", "ONNX Runtime GPU (선택)", "GPU PC 에서 이 PC 모델을 CUDA 로(EXAONE 2.4B 초당 약 84토큰, CPU 의 7배)",
           where="run.bat · app/llm/local.py", license="MIT",
           why="프로젝트 의존성은 CPU 판 그대로 두고 `uv run --with onnxruntime-gpu[cuda,cudnn]` 로 덧씌운다(충돌 없음)."),
    _stack("handover", "인수인계서", "초안·출처 대조·검토·판(app/handover)", "규칙 단서(일정·현안·연락처·R&R) + AI 문장, 근거 번호 → 출처, 숫자·날짜·금액·이름 대조, 판 비교·복원",
           where="app/handover/ · config.yaml(handover.sections · optional_sections)", why="기본기능 ②③: 모든 항목에 출처, 전임자 검토·승인 뒤 후임자에게 게시"),
    _stack("pseudonym", "LLM", "외부 LLM 전송 가명처리", "[인물1] 같은 가명으로 바꿔 보내고 응답에서 되돌림",
           where="app/pii/deidentify.py(Pseudonymizer) · app/llm/__init__.py", refs=("pseudonym-guide",)),
    _stack("ollama", "LLM", "Ollama (내 PC LLM 서버 엔진)", "양자화 GGUF · GPU 자동 분배 · 모델 받기 — Baton LLM 서버가 앞단에서 문맥 길이·JSON 스키마·사고 수준을 정해 부른다",
           where="llm-server/server/engines.py · config.yaml(local-server)", license="MIT", url="https://ollama.com"),
    _stack("pytest", "개발·품질", "pytest", "전체 흐름 시험(내장 DB)", package="pytest", license="MIT", status="dev", where="tests/"),
    _stack("reportlab", "개발·품질", "reportlab", "모의데이터 PDF 생성", package="reportlab", license="BSD", status="dev",
           where="scripts/make_mock_data.py"),
    _stack("security", "개발·품질", "GitLab 보안 검사 5종", "Gitleaks · Semgrep · OSV-Scanner · Trivy · Syft(푸시 때)",
           status="dev", why="비밀값·취약 의존성이 있으면 푸시가 거부된다."),
]

REFS = [
    # ── 사용자가 지정한 참고 사례 7건 ──
    _ref("privacy-ws", "참고 사례", "개인정보자문 작업 공간",
         "침해사건 조사·자문과 보고서 초안을 법령·판례·결정문 근거로 돕는 웹 도구. 사건별 작업 공간, 출처 붙은 답변, "
         "한글 양식 보고서 초안, AI 엔진 선택(Codex·GPT·Claude·로컬).",
         url="https://hollobit.github.io/PAX/case/f2e5fa95789e73fb.html", links=["https://gitlab.aigov.go.kr/jh.noh/privacy"],
         takeaway="사건(=업무) 단위 작업 공간 · 근거 붙은 답변 · 양식·작성 지침을 분리한 보고서 초안 · 모델 선택", no="사례1"),
    _ref("sdhg", "참고 사례", "쉽다한글 — 한글(HWP) 작업 효율화",
         "교육청 실무자가 만든 한글 편집 도우미(AI 없음). 공문서 목차(□ ○ -) 정리, 표 정리, 내 양식 등록, 날짜·금액 표기, 문서 취합.",
         url="https://hollobit.github.io/PAX/case/e93a0e5c75f51a7b.html", links=["https://brojun.kr/sdhg/"],
         takeaway="공문서 개조식 기호 체계 · 기관 양식 등록 · 금액·날짜 표기 규칙", no="사례2"),
    _ref("gov-office", "참고 사례", "범정부오피스 — 공문서 편집 자동화",
         "공무원이 예산 없이 만든 공문서 편집 자동화 프로그램(AI 없음, 결정적 도구). 여러 기관에서 재사용.",
         url="https://hollobit.github.io/PAX/case/145a534a79c6fc53.html",
         takeaway="AI 없이도 같은 입력에 같은 결과를 내는 기본 기능 · 공문서 서식 자동화", no="사례3"),
    _ref("kordoc", "참고 사례", "Kordoc — 한국 문서 파싱, 문서 생산까지",
         "HWP·HWPX·PDF·오피스를 마크다운·블록 구조로 바꾸고(표 병합 셀 보존), 블록·셀 단위 비교, 마크다운→HWPX 생성(공문서 프리셋), "
         "양식 채우기, 공공언어 검수, 로컬 OCR(PP-OCRv5), 개인정보 마스킹, 오프라인 모드, MCP 서버. Node.js·MIT.",
         url="https://hollobit.github.io/PAX/case/8ff758ac1d5e40eb.html", links=["https://github.com/chrisryugj/kordoc"],
         org="광진구 류승인(개인)", license="MIT",
         takeaway="구조 보존 변환 · 신구대조 · HWPX 생산 · 양식 채우기 · 검수 게이트 — 추출을 넘어 '문서 생산'까지", no="사례4"),
    _ref("docufinder", "참고 사례", "Anything(Docufinder) — 본문으로 찾는 오프라인 문서 검색기",
         "Tauri(Rust) 데스크톱 앱. SQLite FTS5 + KoSimCSE(ONNX, 768차원) 벡터를 RRF 로 합친 하이브리드 검색, 검색 연산자, "
         "실시간 증분 색인, 근거 쪽 표시 AI 답변, 원본 레이아웃 미리보기, 검색 품질 회귀셋(공공문서 50건·질의 44개).",
         url="https://hollobit.github.io/PAX/case/de4b2dab339d69b7.html", links=["https://github.com/chrisryugj/Docufinder"],
         org="광진구 류승인(개인)", license="BSL-1.1(2030년 Apache-2.0 전환)",
         takeaway="하이브리드 RRF · 한국어 임베딩 · 검색 연산자 · 바뀐 파일만 다시 색인 · 품질 회귀셋으로 모델 비교", no="사례5"),
    _ref("nothing", "참고 사례", "Nothing — PDF 개인정보 완전 로컬 마스킹",
         "PDF 를 열어 개인정보를 가리고 결과를 확인한 뒤 저장하는 과정을 PC 안에서 처리(외부 전송 없음, AI 없음). AGPL-3.0.",
         url="https://hollobit.github.io/PAX/case/1c77044568e730de.html", license="AGPL-3.0",
         takeaway="PDF 원래 모양을 유지한 가림 · 확인 후 저장 · 완전 로컬", no="사례6"),
    _ref("gongmun", "참고 사례", "공문 생성기 — 자연어를 공문서로",
         "짧은 자연어 입력을 격식 있는 공문 형식으로 바꿔 주는 웹 도구(LLM).",
         url="https://hollobit.github.io/PAX/case/651bfec5c1ede6d1.html", links=["https://gongmun.com/"],
         takeaway="공문 형식 규범을 내장한 생성 · 사람이 최종 확정", no="사례7"),
    # ── 설계 때 분석한 인수인계 사례(docs/01_사례분석_및_설계.md 2장) ──
    _ref("handover-memory", "인수인계 사례", "업무기억 AI", "폴더 조사 → 추출·색인 → 12개 항목 초안 → 보완질문 → DOCX. "
         "항목별 근거만 AI 에 전달하고 [근거 E1] 번호를 검증, 규칙 기반 시험 모드.",
         links=["https://gitlab.aigov.go.kr/adms25/local-handover-ai"], takeaway="근거 번호 검증 · 규칙 모드"),
    _ref("naepyeon", "인수인계 사례", "내편이음", "최근 문서를 업무별·월별로 정리. 생성형 모델 없이 규칙과 원문 발췌만 사용.",
         links=["https://gitlab.aigov.go.kr/safety/naepyeon-ieum"], takeaway="AI 없는 결정적 정리 · 체험 화면"),
    _ref("workpack", "인수인계 사례", "WorkPack", "문서 검색 + 담당자 확인 내용을 매뉴얼로, 업무 전체를 암호화 패키지로 이관.",
         links=["https://gitlab.aigov.go.kr/y2kthr/workpack"], takeaway="질문·답변·출처 기록 보존 · 이관 패키지"),
    _ref("workdesk", "인수인계 사례", "WORKDESK", "정보시스템 운영 업무관리 + 문서 분석 + 인수인계 ZIP. PDF 쪽·시트 위치를 근거로 유지.",
         links=["https://gitlab.aigov.go.kr/sonwk/workdesk"], takeaway="근거 위치 보존 · 판독 실패 범위 표시"),
    _ref("safedoc", "인수인계 사례", "safeDoc", "규칙 + 로컬 AI 이중 탐지로 개인정보 재현율을 높인 비식별 도구.",
         takeaway="규칙 1차 + 모델 2차 탐지(사람이 확정)"),
    # ── 오픈소스·도구 ──
    _ref("python-hwpx", "오픈소스·도구", "python-hwpx", "한글 없이 HWPX 를 만들고 고치는 파이썬 라이브러리(HWP 5.0 저장 포함).",
         url="https://github.com/airmang/python-hwpx", license="Apache-2.0", takeaway="HWPX 생성(비식별본·인수인계서)"),
    _ref("pgvector", "오픈소스·도구", "pgvector", "PostgreSQL 벡터 확장.", url="https://github.com/pgvector/pgvector",
         license="PostgreSQL"),
    _ref("pax", "오픈소스·도구", "모두의 공공AX 사례 아카이브(PAX)", "공공 AI 사례 589건과 설계 패턴 카탈로그(A·B·C·F 패턴).",
         url="https://hollobit.github.io/PAX/", takeaway="사례 선정과 패턴 매핑(설계서 2.3)"),
    # ── 표준·지침 ──
    _ref("hwp-spec", "표준·지침", "한글 문서 파일 형식 5.0", "한글과컴퓨터 공개 문서. HWP 추출기를 이 문서로 직접 구현.",
         org="한글과컴퓨터"),
    _ref("owpml", "표준·지침", "OWPML(KS X 6101) — HWPX", "개방형 워드프로세서 마크업 언어. HWPX 읽기·쓰기 근거.", org="국가표준"),
    _ref("pseudonym-guide", "표준·지침", "가명정보 처리 가이드라인", "가명·마스킹·삭제 등 비식별 방식의 근거.",
         url="https://www.pipc.go.kr/", org="개인정보보호위원회"),
    _ref("gov-doc-rule", "표준·지침", "행정업무운영 편람 — 공문서 작성", "항목 기호(1. 가. 1) 가) …), 날짜 표기(2026. 10. 22.), '끝.' 표시 등.",
         org="행정안전부", takeaway="HWPX 내보내기의 공문서 표기"),
    # ── 모델·벤치마크 ──
    _ref("e5", "모델·벤치마크", "multilingual-e5 (small·base·large)", "다국어 검색 임베딩. 기본 모델(e5-small).",
         url="https://huggingface.co/intfloat/multilingual-e5-small", license="MIT"),
    _ref("kosimcse", "모델·벤치마크", "KoSimCSE-roberta-multitask", "한국어 문장 임베딩. Docufinder(사례5)가 ONNX int8 로 쓰는 모델.",
         url="https://huggingface.co/BM-K/KoSimCSE-roberta-multitask", license="CC-BY-SA-4.0"),
    _ref("kure", "모델·벤치마크", "KURE-v1", "bge-m3 를 한국어 검색으로 추가 학습한 모델(고려대 NLP).",
         url="https://huggingface.co/nlpai-lab/KURE-v1", license="MIT"),
    _ref("bge-m3", "모델·벤치마크", "BGE-M3", "다국어·긴 문서 임베딩.", url="https://huggingface.co/BAAI/bge-m3", license="MIT"),
    _ref("gemma", "모델·벤치마크", "Gemma 3 (Google) — 공통기반 모델", "1B 지시 모델의 ONNX 4비트판(onnx-community)을 이 PC 에서 직접 실행.",
         url="https://huggingface.co/onnx-community/gemma-3-1b-it-ONNX", license="Gemma 이용약관",
         takeaway="연결·동작 확인용 소형. 큰 판(Gemma 4 E4B·12B)은 GPU 서버(local-server)로"),
    _ref("exaone", "모델·벤치마크", "EXAONE 3.5 (LG AI연구원) — 공통기반 모델", "2.4B 지시 모델의 ONNX 4비트판. 한국어 공문서 이해가 소형 중 좋음.",
         url="https://huggingface.co/onnx-community/EXAONE-3.5-2.4B-Instruct", license="EXAONE AI Model License 1.1 - NC",
         takeaway="비상업 이용 조건 — 공모전 시연·평가 용도로 사용"),
    _ref("ko-retrieval-bench", "모델·벤치마크", "한국어 검색 벤치마크(MTEB 한국어 검색 평균 NDCG@10)",
         "bge-m3 0.724 · e5-large 0.722 · e5-small-ko-v2 0.693 · e5-base 0.689 · e5-small 0.671 (dragonkue 모델 카드 표).",
         url="https://huggingface.co/dragonkue/multilingual-e5-small-ko-v2", takeaway="모델 카탈로그의 품질 등급 근거(이 PC 실측과 함께)"),
    # ── 논문·기법 ──
    _ref("rrf", "논문·기법", "Reciprocal Rank Fusion", "Cormack·Clarke·Büttcher(2009). 여러 순위를 1/(k+순위)로 합친다(k=60).",
         url="https://dl.acm.org/doi/10.1145/1571941.1572114"),
]

FEATURES = [
    # 사례1 개인정보자문 작업 공간
    _feat("privacy-ws", "workspace", "사건별 작업 공간", "업무 폴더 하나 = 프로젝트(자료·검색·개인정보 검토 상태를 묶음)", "done",
          roadmap="S1-1"),
    _feat("privacy-ws", "grounded", "출처 붙은 답변", "후임자 질문에 자료 근거(파일·쪽·셀)를 붙여 답하고, 근거가 없으면 답하지 않음", "done",
          roadmap="S7-4", better="답의 [E1] 을 누르면 원문 위치로 이동, AI 없이도 근거 문장 발췌로 답함"),
    _feat("privacy-ws", "hwp-report", "보고서 초안을 한글 양식으로", "인수인계서를 HWPX 로 내보내기(사무 인계·인수서 서식, 항목마다 출처)", "doing",
          roadmap="S5-5", note="표준 서식 순서·표(연락망·일정)로 내보냄. 기관 서식 파일 채우기는 다음 단계"),
    _feat("privacy-ws", "norm-skill", "양식·작성 지침 분리(규범 스킬)", "인수인계서 섹션 템플릿·작성 지침을 설정으로 분리해 기관별 조정", "done",
          roadmap="S4-1", better="config.yaml handover.sections — 섹션 순서·제목·검색어·단서·작성 안내·AI/규칙을 기관 서식에 맞게"),
    _feat("privacy-ws", "byo-model", "AI 엔진 선택", "LLM 어댑터를 설정만으로 교체(Claude · ChatGPT · 이 PC 의 Gemma · EXAONE · 로컬 서버)",
          "done", roadmap="S6-1"),
    _feat("privacy-ws", "egress", "외부 AI 로 나가는 자료 관리", "외부 API 로는 개인정보를 가린 글만 보냄(임베딩 · LLM 가명처리·응답 복원, 호출 기록)",
          "done", roadmap="S6-3"),
    # 사례2 쉽다한글
    _feat("sdhg", "outline", "공문서 목차 기호(□ ○ -) 정리", "개조식 기호로 제목 계층을 알아내 검색 청크에 '제목 경로'를 붙임", "done",
          roadmap="S1-13"),
    _feat("sdhg", "my-form", "내 양식 등록", "기관 인수인계서 양식(HWPX)을 등록해 채워 내보내기", "ready", roadmap="S5-5"),
    _feat("sdhg", "notation", "날짜·금액 표기", "내보내기에서 공문서 날짜(2026. 10. 22.)·금액 한글 병기", "todo", roadmap="S5-5"),
    _feat("sdhg", "merge", "문서 취합·명패·자동 저장", "", "skip", note="한글 편집기 보조 기능이라 인수인계 도구 범위 밖"),
    # 사례3 범정부오피스
    _feat("gov-office", "deterministic", "AI 없이 같은 결과(결정적 도구)", "추출·검색·개인정보 비식별은 AI 없이 동작(GPU 없는 PC·API 키 없이)",
          "done", roadmap="S1-2"),
    _feat("gov-office", "doc-format", "공문서 서식 자동화", "HWPX 생성 시 공문서 서식(제목·표 테두리·문단)을 적용", "done", roadmap="S3-7",
          note="비식별본 HWPX 에 적용. 인수인계서 내보내기는 S5-5"),
    # 사례4 Kordoc
    _feat("kordoc", "markdown", "HWP·HWPX·PDF → 구조 보존 마크다운", "문서별·프로젝트 전체 마크다운(표는 마크다운 표, 비식별 선택)", "done",
          roadmap="S1-11", better="비식별 마크다운을 함께 제공해 외부 AI 에 안전하게 넣을 수 있게 함"),
    _feat("kordoc", "rag-chunks", "RAG 청크(제목 경로 포함)", "청크마다 가까운 제목을 붙여 색인·표시(제목 경로는 S1-13)", "done",
          roadmap="S1-13"),
    _feat("kordoc", "diff", "블록·셀 단위 비교(신구대조)", "두 문서를 문단·표 셀 단위로 맞대고 바뀐 글자를 강조(이름이 비슷한 문서 추천)",
          "done", roadmap="S2-7", better="5단계 인수인계서 버전 비교에 같은 모듈을 쓴다"),
    _feat("kordoc", "hwpx-gen", "마크다운 → HWPX 생성(공문서 프리셋)", "python-hwpx 로 HWPX 생성 — 비식별본부터 적용", "done",
          roadmap="S3-7", better="HWP·HWPX·DOCX·PDF 비식별본을 한글 문서로 내려받음"),
    _feat("kordoc", "form-fill", "양식(누름틀) 채우기", "기관 인수인계서 서식의 누름틀·표 칸에 승인본 내용을 채움", "ready",
          roadmap="S5-5"),
    _feat("kordoc", "lint", "표기법·공공언어 검수", "초안 검토 때 날짜·숫자 표기, 공공언어 순화 대상 표시", "todo", roadmap="S5-4",
          note="제출 범위 밖(2026-10-27) — 출처·검증 표시가 검토의 핵심"),
    _feat("kordoc", "ocr", "로컬 OCR(PP-OCRv5)", "스캔 PDF(글자 층 없는 쪽)·그림 OCR — 빠름(CPU 18MB)·정확(서버 검출, GPU)", "done",
          roadmap="S1-12",
          better="같은 PP-OCRv5 공식 ONNX 를 파이썬 ONNX Runtime(임베딩과 같은 실행기)으로, OpenCV 없이 numpy 후처리 · 기울어진 스캔도 놓치지 않게 상자 점수를 덩어리 칸 평균으로"),
    _feat("kordoc", "pii-mask", "개인정보 마스킹", "14종 탐지 · 사람 검토 · 가림·가명·삭제 비식별", "done", roadmap="S3-4"),
    _feat("kordoc", "offline", "오프라인 모드(KORDOC_OFFLINE)", "OFFLINE=true 면 모델 내려받기·외부 API 를 막고 로컬 파일만 사용",
          "done", roadmap="S0-9"),
    _feat("kordoc", "mcp", "MCP 서버", "Claude Desktop 등 외부 AI 도구에서 인수인계 자료를 검색(출처 포함)", "todo", roadmap="S7-7",
          note="제출 범위 밖(2026-10-27) — 외부 AI 도구 연계보다 이 PC 안에서의 품질·속도를 우선"),
    # 사례5 Docufinder
    _feat("docufinder", "hybrid", "FTS + 벡터 하이브리드(RRF)", "PostgreSQL 전문 검색 + pgvector 를 RRF(k=60)로 결합", "done",
          roadmap="S2-3"),
    _feat("docufinder", "ko-embed", "한국어 임베딩(KoSimCSE, ONNX)", "KoSimCSE·KURE·e5-small-ko 등을 PC 메모리에 맞춰 골라 쓰기", "done",
          roadmap="S1-10", better="모델 하나로 고정하지 않고 RAM·속도·품질을 이 PC 에서 재서 추천"),
    _feat("docufinder", "operators", "검색 연산자", '"구문" · -제외 · 형식:pdf · 폴더:회의', "done", roadmap="S2-6"),
    _feat("docufinder", "incremental", "바뀐 파일만 다시 색인", "같은 경로·같은 내용(SHA-256)은 건너뛰고 바뀐 파일만 처리", "done",
          roadmap="S1-7"),
    _feat("docufinder", "page-badge", "근거 문서·쪽 표시", "검색 결과·출처에 파일·쪽·셀 위치 표시, PDF 는 원본 해당 쪽 열기", "done",
          roadmap="S2-8"),
    _feat("docufinder", "quality-set", "검색 품질 회귀셋", "데모 질의 18개로 모델별 1위·3위 적중률·MRR 시험(관리자 화면), 측정 스크립트",
          "done", roadmap="S1-10"),
    _feat("docufinder", "watch", "폴더 실시간 감시", "", "skip", note="웹에 올리는 방식이라 PC 폴더를 감시하지 않음(다시 올리면 바뀐 파일만 처리)"),
    _feat("docufinder", "rerank", "재순위(리랭커)", "상위 결과를 한국어 리랭커로 다시 정렬", "skip", roadmap="S2-9",
          note="CPU 에서 질의마다 수 초가 들어 '외부 서버·GPU 없이 빠르게' 원칙과 맞지 않음. 하이브리드(RRF)와 규칙 근거 우선으로 대신"),
    # 사례6 Nothing
    _feat("nothing", "local", "완전 로컬 처리", "탐지·임베딩을 이 PC 에서 계산(외부 전송 없음)", "done", roadmap="S1-8"),
    _feat("nothing", "pdf-redact", "PDF 개인정보 가림 저장", "개인정보 자리를 검게 칠하고 글자 층을 없앤 PDF(복사·검색으로 원래 값이 새지 않음)",
          "done", roadmap="S3-6", note="AGPL 코드는 쓰지 않고 pdfplumber·pypdfium2 로 직접 구현"),
    # 사례7 공문 생성기
    _feat("gongmun", "draft", "자연어 → 공문 초안", "승인된 인수인계서로 '인수인계 완료 보고' 기안문 초안 만들기", "done", roadmap="S7-8",
          better="AI 없이 인수인계서 판에서 바로 — 인계·인수 내용, 섹션별 항목·확인·출처 수, 현안, 미해결 사항, 붙임·끝."),
    _feat("gongmun", "norms", "공문 형식 규범 내장", "항목 기호·날짜 표기·'끝.' 표시 규칙을 내보내기에 적용", "todo", roadmap="S5-5"),
    # 인수인계 사례
    _feat("handover-memory", "evidence-id", "근거 번호 검증", "초안 항목마다 [E1] 근거 번호와 숫자·날짜가 원문에 있는지 대조", "done",
          roadmap="S4-3", better="금액은 원 단위로 환산해 대조, 근거에 없는 이름·영문도 표시, 근거 번호가 문장과 안 맞으면 가장 겹치는 근거로 바로잡음"),
    _feat("handover-memory", "follow-up", "보완 질문", "초안의 빈 곳을 전임자에게 다시 묻기", "done", roadmap="S7-9",
          better="'전임자 질문함': 누락·충돌·불확실·연락처 빈 곳을 규칙으로 찾아 묻고, 후임자가 자료에서 못 찾은 질문도 넣음. "
                 "답은 인수인계서에 반영(출처: 전임자 답변)되고 질의응답 근거가 됨"),
    _feat("naepyeon", "rule-mode", "AI 없는 규칙 모드", "AI 미연결 시 규칙·원문 발췌로 초안 구성", "done", roadmap="S4-1",
          better="AI 를 써도 AI 가 빠뜨린 규칙 항목(출처 있음)을 합치고, 연락망·문서 목록·예산은 늘 규칙"),
    _feat("workdesk", "fail-range", "판독 실패 범위 표시", "추출 실패 사유·글자를 못 읽은 쪽을 표시하고 계속 처리", "done", roadmap="S1-9"),
    _feat("safedoc", "second-pass", "모델 2차 탐지", "규칙 탐지 뒤 한국어 개인정보 모델로 후보를 더하고 사람이 확정", "todo"),
]

SEED = STACK + REFS + FEATURES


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
        if rid not in seed_ids and row.source == "seed":  # 이 파일에서 뺀 기본 항목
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
