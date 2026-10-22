"""웹 앱 조립: API(/api) + 화면(web/, 빌드 없이 쓰는 HTML·JS·CSS)."""
from __future__ import annotations

import hashlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, catalog
from .api import router as api_router
from .db import SessionLocal, init_db
from .embed import load_override, prepare_in_background
from .jobs import embed_missing, recover_interrupted
from .settings import ROOT_DIR, get_settings

log = logging.getLogger("baton")
WEB_DIR = ROOT_DIR / "web"
COOKIE = "baton_access"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    load_override()  # 관리자 화면에서 고른 임베딩 모델(데모 스냅샷 벡터를 쓸지 판단하기 전에 읽는다)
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
    log.info("Baton-less %s 준비 완료", __version__)
    yield


app = FastAPI(title="Baton-less", version=__version__, lifespan=lifespan,
              description="공공기관 업무 인수인계 도우미 — 자료 투입·추출·벡터 검색·개인정보 비식별화")


def _token(code: str) -> str:
    return hashlib.sha256(f"baton:{code}".encode()).hexdigest()


@app.middleware("http")
async def access_code_gate(request: Request, call_next):
    """공개 URL 로 운영할 때 쓰는 접근 코드(선택). 화면 파일·상태 확인 API 는 통과시킨다."""
    code = get_settings().app.access_code
    path = request.url.path
    if code and path.startswith("/api/") and path not in ("/api/health", "/api/session"):
        if request.cookies.get(COOKIE) != _token(code):
            return JSONResponse({"detail": "접근 코드가 필요합니다."}, status_code=401)
    return await call_next(request)


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


class SessionIn(BaseModel):
    code: str


@app.get("/api/session")
def session_state(request: Request):
    code = get_settings().app.access_code
    return {"required": bool(code), "ok": (not code) or request.cookies.get(COOKIE) == _token(code),
            "name": get_settings().app.name, "version": __version__}


@app.post("/api/session")
def session_login(body: SessionIn):
    code = get_settings().app.access_code
    if code and body.code != code:
        return JSONResponse({"detail": "접근 코드가 올바르지 않습니다."}, status_code=401)
    resp = JSONResponse({"ok": True})
    if code:
        resp.set_cookie(COOKIE, _token(code), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 14)
    return resp


app.include_router(api_router)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})
