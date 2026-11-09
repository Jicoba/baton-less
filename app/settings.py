"""설정 읽기: config.yaml + .env(환경변수)."""
from __future__ import annotations

import ipaddress
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

ROOT_DIR = Path(__file__).resolve().parents[1]  # 저장소 루트
_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")
_SAME_PC_HOSTS = {"localhost", "host.docker.internal"}  # 컨테이너에서 같은 PC 의 서버를 부르는 이름 포함


def is_same_pc_url(url: str) -> bool:
    """서버 주소가 이 PC(127.0.0.1 · localhost)인가. 비어 있으면 이 PC 로 본다."""
    host = (urlsplit(url).hostname or "") if url else ""
    if not host or host in _SAME_PC_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class AppSection(BaseModel):
    name: str = "Baton-less"
    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: str = "./data"
    models_dir: str = ""      # 임베딩·LLM 모델 파일 보관 위치(비우면 data_dir/models)
    access_code: str = ""     # 일반 사용자 코드: 정하면 운영자가 알려 준 사람만 들어온다(비우면 코드 없이, app/auth.py)
    admin_code: str = ""  # 관리자 화면 코드. 비우면 내장 코드(auth.ADMIN_DIGEST)
    notice: str = ""          # 화면 위에 띄울 안내(예: 웹 체험판 한도)
    load_demo: bool = True
    offline: bool = False  # 외부 통신 차단(모델 내려받기·외부 API 사용 안 함, 폐쇄망용)
    prepare_models: bool = True  # run.bat · run.sh 로 켜면 모델을 이 폴더에 미리 받아 둔다(app/prepare.py)
    max_upload_mb: int = 300
    max_file_mb: int = 50
    max_files: int = 0        # 프로젝트 하나에 올릴 수 있는 파일 수(0: 제한 없음)
    max_project_mb: int = 2048  # 프로젝트 하나에 저장할 원본 총량(MB, 0: 제한 없음) — 수백 GB 폴더로 DB·디스크가 차지 않게
    max_projects: int = 0     # 만들 수 있는 프로젝트 수(데모 제외, 0: 제한 없음)
    show_dev_admin: bool = False  # 관리자 화면에 개발 관리 탭을 보임(dev_docs_dir 와 함께)
    dev_docs_dir: str = ""        # 개발 관리 자료 폴더(roadmap.yaml · catalog_seed.json, 비우면 없음)
    isolate_projects: str = "auto"  # 브라우저별 작업공간: auto(접근 코드가 있으면 켬, run.bat lan 은 끔) | true | false (app/workspace.py)
    project_ttl_days: int = 0       # 작업공간 프로젝트 보관 기간(일, 0: 지우지 않음) — 웹 체험판용


class DatabaseSection(BaseModel):
    url: str = ""


class EmbeddingInfo(BaseModel):
    """관리자 화면 [임베딩 모델]에서 사용자가 모델을 고를 때 보여 주는 안내(계산에는 쓰지 않는다)."""
    summary: str = ""
    korean: bool = False      # 한국어 특화 모델
    min_ram_gb: int = 8       # 권장 PC 메모리(GB): 8 | 16 | 32
    ram_mb: int = 0           # 모델을 불러 계산할 때 더 쓰는 메모리(측정 PC 실측 기반 추정)
    download_mb: int = 0      # 처음 쓸 때 내려받는 크기
    quality: int = 0          # 검색 품질(상대 1~5)
    speed: int = 0            # 계산 속도(상대 1~5)
    license: str = ""
    url: str = ""
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    bench: dict[str, Any] = Field(default_factory=dict)  # 측정 PC 실측(scripts/bench_embeddings.py)


class EmbeddingProfile(BaseModel):
    label: str = ""
    provider: str  # onnx | openai_compat | none
    variant: str = ""  # 같은 저장소의 다른 정밀도(fp32 등)를 구분하는 이름(벡터 식별자에 붙는다)
    # onnx
    repo: str = ""
    revision: str = ""     # 내려받을 커밋(측정한 파일과 같은 파일을 받도록 고정, 비우면 main)
    file: str = ""
    extra_files: list[str] = Field(default_factory=list)  # 외부 가중치(.onnx_data) 등 함께 받을 파일
    tokenizer_file: str = "tokenizer.json"
    output: str = ""       # 쓸 출력 이름(비우면 첫 출력). 이미 문장 벡터면 풀링을 건너뛴다
    pooling: str = "mean"  # mean | cls
    max_tokens: int = 512
    # openai_compat
    base_url: str = ""
    model: str = ""
    query_model: str = ""  # 질의용 모델이 따로 있으면(예: Upstage)
    api_key_env: str = ""
    # 공통
    dim: int = 0
    batch_size: int = 0    # 0 이면 embedding.batch_size
    external: bool = False  # 외부 서비스로 보내면 개인정보를 가린 글을 보낸다
    query_prefix: str = ""
    passage_prefix: str = ""
    info: EmbeddingInfo = Field(default_factory=EmbeddingInfo)

    @property
    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""

    @property
    def kind(self) -> str:
        """local(이 PC CPU) | server(Ollama 등 로컬 서버) | api(외부 상용 API) | none"""
        if self.provider == "onnx":
            return "local"
        if self.provider == "openai_compat":
            return "api" if self.external else "server"
        return "none"


class EmbeddingSection(BaseModel):
    active: str = "e5-small"
    batch_size: int = 16
    bench_note: str = ""  # info.bench 를 잰 환경
    profiles: dict[str, EmbeddingProfile]


class RerankSettings(BaseModel):
    """검색 순위 다시 매기기(cross-encoder, app/rerank.py)."""
    use: str = "auto"            # auto(모델이 있으면 · 없으면 뒤에서 받음) | off
    label: str = ""
    repo: str = ""
    revision: str = ""
    file: str = "onnx/model.onnx"
    tokenizer_file: str = "tokenizer.json"
    quantize: bool = True        # 받은 뒤 이 PC 에서 int8 로 줄임(속도 2배 · 메모리 절반 · 순위 같음 — 실측)
    candidates: int = 20         # 다시 매길 후보 수(하이브리드 검색 상위)
    max_tokens: int = 512        # 질문 + 청크 길이 상한
    min_ram_gb: int = 8          # 이보다 작은 PC 에서는 쓰지 않음
    download_mb: int = 570
    bench: dict = Field(default_factory=dict)


class SearchSection(BaseModel):
    chunk_chars: int = 400
    default_mode: str = "hybrid"
    top_k: int = 20
    rerank: RerankSettings = Field(default_factory=RerankSettings)


class LLMInfo(BaseModel):
    """관리자 화면 [LLM 모델]에서 모델을 고를 때 보여 주는 안내(호출에는 쓰지 않는다)."""
    summary: str = ""
    params: str = ""          # 매개변수 수(예: 1B)
    korean: bool = False
    min_ram_gb: int = 0       # 이 PC 에서 직접 돌릴 때 권장 메모리(GB)
    ram_mb: int = 0           # 불러올 때 더 쓰는 메모리(측정 PC 실측)
    download_mb: int = 0
    speed: str = ""           # 측정 PC 실측 생성 속도 등
    license: str = ""
    url: str = ""
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)


class LLMPrice(BaseModel):
    """100만 토큰당 달러(사용료 어림 계산용 — 화면·측정에만 쓰고 호출에는 쓰지 않는다)."""
    input: float = 0
    output: float = 0
    cache_read: float = 0
    cache_write: float = 0


class LLMProfile(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    label: str = ""
    provider: str  # anthropic | openai | local | none
    model: str = ""
    base_url: str = ""
    api_key_env: str = ""
    # 외부로 보내는가(그러면 개인정보를 가명처리한 글만 보낸다): true | false | auto(서버 주소가 이 PC 면 false, 다른 PC·인터넷이면 true)
    external_mode: str = Field(default="false", alias="external")
    server: bool = False        # 직접 띄운 LLM 서버(내 PC LLM 서버 · Ollama · vLLM) — 외부로 보내도 화면에서는 '서버'로 묶는다
    light: str = ""             # 이 AI 의 경량 짝(같은 API 키): 사실표·문서 요약·자료 분류처럼 많이 읽는 일을 맡는다
    role: str = ""              # light: 경량 짝으로만 쓰는 프로필(연결 방식 목록에서 고르지 않는다)
    price: LLMPrice | None = None
    max_tokens: int = 4096      # 한 번에 생성할 최대 토큰(요청에서 따로 정하지 않을 때)
    temperature: float | None = None  # 비우면 모델 기본값(Claude 최신 모델·OpenAI 추론 모델은 보내지 않는다)
    # anthropic(Claude)
    effort: str = ""            # low | medium | high | xhigh | max (비우면 모델 기본값)
    server_fallback: bool = False  # 안전 분류기가 거절하면 서버가 권장 대체 모델로 다시 처리
    # openai(ChatGPT · OpenAI 호환 서버)
    reasoning_effort: str = ""  # none | low | medium | high … (비우면 보내지 않음)
    json_mode: str = "json_schema"  # json_schema | json_object | none
    # local(이 PC 에서 ONNX Runtime 으로 직접 실행)
    repo: str = ""
    revision: str = ""
    file: str = ""
    extra_files: list[str] = Field(default_factory=list)
    tokenizer_file: str = "tokenizer.json"
    chat_format: str = ""       # gemma | exaone | chatml
    max_context: int = 4096     # 입력+출력 토큰 상한(CPU 메모리·속도 보호)
    max_context_gpu: int = 0    # GPU(CUDA)로 돌 때 상한(0 이면 max_context). GPU 는 긴 입력도 빨리 읽는다
    repetition_penalty: float = 1.1
    # 인수인계서 초안 응답 형식: json | lines(줄마다 '- 문장 [E1]' — 출력 토큰이 적고 작은 모델이 잘 따른다. 일정 섹션은 늘 json)
    draft_format: str = "json"
    info: LLMInfo = Field(default_factory=LLMInfo)

    @field_validator("external_mode", mode="before")
    @classmethod
    def _external_text(cls, v):
        return str(v).strip().lower() if v is not None else "false"

    @property
    def external(self) -> bool:
        if self.external_mode == "auto":
            return not is_same_pc_url(self.base_url)
        return self.external_mode in ("1", "true", "yes", "on")

    @property
    def api_key(self) -> str:
        """.env 에 넣은 내 키, 없으면 제공 키(app/keybox.py — 코드를 넣으면 이 실행 동안 환경변수에 둔다)."""
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""

    @property
    def kind(self) -> str:
        """local(이 PC) | server(내 PC LLM 서버·Ollama·vLLM 등 직접 띄운 서버) | api(외부 상용 API) | none"""
        if self.provider == "local":
            return "local"
        if self.provider in ("anthropic", "openai"):
            return "server" if self.server or not self.external else "api"
        return "none"


class LLMSection(BaseModel):
    active: str = "none"
    fallback: list[str] = Field(default_factory=list)  # 활성 모델이 실패하면 차례로 시도
    timeout_sec: int = 300
    calls_per_hour: int = 0     # 외부 API 시간당 호출 상한(0: 제한 없음, 공개 URL 운영 때 비용 보호)
    local_device: str = "auto"  # 이 PC 모델 실행 장치: auto(GPU 판 런타임이 있으면 CUDA, 없으면 CPU) | cpu | cuda
    prepare: list[str] = Field(default_factory=list)  # 처음 실행 때 미리 받아 둘 이 PC 모델(app/prepare.py)
    tasks: dict[str, str] = Field(default_factory=dict)  # 기능별 모델(draft·review·qa·manual·…, 비우면 active)
    response_cache_hours: int = 72  # 상용 API 응답 저장 시간(같은 요청을 다시 보내지 않는다, 0: 끔 — app/llm/cache.py)
    profiles: dict[str, LLMProfile]


class PIISection(BaseModel):
    enabled_types: list[str] = Field(default_factory=list)
    default_policy: dict[str, str] = Field(default_factory=dict)
    llm_restore_types: list[str] = Field(default_factory=list)  # 외부 LLM 응답에서 원래 값으로 되돌릴 유형


class IngestSection(BaseModel):
    extensions: list[str]
    exclude_dirs: list[str] = Field(default_factory=list)
    exclude_files: list[str] = Field(default_factory=list)
    max_chars_per_file: int = 300_000
    hwp_convert: str = "builtin"   # HWP → HWPX 변환: builtin | hancom | auto | off (app/convert)
    ocr: str = "auto"              # 스캔 PDF·그림 글자 읽기: auto | fast | accurate | off (app/ocr)


class HandoverSectionCfg(BaseModel):
    """인수인계서 섹션 하나(기관 서식에 맞게 config.yaml 에서 순서·제목·찾을 말을 바꾼다)."""
    key: str
    title: str
    mode: str = "ai"            # ai: AI 를 쓸 수 있으면 AI 로 정리 | rules: 늘 규칙(연락처·문서 목록처럼 정확성이 중요한 것)
    cpu: str = "ai"             # 이 PC 모델이 CPU 로 돌 때: ai | rules(규칙이 정확하고 AI 출력이 길어 느린 섹션 — 예: 일정)
    focus: str = ""             # predecessor: 전임자 본인이 나오는 줄(업무분장 표의 내 행)을 먼저 쓴다(담당 업무 현황)
    builder: str = "cue"        # 규칙으로 만드는 방법: schedule | issues | roles | contacts | documents | folders | budget | cue
    queries: list[str] = Field(default_factory=list)  # 근거를 찾을 검색어
    cues: list[str] = Field(default_factory=list)     # 규칙 모드에서 문장을 고르는 단서 낱말
    prefer: list[str] = Field(default_factory=list)   # 먼저 쓸 문서 성격(official · memo · reference · email · external)
    guide: str = ""             # AI 에 주는 작성 안내
    max_items: int = 8
    core: bool = True           # 표준 서식(늘 들어감) | False: 자료에 따라 더하는 업무별 섹션(app/handover/plan.py)
    group: str = ""             # 화면에서 묶는 이름(업무 파악 · 챙길 일 · 예산·계약 · 사람·협업 · 자료·시스템 · 경험·기타)
    desc: str = ""              # 이 섹션이 무엇인지 한 줄(화면 · 섹션 구성 창)
    signals: list[str] = Field(default_factory=list)  # 업무별 섹션: 문서에 이 말이 있으면 추천
    after: str = ""             # 업무별 섹션: 이 섹션 뒤에 넣는다


class HandoverSection(BaseModel):
    title: str = "사무 인계·인수서"
    evidence_chars: int = 12000   # 상용 API 로 섹션마다 보낼 근거 글자 수 상한(이 PC 모델은 max_context 에 맞춰 줄인다)
    evidence_count: int = 14      # 섹션마다 고를 근거 청크 수 상한
    factsheet: str = "auto"       # 사실표(경량 모델 1차 정리): auto(상용 API 만) | on | off (app/handover/factsheet.py)
    sheet_scope: str = "section"  # 작성 AI 에 줄 사실표: section(그 섹션 묶음) | whole(전체를 시스템 지시에 — 비교 측정용)
    facts_chars: int = 30000      # 경량 모델이 섹션마다 읽을 근거 글자 수(값이 싸므로 더 넓게 읽는다)
    facts_count: int = 40         # 경량 모델이 섹션마다 읽을 근거 청크 수
    sections: list[HandoverSectionCfg] = Field(default_factory=list)
    optional_sections: list[HandoverSectionCfg] = Field(default_factory=list)  # 자료에 따라 더하는 업무별 섹션
    questions: list[str] = Field(default_factory=list)  # 전임자 질문함에 늘 넣는 노하우 질문(자료에 잘 남지 않는 것)


class ConnectorCfg(BaseModel):
    """문서시스템 연계(app/connectors.py)."""
    label: str = ""
    provider: str = "mock"      # mock(모의 시스템) | http(REST API)
    base_url: str = ""
    api_key_env: str = ""

    @property
    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""


class Settings(BaseModel):
    app: AppSection
    database: DatabaseSection
    embedding: EmbeddingSection
    llm: LLMSection
    search: SearchSection
    pii: PIISection
    ingest: IngestSection
    handover: HandoverSection = Field(default_factory=HandoverSection)
    connectors: dict[str, ConnectorCfg] = Field(default_factory=dict)

    @property
    def data_path(self) -> Path:
        p = Path(self.app.data_dir)
        return p if p.is_absolute() else (ROOT_DIR / p).resolve()

    @property
    def models_path(self) -> Path:
        if not self.app.models_dir:
            return self.data_path / "models"
        p = Path(self.app.models_dir)
        return p if p.is_absolute() else (ROOT_DIR / p).resolve()

    @property
    def embed_profile(self) -> EmbeddingProfile:
        key = self.embedding.active
        if key not in self.embedding.profiles:
            raise ValueError(f"config.yaml 에 없는 임베딩 프로필입니다: {key}")
        return self.embedding.profiles[key]


def _substitute_env(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_PATTERN.sub(lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), value)
    if isinstance(value, dict):
        return {k: _substitute_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env(v) for v in value]
    return value


def load_dotenv(path: Path) -> None:
    """간단한 .env 읽기(이미 있는 환경변수는 덮어쓰지 않는다)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def load_settings(config_path: str | os.PathLike | None = None) -> Settings:
    load_dotenv(ROOT_DIR / ".env")
    from . import keybox

    keybox.apply()  # 제공 키: .env 의 코드로 열어 비어 있는 키 자리만 채운다(내 키가 있으면 내 키)
    path = Path(config_path or os.environ.get("CONFIG_PATH") or ROOT_DIR / "config.yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Settings.model_validate(_substitute_env(raw))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
