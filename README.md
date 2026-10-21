# Baton-less — 업무 인수인계 도우미

2026 공공 AI 대전환 챌린지 세션2 지정과제 ① **업무바통(인수인계)** 출품작입니다.
전임자의 업무 폴더(한글·PDF·엑셀 등)를 통째로 올리면 구조를 살려 추출하고, 의미 검색과 개인정보 비식별화를 제공합니다.
그 위에 출처가 붙은 인수인계서 초안·검토·승인·AI 기능을 단계별로 올립니다([구현 단계](docs/roadmap.yaml)).

| 지금 되는 것 (1~3단계) | 다음 단계 |
|---|---|
| ① 폴더째 올리기(폴더 선택·끌어놓기·ZIP) → HWP·HWPX·PDF·엑셀·워드·텍스트·메일 추출 → CPU 임베딩으로 벡터화<br>② 벡터(의미)·키워드·하이브리드 검색, 결과마다 파일·쪽·셀 위치와 원문 보기<br>③ 개인정보 14종 탐지 → 검토(오탐 제외·직접 지정) → 부분 가림·가명·삭제 → 비식별본 내려받기<br>· 관리자 화면: 구현 단계 진행률과 자가 점검 | 인수인계서 초안·문장별 출처(4) · 검토·버전·승인(5) · LLM 교체 계층 — 상용 API + 공통기반 모델(6) · 달력·연락망·질의응답·매뉴얼(7) |

## 빠른 시작

GPU 가 없는 일반 업무용 PC 에서 동작합니다. 파이썬·PostgreSQL 을 따로 설치하지 않아도 됩니다.

### 방법 1. uv (권장)

```powershell
# 1) uv 설치(한 번만) — Windows PowerShell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
#    macOS·Linux:  curl -LsSf https://astral.sh/uv/install.sh | sh

# 2) 받아서 실행
git clone https://gitlab.aigov.go.kr/yangjiho3/baton-less.git
cd baton-less
uv run baton
```

브라우저에서 **http://127.0.0.1:8000** 을 엽니다. 처음 한 번은 1~3분 걸립니다(파이썬 3.12·패키지 설치, 내장 PostgreSQL 준비, 데모 불러오기, 임베딩 모델 118MB 내려받기).

| 명령 | 하는 일 |
|---|---|
| `uv run baton` | 실행(끝내려면 `Ctrl + C`) |
| `uv run baton --host 0.0.0.0` | 같은 망의 다른 PC 에서도 접속 |
| `uv run baton download-model` | 임베딩 모델 미리 내려받기 |
| `uv run baton reset` | 내장 DB 를 지우고 처음 상태로 |

### 방법 2. Docker

```bash
docker compose up -d --build     # http://localhost:8000
docker compose down              # 끝내기(자료까지 지우려면 -v)
```

PostgreSQL+pgvector 컨테이너와 함께 뜨고, 앱 이미지에 임베딩 모델이 들어 있습니다.

### 방법 3. 웹 접속

[운영 URL] — 배포 후 기재(Firebase Hosting + Cloud Run, 8단계).

## 화면

| 메뉴 | 내용 |
|---|---|
| 프로젝트 | 업무 폴더 하나 = 프로젝트 하나. 첫 실행 때 **데모 · 가온시 디지털교육 업무**(합성 모의데이터)가 들어 있습니다 |
| ① 자료 투입·문서 | 폴더 업로드, 처리 진행률, 문서별 상태(완료·실패·제외)·추출 단위·개인정보 수, 원문 보기(위치 라벨·개인정보 강조·비식별 보기) |
| ② 검색 | 하이브리드 / 의미(벡터) / 키워드, 형식·폴더 필터, 개인정보 가리기 |
| ③ 개인정보 | 유형별 건수, 값별 검토, 직접 지정, 비식별 방식, 미리보기, 비식별본(ZIP·문서별) |
| 관리자 | [docs/roadmap.yaml](docs/roadmap.yaml) 구현 단계, **자가 점검**(DB·추출기·임베딩·검색·개인정보를 실제로 돌려 봄), 시스템·모델 상태 |

## 설정

설정은 두 곳에만 있습니다.

- **`config.yaml`** — 임베딩 프로필, 검색, 개인정보 탐지 유형·기본 비식별 방식, 투입 제외 규칙
- **`.env`** — 선택값과 비밀값(`.env.example` 을 복사해 만들고 저장소에 올리지 않음)

| `.env` 항목 | 설명 |
|---|---|
| `EMBED_ACTIVE` | `e5-small`(기본, CPU 118MB) · `bge-m3`(CPU 570MB, 고품질) · `ollama-bge-m3`(Ollama) · `openai-small`(OpenAI) · `none`(키워드만) |
| `DATABASE_URL` | 비우면 내장 PostgreSQL. 외부 DB 예: `postgresql://user:pass@host:5432/db` (pgvector 필요) |
| `APP_ACCESS_CODE` | 공개 URL 로 운영할 때 접근 코드 |
| `LOAD_DEMO` | 첫 실행 때 데모 프로젝트 불러오기(기본 true) |
| `HF_ENDPOINT` | 임베딩 모델을 받을 Hugging Face 미러 주소(선택) |

임베딩 모델을 바꾸면 관리자 화면에서 **[빠진 벡터 계산]** 을 누릅니다. 같은 모델로 만든 벡터끼리만 비교합니다.

## 지원 형식

| 형식 | 추출 단위(출처 위치) |
|---|---|
| HWP 5.0 | 문단 · 표 행(병합 셀 채움) — `문단 3`, `표 2 3행` (배포용·암호 문서는 사유 표시) |
| HWPX | 문단 · 표 · 각주 |
| PDF | 쪽 · 표 — `3쪽`, `3쪽 표1 2행` (스캔 문서는 경고) |
| XLSX · XLS · CSV | 시트 행(머리행 인식) — `예산!A5:F5` |
| DOCX · TXT · MD | 문단 · 표 · 제목 · 목록 |
| EML | 머리글 · 본문 · 첨부파일(위 형식) |

임시파일(`~$`), 산출물 폴더(`outputs` 등), 이미지는 '제외'로 표시하고 처리하지 않습니다.

## 프로젝트 구조

```
baton-less/
├─ app/                  백엔드(FastAPI) — 단계별 모듈
│  ├─ extract/           [1] 형식별 추출기: hwp · hwpx · pdf · excel · word · text · eml
│  ├─ ingest.py          [1] 업로드 → 원본 보관 → 추출 → 개인정보 → 청크 → 벡터
│  ├─ embed.py           [1] 임베딩: onnx(CPU) · openai_compat · none
│  ├─ search.py          [2] 벡터 · 키워드(한국어 bi-gram) · 하이브리드(RRF)
│  ├─ pii/               [3] detector(탐지) · deidentify(비식별) · service(DB·내려받기)
│  ├─ api/               HTTP API: projects · search · pii · admin
│  ├─ roadmap.py         관리자: 구현 단계 + 자가 점검
│  ├─ demo.py · jobs.py · db.py · models.py · settings.py · main.py · __main__.py(baton 명령)
├─ web/                  화면(빌드 없는 HTML·JS·CSS, 외부 CDN 없음)
├─ docs/                 roadmap.yaml(구현 단계) · 사례분석·설계 · 구동안내서 초안
├─ demo/                 합성 모의데이터 폴더 · 미리 만든 색인(snapshot.json.gz)
├─ scripts/              모의데이터 생성 · 데모 스냅샷 생성
├─ tests/                추출 · 개인정보 · 검색 · 전체 흐름(API) 테스트
├─ config.yaml · .env.example · pyproject.toml · uv.lock
└─ Dockerfile · docker-compose.yml
```

## 개발

```bash
uv sync                                        # 개발 도구 포함 설치
uv run pytest                                  # 테스트(내장 DB 로 전체 흐름까지)
uv run python scripts/build_demo_snapshot.py   # 모의데이터·추출 규칙을 바꾼 뒤 데모 스냅샷 다시 만들기
uv run python scripts/make_mock_data.py        # 모의데이터 다시 만들기(HWP 는 한컴오피스가 있는 Windows 에서만)
```

작업 규칙(요구사항·보안·커밋 규칙)은 [CLAUDE.md](CLAUDE.md), 설계는 [docs/01_사례분석_및_설계.md](docs/01_사례분석_및_설계.md) 에 있습니다.

## 데이터·보안 원칙

- 개발·시연에는 **합성 모의데이터만** 씁니다(실제 업무자료·민감자료 금지).
- 사용자 PC 의 폴더는 읽기만 합니다. 올린 원본은 DB 에 한 번 저장한 뒤 바꾸지 않습니다.
- API 키·토큰은 `.env` 에만 둡니다. 외부 서비스로는 개인정보를 가린 글만 보냅니다.
- 실행 중 생기는 데이터는 `data/`(내장 DB·모델)에만 생기며 지우면 초기화됩니다.

## 라이선스

저장소 자체의 라이선스는 제출 전에 정합니다. 주요 의존성: FastAPI·SQLAlchemy·pdfplumber·openpyxl·python-docx(MIT), olefile(BSD), PostgreSQL·pgvector(PostgreSQL), pgserver·tokenizers(Apache-2.0), onnxruntime(MIT), psycopg 3(LGPL-3.0, 수정 없이 사용), 임베딩 모델 multilingual-e5-small·bge-m3(MIT, 실행 때 내려받음). AGPL 구성요소(PyMuPDF·pyhwp)는 쓰지 않습니다. 자세한 표는 [설계서 9장](docs/01_사례분석_및_설계.md#9-의존성-라이선스-검토).
