"""후임자 업무매뉴얼 버전: 만들 때마다 버전으로 남겨 모델·상황별 결과를 나중에 보고 비교하고 파일로 받는다."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import llm
from ..models import ManualVersion
from . import store, versions

CONTENT_KEYS = ("summary", "first_week", "monthly", "faq")


def save(db: Session, project_id: int, manual: dict, usage: dict | None = None) -> ManualVersion:
    """새 버전으로 저장한다(이전 버전은 그대로 남는다)."""
    last = db.scalar(select(func.max(ManualVersion.version_no)).where(ManualVersion.project_id == project_id)) or 0
    row = ManualVersion(project_id=project_id, version_no=last + 1, level=manual.get("level", "new"), who=manual.get("who", "")[:400],
                        mode=manual.get("mode", "rules"), model=manual.get("model", ""), basis=manual.get("basis", ""),
                        notice=manual.get("notice", ""), content={k: manual.get(k) or ([] if k != "summary" else "") for k in CONTENT_KEYS},
                        usage=usage or {})
    db.add(row)
    db.commit()
    return row


def _model_label(row: ManualVersion) -> str:
    return llm.model_label(row.model) if row.model else "규칙"


def out(row: ManualVersion) -> dict:
    return {"version_no": row.version_no, "level": row.level, "who": row.who, "mode": row.mode, "model": row.model,
            "model_label": _model_label(row), "basis": row.basis, "notice": row.notice, "usage": row.usage or {},
            "created_at": row.created_at.isoformat() if row.created_at else "", **row.content}  # 작업 결과(JSON)에 그대로 담긴다


def as_sections(row: ManualVersion) -> dict:
    return versions.manual_sections({"model": row.model, **row.content})


def version_row(row: ManualVersion) -> dict:
    """버전 목록·비교 머리글에 쓰는 요약(인수인계서 버전과 같은 모양)."""
    content = as_sections(row)
    models = versions.models_of(content)
    return {"version_no": row.version_no, "action_label": "매뉴얼 생성", "comment": row.who, "author": "", "created_at": row.created_at,
            "basis": row.basis, "level": row.level, "models": models, "main_model": versions.main_model(models), "stats": store.stats(content),
            "chars": versions.char_count(content), "usage": row.usage or {}}


def all_rows(db: Session, project_id: int) -> list[ManualVersion]:
    return list(db.scalars(select(ManualVersion).where(ManualVersion.project_id == project_id).order_by(ManualVersion.version_no.desc())))


def get(db: Session, project_id: int, version_no: int) -> ManualVersion | None:
    """version_no 가 0 이면 가장 최근 버전."""
    q = select(ManualVersion).where(ManualVersion.project_id == project_id)
    if version_no:
        return db.scalar(q.where(ManualVersion.version_no == version_no))
    return db.scalar(q.order_by(ManualVersion.version_no.desc()).limit(1))
