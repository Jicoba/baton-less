"""설정 로더: config.yaml + 환경변수(.env)를 읽어 앱 전체 설정을 만든다."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

ROOT_DIR = Path(__file__).resolve().parents[2]  # 저장소 루트 (backend/의 상위)
_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


class AppSection(BaseModel):
    name: str = "Baton-less"
    storage_dir: str = "./storage"
    output_dir: str = "./outputs"
    max_upload_mb: int = 300
    max_file_mb: int = 50
    access_code: str = ""
    ai_calls_per_hour: int = 120
    load_demo_on_startup: bool = True
    folder_connector_root: str = "./demo/mock_data"


class DatabaseSection(BaseModel):
    url: str


class LLMProfile(BaseModel):
    label: str = ""
    provider: str  # anthropic | openai_compat | none
    model: str = ""
    base_url: str = ""
    api_key_env: str = ""
    external: bool = False
    effort: str = "medium"
    server_fallback: bool = True
    json_mode: str = "json_object"  # json_object | json_schema | none
    num_ctx: int | None = None
    max_tokens: int = 16000

    @property
    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""


class LLMSection(BaseModel):
    active: str = "rules"
    fallback: list[str] = Field(default_factory=lambda: ["rules"])
    timeout_sec: int = 300
    profiles: dict[str, LLMProfile]


class EmbeddingProfile(BaseModel):
    label: str = ""
    provider: str  # openai_compat | local | none
    model: str = ""
    base_url: str = ""
    api_key_env: str = ""
    dim: int = 0
    query_prefix: str = ""
    passage_prefix: str = ""

    @property
    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""


class EmbeddingSection(BaseModel):
    active: str = "none"
    batch_size: int = 32
    profiles: dict[str, EmbeddingProfile]


class PIISection(BaseModel):
    external_llm: str = "pseudonymize"
    local_llm: str = "none"
    restorable_types: list[str] = Field(default_factory=lambda: ["PERSON", "PHONE", "MOBILE", "EMAIL"])
    enabled_types: list[str] = Field(default_factory=list)


class IngestSection(BaseModel):
    extensions: list[str]
    exclude_dirs: list[str] = Field(default_factory=list)
    exclude_files: list[str] = Field(default_factory=list)
    max_chars_per_file: int = 300_000


class IndexSection(BaseModel):
    chunk_chars: int = 700
    evidence_per_section: int = 12
    max_evidence_chars: int = 14_000


class SectionTemplate(BaseModel):
    key: str
    title: str
    guide: str = ""
    queries: list[str] = Field(default_factory=list)


class HandoverSection(BaseModel):
    sections: list[SectionTemplate]


class Settings(BaseModel):
    app: AppSection
    database: DatabaseSection
    llm: LLMSection
    embedding: EmbeddingSection
    pii: PIISection
    ingest: IngestSection
    index: IndexSection
    handover: HandoverSection

    def resolve_path(self, value: str) -> Path:
        """설정의 상대 경로는 저장소 루트 기준으로 해석한다."""
        p = Path(value)
        return p if p.is_absolute() else (ROOT_DIR / p).resolve()

    @property
    def storage_path(self) -> Path:
        return self.resolve_path(self.app.storage_dir)

    @property
    def output_path(self) -> Path:
        return self.resolve_path(self.app.output_dir)


def _substitute_env(value: Any) -> Any:
    if isinstance(value, str):
        def repl(m: re.Match) -> str:
            return os.environ.get(m.group(1), m.group(2) if m.group(2) is not None else "")
        replaced = _ENV_PATTERN.sub(repl, value)
        # "true"/"false"/숫자 문자열은 pydantic 이 알아서 변환한다.
        return replaced
    if isinstance(value, dict):
        return {k: _substitute_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env(v) for v in value]
    return value


def load_dotenv(path: Path) -> None:
    """간단한 .env 로더 (이미 설정된 환경변수는 덮어쓰지 않는다)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


def load_settings(config_path: str | os.PathLike | None = None) -> Settings:
    load_dotenv(ROOT_DIR / ".env")
    path = Path(config_path or os.environ.get("CONFIG_PATH") or ROOT_DIR / "config.yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Settings.model_validate(_substitute_env(raw))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
