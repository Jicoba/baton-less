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
    max_upload_mb: int = 300
    max_file_mb: int = 50


class DatabaseSection(BaseModel):
    url: str = ""


class EmbeddingProfile(BaseModel):
    label: str = ""
    provider: str  # onnx | openai_compat | none
    # onnx
    repo: str = ""
    file: str = ""
    pooling: str = "mean"  # mean | cls
    max_tokens: int = 512
    # openai_compat
    base_url: str = ""
    model: str = ""
    api_key_env: str = ""
    # 공통
    dim: int = 0
    external: bool = False  # 외부 서비스로 보내면 개인정보를 가린 글을 보낸다
    query_prefix: str = ""
    passage_prefix: str = ""

    @property
    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""


class EmbeddingSection(BaseModel):
    active: str = "e5-small"
    batch_size: int = 16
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
