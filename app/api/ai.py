"""AI 설정 API: 어떤 AI 를 쓸지(규칙만 · 이 PC 공통기반 모델 · 상용 API) 고르고, 상용 API 키를 넣는다.

- 키는 .env 에만 저장하고(app/envfile.py) 화면에는 '설정됨 · 끝 4자리'만 돌려준다.
- 관리자 코드(APP_ADMIN_CODE)를 정한 공개 서버에서는 관리자만 바꾼다(app/main.py 의 관리자 확인).
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import envfile, llm
from ..embed_catalog import memory
from ..llm.local import LocalLLM, runtime_info
from ..settings import get_settings

router = APIRouter()

KEY_HELP = {
    "ANTHROPIC_API_KEY": ("Claude (Anthropic)", "https://platform.claude.com/settings/keys", "sk-ant-"),
    "OPENAI_API_KEY": ("ChatGPT (OpenAI)", "https://platform.openai.com/api-keys", "sk-"),
    "UPSTAGE_API_KEY": ("Upstage (임베딩)", "https://console.upstage.ai/api-keys", "up_"),
}


@router.get("/ai/options")
def ai_options():
    """초안·질의응답 화면에서 고를 AI 목록."""
    return {"active": llm.active_key(), "options": llm.options(), "tasks": {t: llm.task_key(t) for t in llm.TASKS}}


def _state(request: Request) -> dict:
    from ..main import is_admin

    s = get_settings()
    mem = memory()
    profiles = []
    for key, prof in s.llm.profiles.items():
        m = llm.get_llm(key)
        row = {"key": key, "label": prof.label or key, "kind": prof.kind, "external": prof.external, "provider": prof.provider,
               "model": m.model_name, "status": m.status(), "info": prof.info.model_dump(), "key_env": prof.api_key_env,
               "active": key == llm.active_key()}
        if isinstance(m, LocalLLM):
            row.update(downloaded=m.is_downloaded(), downloaded_mb=round(m.downloaded_mb()), loaded=m.loaded,
                       fits=mem["pc_class"] >= (prof.info.min_ram_gb or 8), context=m.context_limit, measure=m.measure)
        profiles.append(row)
    keys = []
    for name, used_by in envfile.key_names().items():
        label, url, prefix = KEY_HELP.get(name, (name, "", ""))
        keys.append({"name": name, "label": label, "url": url, "prefix": prefix, "used_by": used_by,
                     "set": bool(envfile.masked(name)), "masked": envfile.masked(name)})
    tasks = [{"key": t, "label": label, "profile": llm.task_key(t), "source": llm.task_source(t),
              "config": (s.llm.tasks or {}).get(t) or ""} for t, label in llm.TASKS.items()]
    return {"active": llm.active_key(), "config_default": s.llm.active, "profiles": profiles, "keys": keys, "tasks": tasks,
            "can_edit": is_admin(request), "admin_required": bool(s.app.admin_code), "offline": s.app.offline,
            "env_path": str(envfile.ENV_PATH), "runtime": runtime_info(), "memory": mem,
            "calls_per_hour": s.llm.calls_per_hour}


@router.get("/settings/ai")
def ai_settings(request: Request):
    return _state(request)


class KeyIn(BaseModel):
    name: str
    value: str = Field(default="", max_length=400)


@router.put("/settings/ai/key")
def save_key(body: KeyIn, request: Request):
    """API 키를 .env 에 저장하고 바로 쓴다(빈 값이면 지운다)."""
    try:
        envfile.set_value(body.name, body.value)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(500, f".env 파일에 쓰지 못했습니다: {e}")
    llm.reset_clients(body.name)
    return _state(request)


class ActiveIn(BaseModel):
    key: str | None = None


class TaskIn(BaseModel):
    task: str
    key: str | None = None   # 비우면 설정 파일(llm.tasks) → 지금 쓰는 AI 를 따른다


@router.put("/settings/ai/task")
def choose_task(body: TaskIn, request: Request):
    """기능별 AI(초안 · 검토 · 질의응답 · 업무매뉴얼)를 고른다."""
    try:
        llm.set_task(body.task, body.key or None)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    return _state(request)


@router.put("/settings/ai/active")
def choose(body: ActiveIn, request: Request):
    try:
        llm.set_active(body.key)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    return _state(request)
