"""API 공통: 사용자 표시 이름, 직렬화 도우미."""
from __future__ import annotations

from urllib.parse import unquote

from fastapi import Header, HTTPException
from sqlalchemy.orm import Session

from ..analyze.classify import KIND_LABELS
from ..extract.registry import FORMAT_LABELS
from ..models import Document, Project


def actor(x_user_name: str | None = Header(default=None), x_user_role: str | None = Header(default=None)) -> str:
    """화면에서 고른 역할·이름(인증 시스템 연계 전 단계). 헤더 값은 URL 인코딩되어 온다."""
    name = unquote(x_user_name or "").strip()[:50]
    role = {"predecessor": "전임자", "successor": "후임자", "admin": "관리자"}.get(x_user_role or "", "")
    return f"{name}({role})" if name and role else name or role or "사용자"


def get_project_or_404(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    return p


def project_out(p: Project, stats: dict | None = None) -> dict:
    return {
        "id": p.id, "name": p.name, "org": p.org, "dept": p.dept, "task_name": p.task_name,
        "predecessor": p.predecessor, "successor": p.successor,
        "handover_date": p.handover_date.isoformat() if p.handover_date else None,
        "description": p.description, "is_demo": p.is_demo,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        **({"stats": stats} if stats is not None else {}),
    }


def document_out(d: Document) -> dict:
    return {
        "id": d.id, "rel_path": d.rel_path, "filename": d.filename, "ext": d.ext,
        "format_label": FORMAT_LABELS.get(d.ext, d.ext.upper()), "size": d.size,
        "doc_kind": d.doc_kind, "kind_label": KIND_LABELS.get(d.doc_kind, d.doc_kind), "kind_reason": d.kind_reason,
        "kind_manual": d.kind_manual, "title": d.title, "doc_date": d.doc_date.isoformat() if d.doc_date else None,
        "extract_status": d.extract_status, "extract_error": d.extract_error, "warnings": d.warnings or [],
        "segment_count": d.segment_count, "char_count": d.char_count, "pii_count": d.pii_count, "source": d.source,
        "mtime": d.mtime.isoformat() if d.mtime else None,
    }
