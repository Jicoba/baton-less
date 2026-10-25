"""인수인계서 API: 초안 만들기(작업) · 검토 저장 · 승인·게시 · 판 비교·복원 · 내보내기 · 달력 · 질의응답 · 업무매뉴얼."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import llm
from ..db import get_db
from ..handover import draft, qa, store
from ..handover.classify import KIND_LABELS, ensure_kinds
from ..handover.export import to_hwpx_bytes, to_markdown
from ..jobs import JobBusy, job_out, start_job
from ..models import Document, Project, QALog
from ..settings import get_settings
from .common import download, get_document_or_404, get_project_or_404

router = APIRouter()


def _profile(key: str | None) -> str | None:
    """요청에서 고른 AI: None(지금 설정) · 'none'(AI 없이) · 프로필 이름."""
    if key in (None, "", "default"):
        return None
    if key != "none" and key not in get_settings().llm.profiles:
        raise HTTPException(400, f"config.yaml 에 없는 LLM 프로필입니다: {key}")
    return key


def _handover_or_404(db: Session, pid: int):
    h = store.get(db, pid)
    if h is None:
        raise HTTPException(404, "아직 인수인계서 초안이 없습니다. [초안 만들기]를 누르세요.")
    return h


@router.get("/projects/{pid}/handover")
def get_handover(pid: int, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    h = store.get(db, pid)
    sections = [{"key": s.key, "title": s.title, "mode": s.mode} for s in get_settings().handover.sections]
    if h is None:
        return {"exists": False, "info": store.default_info(project), "sections": sections,
                "title": get_settings().handover.title}
    return store.out(db, h) | {"exists": True, "sections": sections}


class GenerateIn(BaseModel):
    profile: str | None = None            # 비우면 지금 설정한 AI, 'none' 이면 규칙만
    sections: list[str] = Field(default_factory=list)  # 비우면 모든 섹션
    info: dict = Field(default_factory=dict)
    author: str = ""


@router.post("/projects/{pid}/handover/generate")
def generate(pid: int, body: GenerateIn, db: Session = Depends(get_db)):
    """초안 만들기(백그라운드 작업). 섹션을 고르면 그 섹션만 다시 만들고 나머지는 그대로 둔다."""
    project = get_project_or_404(db, pid)
    profile = _profile(body.profile)
    if not db.scalar(select(Document.id).where(Document.project_id == pid, Document.status == "done").limit(1)):
        raise HTTPException(400, "처리가 끝난 문서가 없습니다. 먼저 자료를 올리세요.")
    h = store.get(db, pid)
    info = store.clean_info(body.info or (h.info if h else store.default_info(project)))
    keys = [k for k in body.sections if k in {s.key for s in get_settings().handover.sections}]

    def run(s: Session, prog):
        p = s.get(Project, pid)
        results = draft.generate(s, p, info, profile, keys or None, prog)
        saved = store.save_generated(s, p, results, info, body.author, partial=bool(keys))
        st = store.stats(saved.content)
        ai = sum(1 for r in results if r.generated_by != "rules")
        return {"message": f"초안 v{saved.version_no} — 항목 {st['items']}개(출처 연결 {st['cited']}) · "
                           f"AI 섹션 {ai}/{len(results)}" + (f" · {saved.generated_with}" if ai else " · 규칙 기반"),
                "version_no": saved.version_no}

    label = "규칙 기반" if profile == "none" else (profile or llm.active_key())
    try:
        job = start_job(db, pid, "handover", run, f"인수인계서 초안 대기 중({label})")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


class EditIn(BaseModel):
    sections: list[dict] = Field(default_factory=list)
    info: dict | None = None
    title: str = ""
    author: str = ""
    comment: str = ""


@router.put("/projects/{pid}/handover")
def save(pid: int, body: EditIn, db: Session = Depends(get_db)):
    h = _handover_or_404(db, pid)
    payload = {"sections": body.sections, "title": body.title}
    if body.info is not None:
        payload["info"] = body.info
    store.apply_edit(db, h, payload, body.author, body.comment)
    return store.out(db, h) | {"exists": True}


class StatusIn(BaseModel):
    action: str  # approve | publish | reopen
    author: str = ""
    comment: str = ""


@router.post("/projects/{pid}/handover/status")
def set_status(pid: int, body: StatusIn, db: Session = Depends(get_db)):
    h = _handover_or_404(db, pid)
    try:
        store.set_status(db, h, body.action, body.author, body.comment)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return store.out(db, h) | {"exists": True}


@router.get("/projects/{pid}/handover/versions/{version_no}")
def get_version(pid: int, version_no: int, db: Session = Depends(get_db)):
    h = _handover_or_404(db, pid)
    rev = store.revision(db, h, version_no)
    if rev is None:
        raise HTTPException(404, "그 판이 없습니다.")
    return {"version_no": rev.version_no, "action": rev.action, "author": rev.author, "comment": rev.comment,
            "created_at": rev.created_at, "content": rev.content, "stats": store.stats(rev.content)}


@router.get("/projects/{pid}/handover/diff")
def diff(pid: int, a: int, b: int = 0, db: Session = Depends(get_db)):
    """판 비교: a(이전) ↔ b(이후, 0 이면 지금 내용)."""
    h = _handover_or_404(db, pid)
    old = store.revision(db, h, a)
    if old is None:
        raise HTTPException(404, f"v{a} 판이 없습니다.")
    new = store.revision(db, h, b) if b else None
    if b and new is None:
        raise HTTPException(404, f"v{b} 판이 없습니다.")
    return store.diff(old.content, new.content if new else h.content) | {"a": a, "b": b or h.version_no}


class RestoreIn(BaseModel):
    version_no: int
    author: str = ""


@router.post("/projects/{pid}/handover/restore")
def restore(pid: int, body: RestoreIn, db: Session = Depends(get_db)):
    h = _handover_or_404(db, pid)
    try:
        store.restore(db, h, body.version_no, body.author)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return store.out(db, h) | {"exists": True}


@router.get("/projects/{pid}/handover/export")
def export(pid: int, format: str = "hwpx", published: bool = False, db: Session = Depends(get_db)):
    """내려받기: format=hwpx(한글) | md(마크다운). published=true 면 게시판."""
    h = _handover_or_404(db, pid)
    content, _ = store.published_content(db, h) if published else (h.content, "")
    stamp = dt.date.today().strftime("%Y%m%d")
    name = f"{h.title}_{(h.info or {}).get('task') or 'Baton-less'}_{stamp}".replace("/", "_")
    if format == "md":
        return download(to_markdown(h, content, published).encode("utf-8"), f"{name}.md", "text/markdown; charset=utf-8")
    return download(to_hwpx_bytes(h, content, published), f"{name}.hwpx", "application/hwp+zip")


@router.get("/projects/{pid}/calendar")
def calendar(pid: int, db: Session = Depends(get_db)):
    """연간 업무 달력: 인수인계서 '시기별 할 일' 항목(게시판이 있으면 게시판)을 달별로."""
    get_project_or_404(db, pid)
    content, basis = store.published_content(db, store.get(db, pid))
    months: dict[int, list] = {m: [] for m in range(1, 13)}
    recurring: list[dict] = []
    for sec in (content or {}).get("sections", []):
        if sec["key"] != "schedule":
            continue
        for it in sec.get("items", []):
            if "missing" in it.get("flags", []):
                continue
            d = it.get("data") or {}
            entry = {"id": it["id"], "text": it["text"], "display": d.get("display", ""), "day": d.get("day"),
                     "recurrence": d.get("recurrence", "once"), "deadline": bool(d.get("deadline")),
                     "flags": it.get("flags", []), "citations": it.get("citations", []), "conflicts": d.get("conflicts", [])}
            ms = [m for m in (d.get("months") or [d.get("month")]) if m]
            if not ms:
                recurring.append(entry)
            for m in ms:
                if 1 <= int(m) <= 12:
                    months[int(m)].append(entry)
    for m in months:
        months[m].sort(key=lambda e: e["day"] or 15)
    return {"basis": basis, "months": months, "recurring": recurring, "today": dt.date.today().isoformat()}


# ───────────────────────── 문서 성격(공식문서 · 개인메모 …) ─────────────────────────

@router.get("/projects/{pid}/kinds")
def kinds(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    ensure_kinds(db, pid)
    return {"labels": KIND_LABELS}


class KindIn(BaseModel):
    kind: str


@router.patch("/documents/{did}/kind")
def set_kind(did: int, body: KindIn, db: Session = Depends(get_db)):
    """사람이 문서 성격을 바로잡는다(다시 처리해도 유지)."""
    doc = get_document_or_404(db, did)
    if body.kind not in KIND_LABELS:
        raise HTTPException(400, "알 수 없는 문서 성격입니다.")
    doc.meta = {**(doc.meta or {}), "kind": body.kind, "kind_by": "user", "kind_reason": "사람이 지정"}
    db.commit()
    return {"id": doc.id, "kind": body.kind, "label": KIND_LABELS[body.kind]}


# ───────────────────────── 질의응답 · 업무매뉴얼 ─────────────────────────

class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    profile: str | None = None


@router.post("/projects/{pid}/qa")
def ask(pid: int, body: AskIn, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    try:
        return qa.answer(db, project, body.question.strip(), _profile(body.profile))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/projects/{pid}/qa")
def qa_history(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    return qa.history(db, pid)


class FeedbackIn(BaseModel):
    value: str  # up | down | ""


@router.post("/qa/{qid}/feedback")
def qa_feedback(qid: int, body: FeedbackIn, db: Session = Depends(get_db)):
    row = db.get(QALog, qid)
    if row is None:
        raise HTTPException(404, "질문 기록이 없습니다.")
    row.feedback = body.value if body.value in ("up", "down") else ""
    db.commit()
    return {"ok": True}


class ManualIn(BaseModel):
    level: str = "new"   # new | similar | expert
    note: str = Field(default="", max_length=300)
    profile: str | None = None


@router.post("/projects/{pid}/manual")
def make_manual(pid: int, body: ManualIn, db: Session = Depends(get_db)):
    """후임자 맞춤형 업무매뉴얼(백그라운드 작업 — 결과는 작업의 result.manual)."""
    get_project_or_404(db, pid)
    _handover_or_404(db, pid)
    profile = _profile(body.profile)

    def run(s: Session, prog):
        prog(0.1, "업무매뉴얼 만드는 중" + ("" if profile == "none" else " (AI)"))
        m = qa.manual(s, s.get(Project, pid), body.level, body.note, profile)
        return {"message": f"업무매뉴얼 — 첫 주 {len(m['first_week'])}개 · {len(m['monthly'])}개월", "manual": m}

    try:
        job = start_job(db, pid, "manual", run, "업무매뉴얼 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}
