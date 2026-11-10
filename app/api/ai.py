"""AI 설정 API: 어떤 AI 를 쓸지(규칙만 · 외부 LLM API · LLM 서버 — 이 PC 바로 실행 · 이 PC/다른 PC 서버) 고르고, API 키를 넣는다.

- 키는 .env 에만 저장하고(app/envfile.py) 화면에는 '설정됨 · 끝 4자리'만 돌려준다.
- 이 PC 브라우저가 아니면 관리자만 바꾼다(app/main.py 의 관리자 확인).
"""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import envfile, keybox, llm, ocr, sysinfo
from ..auth import can_change_settings, same_pc
from ..embed_catalog import memory
from ..llm import capabilities
from ..llm import server_proc
from ..llm.local import LocalLLM, runtime_info
from ..llm.openai_compat import OpenAILLM
from ..settings import get_settings, is_same_pc_url

router = APIRouter()

KEY_HELP = {
    "ANTHROPIC_API_KEY": ("Claude (Anthropic)", "https://platform.claude.com/settings/keys", "sk-ant-"),
    "OPENAI_API_KEY": ("ChatGPT (OpenAI)", "https://platform.openai.com/api-keys", "sk-"),
    "GEMINI_API_KEY": ("Gemini (Google)", "https://aistudio.google.com/apikey", "AIza… 또는 AQ."),  # 새로 만든 키는 AQ. 로 시작
    "BATON_LLM_API_KEY": ("LLM 서버", "", "bl-"),
    "UPSTAGE_API_KEY": ("Upstage (임베딩)", "https://console.upstage.ai/api-keys", "up_"),
}
SERVER_PROFILE = "mypc"  # 화면에서 주소·모델을 바꿀 수 있는 내 PC LLM 서버 프로필


@router.get("/ai/options")
def ai_options():
    """초안·질의응답 화면에서 고를 AI 목록(쓸 수 있는지 함께)."""
    opts = llm.options()
    capabilities.warm_pings()
    for o in opts:
        st = capabilities.model_state(o["key"])
        o["available"], o["reason"] = st.available, st.reason
    return {"active": llm.active_key(), "options": opts, "tasks": {t: llm.task_key(t) for t in llm.TASKS}}


@router.get("/ai/capabilities")
def ai_capabilities():
    """AI 기능별로 지금 쓸 수 있는지 · 쓸 모델 · 못 쓰는 이유 · 대안(화면이 버튼을 잠그고 안내한다)."""
    return capabilities.capabilities()


@router.get("/settings/ai/remote-models")
def remote_models(profile: str = SERVER_PROFILE):
    """내 PC LLM 서버(또는 OpenAI 호환 서버)가 제공하는 모델 목록. 내 PC LLM 서버는 PC 사양 적합성(fit)도 준다."""
    m = llm.get_llm(profile)
    if not isinstance(m, OpenAILLM):
        raise HTTPException(400, "OpenAI 호환 서버 프로필이 아닙니다.")
    base = {"profile": profile, "base_url": m.profile.base_url, "model": m.profile.model}
    try:
        rows = m.list_models()
    except llm.LLMError as e:
        # 서버가 꺼져 있는 것은 흔한 상태라 오류 응답 대신 이유를 실어 보낸다(화면이 그대로 안내)
        return base | {"models": [], "error": str(e)}
    m.ping(force=True)
    return base | {"models": rows}


class ServerIn(BaseModel):
    base_url: str | None = Field(default=None, max_length=300)
    model: str | None = Field(default=None, max_length=200)


@router.put("/settings/ai/server")
def save_server(body: ServerIn, request: Request):
    """내 PC LLM 서버 주소·모델을 .env(BATON_LLM_URL·BATON_LLM_MODEL)에 저장하고 바로 쓴다."""
    fields: dict = {}
    if body.base_url is not None:
        url = body.base_url.strip().rstrip("/")
        if url and not re.match(r"^https?://[\w.\-:\[\]]+(/[\w.\-/]*)?$", url):
            raise HTTPException(400, "서버 주소는 http:// 또는 https:// 로 시작해야 합니다(예: http://192.168.0.10:8100/v1).")
        if url and not url.endswith("/v1"):
            url += "/v1"
        fields["base_url"], env_url = url or "http://127.0.0.1:8100/v1", url
    if body.model is not None:
        model = body.model.strip()
        if model and not re.match(r"^[\w.\-:/]{1,200}$", model):
            raise HTTPException(400, "모델 이름 형식이 올바르지 않습니다.")
        fields["model"] = model
    try:
        if "base_url" in fields:
            envfile.set_value("BATON_LLM_URL", env_url)
        if "model" in fields:
            envfile.set_value("BATON_LLM_MODEL", fields["model"])
    except (ValueError, OSError) as e:
        raise HTTPException(400, f".env 파일에 쓰지 못했습니다: {e}")
    llm.update_profile(SERVER_PROFILE, **fields)
    return _state(request)


def _state(request: Request) -> dict:
    s = get_settings()
    mem = memory()
    capabilities.warm_pings()
    profiles = []
    for key, prof in s.llm.profiles.items():
        m = llm.get_llm(key)
        st = capabilities.model_state(key)
        row = {"key": key, "label": prof.label or key, "kind": prof.kind, "role": prof.role, "external": prof.external, "provider": prof.provider,
               "model": m.model_name, "name": llm.model_name(key), "place": llm.place(prof), "status": m.status(), "info": prof.info.model_dump(), "key_env": prof.api_key_env,
               "active": key == llm.active_key(), "available": st.available, "reason": st.reason,
               "base_url": prof.base_url if prof.provider == "openai" else "", "external_mode": prof.external_mode,
               "same_pc": prof.kind == "server" and is_same_pc_url(prof.base_url),
               "provided": keybox.in_use(prof.api_key_env), "light": prof.light}
        if isinstance(m, LocalLLM):
            row.update(downloaded=m.is_downloaded(), downloaded_mb=round(m.downloaded_mb()), loaded=m.loaded,
                       fits=mem["pc_class"] >= (prof.info.min_ram_gb or 8), context=m.context_limit, measure=m.measure)
        profiles.append(row)
    keys = []
    for name, used_by in envfile.key_names().items():
        label, url, prefix = KEY_HELP.get(name, (name, "", ""))
        keys.append({"name": name, "label": label, "url": url, "prefix": prefix, "used_by": used_by,
                     # 제공 키로 채운 자리는 '내 키 없음'으로 보이고 끝자리도 보이지 않는다(운영자의 키)
                     "set": bool(envfile.masked(name)) and not keybox.in_use(name),
                     "masked": "" if keybox.in_use(name) else envfile.masked(name), "provided": keybox.in_use(name)})
    tasks = [{"key": t, "label": label, "profile": llm.task_key(t), "source": llm.task_source(t),
              "config": (s.llm.tasks or {}).get(t) or ""} for t, label in llm.TASKS.items()]
    return {"active": llm.active_key(), "config_default": s.llm.active, "profiles": profiles, "keys": keys, "tasks": tasks,
            "can_edit": can_change_settings(request), "offline": s.app.offline,
            "env_path": str(envfile.ENV_PATH), "runtime": runtime_info(), "memory": mem,
            "calls_per_hour": s.llm.calls_per_hour, "capabilities": capabilities.capabilities(), "provided": keybox.info(),
            "server_profile": SERVER_PROFILE}


@router.get("/settings/ai")
def ai_settings(request: Request):
    return _state(request)


@router.get("/settings/ai/server/process")
def server_process():
    """이 PC 의 LLM 서버(llm-server/)가 켜져 있는지 · 켜는 중인지 · Ollama 가 있는지."""
    return server_proc.status()


@router.post("/settings/ai/server/{action}")
def server_power(action: str, request: Request):
    """[서버 켜기]·[서버 끄기]: 이 PC 에서 연 화면만(다른 PC·터널에서는 이 PC 의 프로그램을 띄우지 않는다)."""
    if action not in ("start", "stop"):
        raise HTTPException(404, "start · stop 만 있습니다.")
    if not same_pc(request):
        raise HTTPException(403, "LLM 서버는 이 PC 에서 연 화면에서만 켜고 끕니다.")
    try:
        return server_proc.start() if action == "start" else server_proc.stop()
    except (RuntimeError, OSError) as e:
        raise HTTPException(400, str(e))


class ProvidedIn(BaseModel):
    code: str = Field(default="", max_length=200)


@router.put("/settings/ai/provided")
def use_provided(body: ProvidedIn, request: Request):
    """제공 키 코드를 넣는다: 맞으면 .env 에 코드를 저장하고 키가 없는 API 에 운영자의 키를 쓴다. 빈 값이면 끈다."""
    try:
        names = keybox.unlock(body.code) if body.code.strip() else keybox.lock()
    except ValueError as e:
        raise HTTPException(400, str(e))
    for name in names:
        llm.reset_clients(name)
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
    keybox.apply()  # 내 키를 지우면 제공 키(코드를 넣어 두었으면)가 다시 그 자리를 채운다
    llm.reset_clients(body.name)
    return _state(request)


class ActiveIn(BaseModel):
    key: str | None = None
    keep_tasks: bool = False   # 기본: 기능별 AI 도 모두 새로 고른 AI 를 따른다(연결 방식과 기능별 AI 가 어긋나 보이지 않게)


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


@router.put("/settings/ai/tasks/follow")
def follow_tasks(request: Request):
    """기능별 AI 를 모두 '지금 쓰는 AI 따름'으로 되돌린다."""
    changed = llm.follow_active()
    return _state(request) | {"tasks_changed": [llm.TASKS[t] for t in changed]}


@router.put("/settings/ai/active")
def choose(body: ActiveIn, request: Request):
    try:
        llm.set_active(body.key)
    except llm.LLMError as e:
        raise HTTPException(400, str(e))
    changed = [] if body.keep_tasks else llm.follow_active()
    return _state(request) | {"tasks_changed": [llm.TASKS[t] for t in changed]}


# ───────────────────────── 이 PC 진단 · OCR ─────────────────────────

@router.get("/settings/diagnosis")
def diagnosis():
    """CPU·메모리·GPU·디스크 → 검색 모델·OCR·글쓰기 AI 권장, 받아 둔 모델 용량(app/sysinfo.py)."""
    return sysinfo.diagnose()


class OcrIn(BaseModel):
    engine: str


@router.put("/settings/ocr")
def choose_ocr(body: OcrIn):
    try:
        ocr.set_engine(body.engine)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return ocr.status()


@router.post("/settings/ocr/{engine}/download")
def download_ocr(engine: str):
    """OCR 모델 받기(빠름 18MB · 정확 101MB). 받은 뒤 바로 불러 써 보지는 않는다."""
    if engine not in ocr.ENGINES:
        raise HTTPException(404, "없는 OCR 엔진입니다.")
    try:
        ocr.download(engine)
    except Exception as e:  # noqa: BLE001 — 오프라인·네트워크
        raise HTTPException(400, str(e))
    return ocr.status()


@router.delete("/settings/ocr/{engine}/files")
def delete_ocr(engine: str):
    if engine not in ocr.ENGINES:
        raise HTTPException(404, "없는 OCR 엔진입니다.")
    if ocr.engine_name() == engine:
        raise HTTPException(400, "지금 쓰는 엔진의 모델은 지울 수 없습니다(다른 엔진을 고른 뒤 지우세요).")
    return {"freed_mb": ocr.remove(engine), **ocr.status()}
