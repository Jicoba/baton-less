"""LLM 모델 API: 모델 목록·상태 · 고르기 · 이 PC 모델 내려받기/지우기 · 연결 시험 · 호출 기록.

관리자 화면 [LLM 모델]이 쓴다. 연결 시험은 외부 API 를 실제로 호출하므로 사용료가 들고, 시간당 한도(llm.calls_per_hour)를 따른다.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import llm
from ..db import get_db
from ..embed_catalog import memory
from ..jobs import JobBusy, job_out, running_exclusive, start_job
from ..llm.local import LocalLLM
from ..models import Job, LLMCall
from ..pii import TYPE_LABELS
from ..settings import get_settings

router = APIRouter(prefix="/llm")


def _profile_out(key: str, mem: dict) -> dict:
    s = get_settings()
    prof = s.llm.profiles[key]
    m = llm.get_llm(key)
    out = {
        "key": key, "label": prof.label or key, "provider": prof.provider, "kind": prof.kind, "external": prof.external,
        "model": m.model_name, "status": m.status(), "loaded": m.loaded, "info": prof.info.model_dump(),
        "active": key == llm.active_key(), "fallback": key in s.llm.fallback, "key_env": prof.api_key_env,
        "base_url": prof.base_url, "measure": m.measure,
    }
    if isinstance(m, LocalLLM):
        need = prof.info.min_ram_gb or 8
        out.update(dir=str(m.dir), downloaded_mb=round(m.downloaded_mb()), max_context=prof.max_context,
                   fits=mem["pc_class"] >= need, chat_format=prof.chat_format)
    return out


def _state(db: Session) -> dict:
    s = get_settings()
    mem = memory()
    recent = db.scalars(select(LLMCall).order_by(LLMCall.id.desc()).limit(20)).all()
    return {
        "active": llm.active_key(), "config_default": s.llm.active, "overridden": llm.active_key() != s.llm.active,
        "fallback": s.llm.fallback, "offline": s.app.offline, "calls_per_hour": s.llm.calls_per_hour,
        "restore_types": [TYPE_LABELS.get(t, t) for t in s.pii.llm_restore_types], "memory": mem,
        "profiles": [_profile_out(k, mem) for k in s.llm.profiles],
        "recent": [{"at": c.at, "profile": c.profile, "model": c.model, "task": c.task, "external": c.external, "ok": c.ok,
                    "error": c.error, "input_tokens": c.input_tokens, "output_tokens": c.output_tokens,
                    "cached_tokens": c.cached_tokens, "cost_usd": c.cost_usd, "from_cache": c.from_cache,
                    "elapsed_ms": c.elapsed_ms, "pii_replaced": c.pii_replaced} for c in recent],
        "job": job_out(db.scalar(select(Job).where(*running_exclusive()).order_by(Job.id.desc()))),
    }


@router.get("")
def llm_state(db: Session = Depends(get_db)):
    return _state(db)


class ActiveIn(BaseModel):
    key: str | None = None  # None 이면 설정 파일(LLM_ACTIVE) 기본값으로 되돌린다


@router.put("/active")
def choose(body: ActiveIn, db: Session = Depends(get_db)):
    try:
        llm.set_active(body.key)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    return _state(db)


def _local(key: str) -> LocalLLM:
    if key not in get_settings().llm.profiles:
        raise HTTPException(404, "없는 모델입니다.")
    m = llm.get_llm(key)
    if not isinstance(m, LocalLLM):
        raise HTTPException(400, "이 PC 에서 실행하는 모델이 아닙니다.")
    return m


@router.post("/{key}/download")
def download(key: str, db: Session = Depends(get_db)):
    """이 PC 모델 파일을 내려받고 불러 둔다(백그라운드 작업)."""
    m = _local(key)

    def run(_s: Session, prog):
        m.ensure_ready(prog)
        return {"message": f"{m.profile.label} 준비 완료({m.downloaded_mb():,.0f}MB, 불러오기 {m.measure.get('load_s', '-')}초)"}

    try:
        job = start_job(db, None, "llm_download", run, f"{m.profile.label} 내려받기 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


@router.post("/{key}/unload")
def unload(key: str, db: Session = Depends(get_db)):
    """불러 둔 이 PC 모델을 메모리에서 내린다."""
    _local(key).unload()
    return _state(db)


@router.delete("/{key}/files")
def delete_files(key: str, db: Session = Depends(get_db)):
    """내려받은 모델 파일을 지워 디스크를 비운다(지금 쓰는 모델은 지울 수 없다)."""
    m = _local(key)
    if key == llm.active_key():
        raise HTTPException(400, "지금 쓰는 모델은 지울 수 없습니다. 다른 모델로 바꾼 뒤 지우세요.")
    m.delete_files()
    return _state(db)


class TestIn(BaseModel):
    profile: str | None = None  # 비우면 지금 쓰는 모델
    prompt: str = Field(default="공공기관 업무 인수인계서에 꼭 들어가야 할 항목 세 가지를 한 줄씩 쓰세요.", max_length=4000)
    system: str = Field(default="당신은 공공기관 업무 인수인계를 돕는 도우미입니다. 한국어로 짧게 답하세요.", max_length=4000)
    max_tokens: int = Field(default=300, ge=1, le=4000)


@router.post("/test")
def test(body: TestIn):
    """연결 시험: 고른 모델에 짧게 묻고 답·걸린 시간·토큰·가명처리해 보낸 글을 보여 준다(폴백 없이 그 모델만)."""
    key = body.profile or llm.active_key()
    if key not in get_settings().llm.profiles:
        raise HTTPException(404, "없는 모델입니다.")
    try:
        r = llm.generate(body.prompt, system=body.system, max_tokens=body.max_tokens, profile=key, task="연결 시험",
                         fallback=False)
    except llm.LLMUnavailable as e:
        raise HTTPException(400, str(e))
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    return {"text": r.text, "profile": r.profile, "model": r.model, "kind": r.kind, "external": r.external,
            "elapsed_ms": r.elapsed_ms, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
            "pii_replaced": r.pii_replaced, "sent": r.sent if r.external else [], "extra": r.extra}
