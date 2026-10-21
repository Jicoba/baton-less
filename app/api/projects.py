"""프로젝트 · 자료 투입(폴더 업로드) · 문서 · 원문 보기 API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..ingest import Registered, expand_zip, process_project, register_file
from ..jobs import JobBusy, active_job, job_out, start_job
from ..models import Chunk, Document, DocumentFile, Job, PIIFinding, Project, Segment
from ..pii import TYPE_LABELS
from ..pii.service import Context, detect_project, segment_matches
from ..settings import get_settings
from .common import document_out, download, get_document_or_404, get_project_or_404

router = APIRouter()


class ProjectIn(BaseModel):
    name: str
    description: str = ""


def _stats(db: Session, pid: int) -> dict:
    by = dict(db.execute(select(Document.status, func.count()).where(Document.project_id == pid)
                         .group_by(Document.status)).all())
    chunks = db.scalar(select(func.count(Chunk.id)).where(Chunk.project_id == pid)) or 0
    vectors = db.scalar(select(func.count(Chunk.id)).where(Chunk.project_id == pid, Chunk.embedding.is_not(None))) or 0
    return {
        "documents": sum(by.values()), "done": by.get("done", 0), "failed": by.get("failed", 0),
        "skipped": by.get("skipped", 0), "pending": by.get("pending", 0), "chunks": chunks, "vectors": vectors,
        "pii": db.scalar(select(func.count(PIIFinding.id)).where(PIIFinding.project_id == pid)) or 0,
    }


def _project_out(db: Session, p: Project) -> dict:
    return {"id": p.id, "name": p.name, "description": p.description, "is_demo": p.is_demo,
            "created_at": p.created_at, "stats": _stats(db, p.id), "job": job_out(active_job(db, p.id))}


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    projects = db.scalars(select(Project).order_by(Project.is_demo.desc(), Project.id.desc())).all()
    return [_project_out(db, p) for p in projects]


@router.post("/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    if not body.name.strip():
        raise HTTPException(400, "프로젝트 이름을 입력하세요.")
    p = Project(name=body.name.strip()[:200], description=body.description.strip())
    db.add(p)
    db.commit()
    return _project_out(db, p)


@router.get("/projects/{pid}")
def get_project(pid: int, db: Session = Depends(get_db)):
    return _project_out(db, get_project_or_404(db, pid))


@router.patch("/projects/{pid}")
def update_project(pid: int, body: ProjectIn, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    p.name, p.description = body.name.strip()[:200] or p.name, body.description.strip()
    db.commit()
    return _project_out(db, p)


@router.delete("/projects/{pid}")
def delete_project(pid: int, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    if active_job(db, pid):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 삭제하세요.")
    db.delete(p)
    db.commit()
    return {"ok": True}


# ───────────────────────── 자료 투입 ─────────────────────────

@router.post("/projects/{pid}/files")
async def upload_files(pid: int, files: list[UploadFile] = File(...), paths: list[str] = Form(default=[]),
                       db: Session = Depends(get_db)):
    """폴더 선택·끌어놓기·여러 파일·ZIP 업로드. paths 는 폴더 기준 상대 경로(files 와 같은 순서).

    화면은 큰 폴더를 여러 번에 나눠 보내고, 다 보낸 뒤 /process 로 처리를 시작한다.
    """
    get_project_or_404(db, pid)
    if active_job(db, pid):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 올리세요.")
    settings = get_settings()
    max_file = settings.app.max_file_mb * 1024 * 1024
    summary, too_big, total = Registered(), [], 0
    for i, uf in enumerate(files):
        rel = (paths[i] if i < len(paths) and paths[i] else uf.filename) or f"file{i}"
        data = await uf.read()
        total += len(data)
        if total > settings.app.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"한 번에 올릴 수 있는 용량({settings.app.max_upload_mb}MB)을 넘었습니다.")
        entries = expand_zip(data, rel[:-4]) if rel.lower().endswith(".zip") else [(rel, data)]
        for name, content in entries:
            if len(content) > max_file:
                too_big.append(name)
                continue
            register_file(db, pid, name, content, settings, summary)
    db.commit()
    return summary.as_dict() | {"too_big": too_big}


def _start(db: Session, pid: int, reprocess: bool) -> dict:
    try:
        job = start_job(db, pid, "ingest", lambda s, prog: process_project(s, pid, prog, reprocess_all=reprocess),
                        "자료 처리 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


@router.post("/projects/{pid}/process")
def process(pid: int, db: Session = Depends(get_db)):
    """올린 파일 중 대기 상태인 것을 처리한다(추출 → 개인정보 → 청크 → 벡터)."""
    get_project_or_404(db, pid)
    return _start(db, pid, reprocess=False)


@router.post("/projects/{pid}/reprocess")
def reprocess(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    return _start(db, pid, reprocess=True)


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    return job_out(job)


# ───────────────────────── 문서 ─────────────────────────

@router.get("/projects/{pid}/documents")
def list_documents(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    docs = db.scalars(select(Document).where(Document.project_id == pid).order_by(Document.rel_path)).all()
    return [document_out(d) for d in docs]


@router.get("/documents/{did}")
def get_document(did: int, deid: bool = False, db: Session = Depends(get_db)):
    """원문 보기: 추출 단위(Segment)와 위치, 개인정보 위치. deid=true 이면 비식별 글도 함께 준다."""
    doc = get_document_or_404(db, did)
    matches = segment_matches(db, did)
    findings: dict[int, list[PIIFinding]] = {}
    for f in db.scalars(select(PIIFinding).where(PIIFinding.document_id == did).order_by(PIIFinding.start)):
        findings.setdefault(f.segment_id, []).append(f)
    ctx = Context(db, db.get(Project, doc.project_id)) if deid else None
    segs = []
    for s in db.scalars(select(Segment).where(Segment.document_id == did).order_by(Segment.ord)):
        item = {"id": s.id, "ord": s.ord, "kind": s.kind, "label": s.label, "loc": s.loc, "text": s.text,
                "pii": [{"id": f.id, "start": f.start, "end": f.end, "type": f.pii_type,
                         "label": TYPE_LABELS.get(f.pii_type, f.pii_type), "method": f.method}
                        for f in findings.get(s.id, [])]}
        if ctx:
            item["deid_text"] = ctx.deid.apply(s.text, matches.get(s.id, []))
        segs.append(item)
    return document_out(doc) | {"segments": segs}


@router.get("/documents/{did}/original")
def download_original(did: int, db: Session = Depends(get_db)):
    doc = get_document_or_404(db, did)
    row = db.get(DocumentFile, did)
    if row is None:
        raise HTTPException(404, "보관된 원본이 없습니다(처리 제외 파일).")
    return download(row.data, doc.filename)


@router.delete("/documents/{did}")
def delete_document(did: int, db: Session = Depends(get_db)):
    doc = get_document_or_404(db, did)
    if active_job(db, doc.project_id):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 삭제하세요.")
    pid = doc.project_id
    db.delete(doc)
    db.commit()
    detect_project(db, pid)  # 이 문서에서만 찾았던 이름이 다른 문서에 남지 않도록 다시 탐지
    return {"ok": True}
