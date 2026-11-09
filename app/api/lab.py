"""기능 시험실 · 초안 AI 검토 API.

  GET  /projects/{pid}/lab            시험실 준비 정보(기능 · 섹션 · 데모 정답셋 질문 · 고를 모델 · 최근 시험)
  POST /projects/{pid}/lab/run        기능 하나를 모델 여러 개로 시험(작업 — 결과는 작업의 result.runs)
  POST /projects/{pid}/handover/review  초안 AI 검토(작업 — 결과는 작업의 result.review, 저장하지 않는 제안)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import llm
from ..llm import capabilities
from ..db import get_db
from ..handover import lab, review, store
from ..jobs import JobBusy, job_out, start_job
from ..models import Job, Project
from ..settings import get_settings
from .common import get_project_or_404

router = APIRouter()


@router.get("/projects/{pid}/lab")
def lab_info(pid: int, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    h = store.get(db, pid)
    sections = [{"key": s.key, "title": s.title, "mode": s.mode, "cpu": s.cpu, "golds": len(lab.section_golds(s.key))
                 if project.is_demo else 0} for s in get_settings().handover.sections]
    tasks = {t: {"profile": llm.task_key(t), "source": llm.task_source(t)} for t in llm.TASKS}
    profiles = []
    for o in llm.options():
        if o["kind"] == "none":
            continue
        st = capabilities.model_state(o["key"])  # 쓸 수 없는 모델(키 없음·서버 응답 없음)은 화면에서 고를 수 없다
        profiles.append(o | {"device": lab.device_of(o["key"]), "available": st.available, "reason": st.reason})
    return {"features": lab.FEATURES, "sections": sections, "demo": bool(project.is_demo),
            "questions": lab.gold_questions() if project.is_demo else [], "profiles": profiles, "tasks": tasks,
            "has_handover": bool(h and (h.content or {}).get("sections")), "runs": _recent(db, pid)}


def _recent(db: Session, pid: int, limit: int = 12) -> list[dict]:
    rows = db.scalars(select(Job).where(Job.project_id == pid, Job.kind == "lab").order_by(Job.id.desc()).limit(limit)).all()
    out = []
    for j in rows:
        r = j.result or {}
        out.append({"id": j.id, "status": j.status, "message": j.message, "created_at": j.created_at,
                    "feature": r.get("feature", ""), "feature_label": r.get("feature_label", ""), "params": r.get("params", {}),
                    "profiles": [x.get("label") for x in r.get("runs", [])]})
    return out


class LabIn(BaseModel):
    feature: str
    profiles: list[str] = Field(min_length=1, max_length=lab.MAX_PROFILES)
    section: str = ""
    question: str = Field(default="", max_length=1000)
    level: str = "new"
    note: str = Field(default="", max_length=300)


@router.post("/projects/{pid}/lab/run")
def lab_run(pid: int, body: LabIn, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    if body.feature not in lab.FEATURES:
        raise HTTPException(400, "알 수 없는 기능입니다.")
    if body.feature in ("review", "manual") and store.get(db, pid) is None:
        raise HTTPException(400, "인수인계서 초안을 먼저 만들어 주세요(검토·업무매뉴얼은 초안을 씁니다).")
    if body.feature == "draft" and body.section not in {s.key for s in get_settings().handover.sections}:
        raise HTTPException(400, "시험할 섹션을 고르세요.")
    if body.feature == "qa" and len(body.question.strip()) < 2:
        raise HTTPException(400, "질문을 넣으세요.")
    params = body.model_dump(exclude={"feature", "profiles"})

    def run(s: Session, prog):
        return lab.run(s, s.get(Project, pid), body.feature, body.profiles, params, prog)

    try:
        job = start_job(db, pid, "lab", run, f"기능 시험 대기 중({lab.FEATURES[body.feature]})",
                        meta={"feature": body.feature, "title": lab.FEATURES[body.feature]})
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


@router.get("/projects/{pid}/lab/runs/{job_id}")
def lab_result(pid: int, job_id: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    j = db.get(Job, job_id)
    if j is None or j.project_id != pid or j.kind != "lab":
        raise HTTPException(404, "시험 기록이 없습니다.")
    return job_out(j)


class ReviewIn(BaseModel):
    section: str = ""
    profile: str | None = None   # 비우면 기능별 설정(review), 'none' 이면 규칙만


@router.post("/projects/{pid}/handover/review")
def review_draft(pid: int, body: ReviewIn, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    if store.get(db, pid) is None:
        raise HTTPException(404, "아직 인수인계서 초안이 없습니다.")
    profile = body.profile or None
    if profile not in (None, "none") and profile not in get_settings().llm.profiles:
        raise HTTPException(400, f"config.yaml 에 없는 LLM 프로필입니다: {profile}")
    if (profile or llm.task_key("review")) != "none":
        capabilities.require("review", profile)

    def run(s: Session, prog):
        r = review.review(s, s.get(Project, pid), body.section or None, profile, prog)
        c = r["counts"]
        return {"message": f"검토 {len(r['items'])}개 — 맞음 {c['ok']} · 일부 {c['partial']} · 근거 없음 {c['unsupported']}"
                           f" · 출처 없음 {c['uncited']}" + (f" · {r['model']}" if r["model"] else " · 규칙 대조"), "review": r}

    try:
        job = start_job(db, pid, "review", run, "초안 검토 대기 중", meta={"section": body.section})
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}
