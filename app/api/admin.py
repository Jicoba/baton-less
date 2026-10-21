"""관리자 API: 구현 단계 · 자가 점검 · 시스템 상태 · 벡터 다시 만들기 · 데모 다시 불러오기."""
from __future__ import annotations

import platform
import sys

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__
from ..db import db_info, get_db
from ..demo import demo_project, load_demo
from ..embed import get_embedder
from ..ingest import embed_project, reset_embeddings
from ..jobs import JobBusy, active_job, job_out, start_job
from ..models import Chunk, Document, PIIFinding, Project
from ..roadmap import CHECKS, load_roadmap, run_checks
from ..settings import get_settings

router = APIRouter(prefix="/admin")


@router.get("/roadmap")
def roadmap():
    return load_roadmap()


class ChecksIn(BaseModel):
    names: list[str] = []


@router.get("/checks")
def list_checks():
    return [{"id": k, "title": t} for k, (t, _) in CHECKS.items()]


@router.post("/checks")
def checks(body: ChecksIn, db: Session = Depends(get_db)):
    return run_checks(db, body.names or None)


@router.get("/system")
def system(db: Session = Depends(get_db)):
    s = get_settings()
    emb = get_embedder()
    model_id = emb.model_id
    total_chunks = db.scalar(select(func.count(Chunk.id))) or 0
    current = db.scalar(select(func.count(Chunk.id)).where(Chunk.embed_model == model_id, Chunk.embedding.is_not(None))) if model_id else 0
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "database": db_info(),
        "embedding": {
            "active": s.embedding.active, "label": emb.profile.label, "provider": emb.profile.provider,
            "model_id": model_id, "dim": emb.profile.dim, "status": emb.status(),
            "profiles": {k: p.label for k, p in s.embedding.profiles.items()},
        },
        "counts": {
            "projects": db.scalar(select(func.count(Project.id))) or 0,
            "documents": db.scalar(select(func.count(Document.id))) or 0,
            "chunks": total_chunks,
            "vectors_current": current or 0,
            "pii": db.scalar(select(func.count(PIIFinding.id))) or 0,
        },
        "access_code": bool(s.app.access_code),
        "job": job_out(active_job(db, None)),
    }


@router.post("/reembed")
def reembed(full: bool = False, db: Session = Depends(get_db)):
    """활성 임베딩 모델 벡터가 없는 청크를 계산한다. full=true 면 모든 벡터를 지우고 처음부터 만든다."""
    if not get_embedder().enabled:
        raise HTTPException(400, "임베딩 미사용 설정입니다(EMBED_ACTIVE).")

    def run(s: Session, prog):
        if full:
            reset_embeddings(s)
        done, note = embed_project(s, None, prog)
        return {"embedded": done, "message": f"벡터 {done}개 계산" + (f" · {note}" if note else "")}

    try:
        job = start_job(db, None, "embed", run, "벡터 계산 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


@router.post("/demo/reset")
def reset_demo(db: Session = Depends(get_db)):
    """데모 프로젝트를 지우고 모의데이터와 스냅샷에서 다시 불러온다."""
    current = demo_project(db)
    if current and active_job(db, current.id):
        raise HTTPException(409, "데모 자료를 처리하는 중입니다. 끝난 뒤 다시 시도하세요.")
    p = load_demo(db, force=True)
    if p is None:
        raise HTTPException(404, "모의데이터 폴더(demo/mock_data)가 없습니다.")
    return {"project_id": p.id}
