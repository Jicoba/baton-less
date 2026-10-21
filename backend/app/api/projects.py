"""프로젝트·자료 투입·문서·출처 원문·검색·작업 API."""
from __future__ import annotations

import datetime as dt
import os
import shutil
import stat
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..analyze.classify import KIND_LABELS
from ..config import get_settings
from ..connectors.base import ConnectorError, get_connector, list_connectors
from ..db import get_db
from ..index.search import hybrid_search
from ..models import Chunk, Document, Fact, Handover, Job, PIIFinding, Project, Segment
from ..pii.detector import TYPE_LABELS
from ..services.ingest import process_project, register_files
from ..services.jobs import JobBusy, active_job, start_job
from ..services.runtime import get_embedder
from ..services.storage import IncomingFile, OriginalStore, expand_zip, safe_rel_path
from .common import actor, document_out, get_project_or_404, project_out

router = APIRouter(prefix="/api")


class ProjectIn(BaseModel):
    name: str
    org: str = ""
    dept: str = ""
    task_name: str = ""
    predecessor: str = ""
    successor: str = ""
    handover_date: dt.date | None = None
    description: str = ""


def _stats(db: Session, pid: int) -> dict:
    rows = db.execute(select(Document.extract_status, func.count()).where(Document.project_id == pid).group_by(Document.extract_status)).all()
    by = dict(rows)
    h = db.scalar(select(Handover).where(Handover.project_id == pid))
    return {
        "documents": sum(by.values()), "done": by.get("done", 0), "failed": by.get("failed", 0),
        "skipped": by.get("skipped", 0), "pending": by.get("pending", 0),
        "pii": db.scalar(select(func.count(PIIFinding.id)).where(PIIFinding.project_id == pid)) or 0,
        "handover_status": h.status if h else None, "handover_version": h.version_no if h else None,
        "published_version": h.published_version if h else None,
    }


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    projects = db.scalars(select(Project).order_by(Project.is_demo.desc(), Project.id.desc())).all()
    return [project_out(p, _stats(db, p.id)) for p in projects]


@router.post("/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    p = Project(**body.model_dump())
    db.add(p)
    db.commit()
    return project_out(p, _stats(db, p.id))


@router.get("/projects/{pid}")
def get_project(pid: int, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    job = active_job(db, pid)
    return project_out(p, _stats(db, pid)) | {"active_job": _job_out(job) if job else None}


@router.patch("/projects/{pid}")
def update_project(pid: int, body: ProjectIn, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return project_out(p, _stats(db, pid))


def _rmtree(path: Path) -> None:
    def onerror(func, p, _):  # 읽기 전용 보관 사본도 지울 수 있게
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if path.exists():
        shutil.rmtree(path, onerror=onerror)


@router.delete("/projects/{pid}")
def delete_project(pid: int, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    db.delete(p)
    db.commit()
    _rmtree(get_settings().storage_path / "originals" / str(pid))
    return {"ok": True}


# ───────────────────────── 자료 투입 ─────────────────────────

def _start_processing(db: Session, pid: int, summary: dict) -> dict:
    settings = get_settings()
    job = start_job(db, pid, "ingest", lambda s, prog: process_project(s, settings, pid, prog) | {"registered": summary},
                    "자료 처리 대기 중")
    return {"job": _job_out(job), "registered": summary}


@router.post("/projects/{pid}/upload")
async def upload(pid: int, files: list[UploadFile] = File(...), paths: list[str] = Form(default=[]),
                 db: Session = Depends(get_db)):
    """폴더 선택(webkitdirectory)·다중 파일·ZIP 업로드. paths 는 폴더 기준 상대 경로(파일 순서와 같음)."""
    get_project_or_404(db, pid)
    settings = get_settings()
    if active_job(db, pid):
        raise HTTPException(409, "이미 진행 중인 작업이 있습니다.")
    store = OriginalStore(settings, pid)
    incoming: list[IncomingFile] = []
    too_big: list[str] = []
    total = 0
    for i, uf in enumerate(files):
        rel = safe_rel_path(paths[i] if i < len(paths) and paths[i] else uf.filename or f"file{i}")
        data = await uf.read()
        total += len(data)
        if total > settings.app.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"한 번에 올릴 수 있는 용량({settings.app.max_upload_mb}MB)을 넘었습니다.")
        if rel.lower().endswith(".zip"):
            prefix = rel[:-4]
            for name, content, mtime in expand_zip(data, prefix):
                if len(content) > settings.app.max_file_mb * 1024 * 1024:
                    too_big.append(name)
                    continue
                incoming.append(store.put_bytes(name, content, mtime))
            continue
        if len(data) > settings.app.max_file_mb * 1024 * 1024:
            too_big.append(rel)
            continue
        incoming.append(store.put_bytes(rel, data))
    summary = register_files(db, settings, pid, incoming, "upload")
    summary["too_big"] = too_big
    try:
        return _start_processing(db, pid, summary)
    except JobBusy as e:
        raise HTTPException(409, str(e))


class ImportIn(BaseModel):
    connector: str = "folder"
    path: str = ""
    params: dict = {}


@router.get("/connectors")
def connectors():
    return list_connectors()


@router.get("/connectors/{name}/browse")
def browse(name: str, path: str = ""):
    try:
        return get_connector(name).browse(path)
    except ConnectorError as e:
        raise HTTPException(400, str(e))


@router.post("/projects/{pid}/import")
def import_from_connector(pid: int, body: ImportIn, db: Session = Depends(get_db)):
    """서버 폴더(읽기 전용) 또는 문서시스템 API(모의)에서 자료를 가져온다."""
    get_project_or_404(db, pid)
    settings = get_settings()
    try:
        conn = get_connector(body.connector)
        incoming = conn.fetch(body.path, body.params, OriginalStore(settings, pid))
    except ConnectorError as e:
        raise HTTPException(400, str(e))
    summary = register_files(db, settings, pid, incoming, conn.source_name)
    try:
        return _start_processing(db, pid, summary)
    except JobBusy as e:
        raise HTTPException(409, str(e))


@router.post("/projects/{pid}/reprocess")
def reprocess(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    settings = get_settings()
    try:
        job = start_job(db, pid, "ingest", lambda s, prog: process_project(s, settings, pid, prog, reprocess_all=True), "재처리 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": _job_out(job)}


# ───────────────────────── 문서·원문 ─────────────────────────

@router.get("/projects/{pid}/documents")
def list_documents(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    docs = db.scalars(select(Document).where(Document.project_id == pid).order_by(Document.rel_path)).all()
    kinds: dict[str, int] = {}
    for d in docs:
        if d.extract_status == "done":
            kinds[d.doc_kind] = kinds.get(d.doc_kind, 0) + 1
    return {"documents": [document_out(d) for d in docs],
            "kinds": [{"kind": k, "label": KIND_LABELS.get(k, k), "count": v} for k, v in kinds.items()]}


@router.get("/documents/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "문서를 찾을 수 없습니다.")
    segs = db.scalars(select(Segment).where(Segment.document_id == doc_id).order_by(Segment.ord).limit(3000)).all()
    findings = db.scalars(select(PIIFinding).where(PIIFinding.document_id == doc_id)).all()
    by_seg: dict[int, list] = {}
    counts: dict[str, int] = {}
    for f in findings:
        by_seg.setdefault(f.segment_id, []).append({"type": f.pii_type, "label": TYPE_LABELS.get(f.pii_type, f.pii_type),
                                                     "start": f.start, "end": f.end, "masked": f.value_masked})
        counts[f.pii_type] = counts.get(f.pii_type, 0) + 1
    return {
        "document": document_out(d) | {"meta": d.meta},
        "segments": [{"id": s.id, "ord": s.ord, "kind": s.kind, "text": s.text, "text_masked": s.text_masked,
                      "label": s.label, "pii": by_seg.get(s.id, [])} for s in segs],
        "pii_summary": [{"type": k, "label": TYPE_LABELS.get(k, k), "count": v} for k, v in sorted(counts.items(), key=lambda x: -x[1])],
    }


class DocPatch(BaseModel):
    doc_kind: str


@router.patch("/documents/{doc_id}")
def patch_document(doc_id: int, body: DocPatch, db: Session = Depends(get_db), who: str = Depends(actor)):
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "문서를 찾을 수 없습니다.")
    if body.doc_kind not in KIND_LABELS:
        raise HTTPException(400, "알 수 없는 분류입니다.")
    d.doc_kind, d.kind_manual = body.doc_kind, True
    d.kind_reason = f"{who}이(가) 직접 지정"
    db.commit()
    return document_out(d)


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "문서를 찾을 수 없습니다.")
    db.delete(d)
    db.commit()
    return {"ok": True}


@router.get("/documents/{doc_id}/original")
def download_original(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if d is None or not d.storage_path or not Path(d.storage_path).exists():
        raise HTTPException(404, "원본 사본이 없습니다.")
    return FileResponse(d.storage_path, filename=d.filename)


@router.get("/chunks/{chunk_id}")
def get_chunk(chunk_id: int, context: int = 3, db: Session = Depends(get_db)):
    """출처 확인: 청크와 앞뒤 문맥 Segment 를 돌려준다(화면에서 인용문을 강조)."""
    c = db.get(Chunk, chunk_id)
    if c is None:
        raise HTTPException(404, "출처 청크를 찾을 수 없습니다(문서가 다시 처리되었을 수 있습니다).")
    d = db.get(Document, c.document_id)
    segs = db.scalars(select(Segment).where(Segment.document_id == d.id, Segment.ord >= c.seg_start - context,
                                            Segment.ord <= c.seg_end + context).order_by(Segment.ord)).all()
    return {
        "chunk": {"id": c.id, "label": c.label, "text": c.text, "heading": c.heading, "seg_start": c.seg_start, "seg_end": c.seg_end},
        "document": document_out(d),
        "segments": [{"id": s.id, "ord": s.ord, "kind": s.kind, "text": s.text, "text_masked": s.text_masked, "label": s.label,
                      "in_chunk": c.seg_start <= s.ord <= c.seg_end} for s in segs],
    }


@router.get("/projects/{pid}/search")
def search(pid: int, q: str, limit: int = 15, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    hits = hybrid_search(db, pid, q, get_embedder(db), limit=limit)
    return [{"chunk_id": h.chunk_id, "document_id": h.document_id, "filename": h.filename, "rel_path": h.rel_path,
             "label": h.label, "text": h.text[:600], "doc_kind": h.doc_kind, "kind_label": KIND_LABELS.get(h.doc_kind, ""),
             "score": round(h.score, 4), "via": h.via} for h in hits]


@router.get("/projects/{pid}/facts")
def facts(pid: int, kind: str | None = None, db: Session = Depends(get_db)):
    stmt = select(Fact, Document.filename).join(Document, Document.id == Fact.document_id).where(Fact.project_id == pid)
    if kind:
        stmt = stmt.where(Fact.kind == kind)
    return [{"id": f.id, "kind": f.kind, "data": f.data, "quote": f.quote, "label": f"{fn} · {f.label}",
             "chunk_id": f.chunk_id, "document_id": f.document_id} for f, fn in db.execute(stmt.order_by(Fact.id)).all()]


# ───────────────────────── 작업 ─────────────────────────

def _job_out(j: Job) -> dict:
    return {"id": j.id, "project_id": j.project_id, "type": j.type, "status": j.status, "progress": j.progress,
            "message": j.message, "result": j.result, "created_at": j.created_at.isoformat() if j.created_at else None}


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    db.refresh(j)
    return _job_out(j)
