"""웹 앱 조립: API(/api) + 화면(web/, 빌드 없이 쓰는 HTML·JS·CSS)."""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, catalog, llm, workspace
from .api import router as api_router
from .db import SessionLocal, init_db
from .embed import load_override, prepare_in_background
from .jobs import embed_missing, recover_interrupted
from .llm.capabilities import AIRequired
from .settings import ROOT_DIR, get_settings

log = logging.getLogger("baton")
WEB_DIR = ROOT_DIR / "web"
COOKIE = "baton_access"
STARTED = time.time()
STOP_HEADER = "X-Baton-Stop"  # 끄기 열쇠(baton serve 가 data/stop.token 에 써 둔 값 — 이 PC 에서 그 파일을 읽을 수 있어야 끈다)
ADMIN_COOKIE = "baton_admin"
# 관리자 코드(APP_ADMIN_CODE)를 정하면 이 경로로 바꾸는 요청(POST·PUT·PATCH·DELETE)에 코드가 필요하다.
# 모델 선택·API 키·모델 내려받기·관리 목록·데모 초기화처럼 서버 전체에 영향을 주거나 사용료가 드는 일.
ADMIN_PREFIXES = ("/api/admin/", "/api/llm", "/api/settings/")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    load_override()  # 관리자 화면에서 고른 임베딩 모델(데모 스냅샷 벡터를 쓸지 판단하기 전에 읽는다)
    llm.load_override()  # 관리자 화면에서 고른 LLM 모델
    db = SessionLocal()
    try:
        recover_interrupted(db)
        catalog.sync(db)
        if settings.app.load_demo:
            from .demo import load_demo
            try:
                load_demo(db)
            except Exception:
                log.exception("데모 불러오기 실패(앱은 계속 실행)")
    finally:
        db.close()
    prepare_in_background(on_ready=embed_missing)
    llm.prepare_in_background()
    log.info("Baton-less %s 준비 완료", __version__)
    yield


app = FastAPI(title="Baton-less", version=__version__, lifespan=lifespan,
              description="공공기관 업무 인수인계 도우미 — 자료 투입·추출·벡터 검색·개인정보 비식별화·LLM 연결")


def _token(code: str, kind: str = "baton") -> str:
    return hashlib.sha256(f"{kind}:{code}".encode()).hexdigest()


def is_admin(request: Request) -> bool:
    """관리자 코드를 정하지 않았으면(PC 에서 혼자 쓰는 기본) 누구나 관리자다."""
    code = get_settings().app.admin_code
    return not code or request.cookies.get(ADMIN_COOKIE) == _token(code, "admin")


@app.middleware("http")
async def access_code_gate(request: Request, call_next):
    """공개 URL 로 운영할 때 쓰는 접근 코드(선택)와 관리자 코드. 화면 파일·상태 확인 API 는 통과시킨다."""
    code = get_settings().app.access_code
    path = request.url.path
    if code and path.startswith("/api/") and path not in ("/api/health", "/api/session", "/api/shutdown"):
        if request.cookies.get(COOKIE) != _token(code):
            return JSONResponse({"detail": "접근 코드가 필요합니다."}, status_code=401)
    if request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith(ADMIN_PREFIXES) and not is_admin(request):
        return JSONResponse({"detail": "이 서버에서는 관리자만 설정을 바꿀 수 있습니다(관리자 화면에서 관리자 코드 입력)."},
                            status_code=403)
    token, fresh = "", False
    if workspace.enabled() and path.startswith("/api/"):  # 웹 체험판: 브라우저별 작업공간
        token = request.cookies.get(workspace.COOKIE) or ""
        fresh = not token
        token = token or workspace.new_token()
        workspace.use(token)
    response = await call_next(request)
    if fresh:
        response.set_cookie(workspace.COOKIE, token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return response


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__, "pid": os.getpid(), "started": STARTED}


@app.post("/api/shutdown")
def shutdown(request: Request):
    """이 PC 에서 `baton stop` 으로 끈다 — Ctrl+C 와 같은 정상 종료(내장 DB 도 함께 멈춤). 이 PC(127.0.0.1)에서 온 요청만 받는다."""
    host = request.client.host if request.client else ""
    server, token = getattr(request.app.state, "server", None), getattr(request.app.state, "stop_token", "")
    if server is None or not token:
        return JSONResponse({"detail": "이 실행 방식(uvicorn 직접·Docker)에서는 끌 수 없습니다. 그 실행 도구로 멈추세요."}, status_code=409)
    if host not in ("127.0.0.1", "::1") or not hmac.compare_digest(request.headers.get(STOP_HEADER, ""), token):
        return JSONResponse({"detail": "이 PC 에서 `uv run baton stop` 으로만 끌 수 있습니다."}, status_code=403)
    server.should_exit = True
    return {"ok": True, "pid": os.getpid()}


class SessionIn(BaseModel):
    code: str


@app.get("/api/session")
def session_state(request: Request):
    s = get_settings().app
    code = s.access_code
    return {"required": bool(code), "ok": (not code) or request.cookies.get(COOKIE) == _token(code),
            "name": s.name, "version": __version__, "notice": s.notice,
            "admin_required": bool(s.admin_code), "admin": is_admin(request), "dev_admin": s.show_dev_admin,
            "limits": {"max_upload_mb": s.max_upload_mb, "max_file_mb": s.max_file_mb, "max_files": s.max_files,
                       "max_project_mb": s.max_project_mb, "max_projects": s.max_projects}}


@app.post("/api/session/admin")
def admin_login(body: SessionIn):
    code = get_settings().app.admin_code
    if not code:
        return {"ok": True}
    if not hmac.compare_digest(body.code.encode(), code.encode()):
        return JSONResponse({"detail": "관리자 코드가 올바르지 않습니다."}, status_code=401)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(ADMIN_COOKIE, _token(code, "admin"), httponly=True, samesite="lax", max_age=60 * 60 * 12)
    return resp


@app.post("/api/session")
def session_login(body: SessionIn):
    code = get_settings().app.access_code
    if code and not hmac.compare_digest(body.code.encode(), code.encode()):
        return JSONResponse({"detail": "접근 코드가 올바르지 않습니다."}, status_code=401)
    resp = JSONResponse({"ok": True})
    if code:
        resp.set_cookie(COOKIE, _token(code), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 14)
    return resp


@app.exception_handler(AIRequired)
def ai_required(request: Request, exc: AIRequired):
    """AI 가 꼭 필요한 기능을 쓸 수 있는 AI 없이 요청 → 409(화면은 '제한' 표시와 [AI 설정] 바로가기)."""
    return JSONResponse({"detail": str(exc), "code": "ai_required", "feature": exc.feature}, status_code=409)


app.include_router(api_router)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/guide", include_in_schema=False)
def guide():
    """사용 안내: 저장소 맨 위 파일(압축을 풀고 더블클릭해도 볼 수 있게 한 파일로 둔다)."""
    return FileResponse(WEB_DIR.parent / "사용안내.html", headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})
