"""API 공통 도우미."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from .. import workspace
from ..extract import FORMAT_LABELS
from ..models import Document, Project


def get_project_or_404(db: Session, pid: int) -> Project:
    """프로젝트를 찾는다. 웹 체험판(작업공간 격리)에서는 다른 브라우저의 프로젝트도 '없음'으로 본다."""
    p = db.get(Project, pid)
    if p is None or not workspace.visible(p):
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    return p


def get_document_or_404(db: Session, did: int) -> Document:
    d = db.get(Document, did)
    if d is None or not workspace.visible(db.get(Project, d.project_id)):
        raise HTTPException(404, "문서를 찾을 수 없습니다.")
    return d


def document_out(d: Document) -> dict:
    return {
        "id": d.id, "project_id": d.project_id, "rel_path": d.rel_path, "filename": d.filename, "ext": d.ext,
        "format": FORMAT_LABELS.get(d.ext, d.ext.upper()), "size": d.size, "status": d.status, "error": d.error,
        "warnings": d.warnings or [], "meta": d.meta or {}, "title": d.title, "segment_count": d.segment_count,
        "char_count": d.char_count, "pii_count": d.pii_count, "created_at": d.created_at, "processed_at": d.processed_at,
    }


def download(data: bytes, filename: str, media_type: str = "application/octet-stream") -> Response:
    """한글 파일 이름이 깨지지 않게 내려받기 응답을 만든다."""
    ascii_name = filename.encode("ascii", "ignore").decode() or "download"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    return Response(content=data, media_type=media_type, headers={"Content-Disposition": disposition})
