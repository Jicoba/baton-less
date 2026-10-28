"""명령줄 진입점.

  uv run baton                       웹 앱 실행 (http://127.0.0.1:8000)
  uv run baton --host 0.0.0.0        같은 망의 다른 PC 에서도 접속
  uv run baton --open                준비되면 브라우저로 열기(run.bat · run.sh 가 씀)
  uv run baton download-model        임베딩 모델 미리 내려받기(인터넷이 되는 곳에서 한 번)
  uv run baton download-llm gemma3-1b  이 PC 에서 돌릴 LLM(공통기반 모델) 미리 내려받기
  uv run baton ask "질문" [--profile claude]  LLM 연결 시험(설정한 모델에 바로 묻기)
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
    url = f"http://{shown}:{port}"
    print(f"\n  Baton-less 실행 중 → {url}  (끝내려면 이 창을 닫거나 Ctrl+C)\n", flush=True)
    if host in ("0.0.0.0", "::"):
        _print_lan(port, s)
    if args.open:
        _open_when_ready(url)
    uvicorn.run("app.main:app", host=host, port=port, log_level="info")


def lan_addresses() -> list[str]:
    """이 PC 의 내부망 IPv4 주소(같은 망의 다른 PC 가 들어올 주소). UDP connect 는 경로만 고르고 패킷을 보내지 않는다."""
    import socket

    main_ip, ips = "", set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            main_ip = sock.getsockname()[0]
    except OSError:
        pass
    try:
        ips.update(i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    ok = lambda ip: ip and not ip.startswith(("127.", "169.254.", "0."))  # noqa: E731
    return ([main_ip] if ok(main_ip) else []) + sorted(ip for ip in ips if ok(ip) and ip != main_ip)  # 기본 경로 주소를 먼저


def _print_lan(port: int, s) -> None:
    from . import workspace

    urls = [f"http://{ip}:{port}" for ip in lan_addresses()]
    if not urls:
        return
    print("  같은 망의 다른 PC 브라우저에서: " + "  ".join(urls), flush=True)
    print("    · 처음 한 번 Windows 방화벽 창이 뜨면 '개인 네트워크' 허용을 누르세요(안 뜨면 이 포트의 인바운드를 허용).", flush=True)
    if not s.app.access_code:
        print("    · 접근 코드가 없어 같은 망의 누구나 들어올 수 있습니다 — .env 에 APP_ACCESS_CODE 를 정하세요.", flush=True)
    elif workspace.enabled():
        print("    · 접근 코드가 있어 브라우저마다 작업공간이 나뉩니다. 같은 과에서 함께 쓰려면 .env 에 ISOLATE_PROJECTS=false.", flush=True)
    print(flush=True)


def _open_when_ready(url: str) -> None:
    """서버가 응답하면 기본 브라우저로 연다(실행 파일 run.bat · run.sh 가 쓴다)."""
    import threading
    import time
    import webbrowser

    import httpx

    def wait():
        for _ in range(240):
            try:
                if httpx.get(f"{url}/api/health", timeout=2).status_code == 200:
                    webbrowser.open(url)
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
    threading.Thread(target=wait, daemon=True).start()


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


def download_llm(args) -> None:
    from . import llm, state
    from .llm.local import LocalLLM

    state.disable()
    m = llm.get_llm(args.profile)
    if not isinstance(m, LocalLLM):
        print(f"'{m.key}' 는 이 PC 에서 실행하는 모델이 아닙니다(provider={m.profile.provider}).")
        return
    last = [-1]

    def progress(p: float, msg: str) -> None:
        pct = int(p * 100)
        if pct != last[0]:
            last[0] = pct
            print(f"\r  {msg} ({pct}%)", end="", flush=True)

    m.ensure_ready(progress)
    print(f"\n  준비 완료: {m.dir} ({m.downloaded_mb():,.0f}MB, 불러오기 {m.measure.get('load_s')}초)")


def ask(args) -> None:
    import time

    from . import llm, state

    state.disable()  # DB 없이 바로 묻는다(호출 기록은 남기지 않음)
    key = args.profile or llm.active_key()
    print(f"  모델: {key} ({llm.get_llm(key).model_name}) — 묻는 중…", flush=True)
    t0 = time.perf_counter()
    try:
        r = llm.generate(args.question, system=args.system, max_tokens=args.max_tokens, profile=key, fallback=False)
    except llm.LLMError as e:
        print(f"  실패: {e}")
        raise SystemExit(1)
    print(f"\n{r.text}\n")
    rate = f" · 초당 {r.extra['tokens_per_s']}토큰" if r.extra.get("tokens_per_s") else ""
    pii = f" · 개인정보 {r.pii_replaced}건 가명처리해 보냄" if r.external else ""
    print(f"  ({r.model} · {time.perf_counter() - t0:.1f}초 · 입력 {r.input_tokens} / 출력 {r.output_tokens} 토큰{rate}{pii})")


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
    parser.add_argument("--open", action="store_true", help="준비되면 브라우저로 열기")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="웹 앱 실행(기본)")
    dm = sub.add_parser("download-model", help="임베딩 모델 미리 내려받기")
    dm.add_argument("profile", nargs="?", default=None, help="config.yaml 의 임베딩 프로필(기본: 활성 프로필)")
    dl = sub.add_parser("download-llm", help="이 PC 에서 돌릴 LLM 모델 미리 내려받기")
    dl.add_argument("profile", nargs="?", default=None, help="config.yaml 의 llm 프로필(기본: 활성 프로필)")
    ak = sub.add_parser("ask", help="LLM 에 바로 묻기(연결 시험)")
    ak.add_argument("question", help="질문")
    ak.add_argument("--profile", default=None, help="config.yaml 의 llm 프로필(기본: 활성 프로필)")
    ak.add_argument("--system", default="당신은 공공기관 업무 인수인계를 돕는 도우미입니다. 한국어로 답하세요.")
    ak.add_argument("--max-tokens", type=int, default=512)
    rs = sub.add_parser("reset", help="내장 DB 초기화")
    rs.add_argument("--yes", action="store_true", help="묻지 않고 지우기")
    args = parser.parse_args()
    {"download-model": download_model, "download-llm": download_llm, "ask": ask, "reset": reset}.get(args.cmd, serve)(args)


if __name__ == "__main__":
    main()
