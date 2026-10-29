"""Baton LLM 서버 — 내 PC(GPU)에 올린 모델을 OpenAI 호환 API 로 제공한다.

  GET  /                       상태 화면(이 PC 에서 열거나 키를 넣어 연다)
  GET  /health                 살아 있는지 · 엔진 · 설치·불러온 모델 수 · PID (인증 없음, 모델 이름은 주지 않음)
  POST /shutdown               `baton-llm stop` 이 정상 종료를 요청(data/stop-<포트>.token 의 열쇠가 있어야 — 터널 요청은 열쇠가 없다)
  GET  /v1/models              쓸 수 있는 모델(설치됨 + 이 PC 에서 돌 수 있음) — fit·용량·계열을 덧붙인다
  POST /v1/chat/completions    OpenAI 형식 대화(스트리밍 포함). 동시 실행 MAX_CONCURRENT, 대기 MAX_QUEUE
  /admin/*                     상태 · 모델 받기 · 불러오기 · 내리기 · 기본 모델 · 지우기 · 시험 (이 PC 또는 API 키)

보안: API 키(LLM_SERVER_API_KEYS)를 정하면 /v1 은 늘 키가 필요하다(터널은 접속이 127.0.0.1 로 보이므로 주소를 믿지 않는다).
키가 없으면 이 PC 에서 온 요청(프록시 머리글 없음)만 받는다. 요청 본문·응답은 저장하지 않고 통계만 남긴다.
"""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import logging
import os
import socket
import time
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .catalog import Catalog, describe, judge
from .config import ROOT, get_settings, read_state, write_state
from .engines import EngineError, OllamaEngine, OpenAICompatEngine
from .hardware import detect

log = logging.getLogger("baton-llm")
WEB = ROOT / "web"
FORWARD_HEADERS = ("x-forwarded-for", "forwarded", "cf-connecting-ip", "x-real-ip")
STARTED = time.time()


class Runtime:
    """실행 중 상태: 엔진 · 카탈로그 · 대기열 · 요청 기록 · 모델 받기 진행."""

    def __init__(self):
        s = get_settings()
        self.settings = s
        self.catalog = Catalog(s.catalog_path)
        self.engine = (OpenAICompatEngine(s.engine_url, s.engine_api_key, s.timeout_sec) if s.engine == "openai"
                       else OllamaEngine(s.ollama_url, s.timeout_sec))
        self.sem = asyncio.Semaphore(s.max_concurrent)
        self.waiting = 0
        self.active = 0
        self.log: deque[dict] = deque(maxlen=200)
        self.pulls: dict[str, dict] = {}
        self.started = time.time()


rt: Runtime | None = None


def runtime() -> Runtime:
    global rt
    if rt is None:
        rt = Runtime()
    return rt


@asynccontextmanager
async def lifespan(_app: FastAPI):
    runtime()
    yield


app = FastAPI(title="Baton LLM 서버", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=WEB), name="static")


# ───────────────────────── 인증 ─────────────────────────

def _token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-api-key", "").strip()


def is_local(request: Request) -> bool:
    """이 PC 에서 직접 온 요청인가(터널·프록시를 거치면 머리글이 붙으므로 아니다)."""
    if any(h in request.headers for h in FORWARD_HEADERS):
        return False
    host = request.client.host if request.client else ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host in ("localhost", "testclient")


def key_ok(request: Request) -> bool:
    token = _token(request)
    return bool(token) and any(hmac.compare_digest(token.encode(), k.encode()) for k in runtime().settings.api_keys)


def require_api(request: Request) -> None:
    keys = runtime().settings.api_keys
    if keys:
        if not key_ok(request):
            raise HTTPException(401, "API 키가 필요합니다(Authorization: Bearer <키>).")
    elif not is_local(request):
        raise HTTPException(403, "API 키 없이 켠 서버는 이 PC 에서만 쓸 수 있습니다(.env 의 LLM_SERVER_API_KEYS 를 정하세요).")


def require_admin(request: Request) -> None:
    if is_local(request) or key_ok(request):
        return
    raise HTTPException(401, "관리 기능은 이 PC 에서 열거나 API 키를 넣어야 합니다.")


@app.exception_handler(EngineError)
async def engine_error(_request: Request, exc: EngineError):
    return JSONResponse({"error": {"message": str(exc), "type": "engine_error"}, "detail": str(exc)}, status_code=exc.status)


# ───────────────────────── 모델 ─────────────────────────

async def _models() -> tuple[dict, dict]:
    r = runtime()
    try:
        installed = await r.engine.installed()
    except EngineError:
        installed = {}
    try:
        running = await r.engine.running()
    except EngineError:
        running = {}
    return installed, running


def _describe(model_id: str, installed: dict, running: dict) -> dict:
    r = runtime()
    inst = installed.get(model_id)
    size_gb = (inst or {}).get("size", 0) / 1024**3
    params = _params_b((inst or {}).get("details", {}).get("parameter_size", ""))
    e = r.catalog.entry_for(model_id, size_gb=round(size_gb, 2), params_b=params)
    return describe(e, detect(), inst, running.get(model_id))


def _params_b(text: str) -> float:
    try:
        return float(text.upper().rstrip("B")) if text else 0.0
    except ValueError:
        return 0.0


def _allowed(d: dict) -> tuple[bool, str]:
    s = runtime().settings
    if d["fit"] == "no" and not s.allow_oversize:
        return False, f"이 PC 에서 돌릴 수 없는 모델입니다 — {d['fit_reason']}"
    if d["fit"] == "partial" and not s.allow_partial:
        return False, "일부 CPU 로 도는 모델은 막아 두었습니다(.env ALLOW_PARTIAL=true 로 허용)."
    return True, ""


def default_model(installed: dict) -> str:
    s, st = runtime().settings, read_state()
    for name in (st.get("default_model"), s.default_model):
        if name and name in installed:
            return name
    rec = [e.id for e in runtime().catalog.entries.values() if e.recommended and e.id in installed]
    return rec[0] if rec else next(iter(installed), "")


@app.get("/health")
async def health():
    r = runtime()
    try:
        version = await r.engine.version()
        installed, running = await _models()
        ok = True
    except EngineError as e:
        version, installed, running, ok = str(e), {}, {}, False
    return {"ok": ok, "engine": r.engine.name, "engine_version": version, "installed": len(installed),
            "loaded": len(running), "busy": r.active, "waiting": r.waiting, "version": __version__,
            "pid": os.getpid(), "started": STARTED}


@app.post("/shutdown")
async def shutdown(request: Request):
    """`baton-llm stop` — Ctrl+C 와 같은 정상 종료. 서버가 켤 때 이 PC 에 써 둔 열쇠가 맞아야 한다(Ollama 는 따로 둔다)."""
    server, token = getattr(app.state, "server", None), getattr(app.state, "stop_token", "")
    if server is None or not token:
        return JSONResponse({"detail": "이 실행 방식에서는 끌 수 없습니다."}, status_code=409)
    if not hmac.compare_digest(request.headers.get("x-baton-stop", ""), token):
        return JSONResponse({"detail": "이 PC 에서 `uv run baton-llm stop` 으로만 끌 수 있습니다."}, status_code=403)
    server.should_exit = True
    return {"ok": True, "pid": os.getpid()}


@app.get("/v1/models")
async def list_models(request: Request):
    require_api(request)
    installed, running = await _models()
    default = default_model(installed)
    data = []
    for name in installed:
        d = _describe(name, installed, running)
        if not _allowed(d)[0]:
            continue
        data.append({"id": name, "object": "model", "created": int(runtime().started), "owned_by": d["family"] or "local",
                     "label": d["label"], "family": d["family"], "gov": d["gov"], "params_b": d["params_b"],
                     "quant": d["quant"], "size_gb": d.get("installed_gb") or d["size_gb"], "ctx": d["ctx"],
                     "fit": d.get("measured_fit") or d["fit"], "fit_label": d["fit_label"], "loaded": d["loaded"],
                     "korean": d["korean"], "default": name == default, "license": d["license"], "note": d["note"]})
    data.sort(key=lambda m: (not m["default"], not m["gov"], m["fit"] != "gpu", m["id"]))
    return {"object": "list", "data": data}


class ChatIn(BaseModel):
    model_config = {"extra": "allow"}
    model: str = ""
    messages: list[dict] = Field(default_factory=list)
    stream: bool = False


@app.post("/v1/chat/completions")
async def chat(body: ChatIn, request: Request):
    require_api(request)
    client = "local" if is_local(request) else _client_label(request)
    return await complete(body.model_dump(), client)


async def complete(req: dict, client: str):
    """모델을 고르고(기본 모델 · ':latest' 보정) 적합성을 확인한 뒤 대기열을 거쳐 엔진에 묻는다."""
    r = runtime()
    installed, running = await _models()
    if not installed:
        raise HTTPException(503, "설치된 모델이 없습니다. 상태 화면에서 모델을 받으세요.")
    name = req.get("model") or ""
    if name in ("", "default"):
        name = default_model(installed)
    elif name not in installed and f"{name}:latest" in installed:
        name = f"{name}:latest"
    if name not in installed:
        raise HTTPException(404, f"'{name}' 모델이 이 서버에 없습니다. 있는 모델: {', '.join(list(installed)[:8])}")
    ok, why = _allowed(_describe(name, installed, running))
    if not ok:
        raise HTTPException(400, why)
    req["model"] = name
    entry = r.catalog.entry_for(name)
    ctx = min(entry.ctx or r.catalog.default_ctx, r.settings.max_ctx)
    think = await r.engine.think_mode(name, entry.think)
    if r.waiting >= r.settings.max_queue and r.active >= r.settings.max_concurrent:
        raise HTTPException(429, f"요청이 밀려 있습니다(대기 {r.waiting}건). 잠시 후 다시 시도하세요.")
    row = {"at": time.time(), "client": client, "model": name, "stream": bool(req.get("stream")), "status": "waiting",
           "prompt_tokens": None, "completion_tokens": None, "ms": None, "tokens_per_s": None}
    r.log.appendleft(row)
    started = time.perf_counter()

    r.waiting += 1
    try:
        await r.sem.acquire()
    finally:
        r.waiting -= 1
    r.active += 1
    row["status"] = "running"

    def release(status: str, usage: dict | None = None):
        r.active -= 1
        r.sem.release()
        row.update(status=status, ms=round((time.perf_counter() - started) * 1000))
        if usage:
            row.update(prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"))

    if req.get("stream"):
        async def gen():
            status, usage = "error", None
            try:
                async for part in r.engine.chat_stream(req, ctx, r.catalog.keep_alive, think):
                    if '"usage"' in part:
                        try:
                            usage = json.loads(part[6:]).get("usage")
                        except ValueError:
                            pass
                    yield part
                status = "ok"
            except EngineError as e:
                yield "data: " + json.dumps({"error": {"message": str(e)[:300]}}, ensure_ascii=False) + "\n\n"
            finally:
                release(status, usage)

        return StreamingResponse(gen(), media_type="text/event-stream")

    try:
        out = await r.engine.chat(req, ctx, r.catalog.keep_alive, think)
    except EngineError:
        release("error")
        raise
    release("ok", out.get("usage"))
    row["tokens_per_s"] = (out.get("x_timings") or {}).get("tokens_per_s")
    return out


def _client_label(request: Request) -> str:
    fwd = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    host = fwd or (request.client.host if request.client else "")
    parts = host.split(".")
    return ".".join(parts[:3] + ["*"]) if len(parts) == 4 else (host[:12] + "…" if host else "알 수 없음")  # 끝자리는 가린다


# ───────────────────────── 관리 ─────────────────────────

def lan_addresses() -> list[str]:
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ipaddress.ip_address(ip).is_private and not ip.startswith("127."):
                out.add(ip)
    except OSError:
        pass
    return sorted(out)


@app.get("/admin/state")
async def admin_state(request: Request):
    require_admin(request)
    r, s = runtime(), runtime().settings
    hw = detect(force=True)
    health_row = await health()
    installed, running = await _models()
    names = list(dict.fromkeys([*r.catalog.entries, *installed]))
    models = []
    for name in names:
        d = _describe(name, installed, running)
        d["allowed"], d["blocked_reason"] = _allowed(d)
        d["pull"] = r.pulls.get(name)
        models.append(d)
    port = s.port
    hosts = ["127.0.0.1", *lan_addresses()] if s.host in ("0.0.0.0", "::") else [s.host]
    return {"hardware": hw.out(), "health": health_row, "models": models, "default_model": default_model(installed),
            "config": {"host": s.host, "port": port, "engine": s.engine, "engine_url": s.engine_url or s.ollama_url,
                       "keys": len(s.api_keys), "max_concurrent": s.max_concurrent, "max_queue": s.max_queue,
                       "allow_partial": s.allow_partial, "allow_oversize": s.allow_oversize},
            "urls": [f"http://{h}:{port}/v1" for h in hosts], "requests": list(r.log)[:50],
            "uptime_s": round(time.time() - r.started)}


class ModelIn(BaseModel):
    model: str = Field(min_length=1, max_length=200)


def _check_pull_allowed(name: str) -> None:
    e = runtime().catalog.get(name)
    if e is None:
        return  # 카탈로그 밖 모델은 받은 뒤 크기로 판정한다
    f = judge(e, detect())
    if f.fit == "no" and not runtime().settings.allow_oversize:
        raise HTTPException(400, f"이 PC 에서 돌릴 수 없는 모델이라 받지 않습니다 — {f.reason}")


@app.post("/admin/pull")
async def admin_pull(body: ModelIn, request: Request):
    require_admin(request)
    r = runtime()
    _check_pull_allowed(body.model)
    if (r.pulls.get(body.model) or {}).get("state") == "running":
        return {"pull": r.pulls[body.model]}
    st = r.pulls[body.model] = {"state": "running", "status": "시작", "completed": 0, "total": 0, "error": ""}

    async def run():
        try:
            async for row in r.engine.pull(body.model):
                st.update(status=row.get("status", ""), completed=row.get("completed") or st["completed"],
                          total=row.get("total") or st["total"])
            st.update(state="done", status="완료")
        except (EngineError, Exception) as e:  # noqa: BLE001 — 화면에 사유를 보여 준다
            st.update(state="error", error=str(e)[:300])

    asyncio.create_task(run())
    return {"pull": st}


@app.post("/admin/load")
async def admin_load(body: ModelIn, request: Request):
    require_admin(request)
    r = runtime()
    installed, running = await _models()
    if body.model not in installed:
        raise HTTPException(404, "설치되지 않은 모델입니다.")
    ok, why = _allowed(_describe(body.model, installed, running))
    if not ok:
        raise HTTPException(400, why)
    e = r.catalog.entry_for(body.model)
    started = time.perf_counter()
    async with r.sem:
        await r.engine.load(body.model, min(e.ctx or r.catalog.default_ctx, r.settings.max_ctx), r.catalog.keep_alive)
    return {"ok": True, "ms": round((time.perf_counter() - started) * 1000)}


@app.post("/admin/unload")
async def admin_unload(body: ModelIn, request: Request):
    require_admin(request)
    await runtime().engine.unload(body.model)
    return {"ok": True}


@app.post("/admin/default")
async def admin_default(body: ModelIn, request: Request):
    require_admin(request)
    installed, _ = await _models()
    if body.model not in installed:
        raise HTTPException(404, "설치되지 않은 모델입니다.")
    write_state(default_model=body.model)
    return {"ok": True, "default_model": body.model}


@app.delete("/admin/models/{name:path}")
async def admin_delete(name: str, request: Request):
    require_admin(request)
    await runtime().engine.delete(name)
    return {"ok": True}


class TestIn(BaseModel):
    model: str = ""
    prompt: str = Field(default="공공기관 업무 인수인계서에 꼭 들어가야 할 항목 세 가지를 한 줄씩 쓰세요.", max_length=2000)


@app.post("/admin/test")
async def admin_test(body: TestIn, request: Request):
    require_admin(request)
    req = {"model": body.model, "max_tokens": 300, "messages": [{"role": "system", "content": "한국어로 짧게 답하세요."},
                                                                {"role": "user", "content": body.prompt}]}
    started = time.perf_counter()
    out = await complete(req, "관리 화면 시험")
    return {"text": out["choices"][0]["message"]["content"], "model": out["model"], "usage": out.get("usage"),
            "timings": out.get("x_timings"), "ms": round((time.perf_counter() - started) * 1000)}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})
