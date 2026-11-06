# Baton-less — 업무 인수인계 도우미

전임자의 업무 폴더(한글·PDF·엑셀·메일 등)를 통째로 올리면 **모든 항목에 출처가 붙은 인수인계서 초안**을 만듭니다. 전임자가 고쳐 승인하면 후임자가 이어받습니다.
2026 공공 AI 대전환 챌린지 세션2 지정과제 ① **업무바통(인수인계)** 출품작입니다. 심사위원은 [공모 과제와 구현](#공모-과제와-구현)부터 보세요.

## 켜는 법 (설치할 것 없음)

1. **받기** — GitLab 프로젝트 화면의 **[코드 ▾ → zip]** 으로 받아 **압축을 풉니다**(바탕 화면처럼 짧은 위치에. 또는 `git clone https://gitlab.aigov.go.kr/yangjiho3/baton-less.git`).
2. **켜기** — 풀린 폴더의 **`run.bat` 을 더블클릭**합니다(macOS·Linux 는 터미널에서 `sh run.sh`). 처음 한 번은 필요한 파일을 받느라 몇 분 걸립니다(인터넷 필요).
   Windows 보안 창이 뜨면 **[추가 정보 → 실행]** 을 누릅니다.
3. **보기** — 준비되면 브라우저가 저절로 열립니다. 첫 화면의 **[데모 인수인계서 보기]** 나 **'데모 3분 둘러보기'** 부터 보세요. API 키·GPU 없이 모든 화면을 볼 수 있습니다(AI 기능만 🔒).
4. **끄기** — 검은 창을 닫거나(X) `stop.bat` 을 더블클릭합니다. 올린 자료는 남습니다.

AI 를 쓰려면 위쪽 메뉴 **AI 설정 → 외부 LLM API** 에서 API 키를 붙여 넣고 **[저장] → [연결 시험] → [이 AI 쓰기]**.

## 누가 무엇을 하나요

비개발자용 안내는 **[사용안내.html](사용안내.html)** 입니다(압축을 푼 폴더에서 더블클릭, 앱에서는 위쪽 메뉴 **사용 안내**).

| 누가 | 순서 |
|---|---|
| 넘겨주는 분(전임자) | ① 폴더 올리기 → ② 개인정보 살펴보기 → ③ 초안 만들기 → ④ 출처를 눌러 확인·수정 → ⑤ 질문함에 답하기 → ⑥ 승인·게시 → ⑦ **후임자에게 넘기기** |
| 이어받는 분(후임자) | ① 받은 파일 열기 → ② 후임자 홈에서 기한 지난 일·30일 안 할 일 보기 → ③ 달력·연락망 받기 → ④ 질의응답·전임자에게 묻기 → ⑤ 읽고 인수 확인 → ⑥ 완료 보고 |

## AI 와 자료 안전

- AI 없이도 초안·검색·달력·개인정보 가리기가 됩니다. 쓸 수 있는 AI 가 없으면 AI 기능은 '제한'으로 막힙니다.
- 자료를 읽고 처리하는 일은 모두 이 PC 안에서 하며, 생성형 AI 는 사용자가 누를 때만 부릅니다. 외부 AI 서비스로는 이름·전화번호 등을 가명으로 바꿔 보냅니다(자세히: [데이터·보안 원칙](#데이터보안-원칙)).
- 외부 서버·GPU 없이 일반 업무용 PC 의 CPU 만으로 동작하는 것을 기준으로 만들고 정답셋으로 잽니다([품질·속도](#품질속도-gpu-없이-cpu-만으로)).

## 막히면

| 증상 | 이렇게 하세요 |
|---|---|
| '압축을 먼저 풀어 주세요' | ZIP 안에서 실행한 경우입니다. 압축을 푼 폴더의 `run.bat` 을 누릅니다 |
| '켜지 못했습니다' · '실행 도구(uv)를 내려받지 못했습니다' | 기관망이 내려받기를 막은 경우입니다. 창에 적힌 주소의 허용을 전산 담당자에게 요청하거나, [uv 설치 안내](https://docs.astral.sh/uv/getting-started/installation/)대로 설치 또는 Docker(`docker compose up -d --build`). 기관의 TLS 검사 프록시 뒤라면 `run.bat` 이 Windows 인증서로 한 번 더 시도합니다 |
| 주소가 8000 이 아닌 8001 등으로 열림 | 정상입니다. 다른 프로그램이 8000 을 쓰면 다음 번호로 켭니다. 번호를 정하려면 `run.bat --port 8080` |
| '이미 켜져 있습니다' | 브라우저만 다시 엽니다. 끄려면 `stop.bat` |
| 브라우저가 열리지 않음 | 주소창에 http://127.0.0.1:8000 을 직접 넣습니다(Chrome·Edge) |
| 창을 닫은 뒤 바로 켜지지 않음 | 다시 `run.bat` 을 누르고 1분쯤 기다립니다(내장 DB 복구). 멈춰 있으면 압축을 푼 폴더에서 `uv run baton stop --force` |
| 화면 위에 'AI 연결 안 됨' | 정상입니다 — 규칙 기능(초안·검색·달력·개인정보·내려받기)은 그대로 됩니다. AI 를 쓰려면 **AI 설정** |
| 오른쪽 위 '검색 모델 · 받는 중' | 처음 한 번 검색 모델(135MB)을 받는 중입니다. 끝나면 사라지고 검색·질의응답이 동작합니다 |
| 처음 상태로 되돌리기 | 앱을 끄고 `uv run baton reset`(내장 DB 를 지움 — 다음에 켜면 데모부터 다시) |

`uv` 명령이 없다고 나오면 새 명령 창을 열거나 `run.bat` 을 한 번 실행한 뒤 다시 시도합니다(uv 는 사용자 폴더 `%USERPROFILE%\.local\bin` 에 설치됨).

## 공모 과제와 구현

| 공모 과제 | 구현 |
|---|---|
| 기본 ① 형식이 섞인 자료를 폴더째 | 폴더 선택·끌어놓기·ZIP → HWP(→ **HWPX 로 변환**)·HWPX·PDF·엑셀·워드·ODT(공문 본문)·PPTX·텍스트·메일(첨부) 구조 추출 → 벡터화 |
| 기본 ② 자료에 근거한 초안 + 내용별 출처 | '사무 인계·인수서' 표준 서식 12개 섹션. 항목마다 출처(파일·쪽·표 행·셀·인용문) → 원문 위치로 이동. AI 가 쓴 숫자·날짜·금액·이름을 근거와 대조('검증 필요'), 근거 번호가 틀리면 바로잡음 |
| 기본 ③ 전임자 검토·수정 | 항목 고치기·추가·삭제·출처 붙이기·확인 → 저장할 때마다 판(버전) → 판 비교·복원 → **승인 전 점검**(확인 안 한 검증 필요·충돌·누락) → 승인 → 후임자에게 게시 → 후임자 **인수 확인** → 한글(HWPX, 인계자·인수자·입회자 서명란)·마크다운 내려받기. 다시 만들어도 사람이 고친 항목은 남고, 동시 편집은 판 번호로 막음 |
| 팀 추가: 민감정보 탐지·비식별화 | 14종 탐지 → 검토 → 부분 가림·가명·삭제 → 비식별본(엑셀·CSV 형식 유지, PDF 검게 칠함, 한글·워드 HWPX). 외부 AI 로는 가명처리한 글만 |
| 팀 추가: HWP·PDF·엑셀 추출기 | 직접 구현한 HWP 5.0 추출기 등 — 문단·표(병합 셀)·시트 셀 위치 보존, 마크다운·문서 비교(신구대조) |
| 선택: 연간 업무 달력 · R&R·연락망·현안 · 공식/메모 구분과 누락·충돌·불확실 · 후임자 질의응답 · 맞춤형 매뉴얼 | 업무 달력(ICS 로 내 달력에) · 초안의 현안/R&R/연락망 섹션(연락망 엑셀) · 문서 성격 분류(공식문서·개인메모·참고자료·메일)와 표시 · 질의응답(답의 [E1] → 근거, 자료에 없으면 '없음', 근거에 없는 값은 '검증 필요') · 업무매뉴얼(신규·경력별) |
| 더한 것: 암묵지 · 마무리 | **전임자 질문함**(초안의 빈 곳·후임자가 못 찾은 질문 → 전임자 답 → 인수인계서·질의응답 근거) · **후임자 홈**·인수 확인 · 인수인계 완료 보고(기안문) · 결과물 묶음(ZIP) |
| 모델 비종속 | `app.llm.generate()` 한 곳을 거쳐 Claude·ChatGPT·Gemini·내 PC LLM 서버(EXAONE·Gemma·Llama·GPT-OSS·Solar·HyperCLOVA X·Qwen)·이 PC 모델을 화면·`.env` 한 줄로 교체(가명처리·폴백·호출 기록 공통). **공통기반 2종(EXAONE 3.5 7.8B · Gemma 4 12B) 실측** |

## 후임자에게 넘기는 법

게시만으로는 알림이 가지 않습니다. 인수인계서 화면의 **[후임자에게 넘기는 방법]** 에서 고릅니다.

| 상황 | 방법 | 이어 쓸 수 있나 |
|---|---|---|
| 같은 PC | 프로젝트의 **후임자 홈** | 예 |
| 후임자 PC 가 따로 있음 | **옮기기 파일(.baton.zip)**: 전임자 [자료 → 다른 PC 로 옮기기] → 후임자 첫 화면 [전임자에게 받은 파일 열기]. 원본·추출 결과·검색 벡터·인수인계서 판 기록·질의응답·질문함이 옮겨지고, 검색 모델이 다르면 벡터만 다시 계산 | 예(옮긴 뒤 변경은 서로 맞춰지지 않음) |
| 같은 망 | `run.bat lan` 으로 켜고 주소 공유(아래 '같은 망의 여러 PC') | 예 |
| 문서만 | **한글 문서** 또는 **결과물 묶음(ZIP)**: 인수인계서·달력·연락망·완료 보고 | 아니요(읽기만) |

**옮기기 파일은 암호화하지 않은 ZIP 이고 원본과 개인정보가 그대로 들어 있습니다.** 메일·메신저로 보내지 말고 기관에서 허용한 방법으로 전달합니다.

## 그 밖의 실행 방법

GPU 가 없는 일반 업무용 PC 에서 동작합니다. 파이썬·PostgreSQL 을 따로 설치하지 않아도 됩니다.

### 방법 1. 더블클릭 (권장)

GitLab 에서 ZIP 으로 받아 풀거나 `git clone https://gitlab.aigov.go.kr/yangjiho3/baton-less.git` 한 뒤,

- Windows: **`run.bat`** 더블클릭 — NVIDIA GPU 가 있으면 알아서 GPU 판 런타임으로 켭니다(처음 한 번 약 2GB 더 받음)
- macOS · Linux: 터미널에서 `sh run.sh`

| 실행 | 하는 일 |
|---|---|
| `run.bat` | 이 PC 에서만 씀. NVIDIA GPU 가 있으면 GPU 로(이 PC 내장 EXAONE 이 약 7배 빠름), 없으면 CPU |
| `run.bat lan` | 같은 망의 다른 PC 에서도 접속(창에 `http://내부IP:8000` 이 뜸) |
| `run.bat cpu` | GPU 가 있어도 CPU 로(GPU 판 런타임을 받지 않음). `run.bat lan cpu` 처럼 함께 써도 됨 |

실행 도구(uv)가 없으면 설치하고(사용자 폴더, 관리자 권한 불필요) 파이썬 3.12·패키지·내장 PostgreSQL 을 준비한 뒤 브라우저로 **http://127.0.0.1:8000** 을 엽니다.
처음 한 번은 2~4분 걸립니다. 데모 프로젝트(합성 자료)에 인수인계서 초안 두 판(규칙 · 이 PC 의 공통기반 모델 AI)이 들어 있어 키 없이도 바로 볼 수 있습니다.

### 방법 2. 명령

```powershell
uv run baton            # uv 가 있을 때. 끝내려면 Ctrl + C(압축을 푼 폴더에서 실행)
```

| 명령 | 하는 일 |
|---|---|
| `uv run baton --open` | 실행하고 준비되면 브라우저 열기 |
| `uv run baton --host 0.0.0.0` | 같은 망의 다른 PC 에서도 접속(`run.bat lan` 과 같음 — 접속 주소를 창에 보여 줌) |
| `uv run --with "onnxruntime-gpu[cuda,cudnn]==1.31.0" baton` | NVIDIA GPU 로 이 PC 모델 실행(GPU PC 에서 `run.bat` 이 하는 일) |
| `uv run baton download-llm exaone3.5-2.4b` | 이 PC 에서 돌릴 공통기반 모델 미리 내려받기(`gemma3-1b` 도) |
| `uv run baton ask "질문" --profile claude` | LLM 연결 시험(설정한 모델에 바로 묻기) |
| `uv run baton reset` | 내장 DB 를 지우고 처음 상태로 |
| `uv run baton status` | 켜져 있는지(주소·PID·켠 시각) 확인. 강제로 꺼져 내장 DB 가 남았으면 알려 줌 |
| `uv run baton stop` | 켜져 있는 앱을 끔(Ctrl+C 와 같은 정상 종료, 내장 DB 도 함께). 응답이 없으면 `--force`(강제 종료 후 DB 정리) |

### 방법 3. Docker

```bash
docker compose up -d --build     # http://localhost:8000
docker compose down              # 끝내기(자료까지 지우려면 -v)
```

### 방법 4. 웹 체험판

[운영 URL] — Google Cloud Run + Neon PostgreSQL(무료 한도). 배포·유지 방법과 무료 호스팅 검토는 [docs/03_배포_및_실행환경.md](docs/03_배포_및_실행환경.md).

### 같은 망(내부망)의 여러 PC 에서 함께 쓰기

한 PC 에서 **`run.bat lan`**(또는 `uv run baton --host 0.0.0.0`)으로 켜면 창에 `http://내부IP:8000` 주소가 뜹니다.
같은 망의 다른 PC 는 브라우저로 그 주소에 들어와 **자료 올리기 · 인수인계서 검토·저장 · 전임자 질문함 질문·답 · 질의응답**을 함께 씁니다
(자료·판·질문은 실행한 PC 의 DB 하나에 모임 — 다른 PC 에 설치할 것 없음).

- 처음 한 번 Windows 방화벽 창이 뜨면 **개인 네트워크 허용**(안 뜨면 그 포트의 인바운드 허용)
- `.env` 에 **`APP_ACCESS_CODE`**(접근 코드)를 정하고, 같은 프로젝트를 함께 보려면 **`ISOLATE_PROJECTS=false`**
  (접근 코드가 있으면 기본으로 브라우저마다 작업공간을 나눔 — 웹 체험판용). 설정 변경을 막으려면 `APP_ADMIN_CODE`
- 둘이 같은 판을 고쳐도 덮어쓰지 않습니다: 먼저 저장한 사람이 새 판을 남기면, 다른 사람 화면에 **'다른 곳에서 새 판 vN'** 알림이 뜨고
  그 사람이 저장하려 하면 다시 불러오라고 묻습니다. 누가 고쳤는지는 판 기록의 검토자 이름으로 남습니다(계정 로그인은 없음)
- 이 PC 모델(AI)은 실행한 PC 의 CPU·GPU 로 돕니다 — GPU 가 있는 PC 에서 `run.bat lan` 으로 켜면 모두가 그 GPU 를 씁니다.
  AI 작업(초안·검토·매뉴얼·시험)은 프로젝트마다 한 번에 하나씩 돌아갑니다
- 통신은 HTTP(암호화 없음)입니다. 내부망 밖으로 열려면 `deploy/compose.web.yml`(Caddy HTTPS)을 쓰세요

## AI 설정과 API 키

위쪽 메뉴 **AI 설정**에서 연결 방식을 고릅니다(초안·질의응답·매뉴얼 화면에서도 그때그때 따로 고를 수 있음). 맨 위에 AI 기능 6개를 지금 쓸 수 있는지(못 쓰면 이유)가 보입니다.

1. **AI 없이** — 모델·키·인터넷 없이 규칙 기능(규칙 초안·검색·달력·개인정보·내려받기)이 동작. AI 기능은 '제한'으로 막힘(버튼 🔒, 화면 위 'AI 연결 안 됨' 띠, API 409)
2. **외부 LLM API** — Claude · ChatGPT · **Gemini**. **'API 키' 칸에 붙여 넣고 [저장] → [연결 시험]**. 키는 `.env` 에만 저장되고 화면에는 끝 4자리만 보입니다
3. **LLM 서버** — 공통기반 오픈모델을 직접 돌려 씁니다(사용료 없음). 모델이 도는 곳을 고릅니다:
   - **이 PC · 바로 실행** — Gemma 3 1B · EXAONE 3.5 2.4B 를 앱이 직접 실행(설치 없음, 처음 쓸 때 Hugging Face 에서 자동 내려받기). NVIDIA GPU 가 있으면 `run.bat` 이 GPU 로 켬(EXAONE 약 7배 빠름)
   - **이 PC · LLM 서버** — [`llm-server/`](llm-server/README.md)(Ollama 위의 OpenAI 호환 API)를 따로 켜고 **[서버 모델 불러오기]** 로 더 큰 모델을 고름(16GB GPU: EXAONE 3.5 7.8B · Gemma 4 12B · GPT-OSS 20B · Llama 3.1 8B · Solar · HyperCLOVA X SEED · Qwen 3.5)
   - **다른 PC · LLM 서버** — 서버 PC 의 주소와 키를 넣음. 자료가 이 PC 밖으로 나가므로 외부 API 처럼 개인정보를 가명처리해 보냄

질의응답·업무매뉴얼 답에는 쓴 모델이 '모델 · 도는 곳'(예: `qwen3.5:9b · 이 PC LLM 서버`)으로 붙습니다. 자료에 없는 질문은 AI 를 부르지 않고 'AI 호출 안 함'으로 표시합니다.

### 모델이 도는 곳

| 연결 방식 · 도는 곳 | 언제 | 어떻게 | 개인정보 |
|---|---|---|---|
| 외부 LLM API | 어느 PC 든(인터넷) | AI 설정 → 외부 LLM API 에 키를 넣음 | 가명처리해 보냄(`[인물1]` 등, 답에서 되돌림) |
| LLM 서버 · 이 PC 바로 실행 | GPU 없는 PC 도(작은 모델) | AI 설정 → LLM 서버 → **[이 PC · 바로 실행]** 에서 모델의 [이 AI 쓰기] | 원문 그대로(이 PC 밖으로 안 나감) |
| LLM 서버 · 이 PC LLM 서버 | GPU·RAM 이 넉넉한 PC | 같은 PC 에서 `llm-server/run.bat` 과 `run.bat` 을 **따로** 켜고, AI 설정 → LLM 서버 → **[이 PC · LLM 서버]**(키 필요 없음) | 원문 그대로(이 PC 밖으로 안 나감) |
| LLM 서버 · 다른 PC LLM 서버 | 이 PC 사양이 모자랄 때 | 서버 PC 에서 `llm-server/run.bat lan`(키를 만들고 주소를 보여 줌) → 이 PC 의 AI 설정 → LLM 서버 → **[다른 PC · LLM 서버]** 에 주소·키. 같은 망 밖이면 터널 주소 | 외부 API 처럼 가명처리해 보냄 |

다른 PC LLM 서버의 가명처리는 서버 주소로 정합니다(`config.yaml` 의 `mypc.external: auto` — 주소가 127.0.0.1·localhost 가 아니면 가명처리).
기관이 운영하는 내부망 서버라 필요 없으면 `.env` 에 `BATON_LLM_EXTERNAL=false`. LLM 서버가 다른 PC 에 있어도 `OFFLINE=true`(폐쇄망)에서 그대로 씁니다.

**기능별 AI** — 같은 화면 아래에서 인수인계서 초안 · 초안 AI 검토 · 질의응답 · 업무매뉴얼 · 문서 요약 · 자료 분류마다 다른 모델을 고를 수 있습니다
(예: 초안·매뉴얼은 내 PC 서버의 Gemma 4 12B, 질의응답은 Gemini). 비우면 위에서 고른 AI 를 씁니다. 설정 파일은 `config.yaml` 의 `llm.tasks`
(`.env` 의 `LLM_TASK_DRAFT` 등). 고르기 전에 **기능 시험실**에서 같은 입력으로 모델들을 재어 보세요.

## 화면

메뉴는 두 줄입니다. 위쪽 검은 줄은 **프로젝트 · AI 설정 · 관리자**, 프로젝트를 열면 그 아래 한 줄에 모든 화면이 묶음별로 보입니다 —
**준비**(자료 · 검색 · 개인정보) │ **전임자**(인수인계서 · 질문함) │ **후임자**(후임자 홈 · 업무 달력 · 질의응답 · 업무매뉴얼) │ **도구**(기능 시험실).
좁은 화면(태블릿·휴대폰)에서는 오른쪽의 **[지금 화면 ▾]** 를 누르면 같은 목록이 펼쳐집니다.

| 메뉴 | 내용 |
|---|---|
| 프로젝트 | 업무 폴더 하나 = 프로젝트 하나. 첫 실행 때 **데모 · 가온시 디지털교육 업무**(합성 모의데이터) |
| 준비 › 자료 | 폴더 업로드, 처리 진행률, 형식·성격 분포 막대, 문서별 상태·**성격(공식문서·개인메모 등, 눌러서 바꿈 · AI 로 분류 보정)**·개인정보 수. **원문 미리보기**(PDF·한글 HWPX·HWP(→HWPX 변환본)·엑셀·워드를 원래 모양 그대로, 출처 위치로 이동, 개인정보 가리기) · 추출 원문 · 다른 판과 비교 · 마크다운 · **AI 요약**(문장마다 근거) · HWPX 로 내려받기 |
| 준비 › 검색 | 하이브리드 / 의미(벡터) / 키워드, 형식·폴더 필터, 검색 연산자, 개인정보 가리기 |
| 준비 › 개인정보 | 유형별 건수, 값별 검토, 직접 지정, 비식별 방식, 미리보기, 비식별본 |
| 전임자 › 인수인계서 | 단계 표시(초안 → 검토 → 승인 → 게시 → 인수 확인) · 출처 연결·확인·검토 진행 고리 · 왼쪽 **섹션 목차**(섹션별 확인 진행·확인할 곳 수) · 초안 만들기(규칙 초안 / AI 초안 · 섹션만 다시 · AI 를 고르면 규칙 초안이 먼저 나와 바로 검토) · 항목별 출처(누르면 오른쪽 서랍에 원문·인용 형광) · 검증 필요/충돌/불확실/개인메모/누락/원문 바뀜 표시 · 섹션별 **AI 검토**(출처 원문과 대조 → 맞음·일부·근거 없음 · 고칠 문장 제안) · 고치기·출처 붙이기·확인 · 저장(판) · 다른 PC 가 저장한 새 판 알림 · 판 비교·복원 · 승인 전 점검 · 승인 · 게시 · 내려받기(한글·마크다운·달력·연락망·완료 보고·결과물 묶음) |
| 전임자 › 질문함 | 초안의 빈 곳(누락·충돌·불확실·연락처)과 노하우 질문, 후임자가 자료에서 못 찾은 질문 → 전임자가 답하고 인수인계서에 반영(출처: 전임자 답변) |
| 후임자 › 후임자 홈 | 숫자 타일(30일 안 할 일 · 현안 · 관계자 · 인수 확인) · **앞으로 30일 띠**와 D-day 카드 · 이번 달·다음 달 할 일 · 현안 · 관계자 카드 · 섹션별 인수 확인 |
| 후임자 › 업무 달력 | **월 보기**(요일 격자, 날짜 칸에 짧은 제목 · 마감·충돌 표시 · 날짜 미정은 '이 달 중' 줄) · **연간 보기**(12개월 · 날짜별 건수 농도) · **목록 보기** · 일정을 누르면 원문 문장·표시·출처 서랍 · 늘 하는 일 · 달력 파일(ICS) |
| 후임자 › 질의응답 | 자료·인수인계서·전임자 답변을 근거로 답, [E1] → 근거 원문, 자료에 없으면 '없음' + [전임자에게 묻기], 근거에 없는 값은 '검증 필요' |
| 후임자 › 업무매뉴얼 | 후임자 상황(신규·비슷한 경력·경력자)별 첫 주 할 일·달마다 할 일·꼭 챙길 점, 인쇄 |
| 도구 › 기능 시험실 | 초안 섹션 · 초안 AI 검토 · 질의응답 · 업무매뉴얼을 **하나씩**, 고른 모델 여러 개(AI 없이 · 이 PC CPU/GPU · LLM 서버 · Ollama·vLLM 직접 연결 · 상용 API)로 같은 입력에 돌려 결과 · 시간 · 토큰 · 초당 토큰 · 장치 · 보낸 글을 나란히. 데모는 정답셋으로 채점. 저장된 인수인계서·질문 기록은 바꾸지 않음 |
| AI 설정 | **이 PC 진단**(CPU·메모리·GPU·디스크 → 검색 모델·OCR·글쓰기 AI 권장, OCR 엔진 고르기·받기·지우기, 받아 둔 모델 용량) · AI 기능별 사용 가능 여부 · 연결 방식(AI 없이 · 외부 LLM API 3종 · LLM 서버 — 이 PC 바로 실행 · 이 PC/다른 PC 서버) · API 키 · 서버 주소와 서버 모델 고르기(적합성 표시) · **기능별 AI** · 모델 내려받기 · 연결 시험 |
| 관리자 | **기능 지도**(투입 → 추출·변환 → 개인정보 → 검색 준비 → 초안·출처 → 검토·승인 → 후임자 활용: 단계를 누르면 하는 일·도는 곳·AI 여부·쓰는 기술·관련 화면) · 시스템 · 자가 점검 · 임베딩 모델 · LLM 모델(호출 기록). 개발 PC 는 `SHOW_DEV_ADMIN=true` 로 구현 단계·참고 사례 적용 현황·기술 스택·참고 자료도 |

## 설정

- **`config.yaml`** — 임베딩·LLM 프로필, 검색, 개인정보, 투입 규칙, **인수인계서 섹션(기관 서식에 맞게 순서·제목·찾을 말)**
- **`.env`** — 선택값과 비밀값(`.env.example` 을 복사, 저장소에 올리지 않음)

| `.env` 항목 | 설명 |
|---|---|
| `LLM_ACTIVE` | 쓸 AI: `none`(기본) · `claude` · `openai` · `gemini` · `mypc` · `gemma3-1b` · `exaone3.5-2.4b` · `local-server`. 화면 [AI 설정]이 우선 |
| `ANTHROPIC_API_KEY` · `OPENAI_API_KEY` · `GEMINI_API_KEY` | 상용 API 키(화면에서 넣어도 여기에 저장). 모델 이름은 `ANTHROPIC_MODEL` · `OPENAI_MODEL` · `GEMINI_MODEL` |
| `BATON_LLM_URL` · `BATON_LLM_API_KEY` · `BATON_LLM_MODEL` | 내 PC LLM 서버(`llm-server/`) 주소(`…/v1`) · 키 · 모델(화면 [AI 설정 → LLM 서버]에서 넣어도 여기에 저장) |
| `LLM_TASK_DRAFT` · `LLM_TASK_REVIEW` · `LLM_TASK_QA` · `LLM_TASK_MANUAL` · `LLM_TASK_SUMMARY` · `LLM_TASK_CLASSIFY` | 기능별 AI(비우면 `LLM_ACTIVE`). 화면 [AI 설정 → 기능별 AI]가 우선 |
| `HWP_CONVERT` | HWP → HWPX 변환: `builtin`(내장, 기본) · `hancom`(한컴오피스 설치 Windows, 서식 포함) · `auto` · `off` |
| `LLM_DEVICE` | 이 PC 모델 장치: `auto`(GPU 런타임으로 실행하면 CUDA) · `cpu` |
| `OCR_ENGINE` | 스캔 PDF·그림 OCR: `auto`(기본) · `fast` · `accurate` · `off`. 화면 [AI 설정 → 이 PC 진단]이 우선 |
| `EMBED_ACTIVE` | 임베딩 모델(`e5-small` 기본 · `e5-small-ko` · `kure-v1` · `bge-m3` · …). 관리자 [임베딩 모델]이 우선 |
| `OFFLINE` | `true` 면 외부 통신 차단(폐쇄망 — 모델 파일을 `data/models/` 에) |
| `DATABASE_URL` | 비우면 내장 PostgreSQL. 외부 DB 는 pgvector 필요 |
| `MAX_FILE_MB` · `MAX_UPLOAD_MB` · `MAX_FILES` · `MAX_PROJECT_MB` · `MAX_PROJECTS` | 처리 한도(실행하는 PC·서버 사양에 맞게). `MAX_PROJECT_MB` 는 프로젝트 하나에 저장할 원본 총량(기본 2048, 웹 체험판 권장 200) |
| `APP_ACCESS_CODE` · `APP_ADMIN_CODE` · `APP_NOTICE` · `LLM_CALLS_PER_HOUR` | 공개 서버용: 접속 코드 · 설정은 관리자만 · 화면 안내 · 외부 API 시간당 상한 |
| `ISOLATE_PROJECTS` · `PROJECT_TTL_DAYS` | 공개 서버용: 브라우저마다 작업공간을 나눔(기본 auto — 접속 코드가 있으면 켬, 데모는 사본) · 보관 기간(일) |
| `SHOW_DEV_ADMIN` | `true` 면 관리자 화면에 개발 관리 탭(구현 단계·사례 적용·기술 스택·참고 자료) |
| `LOAD_DEMO` | 첫 실행 때 데모 프로젝트 불러오기(기본 true) |

## 품질·속도 (GPU 없이 CPU 만으로)

합성 모의데이터의 정답셋(초안 사실 51개 · 질문 18개, `app/handover/evaluate.py`)으로 잽니다. 개발 PC(AMD 6코어, RAM 32GB) **CPU**, 2026-10-27,
`scripts/bench_handover.py`. 재현율은 정답 사실이 들어가야 할 섹션의 항목에 있는 비율, 출처 일치는 그 항목의 출처가 정답 문서를 가리키는 비율입니다.

| 방식 | 초안 시간 | 재현율 | 출처 일치 | 검증 필요 | 질의응답 정답 · 평균 | 업무매뉴얼 |
|---|---|---|---|---|---|---|
| AI 없이(규칙) | 1초 | 98% | 100% | 0% | 72% · 바로 | 규칙 |
| 내 PC LLM 서버 · EXAONE 3.5 7.8B(GPU 16GB) | 58초 | 96% | 100% | 8% | 78% · 2.5초 | AI 13초 |
| 내 PC LLM 서버 · Gemma 4 12B QAT(GPU 16GB) | 89초 | 96% | 100% | 6% | **100%** · 3.4초 | AI 36초 |
| 이 PC · EXAONE 3.5 2.4B(16GB) | 3.3분 | 98% | 100% | 0% | 72% · 26초 | AI 1.5분 |
| 이 PC · Gemma 3 1B(8GB) | 1.3분 | 92% | 100% | 10% | 33% · 12초 | AI 0.5분 |
| (고치기 전 EXAONE) | 9.1분 | 94% | 100% | 2% | 67% · 45초 | 규칙으로 떨어짐 |

- 내 PC LLM 서버 두 줄은 RTX 4070 Ti SUPER 16GB · Ollama 0.40.13 · 문맥 16K(2026-10-29, `--profiles none,mypc`, `BATON_LLM_MODEL` 만 바꿈) — 공통기반 모델 2종 구동 입증.
- 규칙이 날짜·연락처·예산·역할을 원문 그대로 뽑고, 이 PC 모델은 개요·업무 현황·현안·노하우 문장만 다듬습니다(CPU 에서는 일정·역할은 규칙 — `config.yaml` 의 `cpu: rules`).
- AI 를 고르면 규칙 초안이 먼저 저장되어 바로 검토할 수 있고, AI 결과는 끝나면 합쳐집니다(그사이 고친 항목은 남음).
- 결재 전 초안 문서(예: `…(초안).hwpx`)에만 있는 값과 주민번호·계좌는 초안에 들어가지 않습니다(정답셋의 금지 값 0건).
- 8GB PC 는 규칙(AI 없이)을 권합니다 — Gemma 1B 는 동작 시험용으로, 정확도가 규칙보다 낮습니다.

## 지원 형식

| 형식 | 추출 단위(출처 위치) |
|---|---|
| HWP 5.0 | **HWPX 로 바꿔 처리**(내장 변환기: 문단·표·칸 합치기 / 한컴오피스: 서식 포함) — `문단 3`, `표 2 3행` 위치는 HWP 와 같음. 배포용·암호 문서는 사유 표시 |
| HWPX | 문단 · 표 · 각주 |
| PDF | 쪽 · 표 — `3쪽`, `3쪽 표1 2행`. 글자 층이 없는 쪽(스캔)은 **OCR** — `1쪽(OCR)` |
| PNG · JPG · TIFF · BMP · WEBP | **OCR**(PP-OCRv5, 이 PC 에서) — `그림(OCR)`, 여러 쪽 TIFF 는 쪽마다. OCR 이 꺼져 있으면 '제외' |
| XLSX · XLS · CSV | 시트 행(머리행 인식) — `예산!A5:F5` |
| DOCX · ODT · TXT · MD | 문단 · 표 · 제목 · 목록 (ODT: 업무관리시스템에서 내려받은 공문 본문) |
| PPTX | 슬라이드별 글상자 · 표 — `슬라이드 3`, `슬라이드 3 표1 2행` |
| EML | 머리글 · 본문 · 첨부파일(위 형식) |

임시파일(`~$`), 산출물 폴더(`outputs` 등), 지원하지 않는 형식(동영상 등)은 '제외'로 표시하고 내용을 보내지 않습니다. 암호가 걸린 문서는 사유를 표시합니다.

**OCR** — 스캔 PDF·그림의 글자를 PaddlePaddle 공식 PP-OCRv5 ONNX(Apache-2.0)로 이 PC 에서 읽습니다(임베딩과 같은 ONNX Runtime, OpenCV 없음).
엔진은 **AI 설정 → 이 PC 진단** 또는 `.env` 의 `OCR_ENGINE`: `auto`(기본 — 처음 필요할 때 18MB 받기) · `fast`(CPU) · `accurate`(서버 검출 모델 101MB, GPU·16GB 권장) · `off`.
모의 스캔 공문 1쪽: 빠름 0.3초 · 정확 1.5초(Ryzen 5 7600 CPU), 띄어쓰기를 빼면 글자 97% 일치. 인식한 글은 출처에 `(OCR)` 표시가 붙습니다 — 숫자·이름은 원문과 대조하세요.

## 프로젝트 구조

```
baton-less/
├─ app/                  백엔드(FastAPI) — 단계별 모듈
│  ├─ extract/           [1] 형식별 추출기: hwp · hwpx · pdf · excel · word · odt · pptx · text · eml
│  ├─ convert/           [1] HWP → HWPX 변환: hwp2hwpx(내장 · python-hwpx) · hancom(한컴오피스 COM)
│  ├─ ocr/               [1] 스캔 PDF·그림 글자 인식(PP-OCRv5 ONNX) · sysinfo.py 이 PC 진단
│  ├─ package.py         옮기기 파일(.baton.zip) 내보내기·가져오기
│  ├─ ingest.py          [1] 업로드 → 원본 보관 → 추출 → 개인정보 → 청크 → 벡터
│  ├─ embed.py           [1] 임베딩: onnx(CPU) · openai_compat · none, 화면에서 모델 교체
│  ├─ embed_catalog.py   [1] PC 메모리 ↔ 모델 맞춤(여유·빠듯함·부족)과 추천 · embed_eval.py 검색 품질 시험
│  ├─ export.py          [1] 구조 보존 마크다운 · HWPX 만들기(python-hwpx)
│  ├─ search.py          [2] 벡터 · 키워드(한국어 bi-gram) · 하이브리드(RRF) · 검색 연산자
│  ├─ diff.py            [2] 문서 비교(신구대조): 문단·표 칸 단위
│  ├─ preview/           원문 미리보기: hwpx · sheet(엑셀·CSV) · docx · 그 밖은 추출 결과(CSP · sandbox, 출처 위치 id)
│  ├─ pii/               [3] detector(탐지) · deidentify(비식별) · service(DB·내려받기) · pdf(가림 PDF)
│  ├─ llm/               [6] LLM 연결 계층: claude(공식 SDK) · openai_compat(ChatGPT·Gemini·내 PC 서버·Ollama) · local(이 PC, ONNX · CUDA) · capabilities(AI 기능 사용 가능 판정)
│  ├─ handover/          [4·5·7] 인수인계서: summarize(문서 요약 · AI 분류 보정) · classify · dates · facts(규칙 단서) · draft(초안·출처 대조) · store(검토·판·인수 확인) · qa(질의응답·매뉴얼) · questions(전임자 질문함) · export(한글·달력·연락망·완료 보고) · evaluate(정답셋) · review(초안 AI 검토) · lab(기능 시험실)
│  ├─ hf.py              Hugging Face 모델 파일 내려받기(임베딩·LLM 공통, 커밋 고정)
│  ├─ envfile.py         화면에서 넣은 API 키를 .env 에 저장
│  ├─ api/               HTTP API: projects · search · pii · handover · lab · ai · llm · admin
│  ├─ roadmap.py         관리자: 구현 단계 + 자가 점검
│  ├─ catalog.py         관리자: 기술 스택 · 참고 자료 · 참고 사례 기능 적용 현황(DB, 기본 목록)
│  ├─ workspace.py       웹 체험판 브라우저별 작업공간(공개 서버에서만)
│  ├─ demo.py · jobs.py · db.py · models.py · settings.py · state.py · main.py · __main__.py(baton 명령)
├─ web/                  화면(빌드 없는 HTML·JS·CSS, 외부 CDN 없음) — 디자인 시스템(DESIGN-apple.md: 단일 강조색·파치먼트·다크 타일·pill)
├─ llm-server/           내 PC LLM 서버(독립 프로젝트): Ollama 위 OpenAI 호환 API · API 키 · PC 사양 맞춤 카탈로그 · 상태 화면
├─ docs/                 roadmap.yaml(구현 단계) · 사례분석·설계 · 구동안내서 초안 · 배포·실행 환경 · 05 고도화 계획서
├─ demo/                 합성 모의데이터 폴더 · 미리 만든 색인(snapshot.json.gz) · 미리 만든 AI 초안(handover_ai.json.gz)
├─ deploy/               웹 배포: Cloud Run(cloudrun.sh) · 서버 한 대 HTTPS(compose.web.yml + Caddyfile)
├─ scripts/              모의데이터 생성 · 데모 스냅샷 생성 · 임베딩 모델 측정 · 인수인계서 품질·속도 측정
├─ tests/                추출 · 개인정보 · 검색 · 인수인계서 · LLM · 전체 흐름(API) 테스트
├─ run.bat · run.sh     더블클릭 실행(uv 설치 → 실행 → 브라우저, GPU 자동 · lan: 같은 망 공유 · cpu: CPU 로) · stop.bat(끄기)
├─ 사용안내.html        비개발자용 안내(더블클릭 · 앱의 /guide)
├─ config.yaml · .env.example · pyproject.toml · uv.lock
└─ Dockerfile · docker-compose.yml
```

## 개발

```bash
uv sync                                        # 개발 도구 포함 설치
uv run pytest                                  # 테스트(내장 DB 로 전체 흐름까지)
uv run python scripts/build_demo_snapshot.py   # 모의데이터·추출 규칙을 바꾼 뒤 데모 스냅샷 다시 만들기
uv run --with "onnxruntime-gpu[cuda,cudnn]" python scripts/build_demo_snapshot.py --handover exaone3.5-2.4b  # + AI 초안
uv run python scripts/make_mock_data.py        # 모의데이터 다시 만들기(HWP 는 한컴오피스가 있는 Windows 에서만)
uv run python scripts/bench_embeddings.py      # 임베딩 모델별 메모리·속도·검색 적중률 측정(config.yaml info 근거)
DATA_DIR=<임시 폴더> MODELS_DIR=data/models LLM_DEVICE=cpu uv run python scripts/bench_handover.py --manual
                                               # 초안·질의응답 정확도·속도(정답셋 app/handover/evaluate.py, 규칙·이 PC 모델 CPU)
```

작업 규칙(요구사항·보안·커밋 규칙)은 [CLAUDE.md](CLAUDE.md), 설계는 [docs/01_사례분석_및_설계.md](docs/01_사례분석_및_설계.md) 에 있습니다.

## 데이터·보안 원칙

- 개발·시연에는 **합성 모의데이터만** 씁니다(실제 업무자료·민감자료 금지).
- 사용자 PC 의 폴더는 읽기만 합니다(브라우저가 사본을 보냄 — USB·외장 디스크도 같음). 올린 원본은 DB 에 한 번 저장한 뒤 바꾸지 않습니다
  (관리자 자가 점검 `original` 이 저장 원본의 SHA-256 을 다시 재어 확인).
- 올리기 전에 화면이 지원하는 형식만 골라 보내고, 나머지(동영상·구형 .doc·.ppt·임시 파일·휴지통 등)는 내용 없이 목록에만 '제외'로 남깁니다. 그림은 OCR 로 읽습니다(끄면 제외).
- **자료를 올리고 처리할 때는 생성형 AI 를 쓰지 않습니다** — 추출 · HWP→HWPX · 성격 분류 · 개인정보 탐지 · 검색 벡터(이 PC CPU)는 모두 이 PC 안에서.
  생성형 AI 는 초안 다듬기 · AI 검토 · 질의응답 · 문서 요약 · AI 분류 · 업무매뉴얼을 사용자가 누를 때만 부릅니다.
- 외부 LLM API · 다른 PC 의 LLM 서버로 보낼 때는 탐지한 개인정보 14종을 모두 가명(`[인물1]` · `[휴대전화1]` · `[주민번호1]` …)으로 바꿔 보내고,
  답에서는 이름·전화·메일만 되돌립니다(주민번호·계좌·카드는 가린 채). 보낸 글은 관리자 [LLM 모델] 연결 시험에서 확인할 수 있습니다.
- API 키·토큰은 `.env` 에만 둡니다. 외부 서비스로는 개인정보를 가린 글만 보냅니다.
- 실행 중 생기는 데이터는 `data/`(내장 DB·모델)에만 생기며 지우면 초기화됩니다.

## 라이선스

저장소 자체의 라이선스는 제출 전에 정합니다. 주요 의존성: FastAPI·SQLAlchemy·pdfplumber·openpyxl·python-docx·anthropic(MIT), olefile·psutil(BSD), PostgreSQL·pgvector(PostgreSQL), pgserver·tokenizers·python-hwpx·pypdfium2(Apache-2.0), Pillow(MIT-CMU), onnxruntime(MIT), psycopg 3(LGPL-3.0, 수정 없이 사용). 임베딩·LLM 모델은 실행 때 내려받습니다(e5·bge-m3·KURE MIT, e5-small-ko Apache-2.0, KoSimCSE CC-BY-SA-4.0, EmbeddingGemma·Gemma 3 Gemma 이용약관, EXAONE 3.5 EXAONE AI Model License 1.1-NC). AGPL 구성요소(PyMuPDF·pyhwp·참고 사례6 코드)는 쓰지 않습니다. 자세한 표는 [설계서 9장](docs/01_사례분석_및_설계.md#9-의존성-라이선스-검토).
