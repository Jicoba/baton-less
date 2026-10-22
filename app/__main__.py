"""명령줄 진입점.

  uv run baton                       웹 앱 실행 (http://127.0.0.1:8000)
  uv run baton --host 0.0.0.0        같은 망의 다른 PC 에서도 접속
  uv run baton download-model        임베딩 모델 미리 내려받기(인터넷이 되는 곳에서 한 번)
  uv run baton reset                 내장 DB 를 지우고 처음 상태로(데모는 다시 불러옴)
"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys


def _setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pgserver").setLevel(logging.WARNING)  # 내장 DB 명령 기록은 문제가 있을 때만
    for stream in (sys.stdout, sys.stderr):  # 윈도 콘솔에서 한글 로그가 깨지지 않게
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def serve(args) -> None:
    import uvicorn

    from .settings import get_settings

    s = get_settings()
    host = args.host or s.app.host
    port = int(args.port or os.environ.get("PORT") or s.app.port)  # PORT: Cloud Run 등 컨테이너 플랫폼
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    print(f"\n  Baton-less 실행 중 → http://{shown}:{port}  (끝내려면 Ctrl+C)\n", flush=True)
    uvicorn.run("app.main:app", host=host, port=port, log_level="info")


def download_model(args) -> None:
    from . import state
    from .embed import OnnxEmbedder, get_embedder

    state.disable()  # 내려받기만 하므로 DB(화면 선택·실측 기록)를 띄우지 않는다(Docker 빌드에는 DB 가 없다)
    emb = get_embedder(args.profile)
    if not isinstance(emb, OnnxEmbedder):
        print(f"'{emb.key}' 프로필은 내려받을 모델 파일이 없습니다(provider={emb.profile.provider}).")
        return
    last = [-1]

    def progress(p: float, msg: str) -> None:
        pct = int(p * 100)
        if pct != last[0]:
            last[0] = pct
            print(f"\r  {msg} ({pct}%)", end="", flush=True)

    emb.ensure_ready(progress)
    print(f"\n  준비 완료: {emb.dir}")


def reset(args) -> None:
    from .settings import get_settings

    s = get_settings()
    if s.database.url:
        print("외부 DB(DATABASE_URL)를 쓰는 중이라 지우지 않습니다. 관리자 화면에서 데모를 다시 불러오세요.")
        return
    target = s.data_path / "pg"
    if not args.yes:
        answer = input(f"{target} 를 지웁니다. 올린 자료가 모두 사라집니다. 계속할까요? [y/N] ")
        if answer.strip().lower() != "y":
            return
    if (target / "postmaster.pid").exists():  # 앱이 비정상 종료되어 내장 DB 가 남아 있으면 먼저 멈춘다
        try:
            from pgserver import _commands
            _commands.pg_ctl(["-w", "stop"], pgdata=target)
        except Exception:
            pass
    shutil.rmtree(target, ignore_errors=True)
    if target.exists():
        print(f"일부 파일을 지우지 못했습니다. Baton-less 창을 모두 닫고 다시 시도하세요: {target}")
        return
    print("초기화했습니다. 다시 실행하면 데모를 불러옵니다.")


def main() -> None:
    _setup_logging()
    parser = argparse.ArgumentParser(prog="baton", description="Baton-less 업무 인수인계 도우미")
    parser.add_argument("--host", default="", help="접속 주소(기본 127.0.0.1, 다른 PC 허용은 0.0.0.0)")
    parser.add_argument("--port", default="", help="포트(기본 8000)")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="웹 앱 실행(기본)")
    dm = sub.add_parser("download-model", help="임베딩 모델 미리 내려받기")
    dm.add_argument("profile", nargs="?", default=None, help="config.yaml 의 임베딩 프로필(기본: 활성 프로필)")
    rs = sub.add_parser("reset", help="내장 DB 초기화")
    rs.add_argument("--yes", action="store_true", help="묻지 않고 지우기")
    args = parser.parse_args()
    {"download-model": download_model, "reset": reset}.get(args.cmd, serve)(args)


if __name__ == "__main__":
    main()
