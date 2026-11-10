"""인수인계서 API: 초안 만들기(작업) · 검토 저장 · 승인·게시 · 버전 비교·복원 · 내보내기 · 달력 · 질의응답 · 업무매뉴얼."""
from __future__ import annotations

import datetime as dt
import re
import time

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import llm, workspace
from ..llm import capabilities
from ..db import get_db
from ..handover import doc_style, draft, manuals, plan, qa, questions, store, summarize, versions
from ..handover.classify import KIND_LABELS, ensure_kinds
from ..handover.dates import is_finished, overdue_date, upcoming
from ..handover.export import (calendar_ics, contacts_xlsx, manual_hwpx, manual_markdown, package_zip, report_hwpx, report_markdown,
                               style_sample, to_hwpx_bytes, to_markdown, version_label)
from ..jobs import JobBusy, JobFailed, job_out, start_job
from ..models import Document, HandoverQuestion, HandoverRevision, Job, Project, QALog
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
    get_project_or_404(db, pid)
    h = store.get(db, pid)
    if h is None:
        raise HTTPException(404, "아직 인수인계서 초안이 없습니다. [초안 만들기]를 누르세요.")
    return h


@router.get("/projects/{pid}/handover")
def get_handover(pid: int, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    h = store.get(db, pid)
    sections = [{"key": s.key, "title": s.title, "mode": s.mode, "core": s.core} for s in plan.resolve(db, project)]
    info = plan.section_info(project)
    if h is None:
        return {"exists": False, "info": store.default_info(project), "sections": sections, "section_info": info,
                "title": get_settings().handover.title}
    return store.out(db, h) | {"exists": True, "sections": sections, "section_info": info}


class PlanCustomIn(BaseModel):
    title: str = Field(max_length=40)
    keywords: list[str] = Field(default_factory=list, max_length=10)


class PlanIn(BaseModel):
    on: list[str] = Field(default_factory=list)       # 켠 업무별 섹션
    off: list[str] = Field(default_factory=list)      # 끈 표준 서식 섹션
    custom: list[PlanCustomIn] = Field(default_factory=list, max_length=plan.MAX_CUSTOM)


@router.get("/projects/{pid}/handover/plan")
def get_plan(pid: int, db: Session = Depends(get_db)):
    """섹션 구성: 표준 서식 + 자료에 맞춰 추천한 업무별 섹션 + 직접 더한 섹션."""
    return plan.describe(db, get_project_or_404(db, pid))


@router.put("/projects/{pid}/handover/plan")
def put_plan(pid: int, body: PlanIn, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    plan.save(project, body.on, body.off, [c.model_dump() for c in body.custom])
    db.flush()
    if not plan.resolve(db, project):
        db.rollback()
        raise HTTPException(400, "섹션을 하나 이상 켜 주세요.")
    db.commit()
    return plan.describe(db, project)


@router.get("/projects/{pid}/handover/head")
def handover_head(pid: int, db: Session = Depends(get_db)):
    """지금 버전 번호·상태·마지막으로 바꾼 사람(가벼운 조회) — 같은 망의 여러 PC 에서 함께 검토할 때 화면이 새 버전을 알아챈다."""
    get_project_or_404(db, pid)
    h = store.get(db, pid)
    if h is None:
        return {"exists": False}
    rev = db.scalar(select(HandoverRevision).where(HandoverRevision.handover_id == h.id)
                    .order_by(HandoverRevision.version_no.desc()).limit(1))
    return {"exists": True, "version_no": h.version_no, "status": h.status,
            "author": rev.author if rev else "", "action": rev.action if rev else "", "at": rev.created_at if rev else None}


class GenerateIn(BaseModel):
    profile: str | None = None            # 비우면 지금 설정한 AI, 'none' 이면 규칙만
    sections: list[str] = Field(default_factory=list)  # 비우면 모든 섹션
    info: dict = Field(default_factory=dict)
    author: str = ""
    keep_edits: bool = True               # 다시 만드는 섹션에서도 사람이 고치거나 확인한 항목은 남긴다
    fresh: bool = False                   # 같은 요청이어도 저장한 AI 응답을 쓰지 않고 새로 부른다


RULES_SAVED = "규칙 초안 저장"  # 화면은 이 진행 문구를 보면 규칙 초안을 먼저 불러와 검토를 시작하게 한다


def _usage_note(usage: dict) -> str:
    """상용 API 를 썼으면 어림 사용료와 아낀 것을 알린다."""
    if not usage["priced"]:
        return ""
    reused = f"저장한 응답 {usage['reused']}회 · " if usage["reused"] else ""
    return f" · 호출 {usage['calls']}회 · {reused}사용료 약 ${usage['cost_usd']:.2f}"


@router.post("/projects/{pid}/handover/generate")
def generate(pid: int, body: GenerateIn, db: Session = Depends(get_db)):
    """초안 만들기(백그라운드 작업). 섹션을 고르면 그 섹션만 다시 만들고 나머지는 그대로 둔다."""
    project = get_project_or_404(db, pid)
    profile = _profile(body.profile)
    if not db.scalar(select(Document.id).where(Document.project_id == pid, Document.status == "done").limit(1)):
        raise HTTPException(400, "처리가 끝난 문서가 없습니다. 먼저 자료를 올리세요.")
    h = store.get(db, pid)
    info = store.clean_info(body.info or (h.info if h else store.default_info(project)))
    keys = [k for k in body.sections if k in plan.order_keys(project)]
    if body.sections and not keys:  # 빈 목록은 '전체'다 — 지운 섹션만 골랐는데 문서 전체를 다시 만들면 안 된다
        raise HTTPException(400, "섹션 구성에 없는 섹션이라 다시 만들 수 없습니다. [섹션 구성]을 확인하세요.")

    use_ai = (profile or llm.task_key("draft")) != "none"
    if use_ai:
        capabilities.require("draft", profile)  # 쓸 수 있는 AI 가 없으면 409 — 화면은 [규칙 초안]만 열어 둔다

    def run(s: Session, prog):
        p = s.get(Project, pid)
        step = prog
        if use_ai:  # 규칙 초안(몇 초)을 먼저 버전으로 남겨 바로 검토하게 하고, AI 결과는 끝나면 합친다
            prog(0.02, "규칙 초안 만드는 중")
            first = draft.generate(s, p, info, "none", keys or None)
            ruled = store.save_generated(s, p, first, info, body.author, partial=bool(keys), keep_edits=body.keep_edits,
                                         comment="규칙 초안 — AI 로 다듬는 중")
            prog(0.06, f"{RULES_SAVED} v{ruled.version_no} — AI 로 다듬는 중(그사이 고친 항목은 남습니다)")

            def step(x: float, m: str) -> None:
                prog(0.06 + 0.94 * x, m)
        last, began = llm.latest_call_id(), time.perf_counter()
        results = draft.generate(s, p, info, profile, keys or None, step, fresh=body.fresh)
        # AI 를 도는 사이 화면에서 고친 항목은 늘 남긴다(규칙 초안 단계에서 이미 keep_edits 를 적용했다)
        saved = store.save_generated(s, p, results, info, body.author, partial=bool(keys), keep_edits=use_ai or body.keep_edits)
        questions.sync(s, p)  # 새 초안의 빈 곳으로 전임자 질문함을 맞춘다
        st = store.stats(saved.content)
        ai = sum(1 for r in results if r.generated_by != "rules")
        usage = llm.usage_since(pid, last)
        if ai and (rev := store.revision(s, saved, saved.version_no)):  # 버전 비교에서 모델별 호출 수·사용료·시간을 보인다
            rev.usage = usage | {"seconds": round(time.perf_counter() - began)}
            s.commit()
        return {"message": f"초안 v{saved.version_no} — 항목 {st['items']}개(출처 연결 {st['cited']}) · "
                           f"AI 섹션 {ai}/{len(results)}" + (f" · {saved.generated_with}" if ai else " · 규칙 기반") + _usage_note(usage),
                "version_no": saved.version_no, "usage": usage}

    label = "규칙 기반" if profile == "none" else (profile or llm.task_key("draft"))
    try:
        job = start_job(db, pid, "handover", run, f"인수인계서 초안 대기 중({label})", meta={"sections": len(keys)})
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


class EditIn(BaseModel):
    sections: list[dict] = Field(default_factory=list)
    info: dict | None = None
    title: str = ""
    author: str = ""
    comment: str = ""
    base_version: int | None = None       # 화면이 읽은 버전(다른 곳에서 먼저 저장했으면 409)


@router.put("/projects/{pid}/handover")
def save(pid: int, body: EditIn, db: Session = Depends(get_db)):
    h = _handover_or_404(db, pid)
    payload = {"sections": body.sections, "title": body.title}
    if body.info is not None:
        payload["info"] = body.info
    try:
        store.apply_edit(db, h, payload, body.author, body.comment, body.base_version)
    except store.StaleEdit as e:
        raise HTTPException(409, str(e))
    questions.sync(db, get_project_or_404(db, pid))
    return store.out(db, h) | {"exists": True}


class StatusIn(BaseModel):
    action: str  # approve | publish | acknowledge(후임자 인수 확인) | reopen
    author: str = ""
    comment: str = ""
    base_version: int | None = None
    override: str = ""                    # 확인하지 않은 항목을 남기고 승인하는 사유


@router.get("/projects/{pid}/handover/readiness")
def readiness(pid: int, db: Session = Depends(get_db)):
    """승인 전 점검: 확인하지 않은 검증 필요·충돌·누락(막음)과 참고할 것."""
    open_q = db.scalar(select(func.count(HandoverQuestion.id)).where(HandoverQuestion.project_id == pid,
                                                                     HandoverQuestion.status == "open")) or 0
    return store.readiness(store.mark_stale(db, pid, _handover_or_404(db, pid).content)) | {"questions_open": open_q}


@router.post("/projects/{pid}/handover/status")
def set_status(pid: int, body: StatusIn, db: Session = Depends(get_db)):
    h = _handover_or_404(db, pid)
    try:
        store.set_status(db, h, body.action, body.author, body.comment, body.base_version, body.override)
    except (store.StaleEdit, store.NotReady) as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return store.out(db, h) | {"exists": True}


@router.get("/projects/{pid}/handover/acks")
def ack_status(pid: int, db: Session = Depends(get_db)):
    """후임자의 섹션별 인수 확인(게시한 버전 기준)."""
    return store.ack_status(db, _handover_or_404(db, pid))


class AckIn(BaseModel):
    section_key: str
    by: str = ""
    undo: bool = False


@router.post("/projects/{pid}/handover/acks")
def ack_section(pid: int, body: AckIn, db: Session = Depends(get_db)):
    try:
        return store.ack_section(db, _handover_or_404(db, pid), body.section_key, body.by, body.undo)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/projects/{pid}/handover/versions/{version_no}")
def get_version(pid: int, version_no: int, db: Session = Depends(get_db)):
    h = _handover_or_404(db, pid)
    rev = store.revision(db, h, version_no)
    if rev is None:
        raise HTTPException(404, "그 버전이 없습니다.")
    return {"version_no": rev.version_no, "action": rev.action, "author": rev.author, "comment": rev.comment,
            "created_at": rev.created_at, "content": rev.content, "stats": store.stats(rev.content)}


@router.get("/projects/{pid}/handover/versions")
def list_versions(pid: int, db: Session = Depends(get_db)):
    """버전 목록: 버전마다 어떤 AI 가 썼고 항목·출처가 얼마인지(버전 비교 화면)."""
    h = store.get(db, pid)
    if h is None:
        return {"versions": [], "current": 0, "published": None}
    revs = db.scalars(select(HandoverRevision).where(HandoverRevision.handover_id == h.id).order_by(HandoverRevision.version_no.desc()))
    return {"versions": [store.version_row(r) for r in revs], "current": h.version_no, "published": h.published_version}


@router.get("/projects/{pid}/handover/compare")
def compare_versions(pid: int, a: int, b: int, db: Session = Depends(get_db)):
    """두 버전을 나란히: 항목마다 같음 · 바뀜 · 한쪽에만 있음, 출처가 달라졌는지."""
    h = _handover_or_404(db, pid)
    left, right = store.revision(db, h, a), store.revision(db, h, b)
    if left is None or right is None:
        raise HTTPException(404, "그 버전이 없습니다.")
    return versions.compare(left.content, right.content) | {"a": store.version_row(left), "b": store.version_row(right)}


@router.get("/projects/{pid}/handover/diff")
def diff(pid: int, a: int, b: int = 0, db: Session = Depends(get_db)):
    """버전 비교: a(이전) ↔ b(이후, 0 이면 지금 내용)."""
    h = _handover_or_404(db, pid)
    old = store.revision(db, h, a)
    if old is None:
        raise HTTPException(404, f"v{a} 버전이 없습니다.")
    new = store.revision(db, h, b) if b else None
    if b and new is None:
        raise HTTPException(404, f"v{b} 버전이 없습니다.")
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
    questions.sync(db, get_project_or_404(db, pid))
    return store.out(db, h) | {"exists": True}


@router.get("/projects/{pid}/handover/export")
def export(pid: int, format: str = "hwpx", published: bool = False, db: Session = Depends(get_db)):
    """내려받기: format=hwpx(한글) | md(마크다운). published=true 면 게시한 버전."""
    h = _handover_or_404(db, pid)
    content, _ = store.published_content(db, h) if published else (h.content, "")
    stamp = dt.date.today().strftime("%Y%m%d")
    name = f"{h.title}_{(h.info or {}).get('task') or 'Baton-less'}_{stamp}".replace("/", "_")
    if format == "md":
        return download(to_markdown(h, content, published).encode("utf-8"), f"{name}.md", "text/markdown; charset=utf-8")
    return download(to_hwpx_bytes(h, content, published, _style(db, pid)), f"{name}.hwpx", "application/hwp+zip")


def _for_successor(db: Session, pid: int, current: bool = False):
    """내려받기의 기준: 게시한 버전이 있으면 그 버전, 없으면 지금 내용.
    current=true 면 게시 뒤 다시 만들거나 고친 지금 버전(전임자가 새 버전을 받을 때)."""
    h = _handover_or_404(db, pid)
    content, _ = (h.content, "") if current else store.published_content(db, h)
    published = bool(h.published_version) and not current
    stamp = dt.date.today().strftime("%Y%m%d")
    name = f"{h.title}_{(h.info or {}).get('task') or 'Baton-less'}_{stamp}".replace("/", "_")
    open_q = db.scalar(select(func.count(HandoverQuestion.id)).where(HandoverQuestion.project_id == pid,
                                                                     HandoverQuestion.status == "open")) or 0
    return h, content, published, name, open_q


@router.get("/projects/{pid}/calendar.ics")
def calendar_file(pid: int, current: bool = False, db: Session = Depends(get_db)):
    """업무 달력을 Outlook·구글·네이버 달력에 넣는 iCalendar 파일로."""
    h, content, _, name, _ = _for_successor(db, pid, current)
    text = calendar_ics(content, h.info or {}, f"{(h.info or {}).get('task') or name} 업무 달력")
    return download(text.encode("utf-8"), f"{name}_업무달력.ics", "text/calendar; charset=utf-8")


@router.get("/projects/{pid}/handover/contacts.xlsx")
def contacts_file(pid: int, current: bool = False, db: Session = Depends(get_db)):
    _, content, _, name, _ = _for_successor(db, pid, current)
    return download(contacts_xlsx(content), f"{name}_연락망.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("/projects/{pid}/handover/report")
def report_file(pid: int, format: str = "hwpx", current: bool = False, db: Session = Depends(get_db)):
    """인수인계 완료 보고(기안문) 초안: format=hwpx(한글) | md."""
    h, content, published, name, open_q = _for_successor(db, pid, current)
    version = version_label(h, published)
    ack = store.acknowledgement(db, h)
    if format == "md":
        return download(report_markdown(h, content, version, open_q, ack).encode("utf-8"), f"인수인계_결과_보고_{name}.md",
                        "text/markdown; charset=utf-8")
    return download(report_hwpx(h, content, version, open_q, ack), f"인수인계_결과_보고_{name}.hwpx", "application/hwp+zip")


@router.get("/projects/{pid}/handover/package")
def package_file(pid: int, current: bool = False, db: Session = Depends(get_db)):
    """결과물 묶음 ZIP: 인수인계서(한글·마크다운) · 업무 달력(ICS) · 연락망(엑셀) · 완료 보고(한글) · 업무매뉴얼(만들었으면).
    current=true 면 지금 버전 기준(인수 확인은 게시한 버전의 것이라 넣지 않는다)."""
    h, content, published, name, open_q = _for_successor(db, pid, current)
    latest = manuals.get(db, pid, 0)
    ack = {} if current else store.acknowledgement(db, h)
    return download(package_zip(h, content, published, name, open_q, ack, manuals.out(latest) if latest else None,
                                _style(db, pid)), f"{name}_인수인계_결과물.zip", "application/zip")


_DATE_BITS = re.compile(r"(?:20\d{2}\s*[.\-/년]\s*)?\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*[.일]?\s*(?:\([월화수목금토일]\))?"
                        r"|\d{1,2}\s*월\s*(?:초|중순|중|말|하순|상순)?|\(\s*[월화수목금토일]\s*\)")


def short_title(text: str, limit: int = 30) -> str:
    """달력 칸에 쓸 짧은 제목: 날짜 표현을 빼고 앞부분을 낱말 경계에서 자른다(전체 글은 항목을 누르면 보인다)."""
    t = re.sub(r"\(\s*[~\-–]?\s*\)", "", _DATE_BITS.sub(" ", text))
    t = re.sub(r"\s+", " ", t).strip(" ·,:;-—()[]")
    t = re.sub(r"(^|[·,]\s*)(?:까지|부터|에|경|중)\s+", r"\1", t)  # 날짜를 뺀 자리에 남은 조사
    t = re.sub(r"\s(?:까지|부터)(?=\s)", "", t)
    if len(t) <= limit:
        return t or text[:limit]
    cut = t.rfind(" ", 0, limit)
    return t[:cut if cut > limit // 2 else limit].rstrip(" ,·") + "…"


@router.get("/projects/{pid}/calendar")
def calendar(pid: int, db: Session = Depends(get_db)):
    """연간 업무 달력: 인수인계서 '시기별 할 일' 항목(게시한 버전이 있으면 그 버전)을 달별로."""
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
            entry = {"id": it["id"], "text": it["text"], "title": short_title(it["text"]), "display": d.get("display", ""),
                     "day": d.get("day"), "year": d.get("year"), "recurrence": d.get("recurrence", "once"),
                     "deadline": bool(d.get("deadline")), "flags": it.get("flags", []), "citations": it.get("citations", []),
                     "conflicts": d.get("conflicts", [])}
            ms = [m for m in (d.get("months") or [d.get("month")]) if m]
            if not ms:
                recurring.append(entry)
            for m in ms:
                if 1 <= int(m) <= 12:
                    months[int(m)].append(entry)
    for m in months:
        months[m].sort(key=lambda e: e["day"] or 15)
    return {"basis": basis, "months": months, "recurring": recurring, "today": dt.date.today().isoformat()}


@router.get("/projects/{pid}/successor")
def successor_home(pid: int, db: Session = Depends(get_db)):
    """후임자 홈: 오늘부터 30일 안 할 일(D-day) · 기한 지난 일 · 이번 달·다음 달 할 일 · 현안 · 먼저 인사할 관계자 · 질문함 · 인수 확인 · 읽을 내용."""
    get_project_or_404(db, pid)
    h = store.get(db, pid)
    content, basis = store.published_content(db, h)
    info = (h.info if h else {}) or {}
    today = dt.date.today()
    try:
        handed = dt.date.fromisoformat(info.get("date") or "")
    except ValueError:
        handed = None
    secs = {s["key"]: s for s in (content or {}).get("sections", [])}

    def live(key: str) -> list[dict]:
        return [it for it in secs.get(key, {}).get("items", []) if "missing" not in (it.get("flags") or [])]

    def brief(it: dict, **extra) -> dict:
        flags = [f for f in it.get("flags", []) if it.get("review") != "confirmed" or f in ("missing", "memo_only")]  # 전임자가 확인한 곳은 다시 경고하지 않는다
        return {"id": it["id"], "text": it["text"], "flags": flags, "citations": it.get("citations", [])} | extra

    soon, overdue, months = [], [], {today.month: [], today.month % 12 + 1: []}
    for it in live("schedule"):
        d = it.get("data") or {}
        rec = d.get("recurrence") or "once"
        if is_finished(it["text"]):
            continue
        for m in [m for m in (d.get("months") or [d.get("month")]) if m]:
            if int(m) in months:
                months[int(m)].append(brief(it, display=d.get("display", "")))
            if not d.get("day"):
                continue
            when = upcoming(int(m), d["day"], rec, d.get("year"), today)
            if when and (when - today).days <= 30:
                soon.append(brief(it, display=d.get("display", ""), date=when.isoformat(), d_day=(when - today).days,
                                  deadline=bool(d.get("deadline"))))
            past = overdue_date(int(m), d["day"], rec, d.get("year"), today)
            if past and d.get("deadline"):
                overdue.append(brief(it, display=d.get("display", ""), date=past.isoformat(), days=(today - past).days))
    soon.sort(key=lambda x: x["date"])
    overdue.sort(key=lambda x: x["date"])
    contacts = [brief(it, data={k: (it.get("data") or {}).get(k) for k in ("name", "title", "org", "phones", "emails")})
                for it in live("contacts")][:8]
    qs = questions.listing(db, db.get(Project, pid))["counts"]
    return {"basis": basis, "published": bool(h and h.published_version), "info": info, "start": (handed or today).isoformat(),
            "has_date": bool(handed), "today": today.isoformat(), "soon": soon[:15], "overdue": overdue[:10],
            "sections": [{"key": s["key"], "title": s["title"], "items": [brief(it) for it in s.get("items", [])]} for s in secs.values()],
            "months": [{"month": m, "items": v[:10]} for m, v in months.items()],
            "issues": [brief(it) for it in live("issues")][:8], "contacts": contacts, "questions": qs,
            "acks": store.ack_status(db, h) if h else None, "status": h.status if h else ""}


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


class AIJobIn(BaseModel):
    profile: str | None = None   # 비우면 기능별 AI → 지금 쓰는 AI
    all: bool = False            # 자료 분류: true 면 규칙 확신도와 상관없이 모든 문서(사람이 정한 분류는 제외)


@router.post("/projects/{pid}/classify-ai")
def classify_ai(pid: int, body: AIJobIn, db: Session = Depends(get_db)):
    """자료 분류 AI 보정(작업): 규칙이 '미분류'이거나 확신도가 낮은 문서만 AI 가 다시 판정한다."""
    get_project_or_404(db, pid)
    profile = _profile(body.profile)
    capabilities.require("classify", profile)
    ensure_kinds(db, pid)

    def run(s: Session, prog):
        r = summarize.classify_with_ai(s, pid, profile, prog, only_uncertain=not body.all)
        return {"message": f"AI 분류 — 대상 {r['targets']}개 · 판정 {r['checked']}개 · 바뀜 {len(r['changed'])}개"
                           + (f" · 실패 {len(r['failed'])}개" if r["failed"] else ""), "classify": r}

    try:
        job = start_job(db, pid, "classify", run, "AI 분류 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


@router.get("/documents/{did}/summary")
def get_summary(did: int, db: Session = Depends(get_db)):
    doc = get_document_or_404(db, did)
    return {"summary": (doc.meta or {}).get("summary"), "ai": capabilities.capabilities()["features"]["summary"]}


@router.post("/documents/{did}/summary")
def make_summary(did: int, body: AIJobIn, db: Session = Depends(get_db)):
    """문서 요약(작업 — 결과는 작업의 result.summary, 문서에도 저장). AI 가 없으면 409."""
    doc = get_document_or_404(db, did)
    if doc.status != "done":
        raise HTTPException(400, "처리가 끝난 문서만 요약할 수 있습니다.")
    profile = _profile(body.profile)
    capabilities.require("summary", profile)

    def run(s: Session, prog):
        prog(0.1, f"요약 중: {doc.filename}")
        out = summarize.summarize_document(s, s.get(Document, did), profile)
        return {"message": f"요약 {len(out['points'])}문장 · {out['model']}", "summary": out}

    try:
        job = start_job(db, doc.project_id, "summary", run, "문서 요약 대기 중",
                        meta={"document_id": did, "filename": doc.filename})
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


# ───────────────────────── 질의응답 · 업무매뉴얼 ─────────────────────────

QA_QUEUE = 5  # 한 프로젝트에서 동시에 답하는 중일 수 있는 질문 수(background)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    profile: str | None = None
    background: bool = False  # true 면 작업으로 돌리고 바로 돌려준다(화면을 떠나도 답이 질문 기록에 남는다)


@router.post("/projects/{pid}/qa")
def ask(pid: int, body: AskIn, db: Session = Depends(get_db)):
    """질문에 답한다. background 면 작업(kind qa — 초안·자료 처리 중에도 함께 돈다)으로, 답은 작업의 result.answer."""
    project = get_project_or_404(db, pid)
    profile = _profile(body.profile)
    if (profile or llm.task_key("qa")) != "none":
        capabilities.require("qa", profile)
    question = body.question.strip()
    if not body.background:
        try:
            return qa.answer(db, project, question, profile)
        except ValueError as e:
            raise HTTPException(400, str(e))

    waiting = db.scalar(select(func.count(Job.id)).where(Job.project_id == pid, Job.kind == "qa",
                                                         Job.status.in_(("queued", "running")))) or 0
    if waiting >= QA_QUEUE:  # 질문은 프로젝트 잠금 없이 줄 서므로 한도를 둔다(공개 서버에서 끝없이 쌓이지 않게)
        raise HTTPException(429, f"답하는 중인 질문이 {waiting}개 있습니다. 답이 나온 뒤 다시 물어 주세요.")

    def run(s: Session, prog):
        p = s.get(Project, pid)
        if p is None:
            raise JobFailed("프로젝트가 지워져 답하지 않았습니다.")
        try:
            a = qa.answer(s, p, question, profile, progress=prog)
        except ValueError as e:
            raise JobFailed(str(e)) from e
        return {"message": "답했습니다" if a.get("found") is not False else "자료에서 답을 찾지 못했습니다",
                "answer": jsonable_encoder(a)}  # 작업 결과는 JSON 으로 저장된다(날짜는 글자로)

    job = start_job(db, pid, "qa", run, "질문을 받았습니다", meta={"question": question[:300]})
    return {"job": job_out(job)}


@router.get("/projects/{pid}/qa")
def qa_history(pid: int, before: int | None = None, limit: int = 30, db: Session = Depends(get_db)):
    """질문 기록(새것부터). before: 그 번호보다 앞의 기록(이전 기록 더 보기)."""
    get_project_or_404(db, pid)
    return qa.history(db, pid, max(1, min(limit, 100)), before)


@router.get("/projects/{pid}/qa/stats")
def qa_stats(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    return qa.history_stats(db, pid)


@router.delete("/projects/{pid}/qa")
def qa_clear(pid: int, older_than_days: int | None = None, db: Session = Depends(get_db)):
    """질문 기록 정리: older_than_days 를 주면 그 날 수가 지난 기록만, 없으면 모두 지운다."""
    get_project_or_404(db, pid)
    if older_than_days is not None and older_than_days < 1:
        raise HTTPException(400, "날 수는 1 이상이어야 합니다.")
    return {"deleted": qa.delete_history(db, pid, older_days=older_than_days)}


@router.delete("/qa/{qid}")
def qa_delete(qid: int, db: Session = Depends(get_db)):
    row = db.get(QALog, qid)
    if row is None:
        raise HTTPException(404, "질문 기록이 없습니다.")
    get_project_or_404(db, row.project_id)
    return {"deleted": qa.delete_history(db, row.project_id, ids=[qid])}


class FeedbackIn(BaseModel):
    value: str  # up | down | ""


@router.post("/qa/{qid}/feedback")
def qa_feedback(qid: int, body: FeedbackIn, db: Session = Depends(get_db)):
    row = db.get(QALog, qid)
    if row is None:
        raise HTTPException(404, "질문 기록이 없습니다.")
    get_project_or_404(db, row.project_id)
    row.feedback = body.value if body.value in ("up", "down") else ""
    db.commit()
    return {"ok": True}


# ───────────────────────── 전임자 질문함 ─────────────────────────

def _question_or_404(db: Session, qid: int) -> HandoverQuestion:
    q = db.get(HandoverQuestion, qid)
    if q is None:
        raise HTTPException(404, "질문을 찾을 수 없습니다.")
    get_project_or_404(db, q.project_id)
    return q


@router.get("/projects/{pid}/questions")
def list_questions(pid: int, db: Session = Depends(get_db)):
    """전임자 질문함: 초안의 빈 곳에서 만든 질문(지금 초안에 맞춤) + 후임자 질문."""
    return questions.listing(db, get_project_or_404(db, pid))


class AskPredecessorIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    asked_by: str = ""


@router.post("/projects/{pid}/questions")
def ask_predecessor(pid: int, body: AskPredecessorIn, db: Session = Depends(get_db)):
    q = questions.ask(db, get_project_or_404(db, pid), body.question, body.asked_by)
    return questions.out(q)


class ByIn(BaseModel):
    by: str = ""


@router.post("/qa/{qid}/ask-predecessor")
def ask_from_qa(qid: int, body: ByIn, db: Session = Depends(get_db)):
    """질의응답에서 자료로 답을 얻지 못한 질문을 전임자 질문함에 넣는다."""
    row = db.get(QALog, qid)
    if row is None:
        raise HTTPException(404, "질문 기록이 없습니다.")
    return questions.out(questions.ask(db, get_project_or_404(db, row.project_id), row.question, body.by, qa_log_id=row.id))


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)
    by: str = ""


@router.post("/questions/{qid}/answer")
def answer_question(qid: int, body: AnswerIn, db: Session = Depends(get_db)):
    return questions.out(questions.answer(db, _question_or_404(db, qid), body.answer, body.by))


@router.post("/questions/{qid}/apply")
def apply_answer(qid: int, body: ByIn, db: Session = Depends(get_db)):
    """답을 인수인계서에 반영한다(새 버전)."""
    q = _question_or_404(db, qid)
    try:
        questions.apply(db, db.get(Project, q.project_id), q, body.by)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return questions.out(q)


@router.post("/questions/{qid}/dismiss")
def dismiss_question(qid: int, db: Session = Depends(get_db)):
    return questions.out(questions.dismiss(db, _question_or_404(db, qid)))


class ManualIn(BaseModel):
    level: str = "new"   # new | similar | expert
    note: str = Field(default="", max_length=300)
    profile: str | None = None


@router.post("/projects/{pid}/manual")
def make_manual(pid: int, body: ManualIn, db: Session = Depends(get_db)):
    """후임자 맞춤형 업무매뉴얼(백그라운드 작업 — 새 버전으로 저장하고 결과는 작업의 result.manual)."""
    get_project_or_404(db, pid)
    _handover_or_404(db, pid)
    profile = _profile(body.profile)
    if (profile or llm.task_key("manual")) != "none":
        capabilities.require("manual", profile)

    def run(s: Session, prog):
        prog(0.1, "업무매뉴얼 만드는 중" + ("" if profile == "none" else " (AI)"))
        last, began = llm.latest_call_id(), time.perf_counter()
        m = qa.manual(s, s.get(Project, pid), body.level, body.note, profile)
        usage = llm.usage_since(pid, last) | {"seconds": round(time.perf_counter() - began)} if m["mode"] == "llm" else {}
        row = manuals.save(s, pid, m, usage)
        return {"message": f"업무매뉴얼 v{row.version_no} — 첫 주 {len(m['first_week'])}개 · {len(m['monthly'])}개월",
                "manual": manuals.out(row)}

    try:
        job = start_job(db, pid, "manual", run, "업무매뉴얼 대기 중", meta={"level": body.level})
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


def _manual_or_404(db: Session, pid: int, version_no: int):
    row = manuals.get(db, pid, version_no)
    if row is None:
        raise HTTPException(404, "그 업무매뉴얼 버전이 없습니다.")
    return row


@router.get("/projects/{pid}/manual")
def get_manual(pid: int, db: Session = Depends(get_db)):
    """가장 최근 업무매뉴얼과 버전 목록."""
    get_project_or_404(db, pid)
    rows = manuals.all_rows(db, pid)
    return {"latest": manuals.out(rows[0]) if rows else None, "versions": [manuals.version_row(r) for r in rows]}


@router.get("/projects/{pid}/manual/versions/{version_no}")
def get_manual_version(pid: int, version_no: int, db: Session = Depends(get_db)):
    return manuals.out(_manual_or_404(db, pid, version_no))


@router.get("/projects/{pid}/manual/compare")
def compare_manuals(pid: int, a: int, b: int, db: Session = Depends(get_db)):
    left, right = _manual_or_404(db, pid, a), _manual_or_404(db, pid, b)
    return versions.compare(manuals.as_sections(left), manuals.as_sections(right)) | {"a": manuals.version_row(left), "b": manuals.version_row(right)}


@router.get("/projects/{pid}/manual/export")
def export_manual(pid: int, version: int = 0, format: str = "hwpx", db: Session = Depends(get_db)):
    """업무매뉴얼 내려받기: format=hwpx(한글) | md(마크다운). version 을 비우면 가장 최근 버전."""
    project = get_project_or_404(db, pid)
    row = _manual_or_404(db, pid, version)
    h = store.get(db, pid)
    info = (h.info if h else {}) or {}
    m = manuals.out(row)
    name = f"후임자_업무매뉴얼_{info.get('task') or project.name}_v{row.version_no}_{dt.date.today():%Y%m%d}".replace("/", "_")
    if format == "md":
        return download(manual_markdown(project.name, info, m).encode("utf-8"), f"{name}.md", "text/markdown; charset=utf-8")
    return download(manual_hwpx(project.name, info, m, project.doc_style or None), f"{name}.hwpx", "application/hwp+zip")


# ───────────────────────── 한글 서식(인수인계서·업무매뉴얼 HWPX 의 글꼴·기호) ─────────────────────────
def _style(db: Session, pid: int) -> dict | None:
    p = db.get(Project, pid)
    return (p.doc_style or None) if p else None


def _style_out(db: Session, p: Project) -> dict:
    """지금 서식 · 고를 수 있는 서식(기본 · 개조식 보고서 · 같은 작업공간의 다른 프로젝트에 올린 양식)."""
    from ..convert import hancom

    stmt = select(Project).where(Project.id != p.id).order_by(Project.id.desc())
    if workspace.enabled():
        stmt = stmt.where(Project.owner == workspace.current())
    others, seen = [], set()
    for q in db.scalars(stmt):
        st = q.doc_style or {}
        if st.get("key") != "file":
            continue
        st = doc_style.normalize(st)
        sig = (st["name"], st["source"], st["desc"])
        if sig not in seen:
            seen.add(sig)
            others.append(st | {"project": q.name})
    return {"current": doc_style.normalize(p.doc_style or None), "chosen": bool(p.doc_style), "presets": doc_style.presets(),
            "others": others[:12], "fonts": doc_style.FONTS, "roles": doc_style.ROLE_LABELS,
            "cite_modes": doc_style.CITE_MODES, "hwp_ok": hancom.available()}


@router.get("/projects/{pid}/doc-style")
def get_doc_style(pid: int, db: Session = Depends(get_db)):
    return _style_out(db, get_project_or_404(db, pid))


@router.post("/projects/{pid}/doc-style/learn")
def learn_doc_style(pid: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """양식 파일(HWPX · 한컴오피스가 있으면 HWP)에서 서식만 읽는다. 저장은 하지 않는다([이 서식으로 정하기]가 저장)."""
    get_project_or_404(db, pid)
    data = file.file.read(doc_style.MAX_FILE + 1)
    try:
        return doc_style.learn(data, file.filename or "")
    except doc_style.StyleError as e:
        raise HTTPException(400, str(e))


class DocStyleIn(BaseModel):
    style: dict = Field(default_factory=dict)  # 비우면 기본 서식으로 되돌린다
    doc: str = "handover"  # 견본: handover | manual


@router.put("/projects/{pid}/doc-style")
def set_doc_style(pid: int, body: DocStyleIn, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    p.doc_style = doc_style.normalize(body.style) if body.style else {}
    db.commit()
    return _style_out(db, p)


@router.post("/projects/{pid}/doc-style/sample")
def sample_doc_style(pid: int, body: DocStyleIn, db: Session = Depends(get_db)):
    """견본 한글 파일: 이 프로젝트의 인수인계서(매뉴얼)를, 없으면 모의 내용을 고른 서식으로."""
    p = get_project_or_404(db, pid)
    style = doc_style.normalize(body.style or p.doc_style or None)
    h = store.get(db, pid)
    latest = manuals.get(db, pid, 0) if body.doc == "manual" else None
    data = style_sample(style, "manual" if body.doc == "manual" else "handover", h, manuals.out(latest) if latest else None, p.name)
    kind = "업무매뉴얼" if body.doc == "manual" else "인수인계서"
    return download(data, f"서식_견본_{kind}_{style['name']}.hwpx".replace("/", "_"), "application/hwp+zip")
