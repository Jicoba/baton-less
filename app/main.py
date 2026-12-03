"""웹 앱 조립: API(/api) + 화면(web/, 빌드 없이 쓰는 HTML·JS·CSS)."""
from __future__ import annotations

import hmac
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, auth, catalog, llm, workspace
from .api import router as api_router
from .db import SessionLocal, init_db
from .embed import load_override, prepare_in_background
from .jobs import embed_missing, recover_interrupted
from .llm.capabilities import AIRequired
from .settings import CLI, ROOT_DIR, get_settings

log = logging.getLogger("baton")
WEB_DIR = ROOT_DIR / "web"
STARTED = time.time()
STOP_HEADER = "X-Baton-Stop"  # 끄기 열쇠(baton serve 가 data/stop.token 에 써 둔 값 — 이 PC 에서 그 파일을 읽을 수 있어야 끈다)
OPEN_PATHS = ("/api/health", "/api/session", "/api/session/desktop", "/api/shutdown")  # 접근 코드 없이 부르는 곳
ADMIN_PREFIX = "/api/admin/"  # 관리자 화면: 읽기까지 관리자 코드가 필요하다
# AI 설정: 바꾸는 요청(POST·PUT·PATCH·DELETE)은 관리자이거나 이 PC 에서 직접 연 브라우저만(app/auth.py).
# 모델 선택·서버 키·모델 내려받기처럼 서버 전체에 영향을 주는 일.
SETTINGS_PREFIXES = ("/api/llm", "/api/settings/")
# 모든 응답: 형식 추측 금지 · 다른 사이트가 화면을 iframe 에 넣어 누르게 하는 것 금지 · 주소를 밖으로 넘기지 않음
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN", "Referrer-Policy": "same-origin"}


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


@app.middleware("http")
async def access_code_gate(request: Request, call_next):
    """접근 코드 · 관리자 코드 확인(app/auth.py). 화면 파일과 상태 확인 API 는 통과시킨다."""
    path = request.url.path
    if path.startswith("/api/") and (auth.cross_site(request) or auth.rebound(request)):
        return JSONResponse({"detail": "다른 사이트에서 보낸 요청은 받지 않습니다. 이 PC 에서는 http://127.0.0.1 주소로 여세요."},
                            status_code=403)
    if path.startswith("/api/") and path not in OPEN_PATHS and not auth.has_access(request):
        return JSONResponse({"detail": "접근 코드가 필요합니다."}, status_code=401)
    if path.startswith(ADMIN_PREFIX) and not auth.is_admin(request):
        return JSONResponse({"detail": "관리자 코드가 필요합니다.", "code": "admin_required"}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith(SETTINGS_PREFIXES) and not auth.can_change_settings(request):
        return JSONResponse({"detail": "이 서버에서는 설정을 바꿀 수 없습니다(서버 PC 의 브라우저에서 바꿉니다).", "code": "admin_required"},
                            status_code=403)
    token, fresh = "", False
    if workspace.enabled() and path.startswith("/api/"):  # 브라우저별 작업공간. 이 PC 주인은 나누지 않는다(코드를 정해도 자기 프로젝트가 그대로 보인다)
        if auth.same_pc(request):
            workspace.use("")
        else:
            token = request.cookies.get(workspace.COOKIE) or ""
            fresh = not token
            token = token or workspace.new_token()
            workspace.use(token)
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():  # 미리보기처럼 따로 정한 응답은 그 값을 둔다
        response.headers.setdefault(name, value)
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
        return JSONResponse({"detail": f"이 PC 에서 `{CLI} stop` 으로만 끌 수 있습니다."}, status_code=403)
    server.should_exit = True
    return {"ok": True, "pid": os.getpid()}


class SessionIn(BaseModel):
    code: str


def _locked(request: Request) -> JSONResponse | None:
    left = auth.locked_seconds(request)
    return JSONResponse({"detail": f"코드를 여러 번 틀렸습니다. {left}초 뒤에 다시 넣어 주세요."}, status_code=429) if left else None


@app.get("/api/session")
def session_state(request: Request):
    s = get_settings().app
    return {"required": bool(s.access_code), "ok": auth.has_access(request),
            "name": s.name, "version": __version__, "notice": s.notice,
            "admin": auth.is_admin(request), "dev_admin": s.show_dev_admin,
            "limits": {"max_upload_mb": s.max_upload_mb, "max_file_mb": s.max_file_mb, "max_files": s.max_files,
                       "max_project_mb": s.max_project_mb, "max_projects": s.max_projects}}


@app.post("/api/session/admin")
def admin_login(body: SessionIn, request: Request):
    if blocked := _locked(request):
        return blocked
    if not auth.admin_code_ok(body.code):
        auth.note_failure(request)
        return JSONResponse({"detail": "관리자 코드가 올바르지 않습니다."}, status_code=401)
    auth.note_success(request)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.ADMIN_COOKIE, auth.admin_token(), httponly=True, samesite="lax", max_age=60 * 60 * 12,
                    secure=request.url.scheme == "https")
    return resp


@app.delete("/api/session/admin")
def admin_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.ADMIN_COOKIE)
    return resp


@app.post("/api/session")
def session_login(body: SessionIn, request: Request):
    code = get_settings().app.access_code
    if blocked := _locked(request):
        return blocked
    if code and not auth.code_matches(body.code, code):
        auth.note_failure(request)
        return JSONResponse({"detail": "접근 코드가 올바르지 않습니다."}, status_code=401)
    auth.note_success(request)
    resp = JSONResponse({"ok": True})
    if code:
        resp.set_cookie(auth.COOKIE, auth.token(code), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 14,
                        secure=request.url.scheme == "https")
    return resp


@app.get("/api/session/desktop", include_in_schema=False)
def desktop_login(request: Request, key: str = "", next: str = "/"):
    """앱 창(Baton-less.exe)의 첫 주소: 실행기가 만든 끄기 열쇠가 맞으면 접근 코드 없이 들여보낸다(같은 망에 열어 코드가 생겨도
    이 PC 주인은 코드를 묻지 않게). 열쇠는 실행기와 이 서버만 안다(켤 때마다 새로 만든다). 이 PC 에서 온 요청만."""
    token = getattr(request.app.state, "stop_token", "")
    target = next if next.startswith("/") and not next.startswith("//") else "/"
    resp = RedirectResponse(target, status_code=303)
    resp.headers["Cache-Control"] = "no-store"
    code = get_settings().app.access_code
    if code and token and auth.same_pc(request) and hmac.compare_digest(key.encode(), token.encode()):  # 한글이 든 값도(문자열 비교는 ASCII 만)
        resp.set_cookie(auth.COOKIE, auth.token(code), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 14)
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
@app.get("/brain", include_in_schema=False)
@app.get("/settings", include_in_schema=False)
@app.get("/admin", include_in_schema=False)  # 관리자 화면은 메뉴에 없다 — 운영자가 이 주소를 직접 넣어 들어온다(코드는 화면에서 묻는다)
@app.get("/p/{rest:path}", include_in_schema=False)
def index(rest: str = ""):
    """화면 주소는 모두 같은 한 쪽짜리 앱을 내준다. 어떤 화면을 그릴지는 web/js/app.js 가 주소를 보고 정한다(새로 고침·직접 입력도 된다)."""
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})
