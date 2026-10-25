"""화면에서 바꾼 설정과 이 PC 에서 잰 값을 DB(app_settings)에 보관한다.

config.yaml·.env 는 기본값이고, 여기 값이 있으면 그것을 쓴다(예: 관리자 화면에서 고른 임베딩 모델).
값은 JSON 으로 저장한다.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from .models import AppSetting

log = logging.getLogger(__name__)
_enabled = {"on": True}


def disable() -> None:
    """DB 없이 쓰는 스크립트(모델 측정 등)에서 저장·읽기를 끈다."""
    _enabled["on"] = False


def enabled() -> bool:
    return _enabled["on"]


def get_value(key: str, default: Any = None) -> Any:
    from .db import SessionLocal

    if not _enabled["on"]:
        return default
    db = SessionLocal()
    try:
        row = db.get(AppSetting, key)
        return default if row is None else row.value.get("v", default)
    finally:
        db.close()


def set_value(key: str, value: Any) -> None:
    """value 가 None 이면 지운다(기본값으로 되돌림)."""
    from .db import SessionLocal

    db = SessionLocal()
    try:
        row = db.get(AppSetting, key)
        if value is None:
            if row is not None:
                db.delete(row)
        elif row is None:
            db.add(AppSetting(key=key, value={"v": value}))
        else:
            row.value = {"v": value}
        db.commit()
    finally:
        db.close()


def values_with_prefix(prefix: str) -> dict[str, Any]:
    from .db import SessionLocal

    db = SessionLocal()
    try:
        rows = db.scalars(select(AppSetting).where(AppSetting.key.startswith(prefix, autoescape=True))).all()
        return {r.key[len(prefix):]: r.value.get("v") for r in rows}
    finally:
        db.close()


def safe_set(key: str, value: Any) -> None:
    """측정값처럼 저장에 실패해도 기능에 영향이 없는 값을 남긴다(DB 를 쓸 수 없는 스크립트 등)."""
    if not _enabled["on"]:
        return
    try:
        set_value(key, value)
    except Exception as e:  # noqa: BLE001 — 기록 실패는 무시
        log.debug("설정 저장 실패(%s): %s", key, e)
