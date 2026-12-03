"""앱 설정(화면 [설정 → 앱]): 버전 · 실행 방식 · 지금 실행 상태 · 자료 폴더 · 같은 망 공유.

- 같은 망 공유를 켜면 .env 에 APP_HOST=0.0.0.0 을 적고, 다시 켤 때 접근 코드를 만들어 같은 망의 다른 PC 가 코드로 들어오게 한다
  (app/__main__.py 의 _prepare_lan). 앱 창(Baton-less.exe)은 [지금 다시 시작]으로 서버만 다시 켠다.
- 폴더 경로·접근 코드는 이 PC 화면(또는 관리자)에만 보이고, 폴더 열기는 이 PC 화면에서만 한다.
"""
from __future__ import annotations

import os
import subprocess
import sys

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .. import __version__, envfile, prepare
from ..auth import can_change_settings, same_pc
from ..settings import CLI, DESKTOP, FROZEN, HOME_DIR, LAUNCHER, get_settings

router = APIRouter(prefix="/settings/app")
ANY_HOST = ("0.0.0.0", "::")


def _folders() -> dict:
    s = get_settings()
    out = {"home": HOME_DIR, "data": s.data_path, "models": s.models_path}
    if DESKTOP:
        out["logs"] = HOME_DIR / "data" / "logs"  # 앱 창의 실행기가 남기는 기록(packaging/desktop/Server.cs)
    return out


@router.get("")
def app_info(request: Request):
    s = get_settings()
    mine = can_change_settings(request)
    on = s.app.host in ANY_HOST
    saved = os.environ.get("APP_HOST", "").strip() in ANY_HOST
    port = request.url.port or s.app.port
    from ..__main__ import lan_addresses

    out = {"version": __version__, "frozen": FROZEN, "desktop": DESKTOP, "launcher": LAUNCHER, "cli": CLI,
           "can_edit": mine, "same_pc": same_pc(request), "run": prepare.run_status(),
           "lan": {"on": on, "saved": saved, "forced": on and os.environ.get("BATON_LAN") == "1",
                   "urls": [f"http://{ip}:{port}" for ip in lan_addresses()] if on else [],
                   "has_code": bool(s.app.access_code), "code": s.app.access_code if mine else ""}}
    if mine:
        out["paths"] = {k: str(v) for k, v in _folders().items()}
    return out


class AppIn(BaseModel):
    lan: bool | None = None  # 같은 망의 다른 PC 도 들어오게(다시 켜면 적용)


@router.put("")
def save_app(body: AppIn, request: Request):
    if body.lan is not None:
        try:
            envfile.set_value("APP_HOST", "0.0.0.0" if body.lan else "")
        except (ValueError, OSError) as e:
            raise HTTPException(400, f".env 파일에 쓰지 못했습니다: {e}") from e
    return app_info(request)


@router.post("/open/{what}")
def open_folder(what: str, request: Request):
    """자료 폴더 · 모델 폴더 · 기록 폴더를 파일 탐색기로 연다 — 이 PC 에서 연 화면만(다른 PC 의 화면이 이 PC 의 창을 띄우지 않게)."""
    if not same_pc(request):
        raise HTTPException(403, "폴더는 이 PC 에서 연 화면에서만 엽니다.")
    path = _folders().get(what)
    if path is None:
        raise HTTPException(404, "없는 폴더입니다.")
    path.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606 — 고정된 앱 폴더만 연다
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])  # noqa: S603
    except OSError as e:
        raise HTTPException(400, f"폴더를 열지 못했습니다: {e}") from e
    return {"ok": True, "path": str(path)}
