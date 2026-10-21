# Baton-less 업무 바통 (인수인계 도우미)

전임자의 업무 폴더를 넣으면 **출처가 붙은 인수인계서 초안**을 만들고, 전임자가 **검토·수정·승인**한 뒤 후임자가 **게시본·연간 달력·질의응답·업무매뉴얼**로 바로 일을 이어가게 하는 웹 도구입니다.

> 2026 공공 AI 대전환 챌린지 세션2 지정과제 ① 업무바통(인수인계) 출품작

- **접속 주소**: (운영 URL 확정 후 기재)
- **데모**: 첫 화면의 '데모 프로젝트'는 합성 모의데이터(가상의 '가온시' 교육 담당 업무 폴더)로 만든 인수인계서가 초안 → 전임자 수정 → 승인 → 게시까지 진행된 상태입니다. API 키 없이 바로 볼 수 있습니다.

---

## 주요 기능

| 구분 | 기능 | 화면 |
|---|---|---|
| 기본① | 한글(HWP·HWPX)·PDF·엑셀(XLSX·XLS)·CSV·워드·텍스트·마크다운·메일(EML, 첨부 포함)을 **폴더째** 투입(폴더 선택·끌어놓기·ZIP·서버 폴더) | 자료·문서 |
| 기본② | 섹션별 인수인계서 초안 + **항목마다 출처**(파일·쪽·시트 셀·문단·표 행). 출처를 누르면 원문 위치가 강조되어 열림 | 초안 검토·수정 |
| 기본③ | 전임자 **검토·수정·항목 추가(출처 검색 연결)·확인 완료·승인·게시**, 저장할 때마다 **버전 기록·비교·복원** | 초안 검토·수정, 버전 이력·비교 |
| 기본(추가) | **개인정보 자동 탐지·비식별**(주민·외국인번호, 전화, 이메일, 카드, 계좌, 여권, 면허, 사업자번호, 차량, IP, 이름, 주소). 외부 AI에는 **가명처리본만 전송**하고 응답은 서버에서 복원 | 자료·문서, 모델 설정 |
| 선택 | 시기별 할 일을 모은 **연간 업무 달력** | 연간 업무 달력 |
| 선택 | **R&R·연락망·진행 중 현안** 정리 | 초안 검토·수정 |
| 선택 | **공식문서·개인메모 구분**, **누락·충돌·불확실·검증 필요** 표시 | 확인 필요 |
| 선택 | 전임자 자료·게시본을 근거로 **후임자 질의응답**(근거 없으면 '찾을 수 없음') | 질의응답 |
| 선택 | **후임자 맞춤 업무매뉴얼**(첫 주 할 일·월별 할 일·FAQ) | 업무매뉴얼 |
| 선택 | **문서시스템 API 연계 구조**(커넥터 인터페이스 + 모의 전자문서시스템 커넥터) | 자료·문서 → 가져오기 |

**AI 없이도 동작합니다.** 'AI 미사용(규칙)' 모드에서는 일정·연락처·현안·역할 분담을 규칙으로 추출하고 원문 문장을 그대로 항목으로 씁니다. AI는 사용자가 '초안 만들기·질문·매뉴얼 만들기'를 누를 때만 호출합니다.

---

## 빠른 실행 (Docker)

필요한 것: Docker Desktop(또는 Docker Engine + Compose v2.24 이상). GPU는 필요 없습니다.

```bash
git clone https://gitlab.aigov.go.kr/yangjiho3/baton-less.git
cd baton-less
cp .env.example .env          # 필요하면 API 키·모델 프로필 입력 (비워 두면 규칙 모드)
docker compose up -d --build
```

브라우저에서 **http://localhost:8000** 을 엽니다. 첫 기동 때 데모 프로젝트를 자동으로 불러옵니다(약 1분 이내).

| 명령 | 용도 |
|---|---|
| `docker compose logs -f app` | 앱 로그 보기 |
| `docker compose down` | 중지(데이터 유지) |
| `docker compose down -v` | 중지 + DB·보관 데이터 삭제 |

---

## LLM 연결 설정 (모델 교체)

모델은 **`config.yaml`의 `llm.profiles`** 한 곳에서 정의하고, API 키는 **`.env`**에만 넣습니다. 사용할 프로필은 `.env`의 `LLM_ACTIVE` 또는 화면 **모델 설정**에서 고릅니다(화면에서 바꾼 값이 우선).

| 프로필 | 연결 | 모델(기본값) | 키·주소 |
|---|---|---|---|
| `rules` | AI 미사용(규칙) | - | - |
| `claude` | Anthropic Messages API (공식 SDK) | `claude-opus-5-5` | `ANTHROPIC_API_KEY` |
| `openai` | OpenAI 호환 Chat Completions | `gpt-5-mini` (`OPENAI_MODEL`) | `OPENAI_API_KEY` |
| `ollama-gemma` | Ollama 네이티브 API(공통기반 모델) | `gemma4:12b-it-qat` | `OLLAMA_BASE_URL` |
| `ollama-exaone` | Ollama 네이티브 API(공통기반 모델) | `exaone3.5:7.8b` | `OLLAMA_BASE_URL` |

- vLLM·LM Studio·행정안전부 AI 공통기반 등 **OpenAI 호환 엔드포인트**는 `provider: openai_compat` 프로필을 하나 추가하고 `base_url`·`model`만 바꾸면 됩니다(코드 수정 없음).
- 호출이 실패하면 `llm.fallback` 순서대로 다른 프로필을 시도하고, 끝내 실패하면 그 섹션은 규칙 결과로 대체합니다.
- `external: true` 프로필(상용 API)로 보낼 때는 개인정보를 `⟦인물_1⟧` 같은 토큰으로 바꿔 보내고, 응답의 토큰을 서버에서 되돌립니다. 주민번호·계좌·카드번호는 되돌리지 않습니다.
- Claude 프로필은 안전 분류기가 요청을 거절하면 서버 측 대체 모델로 다시 처리하는 옵션(`server_fallback: true`)을 켜 두었습니다.

### 공통기반 오픈모델(로컬 PC) 연결 예

```bash
# Windows/macOS: https://ollama.com 에서 Ollama 설치 후
ollama pull gemma4:12b-it-qat     # 약 7.2GB, VRAM 16GB 에서 실용 속도
ollama pull exaone3.5:7.8b
ollama pull bge-m3                # 임베딩(의미 검색), 약 1.2GB
```

`.env`에 `LLM_ACTIVE=ollama-gemma`, `EMBED_ACTIVE=ollama-bge-m3`를 넣고 `docker compose up -d`로 다시 시작합니다. 컨테이너는 `host.docker.internal:11434`로 PC의 Ollama에 연결합니다.

### 임베딩(의미 검색)

| 프로필 | 설명 |
|---|---|
| `none` (기본) | 한국어 2글자 단위(bi-gram) 키워드 검색만 사용 |
| `ollama-bge-m3` | Ollama bge-m3 (권장) |
| `openai-small` | OpenAI text-embedding-3-small |
| `local-e5-small` | CPU용 multilingual-e5-small (`docker compose build --build-arg LOCAL_EMBED=true`) |

임베딩을 쓰면 키워드 검색과 벡터 검색 결과를 RRF로 합칩니다. 프로필을 바꾼 뒤에는 자료 화면에서 '전체 다시 처리'를 누르세요.

---

## 사용 흐름

1. **새 인수인계 시작** → 업무명·전임자·후임자 입력
2. **자료·문서**: 업무 폴더를 끌어다 놓거나 '폴더 선택'. 처리 결과(문서 역할, 개인정보 건수, 실패 사유)를 확인
3. **초안 검토·수정**: 'AI로 작성' 또는 'AI 없이(규칙) 작성' → 항목의 출처를 눌러 원문 대조 → 수정·추가·'확인 완료' → 저장(새 버전)
4. **확인 필요**: 충돌·검증 필요·불확실·개인메모 근거 항목 정리
5. **승인 → 후임자에게 게시**
6. 후임자: 상단 **후임자** 전환 → 게시본, 연간 업무 달력, 질의응답, 업무매뉴얼

---

## 개발 환경

```bash
# 1) DB
docker compose up -d db                      # localhost:5433

# 2) 백엔드 (Python 3.10+)
cd backend
python -m venv .venv && .venv/Scripts/activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000

# 3) 화면 (Node 20+)
cd frontend
npm install
npm run dev                                   # http://localhost:5173 (API 는 8000 으로 프록시)
```

| 명령 (backend 폴더) | 용도 |
|---|---|
| `pytest` | 단위·통합 테스트 (추출기·개인정보·규칙 분석·LLM 경로) |
| `python scripts/make_mock_data.py --font-dir <나눔고딕 TTF 폴더>` | 합성 모의데이터 다시 만들기 |
| `python scripts/build_demo_snapshot.py [--profile claude]` | 데모 스냅샷 다시 만들기(AI 초안으로 만들려면 프로필 지정) |

---

## 구조

```
config.yaml              모델·임베딩·개인정보·인수인계서 템플릿 설정(한 곳)
docker-compose.yml       db(PostgreSQL 16 + pgvector) + app
backend/app/
  extract/               형식별 추출기 → Segment(텍스트 + 위치)
  pii/                   개인정보 탐지·마스킹·가명처리
  analyze/               문서 분류, 일정·연락처·현안 규칙 추출
  index/                 청크, 한국어 bi-gram 전문 검색, pgvector, RRF
  llm/                   어댑터(anthropic · openai_compat · ollama · none) + 게이트웨이
  embed/                 임베딩 어댑터
  handover/              초안 생성·인용 검증·버전·질의응답·매뉴얼·내보내기
  connectors/            서버 폴더(읽기 전용) · 문서시스템 API(모의)
  services/              투입 파이프라인, 작업 실행기, 데모
  api/                   REST API
frontend/                React + Vite 화면
demo/mock_data/          합성 모의데이터(가상 기관·인물)
demo/docsys_mock/        모의 문서시스템 API 응답
demo/snapshot/           미리 만든 데모 프로젝트(버전 이력 포함)
docs/                    사례 분석·설계서, 구동안내서 초안
```

---

## 보안·개인정보

- 원본 파일은 읽기만 하고 수정·이동·삭제하지 않습니다. 업로드 파일은 해시 이름의 읽기 전용 사본으로 보관하고, 서버 폴더는 컨테이너에 `:ro`로 연결합니다. 내보낸 인수인계서는 별도 `outputs` 폴더에 저장합니다.
- 외부 AI 전송 시 가명처리, 질의응답 기록에는 민감 유형(주민번호·계좌 등)을 가립니다.
- 모든 AI 호출은 감사 로그(모델·토큰·가명처리 건수)에 남고, 시간당 호출 상한(`AI_CALLS_PER_HOUR`)이 있습니다.
- 공개 URL로 운영할 때는 `.env`의 `APP_ACCESS_CODE`로 접근 코드를 걸 수 있습니다.
- 개발·시연에는 합성 모의데이터만 사용했습니다.

## 라이선스·제3자 구성요소

| 구성요소 | 라이선스 |
|---|---|
| FastAPI, Uvicorn, Pydantic, SQLAlchemy, httpx, openpyxl, python-docx, pdfplumber·pdfminer.six, charset-normalizer, anthropic SDK, React, Vite | MIT |
| olefile, xlrd | BSD |
| psycopg 3 | LGPL-3.0 (수정 없이 동적 사용) |
| PostgreSQL / pgvector | PostgreSQL License |
| python-hwpx (모의데이터 생성용 개발 도구) | Apache-2.0 |
| Gemma 4 / EXAONE 3.5 (선택, 가중치 미포함) | Gemma Terms of Use / EXAONE AI Model License(비상업) |

- 재배포가 제한되는 AGPL 구성요소(PyMuPDF, pyhwp)는 사용하지 않습니다.
- HWP 5.0 바이너리 추출은 한글과컴퓨터가 공개한 HWP 5.0 문서 형식을 참고해 자체 구현했습니다.
- 모의 PDF의 한글 글꼴은 나눔고딕(SIL OFL 1.1)을 내장했습니다.
- 참고한 공개 사례와 설계 근거는 [docs/01_사례분석_및_설계.md](docs/01_사례분석_및_설계.md)에 정리했습니다.
