"""인수인계서(생성·검토·버전·게시), 달력·연락망·확인 필요, 질의응답·업무매뉴얼, 내보내기 API."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..handover.export import to_docx, to_markdown
from ..handover.generate import generate_draft
from ..handover.qa import answer_question, build_manual
from ..handover.store import (FLAG_LABELS, STATUS_LABELS, apply_edit, diff_snapshots, get_handover, get_revision,
                              restore_version, save_generated, set_status, snapshot)
from ..llm.gateway import RateLimited
from ..models import AppSetting, Document, QALog, Revision
from ..services.jobs import JobBusy, start_job
from ..services.runtime import active_llm_key
from .common import actor, get_project_or_404
from .projects import _job_out

router = APIRouter(prefix="/api/projects/{pid}")


class GenerateIn(BaseModel):
    mode: str = "auto"  # auto(활성 모델) | rules(AI 미사용)
    profile: str | None = None


@router.post("/handover/generate")
def generate(pid: int, body: GenerateIn, db: Session = Depends(get_db), who: str = Depends(actor)):
    project = get_project_or_404(db, pid)
    if not db.scalar(select(Document.id).where(Document.project_id == pid, Document.extract_status == "done").limit(1)):
        raise HTTPException(400, "처리된 자료가 없습니다. 먼저 자료를 넣어 주세요.")
    settings = get_settings()

    def run(s: Session, progress):
        p = s.get(type(project), pid)
        sections = generate_draft(s, settings, p, body.mode, body.profile, progress)
        h = save_generated(s, p, sections, who)
        n_items = sum(len(x.items) for x in sections)
        return {"version": h.version_no, "generated_with": h.generated_with, "items": n_items,
                "notices": [f"{x.title}: {x.notice}" for x in sections if x.notice],
                "message": f"초안 생성 완료 (항목 {n_items}개)"}

    try:
        job = start_job(db, pid, "generate", run, "초안 생성 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": _job_out(job)}


def _decorate(snap: dict) -> dict:
    """화면 표시용: 플래그 이름, 섹션별 집계."""
    totals = {f: 0 for f in FLAG_LABELS}
    for sec in snap["sections"]:
        sec_flags = {f: 0 for f in FLAG_LABELS}
        for it in sec["items"]:
            for f in it.get("flags", []):
                if f in totals:
                    totals[f] += 1
                    sec_flags[f] += 1
        sec["flag_counts"] = sec_flags
        sec["item_count"] = len(sec["items"])
    snap["flag_totals"] = totals
    snap["flag_labels"] = FLAG_LABELS
    snap["status_label"] = STATUS_LABELS.get(snap.get("status"), snap.get("status"))
    return snap


@router.get("/handover")
def get_current(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    h = get_handover(db, pid)
    if h is None:
        return {"exists": False}
    snap = _decorate(snapshot(h))
    return {"exists": True, "id": h.id, "published_version": h.published_version, "approved_by": h.approved_by,
            "approved_at": h.approved_at.isoformat() if h.approved_at else None,
            "published_at": h.published_at.isoformat() if h.published_at else None, **snap}


@router.get("/handover/published")
def get_published(pid: int, db: Session = Depends(get_db)):
    """후임자 화면: 마지막 게시 버전(없으면 exists=false)."""
    h = get_handover(db, pid)
    if h is None or not h.published_version:
        return {"exists": False}
    rev = get_revision(db, h, h.published_version)
    return {"exists": True, "version_no": rev.version_no, "published_at": h.published_at.isoformat() if h.published_at else None,
            **_decorate(rev.snapshot)}


class EditIn(BaseModel):
    sections: list[dict]
    comment: str = ""


@router.put("/handover")
def save_edit(pid: int, body: EditIn, db: Session = Depends(get_db), who: str = Depends(actor)):
    h = get_handover(db, pid)
    if h is None:
        raise HTTPException(404, "인수인계서가 없습니다.")
    h = apply_edit(db, h, body.model_dump(), who, body.comment)
    return get_current(pid, db)


class StatusIn(BaseModel):
    action: str  # approve | publish | reopen
    comment: str = ""


@router.post("/handover/status")
def change_status(pid: int, body: StatusIn, db: Session = Depends(get_db), who: str = Depends(actor)):
    h = get_handover(db, pid)
    if h is None:
        raise HTTPException(404, "인수인계서가 없습니다.")
    try:
        set_status(db, h, body.action, who, body.comment)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return get_current(pid, db)


@router.get("/handover/revisions")
def revisions(pid: int, db: Session = Depends(get_db)):
    h = get_handover(db, pid)
    if h is None:
        return []
    revs = db.scalars(select(Revision).where(Revision.handover_id == h.id).order_by(Revision.version_no.desc())).all()
    return [{"version_no": r.version_no, "action": r.action, "author": r.author, "comment": r.comment,
             "created_at": r.created_at.isoformat(), "items": sum(len(s["items"]) for s in r.snapshot["sections"]),
             "published": r.version_no == h.published_version} for r in revs]


@router.get("/handover/revisions/{version}")
def revision(pid: int, version: int, db: Session = Depends(get_db)):
    h = get_handover(db, pid)
    rev = get_revision(db, h, version) if h else None
    if rev is None:
        raise HTTPException(404, "버전이 없습니다.")
    return _decorate(rev.snapshot) | {"version_no": rev.version_no, "action": rev.action, "author": rev.author}


@router.get("/handover/diff")
def diff(pid: int, a: int, b: int, db: Session = Depends(get_db)):
    h = get_handover(db, pid)
    ra, rb = (get_revision(db, h, a), get_revision(db, h, b)) if h else (None, None)
    if ra is None or rb is None:
        raise HTTPException(404, "비교할 버전이 없습니다.")
    return {"a": a, "b": b, **diff_snapshots(ra.snapshot, rb.snapshot)}


class RestoreIn(BaseModel):
    version: int


@router.post("/handover/restore")
def restore(pid: int, body: RestoreIn, db: Session = Depends(get_db), who: str = Depends(actor)):
    h = get_handover(db, pid)
    if h is None:
        raise HTTPException(404, "인수인계서가 없습니다.")
    try:
        restore_version(db, h, body.version, who)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return get_current(pid, db)


def _snap_for(db: Session, pid: int, view: str) -> tuple[dict | None, int | None]:
    h = get_handover(db, pid)
    if h is None:
        return None, None
    if view == "published":
        if not h.published_version:
            return None, None
        rev = get_revision(db, h, h.published_version)
        return rev.snapshot, rev.version_no
    return snapshot(h), h.version_no


@router.get("/calendar")
def calendar(pid: int, view: str = "current", db: Session = Depends(get_db)):
    """연간 업무 달력: 인수인계서 '연간 업무 일정' 항목을 월별로 묶는다."""
    snap, version = _snap_for(db, pid, view)
    months = {m: [] for m in range(1, 13)}
    floating = []
    if snap:
        sec = next((s for s in snap["sections"] if s["key"] == "schedule"), None)
        for it in (sec or {}).get("items", []):
            if "missing" in it.get("flags", []):
                continue
            d = it.get("data") or {}
            entry = {"id": it["id"], "text": it["text"], "day": d.get("day"), "part": d.get("part", ""),
                     "recurrence": d.get("recurrence", "once"), "deadline": d.get("deadline", False), "display": d.get("display", ""),
                     "year": d.get("year"), "flags": it.get("flags", []), "citations": it.get("citations", []),
                     "conflicts": d.get("conflicts", [])}
            targets = [m for m in (d.get("months") or [d.get("month")]) if m and 1 <= m <= 12]
            for m in dict.fromkeys(targets):
                months[m].append(entry)
            if not targets:
                floating.append(entry)
    for m in months:
        months[m].sort(key=lambda e: (e["day"] or 15))
    return {"version": version, "months": [{"month": m, "items": months[m]} for m in range(1, 13)], "floating": floating}


@router.get("/checks")
def checks(pid: int, db: Session = Depends(get_db)):
    """확인 필요 목록: 누락·충돌·불확실·검증 필요·개인메모 근거 항목 + 처리 실패 문서."""
    snap, version = _snap_for(db, pid, "current")
    groups = {f: [] for f in FLAG_LABELS}
    if snap:
        for sec in snap["sections"]:
            for it in sec["items"]:
                for f in it.get("flags", []):
                    if f in groups:
                        groups[f].append({"section": sec["title"], "section_key": sec["key"], "item_id": it["id"],
                                          "text": it["text"], "detail": (it.get("data") or {}).get(
                                              {"unverified": "unverified", "uncertain": "uncertain", "missing": "missing"}.get(f, ""), ""),
                                          "conflicts": (it.get("data") or {}).get("conflicts", []),
                                          "citations": it.get("citations", [])[:2]})
    failed = db.scalars(select(Document).where(Document.project_id == pid, Document.extract_status.in_(("failed", "skipped")))).all()
    return {"version": version, "labels": FLAG_LABELS,
            "groups": [{"flag": f, "label": FLAG_LABELS[f], "items": v} for f, v in groups.items()],
            "documents": [{"id": d.id, "rel_path": d.rel_path, "status": d.extract_status, "error": d.extract_error} for d in failed]}


class QAIn(BaseModel):
    question: str
    profile: str | None = None


@router.post("/qa")
def ask(pid: int, body: QAIn, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    q = body.question.strip()
    if not q:
        raise HTTPException(400, "질문을 입력하세요.")
    try:
        return answer_question(db, project, q[:500], body.profile)
    except RateLimited as e:
        raise HTTPException(429, str(e))


@router.get("/qa")
def qa_history(pid: int, db: Session = Depends(get_db)):
    rows = db.scalars(select(QALog).where(QALog.project_id == pid).order_by(QALog.id.desc()).limit(50)).all()
    return [{"id": r.id, "question": r.question, "answer": r.answer, "citations": r.citations, "mode": r.mode,
             "model": r.model, "created_at": r.created_at.isoformat()} for r in rows]


@router.post("/manual")
def make_manual(pid: int, body: GenerateIn | None = None, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    try:
        manual = build_manual(db, project, body.profile if body else None)
    except RateLimited as e:
        raise HTTPException(429, str(e))
    if "error" in manual:
        raise HTTPException(400, manual["error"])
    db.merge(AppSetting(key=f"manual:{pid}", value={"v": manual}))
    db.commit()
    return manual


@router.get("/manual")
def get_manual(pid: int, db: Session = Depends(get_db)):
    row = db.get(AppSetting, f"manual:{pid}")
    return row.value["v"] if row else {"exists": False}


@router.get("/handover/export")
def export(pid: int, format: str = "docx", version: int | None = None, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    h = get_handover(db, pid)
    if h is None:
        raise HTTPException(404, "인수인계서가 없습니다.")
    if version:
        rev = get_revision(db, h, version)
        if rev is None:
            raise HTTPException(404, "버전이 없습니다.")
        snap, v = rev.snapshot, version
    else:
        snap, v = snapshot(h), h.version_no
    base = f"{project.task_name or project.name}_인수인계서_v{v}"
    if format == "md":
        body, media, ext = to_markdown(project, snap, v).encode("utf-8"), "text/markdown; charset=utf-8", "md"
    else:
        body, media, ext = to_docx(project, snap, v), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"
    # 산출물은 원본과 분리된 outputs 폴더에도 남긴다.
    out_dir = get_settings().output_path / str(pid)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{base}.{ext}").write_bytes(body)
    return Response(body, media_type=media, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(base)}.{ext}"})


@router.get("/status")
def status(pid: int, db: Session = Depends(get_db)):
    return {"llm_active": active_llm_key(db)}
