"""설정 읽기: config.yaml + .env(환경변수)."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parents[1]  # 저장소 루트
_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


class AppSection(BaseModel):
    name: str = "Baton-less"
    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: str = "./data"
    access_code: str = ""
    load_demo: bool = True
    offline: bool = False  # 외부 통신 차단(모델 내려받기·외부 API 사용 안 함, 폐쇄망용)
    max_upload_mb: int = 300
    max_file_mb: int = 50


class DatabaseSection(BaseModel):
    url: str = ""


class EmbeddingInfo(BaseModel):
    """관리자 화면 [임베딩 모델]에서 사용자가 모델을 고를 때 보여 주는 안내(계산에는 쓰지 않는다)."""
    summary: str = ""
    korean: bool = False      # 한국어 특화 모델
    min_ram_gb: int = 8       # 권장 PC 메모리(GB): 8 | 16 | 32
    ram_mb: int = 0           # 모델을 불러 계산할 때 더 쓰는 메모리(개발 PC 실측 기반 추정)
    download_mb: int = 0      # 처음 쓸 때 내려받는 크기
    quality: int = 0          # 검색 품질(상대 1~5)
    speed: int = 0            # 계산 속도(상대 1~5)
    license: str = ""
    url: str = ""
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    bench: dict[str, Any] = Field(default_factory=dict)  # 개발 PC 실측(scripts/bench_embeddings.py)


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


class SearchSection(BaseModel):
    chunk_chars: int = 400
    default_mode: str = "hybrid"
    top_k: int = 20


class PIISection(BaseModel):
    enabled_types: list[str] = Field(default_factory=list)
    default_policy: dict[str, str] = Field(default_factory=dict)


class IngestSection(BaseModel):
    extensions: list[str]
    exclude_dirs: list[str] = Field(default_factory=list)
    exclude_files: list[str] = Field(default_factory=list)
    max_chars_per_file: int = 300_000


class Settings(BaseModel):
    app: AppSection
    database: DatabaseSection
    embedding: EmbeddingSection
    search: SearchSection
    pii: PIISection
    ingest: IngestSection

    @property
    def data_path(self) -> Path:
        p = Path(self.app.data_dir)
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
    path = Path(config_path or os.environ.get("CONFIG_PATH") or ROOT_DIR / "config.yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Settings.model_validate(_substitute_env(raw))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
