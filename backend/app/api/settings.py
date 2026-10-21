"""모델 설정(프로필 전환·연결 시험), 사용 기록(감사 로그), 데모 초기화 API."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..embed.providers import EmbeddingError, build_embedder
from ..llm.base import LLMError
from ..llm.registry import build_provider
from ..models import AuditLog, Project
from ..services.ingest import _embed_pending
from ..services.jobs import JobBusy, start_job
from ..services.runtime import active_embed_key, active_llm_key, set_setting
from .common import actor
from .projects import _job_out

router = APIRouter(prefix="/api")


@router.get("/settings")
def get_app_settings(db: Session = Depends(get_db)):
    s = get_settings()
    llm = []
    for key, p in s.llm.profiles.items():
        configured = p.provider == "none" or not p.api_key_env or bool(p.api_key)
        llm.append({"key": key, "label": p.label or key, "provider": p.provider, "model": p.model,
                    "base_url": p.base_url, "external": p.external, "configured": configured,
                    "api_key_env": p.api_key_env})
    emb = [{"key": k, "label": p.label or k, "provider": p.provider, "model": p.model, "dim": p.dim,
            "configured": not p.api_key_env or bool(p.api_key)} for k, p in s.embedding.profiles.items()]
    return {
        "llm": {"active": active_llm_key(db), "fallback": s.llm.fallback, "profiles": llm},
        "embedding": {"active": active_embed_key(db), "profiles": emb},
        "pii": s.pii.model_dump(),
        "app": {"name": s.app.name, "access_code": bool(s.app.access_code), "ai_calls_per_hour": s.app.ai_calls_per_hour},
        "handover_sections": [t.model_dump() for t in s.handover.sections],
    }


class SettingsIn(BaseModel):
    llm_active: str | None = None
    embed_active: str | None = None


@router.put("/settings")
def put_settings(body: SettingsIn, db: Session = Depends(get_db), who: str = Depends(actor)):
    s = get_settings()
    if body.llm_active is not None:
        if body.llm_active not in s.llm.profiles:
            raise HTTPException(400, "알 수 없는 LLM 프로필입니다.")
        set_setting(db, "llm.active", body.llm_active)
    if body.embed_active is not None:
        if body.embed_active not in s.embedding.profiles:
            raise HTTPException(400, "알 수 없는 임베딩 프로필입니다.")
        set_setting(db, "embedding.active", body.embed_active)
    db.add(AuditLog(action="settings", actor=who, detail=body.model_dump(exclude_none=True)))
    db.commit()
    return get_app_settings(db)


class TestIn(BaseModel):
    kind: str = "llm"
    profile: str


@router.post("/settings/test")
def test_profile(body: TestIn):
    s = get_settings()
    try:
        if body.kind == "embedding":
            p = s.embedding.profiles.get(body.profile)
            if p is None:
                raise HTTPException(400, "알 수 없는 프로필")
            e = build_embedder(body.profile, p)
            if not e.enabled:
                return {"ok": True, "message": "임베딩 미사용 — 키워드 검색만 사용합니다."}
            vec = e.embed_query("연결 시험")
            return {"ok": True, "message": f"정상 (차원 {len(vec)})"}
        p = s.llm.profiles.get(body.profile)
        if p is None:
            raise HTTPException(400, "알 수 없는 프로필")
        return {"ok": True, "message": build_provider(body.profile, p, 60).ping()}
    except (LLMError, EmbeddingError) as e:
        return {"ok": False, "message": str(e)}


@router.post("/settings/reembed")
def reembed(project_id: int, db: Session = Depends(get_db)):
    """임베딩 모델을 바꾼 뒤 기존 청크의 벡터를 다시 계산한다."""
    settings = get_settings()
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트가 없습니다.")
    try:
        job = start_job(db, project_id, "embed", lambda s, prog: {"embedded": _embed_pending(s, settings, project_id, prog)}, "임베딩 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": _job_out(job)}


@router.get("/audit")
def audit(limit: int = 100, action: str | None = None, project_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 500))
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if project_id:
        stmt = stmt.where(AuditLog.project_id == project_id)
    return [{"id": a.id, "at": a.at.isoformat(), "actor": a.actor, "action": a.action, "project_id": a.project_id, "detail": a.detail}
            for a in db.scalars(stmt)]


@router.get("/usage")
def usage(db: Session = Depends(get_db)):
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "llm_call", AuditLog.at >= since)).all()
    by: dict[str, dict] = {}
    for r in rows:
        k = r.detail.get("profile", "?")
        b = by.setdefault(k, {"profile": k, "calls": 0, "input_tokens": 0, "output_tokens": 0, "pii_replaced": 0})
        b["calls"] += 1
        b["input_tokens"] += r.detail.get("input_tokens") or 0
        b["output_tokens"] += r.detail.get("output_tokens") or 0
        b["pii_replaced"] += r.detail.get("pii_replaced") or 0
    hour = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
    last_hour = db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "llm_call", AuditLog.at >= hour))
    return {"last_24h": list(by.values()), "last_hour": last_hour, "limit_per_hour": get_settings().app.ai_calls_per_hour}


@router.post("/demo/reset")
def demo_reset(db: Session = Depends(get_db)):
    from ..services.demo import load_demo
    try:
        pid = load_demo(db, force=True)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    return {"project_id": pid}
