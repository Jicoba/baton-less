"""백그라운드 작업(자료 처리·벡터 재계산·AI 기능). 앱 프로세스 안의 스레드로 돌리고 진행률을 DB 에 남긴다.

화면을 떠나도 작업은 계속 돌고, 화면은 다시 열 때 진행 중인 작업을 찾아 이어 보여 준다(작업 현황 · GET /api/jobs).
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import Job

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")
# 함께 돌아도 되는 작업: 자료를 읽기만 하고 짧다(질의응답). 프로젝트 작업 잠금에 걸리지 않고 따로 줄 선다 —
# 초안을 오래 만드는 동안에도 질문할 수 있게. 이 PC 모델은 생성 잠금(local.py)이 있어 차례로 돈다.
PARALLEL = frozenset({"qa"})
ENDED = ("done", "failed")
# 끝난 작업 기록을 남겨 두는 날 수. 작업 결과(질의응답 답 · 검토 결과 등)가 기록마다 들어 있어 계속 두면 DB 만 커진다 —
# 질의응답 답은 qa_logs 에, 초안·매뉴얼은 버전 기록에 따로 남으므로 작업 기록은 지난 일의 진행 모습뿐이다.
KEEP_DAYS = 30
_quick = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job-quick")
_lock = threading.Lock()
_unfinished = [0]  # 줄 서 있거나 도는 작업 수

JobFn = Callable[[Session, Callable[[float, str], None]], dict]


class JobBusy(Exception):
    pass


class JobFailed(Exception):
    """사람에게 그대로 보일 실패 사유(예외 이름을 붙이지 않는다)."""


def running_exclusive():
    """'프로젝트를 잠그는 작업이 도는 중' 조건(함께 돌아도 되는 작업은 빼고). 관리·AI 설정 화면도 같은 조건을 쓴다."""
    return (Job.status.in_(("queued", "running")), Job.kind.not_in(PARALLEL))


def busy() -> bool:
    """줄 서 있거나 도는 작업이 있는가."""
    return _unfinished[0] > 0


def job_out(job: Job | None) -> dict | None:
    if job is None:
        return None
    return {"id": job.id, "project_id": job.project_id, "kind": job.kind, "status": job.status, "progress": job.progress,
            "message": job.message, "result": job.result or {}, "meta": job.meta or {}, "created_at": job.created_at,
            "finished_at": job.finished_at}


def active_job(db: Session, project_id: int | None) -> Job | None:
    """프로젝트를 잠그는 작업(자료 처리·초안 등). 함께 돌아도 되는 작업(PARALLEL)은 세지 않는다."""
    stmt = select(Job).where(*running_exclusive())
    stmt = stmt.where(Job.project_id.is_(None) if project_id is None else Job.project_id == project_id)
    return db.scalar(stmt.order_by(Job.id.desc()))


def start_job(db: Session, project_id: int | None, kind: str, fn: JobFn, message: str = "대기 중",
              meta: dict | None = None) -> Job:
    """meta: 작업 현황에 보일 대상(질문 글 · 문서 번호 · 섹션 등). 결과가 아니라 무엇을 하는지다."""
    parallel = kind in PARALLEL
    with _lock:
        if not parallel and (running := active_job(db, project_id)):
            raise JobBusy(f"이미 진행 중인 작업이 있습니다({running.message}). 끝난 뒤 다시 시도하세요.")
        job = Job(project_id=project_id, kind=kind, status="queued", message=message, meta=meta or {})
        db.add(job)
        db.commit()
        db.refresh(job)
        _unfinished[0] += 1
    (_quick if parallel else _pool).submit(_run, job.id, fn)
    return job


def recent_jobs(db: Session, project_id: int | None = None, owner: str | None = None, hours: int = 24,
                finished: int = 12) -> list[tuple[Job, str]]:
    """(작업, 프로젝트 이름): 진행 중인 작업 전부 + 최근에 끝난 작업 몇 개(새것부터).

    project_id 를 주면 그 프로젝트 것만. owner 를 주면(작업공간을 나눈 공개 서버) 그 작업공간의 프로젝트와 전체 작업만 —
    남의 작업이 개수 상한을 채워 내 작업이 목록에서 밀려나지 않게 SQL 에서 거른다.
    """
    from .models import Project

    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    scope = [Job.project_id == project_id] if project_id is not None else []
    if owner is not None:
        scope.append(or_(Job.project_id.is_(None), Project.owner == owner))
    base = select(Job, Project.name).outerjoin(Project, Job.project_id == Project.id).where(*scope)
    running = db.execute(base.where(Job.status.in_(("queued", "running"))).order_by(Job.id.desc())).all()
    ended = db.execute(base.where(Job.status.in_(ENDED), Job.finished_at >= since, Job.hidden.is_(False))
                       .order_by(Job.id.desc()).limit(finished)).all()
    return [(j, name or "") for j, name in [*running, *ended]]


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
        if j is None:  # 그사이 프로젝트를 지웠다(작업 기록도 함께 지워짐)
            return
        j.progress, j.message = round(min(max(p, 0.0), 1.0), 3), msg[:500]
        status_db.commit()

    j = None
    try:
        j = status_db.get(Job, job_id)
        if j is None:
            return
        j.status = "running"
        status_db.commit()
        result = fn(db, progress) or {}
        j = status_db.get(Job, job_id)
        if j is not None:
            status_db.refresh(j)
            j.status, j.progress, j.result = "done", 1.0, result
            j.message = result.get("message", "완료")
    except Exception as e:  # 실패 사유를 화면에 보여 준다.
        log.exception("작업 실패 #%s", job_id)
        db.rollback()
        status_db.rollback()  # 결과를 저장하다 실패했으면 이 세션도 실패 상태다 — 되돌리지 않으면 작업이 끝없이 '진행 중'으로 남는다
        j = status_db.get(Job, job_id)
        if j is not None:
            status_db.refresh(j)
            j.status, j.message = "failed", (str(e) if isinstance(e, JobFailed) else f"{type(e).__name__}: {e}")[:500]
    finally:
        try:
            if j is not None:
                j.finished_at = dt.datetime.now(dt.timezone.utc)
                status_db.commit()
        except Exception:  # 프로젝트를 지운 뒤라 기록할 곳이 없다 — 세션 정리와 작업 수 줄이기는 늘 한다
            log.exception("작업 끝 기록 실패 #%s", job_id)
        finally:
            db.close()
            status_db.close()
            with _lock:
                _unfinished[0] -= 1


def recover_interrupted(db: Session) -> None:
    """앱이 작업 도중 꺼졌다면 남은 '진행 중' 표시를 실패로 바꾸고, 오래된 작업 기록을 지운다."""
    for job in db.scalars(select(Job).where(Job.status.in_(("queued", "running")))):
        job.status, job.message = "failed", "앱이 다시 시작되어 중단되었습니다. 다시 실행하세요."
    db.commit()
    prune(db)


def prune(db: Session, days: int = KEEP_DAYS) -> int:
    """끝난 지 days 일이 지난 작업 기록을 지운다(지운 수). 진행 중인 작업은 건드리지 않는다."""
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    n = db.execute(delete(Job).where(Job.status.in_(ENDED), Job.finished_at < cutoff)).rowcount or 0
    db.commit()
    if n:
        log.info("오래된 작업 기록 %d건 정리", n)
    return n


def hide(db: Session, ids: list[int], owner: str | None = None) -> int:
    """끝난 작업을 작업 현황 목록에서 지운다(숨긴 수). 진행 중인 작업은 숨기지 않는다.
    owner 를 주면(작업공간을 나눈 공개 서버) 그 작업공간의 프로젝트와 전체 작업만."""
    from .models import Project

    stmt = select(Job).outerjoin(Project, Job.project_id == Project.id).where(Job.id.in_(ids), Job.status.in_(ENDED))
    if owner is not None:
        stmt = stmt.where(or_(Job.project_id.is_(None), Project.owner == owner))
    rows = db.scalars(stmt).all()
    for j in rows:
        j.hidden = True
    db.commit()
    return len(rows)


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
        if db.scalar(select(Job.id).where(*running_exclusive()).limit(1)):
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
