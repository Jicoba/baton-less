"""설정: llm-server/.env(없으면 환경변수)와 catalog.yaml. 화면에서 고른 기본 모델은 data/state.json 에 둔다.
LLM_SERVER_HOME 을 정하면 .env · data/ 는 그 폴더에 둔다(Baton-less.exe 가 묶음 안의 서버를 켤 때 — 묶음 안은 읽기만)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # catalog.yaml · web/
HOME = Path(os.environ.get("LLM_SERVER_HOME") or ROOT)  # .env · data/


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    return default if not v else v in ("1", "true", "yes", "on")


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 8100
    api_keys: list[str] = field(default_factory=list)
    engine: str = "ollama"                       # ollama | openai
    ollama_url: str = "http://127.0.0.1:11434"
    engine_url: str = ""                         # engine=openai 일 때(예: http://127.0.0.1:8080/v1 — llama-server)
    engine_api_key: str = ""
    default_model: str = ""
    max_concurrent: int = 1                      # GPU 하나면 1(동시에 돌리면 둘 다 느려진다)
    max_queue: int = 8                           # 기다리는 요청이 이보다 많으면 429
    allow_partial: bool = True                   # 일부 CPU 로 도는 모델도 허용
    allow_oversize: bool = False                 # 메모리 부족 판정 모델도 허용(권하지 않음)
    max_ctx: int = 32768                         # 카탈로그 문맥 길이 상한
    timeout_sec: float = 600.0
    data_dir: Path = HOME / "data"
    catalog_path: Path = ROOT / "catalog.yaml"

    @property
    def state_path(self) -> Path:
        return self.data_dir / "state.json"


def load_settings() -> Settings:
    _load_dotenv(HOME / ".env")
    env = os.environ.get
    keys = [k.strip() for k in env("LLM_SERVER_API_KEYS", "").split(",") if k.strip()]
    return Settings(
        host=env("LLM_SERVER_HOST", "127.0.0.1"), port=int(env("LLM_SERVER_PORT", "8100")), api_keys=keys,
        engine=env("LLM_ENGINE", "ollama"), ollama_url=env("OLLAMA_URL", "http://127.0.0.1:11434"),
        engine_url=env("ENGINE_URL", ""), engine_api_key=env("ENGINE_API_KEY", ""), default_model=env("DEFAULT_MODEL", ""),
        max_concurrent=max(1, int(env("MAX_CONCURRENT", "1"))), max_queue=max(0, int(env("MAX_QUEUE", "8"))),
        allow_partial=_bool("ALLOW_PARTIAL", True), allow_oversize=_bool("ALLOW_OVERSIZE", False),
        max_ctx=int(env("MAX_CTX", "32768")), timeout_sec=float(env("TIMEOUT_SEC", "600")),
        data_dir=Path(env("LLM_SERVER_DATA", str(HOME / "data"))), catalog_path=Path(env("CATALOG_PATH", str(ROOT / "catalog.yaml"))),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def read_state() -> dict:
    p = get_settings().state_path
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def write_state(**values) -> dict:
    s = get_settings()
    state = read_state() | values
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state
