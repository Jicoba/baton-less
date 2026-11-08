"""백그라운드 작업(자료 처리·벡터 재계산). 앱 프로세스 안의 스레드로 돌리고 진행률을 DB 에 남긴다."""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import Job

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")
_lock = threading.Lock()
_unfinished = [0]  # 줄 서 있거나 도는 작업 수

JobFn = Callable[[Session, Callable[[float, str], None]], dict]


class JobBusy(Exception):
    pass


def busy() -> bool:
    """줄 서 있거나 도는 작업이 있는가."""
    return _unfinished[0] > 0


def job_out(job: Job | None) -> dict | None:
    if job is None:
        return None
    return {"id": job.id, "kind": job.kind, "status": job.status, "progress": job.progress, "message": job.message,
            "result": job.result or {}, "created_at": job.created_at, "finished_at": job.finished_at}


def active_job(db: Session, project_id: int | None) -> Job | None:
    stmt = select(Job).where(Job.status.in_(("queued", "running")))
    stmt = stmt.where(Job.project_id.is_(None) if project_id is None else Job.project_id == project_id)
    return db.scalar(stmt.order_by(Job.id.desc()))


def start_job(db: Session, project_id: int | None, kind: str, fn: JobFn, message: str = "대기 중") -> Job:
    with _lock:
        if running := active_job(db, project_id):
            raise JobBusy(f"이미 진행 중인 작업이 있습니다({running.message}). 끝난 뒤 다시 시도하세요.")
        job = Job(project_id=project_id, kind=kind, status="queued", message=message)
        db.add(job)
        db.commit()
        db.refresh(job)
        _unfinished[0] += 1
    _pool.submit(_run, job.id, fn)
    return job


def _run(job_id: int, fn: JobFn) -> None:
    db = SessionLocal()
    status_db = SessionLocal()  # 진행률은 별도 세션으로 바로 기록한다(작업 트랜잭션과 분리)
    last = [0.0]

    def progress(p: float, msg: str) -> None:
        now = time.time()
        if now - last[0] < 0.3 and p < 1.0:
            return
        last[0] = now
        j = status_db.get(Job, job_id)
        j.progress, j.message = round(min(max(p, 0.0), 1.0), 3), msg[:500]
        status_db.commit()

    try:
        j = status_db.get(Job, job_id)
        j.status = "running"
        status_db.commit()
        result = fn(db, progress) or {}
        j = status_db.get(Job, job_id)
        status_db.refresh(j)
        j.status, j.progress, j.result = "done", 1.0, result
        j.message = result.get("message", "완료")
    except Exception as e:  # 실패 사유를 화면에 보여 준다.
        log.exception("작업 실패 #%s", job_id)
        db.rollback()
        status_db.rollback()  # 결과를 저장하다 실패했으면 이 세션도 실패 상태다 — 되돌리지 않으면 작업이 끝없이 '진행 중'으로 남는다
        j = status_db.get(Job, job_id)
        status_db.refresh(j)
        j.status, j.message = "failed", f"{type(e).__name__}: {e}"[:500]
    finally:
        j.finished_at = dt.datetime.now(dt.timezone.utc)
        status_db.commit()
        db.close()
        status_db.close()
        with _lock:
            _unfinished[0] -= 1


def recover_interrupted(db: Session) -> None:
    """앱이 작업 도중 꺼졌다면 남은 '진행 중' 표시를 실패로 바꾼다."""
    for job in db.scalars(select(Job).where(Job.status.in_(("queued", "running")))):
        job.status, job.message = "failed", "앱이 다시 시작되어 중단되었습니다. 다시 실행하세요."
    db.commit()


def embed_missing() -> None:
    """지금 임베딩 모델의 벡터가 빠진 청크가 있으면 백그라운드로 계산한다(앱 시작·모델 교체 뒤).

    다른 작업(자료 처리 등)이 돌고 있으면 그 작업이 벡터까지 만들므로 건너뛴다.
    """
    from .embed import get_embedder
    from .ingest import embed_project
    from .models import Chunk

    emb = get_embedder()
    if not emb.enabled:
        return
    db = SessionLocal()
    try:
        if db.scalar(select(Job.id).where(Job.status.in_(("queued", "running"))).limit(1)):
            return
        missing = db.scalar(select(Chunk.id).where((Chunk.embedding.is_(None)) | (Chunk.embed_model != emb.model_id))
                            .limit(1))
        if missing is None:
            return

        def run(s: Session, prog):
            done, note = embed_project(s, None, prog)
            return {"embedded": done, "message": f"검색 준비 {done}건" + (f" · {note}" if note else "")}

        try:
            start_job(db, None, "embed", run, "검색 준비 대기 중")
        except JobBusy:
            pass
    finally:
        db.close()
