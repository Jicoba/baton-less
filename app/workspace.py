"""웹 체험판의 브라우저별 작업공간 — 공개 서버에서 여러 사람(심사위원)이 올린 자료가 서로 보이지 않게 한다.

접근 코드(APP_ACCESS_CODE)를 정한 공개 서버에서만 켜진다(isolate_projects: auto). 브라우저마다 무작위 토큰을 쿠키로 주고,
프로젝트를 만든 작업공간(토큰의 해시)만 그 프로젝트를 본다. 데모는 작업공간마다 사본을 만든다(서로의 검토·승인이 섞이지 않게).
보관 기간(project_ttl_days)이 지난 프로젝트는 지운다. 내 PC 에서 혼자 쓸 때(접근 코드 없음)는 지금과 똑같이 동작한다.
"""
from __future__ import annotations

import contextvars
import datetime as dt
import hashlib
import logging
import secrets

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import Project
from .settings import get_settings

log = logging.getLogger(__name__)
COOKIE = "baton_ws"
_current: contextvars.ContextVar[str] = contextvars.ContextVar("workspace", default="")


def enabled() -> bool:
    app = get_settings().app
    return app.isolate_projects == "true" or (app.isolate_projects == "auto" and bool(app.access_code))


def new_token() -> str:
    return secrets.token_urlsafe(24)


def owner_of(token: str) -> str:
    return hashlib.sha256(f"workspace:{token}".encode()).hexdigest()[:32] if token else ""


def use(token: str) -> None:
    """이번 요청의 작업공간(미들웨어가 정한다)."""
    _current.set(owner_of(token))


def current() -> str:
    return _current.get()


def visible(project: Project) -> bool:
    return not enabled() or project.owner == current()


def remove_expired(db: Session) -> int:
    """보관 기간이 지난 작업공간 프로젝트를 지운다(공용 데모·내 PC 프로젝트는 owner 가 비어 있어 그대로)."""
    days = get_settings().app.project_ttl_days
    if not enabled() or days <= 0:
        return 0
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    ids = list(db.scalars(select(Project.id).where(Project.owner != "", Project.created_at < cutoff)))
    if ids:
        db.execute(delete(Project).where(Project.id.in_(ids)))
        db.commit()
        log.info("보관 기간(%d일)이 지난 프로젝트 %d개를 지웠습니다.", days, len(ids))
    return len(ids)
