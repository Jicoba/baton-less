"""Baton-less 웹 앱 진입점: API + 정적 화면(React 빌드 결과)을 한 컨테이너에서 제공한다."""
from __future__ import annotations

import hashlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .api import handover, projects, settings as settings_api
from .config import ROOT_DIR, get_settings
from .db import SessionLocal, init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("baton")
FRONT_DIST = ROOT_DIR / "frontend" / "dist"
COOKIE = "baton_access"


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    s.storage_path.mkdir(parents=True, exist_ok=True)
    s.output_path.mkdir(parents=True, exist_ok=True)
    init_db()
    if s.app.load_demo_on_startup:
        from .services.demo import load_demo
        db = SessionLocal()
        try:
            load_demo(db)
        except FileNotFoundError:
            log.info("데모 스냅샷이 없어 건너뜁니다.")
        except Exception:
            log.exception("데모 불러오기 실패")
        finally:
            db.close()
    yield


app = FastAPI(title="Baton-less 업무 인수인계 도우미", version="0.1.0", lifespan=lifespan)


def _token(code: str) -> str:
    return hashlib.sha256(f"baton:{code}".encode()).hexdigest()


@app.middleware("http")
async def access_code_gate(request: Request, call_next):
    """공개 URL 운영 시 접근 코드(선택). 화면 파일과 헬스체크·세션 API 는 통과시킨다."""
    code = get_settings().app.access_code
    path = request.url.path
    if code and path.startswith("/api/") and path not in ("/api/health", "/api/session"):
        if request.cookies.get(COOKIE) != _token(code):
            return JSONResponse({"detail": "접근 코드가 필요합니다."}, status_code=401)
    return await call_next(request)


@app.get("/api/health")
def health():
    return {"ok": True}


class SessionIn(BaseModel):
    code: str


@app.get("/api/session")
def session_state(request: Request):
    code = get_settings().app.access_code
    return {"required": bool(code), "ok": (not code) or request.cookies.get(COOKIE) == _token(code)}


@app.post("/api/session")
def session_login(body: SessionIn):
    code = get_settings().app.access_code
    if code and body.code != code:
        return JSONResponse({"detail": "접근 코드가 올바르지 않습니다."}, status_code=401)
    resp = JSONResponse({"ok": True})
    if code:
        resp.set_cookie(COOKIE, _token(code), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 14)
    return resp


app.include_router(projects.router)
app.include_router(handover.router)
app.include_router(settings_api.router)

if FRONT_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONT_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        target = FRONT_DIST / full_path
        if full_path and target.is_file():
            return FileResponse(target)
        return FileResponse(FRONT_DIST / "index.html")
