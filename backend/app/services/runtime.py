"""실행 중 설정: 활성 LLM·임베딩 프로필(설정 화면에서 바꾼 값이 config.yaml 보다 우선)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..config import get_settings
from ..embed.providers import Embedder, build_embedder
from ..models import AppSetting


def get_setting(db: Session, key: str, default=None):
    row = db.get(AppSetting, key)
    return row.value.get("v", default) if row else default


def set_setting(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value={"v": value}))
    else:
        row.value = {"v": value}
    db.commit()


def active_llm_key(db: Session) -> str:
    s = get_settings()
    key = get_setting(db, "llm.active") or s.llm.active
    return key if key in s.llm.profiles else "rules"


def llm_chain(db: Session, override: str | None = None) -> list[str]:
    """호출 순서: 지정 프로필(또는 활성 프로필) → fallback 목록. 중복 제거."""
    s = get_settings()
    first = override if override in s.llm.profiles else active_llm_key(db)
    chain = [first] + [k for k in s.llm.fallback if k in s.llm.profiles]
    return list(dict.fromkeys(chain))


def active_embed_key(db: Session) -> str:
    s = get_settings()
    key = get_setting(db, "embedding.active") or s.embedding.active
    return key if key in s.embedding.profiles else "none"


def get_embedder(db: Session) -> Embedder:
    s = get_settings()
    key = active_embed_key(db)
    return build_embedder(key, s.embedding.profiles[key], s.embedding.batch_size)
