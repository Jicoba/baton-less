# Baton LLM 서버 — GPU PC·서버의 오픈모델을 API 로

GPU 가 있는 PC 나 기관 GPU 서버에 **오픈모델**을 올려 두고, 같은 PC·다른 PC·웹 체험판의 Baton-less 가
**OpenAI 호환 API** 로 쓰게 하는 작은 서버입니다. 엔진은 [Ollama](https://ollama.com)(양자화 GGUF·GPU 자동 분배)를 쓰고,
이 서버는 그 앞에서 다음을 맡습니다.

| 기능 | 내용 |
|---|---|
| OpenAI 호환 API | `GET /v1/models` · `POST /v1/chat/completions`(스트리밍 포함) — Baton-less 는 `mypc` 프로필로 연결 |
| PC 사양 맞춤 모델 | `catalog.yaml` 의 모델마다 **모델 파일 + 문맥 KV 캐시 + 여유**를 이 PC 의 GPU·RAM 과 비교해 `GPU 전부` · `일부 CPU(느림)` · `메모리 부족`으로 판정. 메모리 부족 모델은 받기·호출을 막음. 불러온 뒤에는 실제 GPU 사용량으로 표시 |
| 문맥 길이 보장 | Ollama 네이티브 API 로 모델별 `num_ctx`(예: 16K)를 정해 보냄 — 기본값(4K) 때문에 근거가 잘리지 않음. JSON 스키마 응답(`format`)·사고 수준(`think`)도 변환 |
| API 키 | `LLM_SERVER_API_KEYS` 를 정하면 `/v1` 은 늘 키 필요. 키가 없으면 이 PC 에서 온 요청만 받음(터널·프록시 머리글이 있으면 이 PC 로 보지 않음) |
| GPU 보호 | 동시 실행 `MAX_CONCURRENT`(기본 1) · 대기 `MAX_QUEUE` 초과 시 429 |
| 상태 화면 | `http://127.0.0.1:8100` — GPU·RAM, 모델 카드(받기·불러오기·내리기·기본 모델), 연결 정보, 요청 기록(본문 저장 안 함), 시험. Baton-less 와 같은 화면 틀(왼쪽 메뉴 · 카드, 어두운 화면 기본 · 위쪽 단추로 밝게) |
| 엔진 비종속 | `LLM_ENGINE=openai` 로 llama.cpp `llama-server` · vLLM · LM Studio 같은 OpenAI 호환 엔진도 앞단에 둘 수 있음 |

## GPU 메모리별 모델

`catalog.yaml` 에 행정안전부 AI 공통기반 지원 계열(Gemma · Llama · GPT-OSS · EXAONE · HyperCLOVA X · Solar)과 Qwen 을 넣어 두었습니다.
필요한 메모리는 **모델 파일 + 문맥 KV 캐시(카탈로그의 문맥 길이) + 0.7GB** 이고, GPU 메모리의 95% 안에 들면 전부 GPU 에서 돕니다.
넘치면 일부를 CPU 로 나눠 돌려 느려집니다. 상태 화면이 PC 의 GPU·RAM 으로 모델마다 다시 판정하므로 아래는 고를 때의 어림입니다.

| GPU 메모리 | 전부 GPU 로 도는 모델(필요 메모리) | 권장 |
|---|---|---|
| 없음(CPU 만) | 서버 대신 앱의 **이 PC · 바로 실행**(EXAONE 3.5 2.4B · Gemma 3 1B) 또는 AI 없이(규칙) | 규칙 |
| 8GB | **EXAONE 3.5 7.8B** `exaone3.5:7.8b`(7.4GB) · Llama 3.1 8B(6.6GB) · Solar 10.7B(7.4GB, 문맥 4K) · Qwen 3.5 4B · EXAONE 3.5 2.4B · HyperCLOVA X SEED 1.5B | EXAONE 3.5 7.8B |
| 12GB | 위 모델 + **Gemma 4 12B QAT** `gemma4:12b-it-qat`(10.8GB) · Qwen 3.5 9B(9.5GB) · Gemma 4 E4B(7.8GB) | Gemma 4 12B QAT |
| 16GB | 위 모델 + GPT-OSS 20B `gpt-oss:20b`(15.1GB, 빠듯 · 추론형) · Solar Pro 22B(14.6GB, 문맥 4K) | Gemma 4 12B QAT |
| 24GB 이상 | 위 모델 + Gemma 4 26B A4B(17.9GB). EXAONE 3.5 32B · Gemma 4 31B · Qwen 3.5 35B 는 23.5GB 안팎이라 24GB 에서는 일부 CPU | |

새 모델은 `catalog.yaml` 에 항목만 더하면 됩니다(코드 수정 없음). 카탈로그에 없는 모델을 `ollama pull` 로 받아도 설치된 크기로 판정해 보여 줍니다.

## 실행

1. **Ollama 설치**: <https://ollama.com/download> (Windows: `winget install Ollama.Ollama`).
   시스템 드라이브 여유가 적으면 먼저 모델 저장 위치를 다른 드라이브로 옮깁니다: `setx OLLAMA_MODELS <드라이브>:\ollama\models` 후 Ollama 를 다시 켭니다.
2. 이 폴더의 **`run.bat` 더블클릭**(macOS·Linux: `sh run.sh`) → 파이썬·패키지를 준비하고 서버를 켭니다(맨 위 폴더의 `run.bat` 을 한 번 실행했다면 인터넷 없이 켜집니다) → <http://127.0.0.1:8100>
   - 실행 파일 하나(`Baton-less.exe`)로 쓰면 이 서버도 그 안에 들어 있습니다: 화면 **설정 → LLM 서버** 의 [서버 켜기](모델 받기 · 불러오기 · 기본 모델 · 시험 · 다른 PC 에 열기도 그 화면에서), 또는 명령 창에서 `Baton-less.exe llm-server`(다른 PC 에 열기: `Baton-less.exe llm-server lan`). 키·상태는 `Baton-less-data\llm-server\` 에 남습니다.
3. 상태 화면에서 모델 **[받기]**. 또는 `ollama pull exaone3.5:7.8b`
   - 받은 모델은 `OLLAMA_MODELS` 폴더에 남아 다음부터는 받지 않습니다(인터넷 없이도 씀). 지우려면 상태 화면 [지우기].
   - **[불러오기]는 꼭 하지 않아도 됩니다.** 요청이 오면 Ollama 가 알아서 불러옵니다(첫 요청만 몇~수십 초 더 걸림). 미리 불러 두면 첫 응답이 빠르고,
     30분(`catalog.yaml` 의 `keep_alive`) 동안 쓰지 않으면 메모리에서 내립니다.
   - 여러 모델을 함께 불러 둘 수 있습니다(GPU 메모리에 다 들어가면). 넘치면 Ollama 가 오래 안 쓴 모델을 내리고 바꿔 올립니다.
     답을 만드는 일은 `MAX_CONCURRENT`(기본 1) 개씩 차례로 합니다.
4. Baton-less 화면 **설정 → LLM 서버** 의 [Baton-less 에서 이 서버 쓰기], 또는 **설정 → AI → LLM 서버**에서 고릅니다.
   - 같은 PC: **[이 PC · LLM 서버]**(`http://127.0.0.1:8100/v1`, 키 없이)
   - 다른 PC 가 이 PC 를 서버로 쓸 때: 이 PC 에서 **이 폴더의 `run.bat lan`** → 창에 나온 주소(`http://내부IP:8100/v1`)와 키를 그 PC 의 **[다른 PC · LLM 서버]** 에.
     그 PC 의 Baton-less 는 개인정보를 가명처리해 보냅니다.

Baton-less 의 [서버 모델 불러오기] 목록은 `/v1/models` 로, **이 서버에 받아 두었고 이 서버 PC 사양으로 돌 수 있는 모델만** 보입니다.
상태 화면(http://127.0.0.1:8100)은 받기 전 후보(`catalog.yaml`)까지 모두 보여 주므로 목록이 더 깁니다. Baton-less 의 '이 PC · 바로 실행' 모델
(Gemma 3 1B · EXAONE 3.5 2.4B, ONNX)은 Baton-less 가 직접 돌리는 별개의 파일이라 이 서버 목록에 나오지 않습니다.

```bash
uv run baton-llm                       # 이 PC 에서만(127.0.0.1:8100) — run.bat
uv run baton-llm lan                   # 다른 PC 도 이 PC 를 LLM 서버로(0.0.0.0, 키가 없으면 만들고 접속 주소를 보여 줌) — run.bat lan
uv run baton-llm new-key               # API 키 만들기(.env 의 LLM_SERVER_API_KEYS 에 더함)
uv run baton-llm --host 0.0.0.0        # 같은 망의 다른 PC 에서도(키 필수 — 없으면 켜지지 않음)
uv run baton-llm check                 # 엔진 연결 · GPU · 설치된 모델과 적합성
uv run baton-llm status                # 켜져 있는지(PID · 켠 시각 · 엔진 · 불러온 모델)
uv run baton-llm stop [--force]        # 정상 종료(Ollama 는 그대로). 응답이 없으면 --force
uv run pytest                          # 시험(가짜 Ollama 응답)
```

### 인터넷(웹 체험판)에서 쓰기

공유기 포트를 열지 않고 터널을 쓰는 것을 권합니다. 예) Cloudflare Tunnel:
`cloudflared tunnel --url http://localhost:8100` → 나온 `https://….trycloudflare.com/v1` 을 Baton-less 의 `BATON_LLM_URL` 에.
터널 접속은 이 PC(127.0.0.1)에서 온 것처럼 보이므로 **API 키를 꼭 정하세요**(이 서버는 프록시 머리글이 있으면 이 PC 로 보지 않습니다).

## 설정(`.env`)

`.env.example` 을 `.env` 로 복사합니다. 주요 값: `LLM_SERVER_HOST` · `LLM_SERVER_PORT` · `LLM_SERVER_API_KEYS` · `LLM_ENGINE`(ollama|openai) ·
`OLLAMA_URL` · `DEFAULT_MODEL` · `MAX_CONCURRENT` · `MAX_QUEUE` · `ALLOW_PARTIAL` · `ALLOW_OVERSIZE` · `MAX_CTX`.

## 구조

```
llm-server/
├─ server/
│  ├─ app.py        FastAPI: /v1 · /admin · 인증 · 대기열 · 요청 기록
│  ├─ engines.py    OllamaEngine(OpenAI ↔ /api/chat 변환) · OpenAICompatEngine
│  ├─ catalog.py    catalog.yaml · 적합성 판정(gpu · partial · no)
│  ├─ hardware.py   nvidia-smi VRAM · RAM
│  ├─ config.py     .env · 상태(data/state.json: 화면에서 고른 기본 모델)
│  └─ __main__.py   baton-llm 명령(serve · new-key · check)
├─ web/             상태 화면(빌드 없는 HTML·JS·CSS, 외부 CDN 없음)
├─ catalog.yaml     모델 카탈로그
└─ tests/           가짜 Ollama 로 도는 시험
```
