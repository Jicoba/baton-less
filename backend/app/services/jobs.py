"""백그라운드 작업(투입·초안 생성 등). 단일 앱 프로세스 안의 스레드 풀로 실행하고 진행률을 DB 에 남긴다."""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import Job

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")
_lock = threading.Lock()

JobFn = Callable[[Session, Callable[[float, str], None]], dict]


class JobBusy(Exception):
    pass


def active_job(db: Session, project_id: int) -> Job | None:
    return db.scalar(select(Job).where(Job.project_id == project_id, Job.status.in_(("queued", "running"))).order_by(Job.id.desc()))


def start_job(db: Session, project_id: int | None, job_type: str, fn: JobFn, message: str = "대기 중") -> Job:
    with _lock:
        if project_id is not None and (running := active_job(db, project_id)):
            raise JobBusy(f"이미 진행 중인 작업이 있습니다({running.type}). 끝난 뒤 다시 시도하세요.")
        job = Job(project_id=project_id, type=job_type, status="queued", message=message)
        db.add(job)
        db.commit()
        db.refresh(job)
    _pool.submit(_run, job.id, fn)
    return job


def _run(job_id: int, fn: JobFn) -> None:
    db = SessionLocal()
    status_db = SessionLocal()  # 진행률은 별도 세션으로 바로 커밋한다(작업 트랜잭션과 분리)
    last = [0.0]

    def progress(p: float, msg: str) -> None:
        now = time.time()
        if now - last[0] < 0.4 and p < 1.0:
            return
        last[0] = now
        j = status_db.get(Job, job_id)
        j.progress, j.message = round(min(max(p, 0.0), 1.0), 3), msg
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
        j.finished_at = dt.datetime.now(dt.timezone.utc)
        status_db.commit()
    except Exception as e:  # 작업 실패는 화면에 사유를 보여 준다.
        log.exception("작업 실패 #%s", job_id)
        db.rollback()
        j = status_db.get(Job, job_id)
        status_db.refresh(j)
        j.status, j.message = "failed", f"{type(e).__name__}: {e}"
        j.finished_at = dt.datetime.now(dt.timezone.utc)
        status_db.commit()
    finally:
        db.close()
        status_db.close()
