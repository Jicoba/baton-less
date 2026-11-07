# Baton-less 작업 규칙

이 저장소에서 작업할 때마다 먼저 읽는 규칙이다(사람·AI 작업자 공통). 근거: 개인 메모 `기본사항 정리.md`(저장소 제외),
행사계획 및 참가 안내서(붙임1), 운영사무국 답변(2026-10). 세부 설계는 `docs/01_사례분석_및_설계.md`.

## 1. 무엇을 만드는가

2026 공공 AI 대전환 챌린지 **세션2 지정과제 ① 업무바통(인수인계)**. 전임자 자료로 출처가 붙은 인수인계 초안을 만들고,
전임자가 검토·수정한 뒤 후임자가 쓰는 도구.

- 기본 기능: 한글·PDF·엑셀 등이 섞인 **폴더째 투입** / 자료에 근거한 초안과 **내용별 출처** / **전임자 검토·수정**
  / (팀 추가) **민감정보 자동 탐지·비식별화** 프로그램 / (팀 추가) **HWP·PDF·엑셀 데이터·구조 추출기**
- 선택 기능: 연간 업무 달력, R&R·연락망·현안, 공식문서·개인메모 구분과 누락·충돌·불확실 표시, 후임자 질의응답,
  후임자 맞춤 업무매뉴얼, 문서시스템 API 연계 구조
- 모델: 상용 API(Claude · ChatGPT · Gemini)로 연동하고, LLM 호출 계층을 추상화해 **설정(config.yaml/.env 또는 화면)만으로 교체**.
  상용 API 1종 + 공통기반 오픈모델 2종으로 주요 기능이 도는 것을 구동안내서·시연영상에서 보인다.
  운영본(웹)은 상용 API 로 시연, 구동영상·안내서에는 **내 PC LLM 서버**(`llm-server/`, RTX 4070 Ti SUPER 16GB · RAM 32GB, Ollama)의
  EXAONE 3.5 7.8B · Gemma 4 12B(QAT)(2026-10-29 실측: 재현율 96% · 출처 일치 100% · 질의응답 78% / 100%).
- **AI 없음은 명시적 제한**: 쓸 수 있는 AI 가 없으면 AI 기능(분류·요약·초안 다듬기·AI 검토·AI 답변·AI 매뉴얼)을 화면에서 '제한'으로 막고 API 는 409.
  규칙 기능(규칙 초안·검색·달력·개인정보·내려받기)은 그대로 — 조용히 규칙으로 대신하지 않는다(`app/llm/capabilities.py`).
- 방향 결정(2026-10-29, `docs/05_고도화_계획서.md`): Baton-less 를 베이스로 유지(task-baton 은 보관·참고), 화면은 Modern Knowledge Workspace(`docs/10_디자인_개편_기록.md`, 2026-11-06 `DESIGN-apple.md` 를 대신함),
  HWP 는 HWPX 로 바꿔 처리.

## 2. 설계 원칙 (기본사항 정리.md)

1. 심사위원은 **GPU 없는 일반 업무용 PC** 에서 쓴다. 가능하면 AI 없이 동작하고, 필요한 기능(분류·요약·초안·근거 답변)에서만 AI 를 부른다.
2. 임베딩(bge-m3, multilingual-e5 등)은 올린 폴더·파일에 대해 계산한다. **CPU 폴백**(작은 모델)을 둔다.
3. **모든 생성 문장에 출처 연결** — 심사위원이 가장 먼저 눌러 볼 기능.
4. **검토·수정·승인 흐름** — 단순 뷰어가 아니라 수정본이 저장·비교되어야 한다.
5. **모델 교체는 설정만으로** — `.env`/`config.yaml` 한 곳(구동안내서 "LLM 연결 설정" 항목을 그대로 채울 수 있게).
6. **GPU 없는 PC 에서도 기본 모드 작동**.
7. **데모 모드** — 합성 모의데이터 + 미리 색인한 결과를 넣어 API 키 없이도 화면을 볼 수 있게.
8. **`gitignore file/` 폴더는 절대 git 에 올리지 않는다.**

- 검색: 임베딩 벡터 검색 중심, 키워드 검색은 보조(OpenSearch 는 쓰지 않음).
- DB: **PostgreSQL + pgvector** 하나로 메타데이터·벡터·검토 상태를 관리.

## 3. 운영사무국 답변 요약 (2026-10)

- 외부 상용 AI API(OpenAI·Anthropic·Google 등) 연계 **가능**. 교체 가능한 구조를 보여 주면 확산용이성에 긍정 반영(불이익 없음).
- "2종 이상 모델 구동 입증"은 **권장**이며 가능한 방법(구동안내서·시연영상 등)으로 보이면 된다.
- 공통기반 모델 API·테스트 환경 제공 계획 **없음**.
- 예선에서 **심사위원이 GitLab 에서 받아 본인 PC(일반 업무 PC, 인터넷 연결)에서 직접 구동**한다. 심사 PC 사양은 추후 안내.
  → `git clone` 후 명령 한 줄로 실행되어야 한다(현재: `uv run baton`, 또는 `docker compose up`).
- 별도 서버에 배포해 **웹 접속도 허용**. 결선 진출 발표까지(진출 시 대회 종료까지) 운영해야 한다.
- API 키는 **제출 메일로 전달**(키 넣는 위치·방법을 함께 적는다). 심사 중 API 비용은 참가자 부담.

## 4. 일정·제출 규칙

- 제출 마감 **2026-11-11**: 메일(참가신청서·구동안내서 PDF·시연영상 mp4·모의데이터) + 공공 GitLab(소스).
  마감 뒤 GitLab 을 고치면 심사 제외 위험 → **11/10 동결**. 예선 11/13~17, 결선 11/25.
- 평가: 활용성 40 · 완성도 30 · 확산용이성 30(모델 비종속).
- GitLab: https://gitlab.aigov.go.kr/yangjiho3/baton-less (비공개, Topic `2026_challenge_session_2`, 기본 브랜치 main).

## 5. 보안·데이터 규칙 (반드시 지킨다)

- `gitignore file/`, `기본사항 정리.md`, `.env`, `data/`, `test_data/` 는 커밋하지 않는다. 커밋 전 `git status` 로 확인.
- `test_data/` 는 사용자의 **실제 업무자료**(로컬 시험 전용)다. 별도 임시 DB(`DATA_DIR`)로 시험하고, 외부 API(상용 LLM·임베딩)로 보내지 않으며,
  보고·로그에는 본문 대신 통계·경로만 남긴다. 저장소 문서·테스트·모의데이터에 그 내용을 옮기지 않는다.
- API 키·GitLab 토큰은 **`.env` 에만**. `.env.example` 에는 빈 값만 둔다(실제 값이 들어가면 즉시 `.env` 로 옮긴다).
- 개발·시연 데이터는 **합성 모의데이터만**(실제 업무자료·민감자료 금지). 합성 휴대전화는 010-0xxx 대역.
- 사용자 원본은 읽기 전용. 올린 원본은 DB 에 한 번 저장한 뒤 수정하지 않는다. 산출물은 내려받기로만.
- 외부 서비스(상용 LLM·임베딩 API)로는 개인정보를 가린(가명처리한) 글만 보낸다.
- 커밋·푸시는 사용자가 요청할 때만. 강제 푸시 금지.
- 공공 GitLab 은 푸시할 때 **보안 검사**(Gitleaks·Semgrep·OSV-Scanner·Trivy·Syft)를 돌려 하나라도 실패하면 거부한다(올리는 끝 커밋의 파일 기준).
  XML 은 `defusedxml` 로 읽고, 알려진 취약점이 있는 의존성 버전을 쓰지 않으며, 비밀값처럼 보이는 문자열을 넣지 않는다.

## 6. 구현 방식

- **단계별로 만든다.** 단계표 원본은 `docs/roadmap.yaml`(관리자 화면 `/#/admin` 이 읽음 — 개발 PC `.env` 에 `SHOW_DEV_ADMIN=true`,
  상태: todo·ready(구현 준비)·doing·done).
  기능을 끝내면 `status: done`·`done:` 날짜를 고치고, 가능하면 `app/roadmap.py` 의 `CHECKS` 에 자가 점검을 추가해 `check:` 로 연결한다.
- **기술 스택·참고 자료·참고 사례 기능 적용 현황은 DB(`catalog_items`)로 관리한다.** 기본 목록은 `app/catalog.py` 한 곳에 두고
  앱 시작 때 DB 에 맞춘다(화면에서 고친 항목은 유지). 참고 사례에서 가져온 기능을 진행하면 여기 상태도 함께 고친다. 관리용 파일을 따로 늘리지 않는다.
- 현재 완료: S0~S3 · S4 초안·출처(규칙 + AI, 출처 대조·보정, 원문 바뀜) · S5 검토·판·승인 전 점검·승인·게시·인수 확인·HWPX ·
  S6 LLM(Claude·ChatGPT·이 PC 의 Gemma·EXAONE, KV 캐시 재사용, 화면 [AI 설정]·API 키) · S7 달력(ICS)·R&R·연락망(엑셀)·성격 분류·
  질의응답·업무매뉴얼·문서시스템 연계·전임자 질문함·후임자 홈·완료 보고 + 참고 사례 기능 ·
  S9 기능 시험실(`#/p/{id}/lab`)·기능별 AI(`llm.tasks`)·초안 AI 검토(`handover/review.py`)·원문 미리보기(`app/preview/`)·같은 망 공유(`run.bat lan`). 설계 `docs/04`.
  S10 고도화(`docs/05`): Gemini · 내 PC LLM 서버(`llm-server/`) · AI 기능 제한(`llm/capabilities.py`) · 문서 요약·AI 분류(`handover/summarize.py`) ·
  HWP→HWPX(`app/convert/`) · 화면 재설계(디자인 시스템 · 상단 내비 · 월 격자 달력 · 섹션 목차 · 출처 서랍).
  S11 사용자 점검 반영(`docs/06`, 묶음 A~D 모두 완료 11/3): A 규칙·큰 폴더 · B PC 진단·OCR · C 한글 서식·기능 지도 · D 옮기기 파일.
  옮기기 파일(`app/package.py`, .baton.zip): 새 테이블·JSON 에 DB 번호를 담으면 내보내기(`_portable`)·가져오기(`_local`)도 함께 고친다.
  인수인계서 한글 서식은 `app/handover/hwpx_doc.py`(바꾸면 한컴오피스로 PDF 저장해 쪽 그림을 본다 — 표는 글자처럼 취급 끔, 칸은 왼쪽 정렬).
  관리자 [기능 지도]의 단계·기술 연결은 `app/catalog.py` 의 `FLOW` · `STACK_STAGES`(새 기술을 더하면 단계도 적는다).
  OCR(`app/ocr/`): PP-OCRv5 공식 ONNX, OpenCV 없이 numpy 후처리. 추출기는 `extract(..., ocr=읽기 함수)` 로만 받고(`OCR_FORMATS`), OCR 꺼짐은 `NeedsOcr` → '제외'.
  시험은 OCR 꺼짐(`TEST_OCR_ENGINE`), 실제 인식은 `TEST_MODELS_DIR=data/models`.
  S13 지식 그래프(`docs/09`): `web/js/pages/brain*.js`(모델·배치는 DOM 없음, 시험 `tests/test_brain.py` 가 node 로 돌림), `#/brain` · `#/p/{id}/brain`. 프런트엔드 전용(기존 API 읽기만) —
  **실제 데이터로 확인되는 관계만** 긋는다(출처·메일 첨부·폴더·같은 파일). API 응답 필드(`citations` · `meta`)를 바꾸면 `test_brain.py` 가 알려 준다.
  S12 처음 쓰는 비개발자 점검(`docs/07`, 11/6 완료): 넘기는 방법 안내(`web/js/handoff.js`) · 비개발자 안내 `사용안내.html`(더블클릭 · `/guide`, 화면 이름을 바꾸면 함께 고친다) · `stop.bat` ·
  창 닫기·정전 뒤 복구(`app/db.py` `_patch_pg_ctl`, `app/__main__.py`). 다음: S8 배포(Cloud Run+Neon)·구동안내서 PDF·시연영상(11/7~9).
  S17(`docs/12`, 11/7): 일정 오탐 · 프로젝트별 섹션 구성(`handover/plan.py`) · 긴 화면 나누기(한 번에 하나만, 내용은 유형에 맞는 모양으로 — 인수인계서 계산은 `pages/handover_model.js`, 시험 `tests/handover_check.mjs`).
  S16(`docs/11`, 11/6): 사실표(`handover/factsheet.py` — 상용 API 초안: 경량 짝이 넓게 읽어 사실 추출 → 원문 대조로 거름 → 플래그십이 그 섹션 사실표로 작성, 최종 문장은 원문 청크로 재대조) ·
  프롬프트 캐싱(`llm/claude.py`, 시스템 지시가 길 때만 — 앞부분에 섹션마다 달라지는 내용을 넣지 않는다) · 응답 저장(`llm/cache.py`, 가명처리된 채 저장, 시험실·측정은 안 씀) · 어림 사용료(프로필 `price`) ·
  인증(`app/auth.py`) · 오프라인 꾸러미(`scripts/make_offline_bundle.py`) · 달력 계산(`pages/calendar_model.js`, 시험 `tests/calendar_check.mjs`).
- **최우선 기준: 외부 서버·GPU 없이 이 PC CPU 로 정확도·품질·속도.** 바꾸면 `scripts/bench_handover.py`(정답셋 `app/handover/evaluate.py`)로
  규칙·Gemma·EXAONE(CPU)을 재서 확인한다. 결과는 `data/bench/`(저장소 제외). 정답셋은 모의데이터에서 뽑았으므로 모의데이터를 바꾸면 함께 고친다.
- 일정 판별은 `app/handover/dates.py` 한 곳: 날짜가 아닌 숫자는 잡지 않고, 날짜지만 할 일이 아니면 `is_doc_date`(+`extra["skip"]`). 규칙을 바꾸면 `tests/test_dates.py`(훅 `.claude/hooks/check_rules.mjs` 가 바로 돌림)와 데모 일정 수를 본다. AI 일정은 `dates.supports` 로 원문과 대조.
- 기능별 모델은 `llm.task_key('draft'|'review'|'qa'|'manual'|…)`(화면 > `config.yaml` `llm.tasks` > active — `summary`·`classify`·`facts` 는 active 의 경량 짝 `light` 먼저). 시험실은 `llm.capture()` 로 호출을 모은다. 스레드로 나눌 때는 `llm.pool_map`(capture·no_cache 가 이어진다).
- 접근: 관리자 화면은 운영자 전용 — 메뉴·안내·링크에 넣지 않고 주소 `/admin` 으로만 들어간다. 화면·`/api/admin/*` 은 늘 코드(`APP_ADMIN_CODE`, 비우면 내장 코드). 내장 코드는 심사위원에게 알리지 않으므로 저장소·문서·기록에 글자로 적지 않는다(`auth.ADMIN_DIGEST` 해시만). 일반 코드(`APP_ACCESS_CODE`)는 정했을 때만 — 시험 클라이언트(conftest)는 관리자로 들어가 있다. AI 설정 변경은 관리자 또는 이 PC 브라우저(`auth.same_pc` — 터널·프록시는 제외). 모든 화면이 읽는 상태는 `/api/status`(관리자 아님).
- AI 기능은 `app.llm.generate()` 만 부르고, `LLMUnavailable`·실패면 규칙 결과를 쓴다. AI 가 꼭 필요한 요청(API)은 먼저 `capabilities.require(기능, 프로필)` 로
  막는다(쓸 AI 없으면 `AIRequired` → 409). 새 AI 기능은 `capabilities.FEATURES` 와 `llm.TASKS` 에 함께 적고, 화면은 `ai.js` 의 `aiLock`·`aiSelect` 를 쓴다. 이 PC 모델용 출력 한도·근거 양은
  `app/handover/draft.py` 의 `output_tokens`·`evidence_budget`·`focus_evidence`, 질의응답은 `qa.py` 의 `QA_LOCAL_CHARS`·`MIN_COVERAGE`.
  CPU 에서 AI 를 쓰지 않을 섹션은 `config.yaml` 의 `cpu: rules`, 이 PC 모델 응답 형식은 프로필의 `draft_format`(json|lines).
- 기존 테이블에 열을 더하면 `app/db.py` 의 `ADDED_COLUMNS` 에 적는다(앱 시작 때 `ALTER TABLE … ADD COLUMN IF NOT EXISTS`).
  열 형식을 넓히면(integer → bigint 등) `WIDENED_COLUMNS`.
- 인수인계서 섹션은 프로젝트마다 다르다(`app/handover/plan.py`, `projects.section_plan`): `config.yaml` 의 `handover.sections`('사무 인계·인수서' 표준 서식 + 시기별 할 일·R&R·노하우, 늘) + `optional_sections`(업무별 10종, 문서의 단서 낱말로 추천 — AI·인터넷 없이) + 직접 더한 섹션. 섹션 목록은 `plan.resolve`·`plan.all_sections` 로 얻고 `get_settings().handover.sections` 를 직접 돌지 않는다(시험실 제외). 연락망·문서 목록·폴더·예산은
  정확성을 위해 늘 규칙(mode: rules). 초안·답에는 주민번호·계좌·카드 같은 민감정보를 남기지 않는다(`draft.mask_sensitive`).
- 시제품 커밋 `06f8e18`(로컬 태그 `prototype-v0`)은 4~7단계를 옮길 때 참고했다. 태그는 예전 의존성 때문에 GitLab 보안 검사에 걸려 원격에 올리지 않는다.
- 구조는 단순하게 유지한다: 단계별 모듈(`app/extract`, `convert/`, `preview/`, `ocr/`, `ingest.py`, `embed.py`, `search.py`, `pii/`, `llm/`, `handover/`, `connectors.py`, `sysinfo.py`),
  API 는 `app/api/`, 화면은 `web/`(빌드 없음). 미리보기 HTML 은 올린 파일로 만드므로 글자 이스케이프·CSP·sandbox iframe 을 지킨다.
- HWP 는 `app/convert` 로 HWPX 변환본(`document_files.converted`)을 만들어 추출·미리보기한다. 내장 변환기는 HWP 추출기와 같은 해석(`parse_hwp`)을 써서
  문단·표 번호가 같다 — HWP 추출기를 고치면 `tests/test_convert.py` 의 왕복 시험을 함께 본다.
- 화면 디자인은 `docs/10_디자인_개편_기록.md` · `web/css/style.css` 토큰만 쓴다: 인디고(`--primary` 면 · `--link` 글자) + 틸(`--accent` 면 · `--accent-ink` 글자), 밝은 회백색/차콜 다크(`[data-theme="dark"]`), 반경 7/10/14/pill.
  흰 글자를 올리는 면은 `--primary`·`--accent`·`--solid`, 인라인 색 금지(다크가 깨진다, `tests/test_design.py`). 카드는 얇은 테두리 + 낮은 그림자, 상태는 점·글자(`.flag`). 공통 부품은 `web/js/ui.js`(`ring`·`stackBar`·`stepper`·`icon`·`pageChip` 화면 유형 칩·`docIcon`·`toneOf` 폴더 색·`drawer` 본문을 막지 않는 오른쪽 패널), 문서 미리보기는 `web/js/preview.js`, 문서의 연결은 `brain_model.js` 의 `docLinks`.
- 화면 틀(2026-11-06): 왼쪽 사이드바(`app.js` 의 `GROUPS`) · 위쪽 바(위치 · 자료 찾기 · 밝기) · 오른쪽 인수인계 현황(`web/js/rail.js`, 프로젝트 정보만 읽음, 넓은 작업 면이 필요한 화면은 `NO_RAIL`). 메뉴 묶음은 준비 │ 전임자 │ 후임자 │ 도구.
  새 화면은 `web/js/app.js` 의 `ROUTES`·`GROUPS`·`ICON` 에 함께 적고, 화면 이름을 바꾸면 README '화면'·구동안내서 5장도 고친다.

## 7. 기술 구성과 명령

- Python 3.12 + **uv**(`pyproject.toml`, `uv.lock`), FastAPI, SQLAlchemy 2, psycopg 3, PostgreSQL 16 + pgvector.
- DB: `DATABASE_URL` 이 비면 **내장 PostgreSQL(pgserver, data/pg)**, 있으면 외부 DB, Docker 는 `pgvector/pgvector:pg16`.
- 임베딩: onnxruntime + tokenizers 로 CPU 계산(기본 `e5-small`), 모델 파일은 `data/models/`(커밋 `revision` 고정). PyTorch 쓰지 않음.
  관리자 [임베딩 모델]에서 PC 메모리(8·16·32GB)에 맞춰 고르고, 선택·실측은 DB `app_settings`. 후보를 더하면
  `scripts/bench_embeddings.py` 로 재서 `config.yaml` 의 `info`(ram_mb·bench)를 채운다. `OFFLINE=true` 는 외부 통신 차단.
- LLM: `app/llm/` — `claude.py`(공식 anthropic SDK, 스트리밍·`output_config`·`fallbacks="default"`), `openai_compat.py`(ChatGPT·Gemini·내 PC 서버·Ollama·vLLM, httpx),
  `local.py`(공통기반 모델을 ONNX Runtime 으로 이 PC 에서 직접 실행, onnx-community 디코더 + KV 캐시, `data/models/llm/<이름>/`).
  GPU 는 `uv run --with "onnxruntime-gpu[cuda,cudnn]==1.31.0" baton` — 프로젝트 의존성은 CPU 판 그대로 둔다.
  실행 파일은 `run.bat` 하나(옛 `run-gpu.bat`·`run-lan.bat` 을 합침, 끄기는 `stop.bat` — `--force` 는 쓰지 않는다: 8000 번을 쓰는 다른 프로그램을 끌 수 있음): NVIDIA GPU(`nvidia-smi -L`)가 있으면 위 GPU 판으로(준비 실패 시 CPU),
  `run.bat lan` 은 `--host 0.0.0.0`(접근 코드가 없으면 만들어 `.env` 에 적고 창에 보임, 작업공간은 나누지 않음), `run.bat cpu` 는 GPU 판을 쓰지 않음, `online`·`offline`·`bundle`. `run.sh` 도 같은 옵션. LLM 서버는 `run-llm.bat`(더블클릭, 상태 화면이 열림).
  **배치 파일 본문은 ASCII 만**: 한글 안내는 `scripts/launcher_messages.txt` 에 키로 적고 `call :say 키`(cmd 가 UTF-8 배치를 읽다가 여러 바이트 글자 중간에서 줄을 잘라 나머지를 명령으로 실행한다 — 실측, `tests/test_launch.py`). CRLF 유지.
  포트: 번호를 안 정하면 쓰고 있을 때 비어 있는 번호로 옮기고 창에 알린다(앱 8000~, LLM 서버 8100~). LLM 서버는 번호를 `llm-server/data/port` 에 남기고 같은 PC 의 앱이 따라간다(`OpenAILLM.follow_server_port`). `--port` 로 정하면 그 번호로만.
  실행 준비 판별(`run.bat`): ① `offline/bundle.txt` 있으면 꾸러미로 ② `.venv` 있으면 그대로(인터넷 없으면 `UV_OFFLINE`·`OFFLINE=true`) ③ 인터넷 되면 내려받기 ④ 셋 다 아닐 때만 묻는다(프록시 · 다시 확인 · 꾸러미 안내).
  화면의 연결 방식은 둘(2026-10-29): ① 외부 LLM API(kind api, 가명처리) ② LLM 서버 — 도는 곳 셋: 이 PC 바로 실행(kind local, ONNX)
  · 이 PC 의 LLM 서버(`llm-server/run.bat` 과 `run.bat` 을 따로 켬, 원문 그대로) · 다른 PC 의 LLM 서버(서버 PC 에서 `llm-server/run.bat lan` — 키를 만들고 주소를 보여 줌).
  화면 이름은 `llm.place()`·`llm.model_label()`('모델 · 도는 곳') 하나로 만든다 — 프로필 키(mypc)를 화면에 그대로 보이지 않는다. LLM 서버 프로필(`server: true`)은
  `external: auto` 라 주소가 이 PC(127.0.0.1·localhost·host.docker.internal)가 아니면 상용 API 처럼 가명처리하고, 화면 묶음(`kind`)은 늘 server,
  `OFFLINE=true` 에서도 쓴다(`settings.is_same_pc_url`).
  선택은 `LLM_ACTIVE`(기본 none) 또는 화면 [AI 설정](DB `app_settings`), 키는 화면에서 넣으면 `.env` 에 저장(`app/envfile.py`).
  외부 모델이면 `pii.llm_restore_types` 기준 가명처리·복원, 호출 기록 `llm_calls`.
- 화면: 빌드 없는 ES 모듈(`web/js`), 외부 CDN·글꼴 없음(폐쇄망 고려). UI 문구는 한국어.

```bash
uv run baton                                  # 실행 → http://127.0.0.1:8000  (사용자용: run.bat [lan] [cpu] · run.sh)
uv run pytest                                 # 테스트(내장 DB 로 전체 흐름 포함)
uv run python scripts/build_demo_snapshot.py  # 모의데이터·추출·청크 규칙을 바꾸면 다시 만든다
uv run --with "onnxruntime-gpu[cuda,cudnn]==1.31.0" python scripts/build_demo_snapshot.py --handover exaone3.5-2.4b  # + 데모 AI 초안
uv run python scripts/make_mock_data.py       # 모의데이터 생성(HWP 는 한컴오피스 있는 Windows 에서만 변환)
uv run python scripts/bench_embeddings.py     # 임베딩 모델 메모리·속도·검색 적중률 측정
DATA_DIR=<임시폴더> MODELS_DIR=data/models LLM_DEVICE=cpu uv run python scripts/bench_handover.py --manual  # 초안·질의응답 정확도·속도(정답셋, CPU)
uv run baton download-llm gemma3-1b           # 이 PC 에서 돌릴 공통기반 모델 받기(exaone3.5-2.4b 도)
uv run baton ask "질문" --profile claude      # LLM 연결 시험(DB 없이 바로)
uv run baton status / stop [--force]        # 켜져 있는지 · 정상 종료(포트를 안 정하면 8000~8009 에서 찾음)(/api/shutdown + data/stop-<포트>.token 열쇠). 작업 중 띄운 앱도 TaskStop 대신 이걸로 끈다
TEST_MODELS_DIR=data/models uv run pytest tests/test_llm.py   # 받아 둔 이 PC 모델로 실제 생성까지 시험
docker compose up -d --build                  # 컨테이너 실행
cd llm-server && uv run baton-llm             # 내 PC LLM 서버(:8100, Ollama 필요 — 모델은 OLLAMA_MODELS=D:\ollama\models). 다른 PC 에 열기: baton-llm lan. 시험: uv run pytest
BATON_LLM_MODEL=gemma4:12b-it-qat DATA_DIR=<임시> MODELS_DIR=data/models uv run python scripts/bench_handover.py --profiles none,mypc --manual
```

- 배포: 주 구동은 내 PC(`run.bat`·`uv run baton`), 웹 체험판은 Cloud Run(도쿄)+Neon(`deploy/cloudrun.sh`), 서버 한 대는
  `deploy/compose.web.yml`(Caddy HTTPS). 판단 근거·무료 호스팅 검토는 `docs/03_배포_및_실행환경.md`(HF Docker Space 유료·Render 512MB·Supabase 1주 정지).
  공개 서버는 `APP_ACCESS_CODE`·`APP_ADMIN_CODE`·`MAX_*`·`LLM_CALLS_PER_HOUR` 를 정한다.

## 8. 작업 습관

- Windows 개발 PC: 파일은 UTF-8·LF. Git Bash 의 curl 은 한글 인자를 깨뜨리므로 한글이 든 API 시험은 파이썬(httpx)으로 한다.
- 코드를 바꾸면 `uv run pytest`, 화면을 바꾸면 브라우저로 확인(콘솔 오류 0, 390px 폭에서 가로 넘침 없음).
- 모의데이터·추출·청크 규칙을 바꾸면 데모 스냅샷을 다시 만든다(스냅샷은 파일 SHA-256 이 맞을 때만 쓰인다).
  `make_mock_data.py` 는 모든 파일을 새로 써서(시각 포함) 해시가 다 바뀐다 → 내용이 바뀐 파일만 남기고 나머지는 `git checkout` 으로 되돌린다.
