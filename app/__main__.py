"""명령줄 진입점. 실행 파일 하나(Baton-less.exe)로 켜면 같은 명령을 `Baton-less.exe status` 처럼 쓴다(packaging/baton_entry.py).

  uv run baton                       웹 앱 실행 (http://127.0.0.1:8000)
  uv run baton --host 0.0.0.0        같은 망의 다른 PC 에서도 접속
  uv run baton --open                준비되면 브라우저로 열기(run.bat · run.sh 가 씀)
  uv run baton download-model        임베딩 모델 미리 내려받기(run.bat 으로 켜면 저절로 받음)
  uv run baton download-llm gemma3-1b  이 PC 에서 돌릴 LLM(오픈모델) 미리 내려받기
  uv run baton ask "질문" [--profile gemma3-1b]  LLM 연결 시험(설정한 모델에 바로 묻기)
  uv run baton reset                 내장 DB 를 지우고 처음 상태로(데모는 다시 불러옴)
  uv run baton status                실행 중인지(주소·PID·켠 시각) 확인
  uv run baton stop [--force]        실행 중인 앱을 끈다(정상 종료 — 내장 DB 도 함께). --force: 응답이 없으면 강제로 끄고 DB 정리
"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
from dataclasses import dataclass


PORT_TRIES = 10  # 포트를 정하지 않고 켰을 때 쓰고 있으면 다음 번호로 넘어가는 횟수


def _setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pgserver").setLevel(logging.WARNING)  # 내장 DB 명령 기록은 문제가 있을 때만
    logging.getLogger("httpx").setLevel(logging.WARNING)  # 요청마다 찍히는 주소(모델 내려받기·서버 확인)로 창이 덮이지 않게
    for stream in (sys.stdout, sys.stderr):  # 윈도 콘솔에서 한글 로그가 깨지지 않게
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def serve(args) -> None:
    import uvicorn

    from .settings import CLI, LAUNCHER, get_settings

    s = get_settings()
    host = s.app.host = args.host or s.app.host  # 앱도 어디에 열었는지 안다(auth.rebound — 이 PC 에만 열었을 때만 이름을 따진다)
    wanted = int(args.port or os.environ.get("PORT") or s.app.port)  # PORT: Cloud Run 등 컨테이너 플랫폼
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    # 번호를 정해 켜면(--port · PORT) 그 번호로만. 아니면 쓰고 있을 때 비어 있는 번호로 옮기고 알린다
    picked = _pick_port(host, wanted, auto=not (args.port or os.environ.get("PORT")))
    if picked.running:
        url = f"http://{shown}:{picked.port}"
        print(f"\n  이미 켜져 있습니다 → {url}\n", flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(url)
        return
    if not picked.port:
        other = _who_uses(wanted)
        print(f"\n  포트 {wanted} 을(를) 다른 프로그램{other}이 쓰고 있어 켤 수 없습니다.\n"
              f"  비어 있는 포트로 켜려면 명령 창에서: {LAUNCHER} --port {picked.free}"
              f"  (번호를 정하지 않으면 비어 있는 번호를 자동으로 고릅니다)\n", flush=True)
        sys.exit(1)
    port, url = picked.port, f"http://{shown}:{picked.port}"
    if port != wanted:
        print(f"\n  [안내] 포트 {wanted} 은(는) 다른 프로그램{_who_uses(wanted)}이 쓰고 있어 {port} 번으로 켭니다.", flush=True)
    if args.open:  # 더블클릭: 기술 기록 대신 사람이 읽을 안내만
        logging.getLogger().setLevel(logging.WARNING)
        print(f"  켜는 중입니다 → {url}\n  이 창을 닫지 말고 기다려 주세요(처음 켤 때는 조금 더 걸립니다).\n", flush=True)
    else:
        print(f"\n  Baton-less 실행 중 → {url}  (끝내려면 이 창에서 Ctrl+C, 다른 창에서 {CLI} stop)\n", flush=True)
    if host in ("0.0.0.0", "::"):
        if args.open:  # run.bat lan: 같은 망에 여는 것 — 코드 없이 열지 않고, 같은 프로젝트를 함께 본다
            _prepare_lan(s)
        _print_lan(port, s)
    elif args.open and s.app.access_code:  # 전에 run.bat lan 으로 코드가 생겼으면 자기 PC 에서도 묻는다 — 창은 이 PC 주인만 본다
        print(f"  첫 화면에서 접근 코드를 물으면: {s.app.access_code}  (없애려면 .env 의 APP_ACCESS_CODE)\n", flush=True)
    if args.open:
        _open_when_ready(url)
    from .main import app

    import secrets

    # 윈도 기본 Proactor 는 연결이 곧바로 끊기면(WinError 64) 듣기 소켓을 닫아 버려 창은 켜져 있는데 접속이 안 된다
    loop = "asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto"
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, loop=loop, log_level="warning" if args.open else "info",
                                           access_log=not args.open))
    _stop_db_on_window_close(s)
    _no_quick_edit()
    app.state.server = server  # /api/shutdown(baton stop)이 정상 종료를 요청할 때 쓴다
    # 앱 창(Baton-less.exe)으로 켜면 실행기가 열쇠를 만들어 넘긴다 — 창을 닫을 때 끄고, 창의 첫 주소(/api/session/desktop)에 쓴다
    app.state.stop_token = os.environ.pop("BATON_STOP_TOKEN", "") or secrets.token_urlsafe(24)
    token_file = _token_file(port)
    try:
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(app.state.stop_token, encoding="utf-8")
    except OSError:
        app.state.stop_token = ""  # 열쇠를 남기지 못하면 baton stop 은 쓰지 못한다(Ctrl+C 는 그대로)
    try:
        server.run()
    except KeyboardInterrupt:
        pass  # Ctrl+C: 위에서 이미 정상 종료했다(기술 기록을 보이지 않는다)
    finally:
        token_file.unlink(missing_ok=True)
    print("\n  Baton-less 를 껐습니다. 올린 자료는 그대로 남아 있습니다.\n", flush=True)
    _end_unfinished_jobs()


def _end_unfinished_jobs() -> None:
    """도는 작업이 있으면 바로 끝낸다. 작업 스레드가 프로세스를 붙잡으면 '껐습니다' 뒤에도 AI 를 계속 부르며 PC 를 붙잡는다.
    끊긴 작업은 다음 실행 때 '중단'으로 정리된다(jobs.recover_interrupted)."""
    from . import db, jobs

    if not jobs.busy():
        return
    print("  진행 중이던 작업은 중단했습니다. 다음에 켠 뒤 다시 실행하세요.\n", flush=True)
    try:
        if db._embedded is not None:
            db._embedded.cleanup()
    except Exception:  # noqa: BLE001 — 못 멈춰도 다음 실행 때 이어 쓴다
        pass
    os._exit(0)


def _stop_db_on_window_close(s) -> None:
    """검은 창 X·로그오프·PC 종료 때 내장 DB 를 정상 종료한다(윈도는 이 함수가 돌아올 때까지 최대 5초 기다린다)."""
    if sys.platform != "win32" or s.database.url:
        return
    import ctypes
    import subprocess

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def on_close(kind):
        if kind in (2, 5, 6):  # CTRL_CLOSE · LOGOFF · SHUTDOWN
            try:
                from pgserver import _commands
                _commands.pg_ctl(["-w", "stop", "-m", "fast"], pgdata=s.data_path / "pg",
                                 creationflags=subprocess.CREATE_NO_WINDOW, timeout=4)
            except Exception:  # noqa: BLE001 — 못 멈춰도 다음 실행 때 이어 쓴다
                pass
        return 0

    ctypes.windll.kernel32.SetConsoleCtrlHandler(on_close, True)
    _stop_db_on_window_close.keep = on_close  # 콜백이 사라지지 않게


def _no_quick_edit() -> None:
    """윈도 검은 창을 마우스로 누르면 '선택' 상태가 되어 앱이 멈춘다(글자를 찍지 못해 기다림) — 빠른 편집을 끈다."""
    if sys.platform != "win32":
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle, mode = kernel32.GetStdHandle(-10), ctypes.c_uint()
    if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, (mode.value & ~0x0040) | 0x0080)  # ENABLE_QUICK_EDIT 끔, ENABLE_EXTENDED_FLAGS 켬


def _port_busy(host: str, port: int) -> bool:
    """다른 프로그램이 이 포트를 쓰는가. 윈도에서는 남이 0.0.0.0 으로 연 포트에도 127.0.0.1 로 붙을 수 있어(그 프로그램을 가린다)
    붙어 보기만 해서는 모른다 — 실제로 연결도 해 본다."""
    import socket

    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as sk:
        try:
            sk.bind((host, port))
        except OSError:
            return True
    with socket.socket(socket.AF_INET) as sk:
        sk.settimeout(0.2)
        return sk.connect_ex(("127.0.0.1", port)) == 0


@dataclass
class PickedPort:
    port: int = 0            # 켤 포트(0: 켤 수 없음)
    running: bool = False    # 이미 켜져 있는 Baton-less
    free: int = 0            # 정한 번호를 쓰고 있을 때 대신 쓸 만한 번호


def _pick_port(host: str, port: int, auto: bool) -> PickedPort:
    """켤 포트를 고른다. 이미 켜 둔 Baton-less 면 그 포트로, auto 면 비어 있는 다음 번호로, 그래도 없으면 OS 가 고른 번호로."""
    import socket

    for p in [port + i for i in range(PORT_TRIES)] if auto else [port]:
        if _health(p):
            return PickedPort(p, running=True)
        if not _port_busy(host, p):
            return PickedPort(p)
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as sk:  # 윈도는 포트를 뭉텅이로 예약해 두기도 한다 — OS 에 묻는다
        sk.bind((host, 0))
        spare = sk.getsockname()[1]
    return PickedPort(spare) if auto else PickedPort(free=next((p for p in range(port + 1, port + PORT_TRIES) if not _port_busy(host, p)), spare))


def _who_uses(port: int) -> str:
    """안내에 넣을 '(프로그램 이름, PID)' — 알 수 없으면 빈 글."""
    proc = _listener(port)
    try:
        return f"({proc.name()}, PID {proc.pid})" if proc else ""
    except Exception:  # noqa: BLE001 — 안내일 뿐이다
        return ""


def _token_file(port: int):
    """baton stop 이 읽는 끄기 열쇠 파일(포트마다). data/ 는 저장소에 올리지 않는다."""
    from .settings import get_settings

    return get_settings().data_path / f"stop-{port}.token"


def _port(args) -> int:
    from .settings import get_settings

    return int(args.port or os.environ.get("PORT") or get_settings().app.port)


def _running_port(args) -> int:
    """켜져 있는 포트를 찾는다. 포트를 정하지 않았으면 serve 처럼 다음 번호까지 본다(다른 프로그램이 8000 을 쓰는 PC)."""
    from .settings import get_settings

    port = _port(args)
    if args.port or os.environ.get("PORT"):
        return port
    # 범위를 다 써서 OS 가 고른 번호로 켰을 수도 있다 — 끄기 열쇠 파일에 포트가 적혀 있다
    keys = [int(f.stem.removeprefix("stop-")) for f in get_settings().data_path.glob("stop-*.token") if f.stem.removeprefix("stop-").isdigit()]
    return next((p for p in [*range(port, port + PORT_TRIES), *keys] if _listener(p) and _health(p)), port)


def _health(port: int) -> dict | None:
    """이 PC 의 그 포트에서 Baton-less 가 응답하면 /api/health 내용, 아니면 None."""
    import httpx

    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=2, trust_env=False)  # 기관 프록시를 거치지 않게
        return r.json() if r.status_code == 200 and r.json().get("ok") else None
    except (httpx.HTTPError, ValueError):
        return None


def _listener(port: int):
    """그 포트를 열어 둔 프로세스(psutil.Process) — 없으면 None."""
    import psutil

    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid:
                return psutil.Process(c.pid)
    except (psutil.Error, OSError):
        pass
    return None


def _since(started: float) -> str:
    import datetime as dt

    return dt.datetime.fromtimestamp(started).strftime("%m-%d %H:%M")


def _app_running(data_path) -> bool:
    """이 데이터 폴더(data_path)를 쓰는 Baton-less 웹 앱 프로세스(status·stop 같은 명령 제외)가 떠 있는지. 포트가 달라도 찾는다."""
    from pathlib import Path

    import psutil

    from .settings import HOME_DIR

    me = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    tools = {"status", "stop", "reset", "ask", "download-model", "download-llm", "llm-server"}
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmd = p.info["cmdline"] or []
            name = (p.info["name"] or "").lower()
            # uv run baton 은 python 프로세스, 실행 파일 하나(Baton-less.exe)로 켜면 그 안의 baton.exe
            if p.info["pid"] in me or not (name.startswith("python") or name == "baton.exe"):
                continue
            if not any(os.path.basename(c).lower() in ("baton", "baton.exe") for c in cmd) or tools & set(cmd):
                continue
            env = p.environ()
            home = Path(env["BATON_HOME"]) if env.get("BATON_HOME") else HOME_DIR
            d = Path(env.get("DATA_DIR") or "./data")
            if (d if d.is_absolute() else home / d).resolve() == data_path:
                return True
        except psutil.AccessDenied:
            return True  # 확인할 수 없으면 떠 있다고 보고 DB 를 건드리지 않는다
        except (psutil.Error, TypeError):
            continue
    return False


def _leftover_db():
    """앱은 꺼졌는데 내장 DB(data/pg)가 남아 있으면 그 폴더(외부 DB 를 쓰거나 앱이 떠 있으면 None)."""
    from .settings import get_settings

    s = get_settings()
    pg = s.data_path / "pg"
    return pg if not s.database.url and (pg / "postmaster.pid").exists() and not _app_running(s.data_path) else None


def _stop_db(pg) -> None:
    try:
        from pgserver import _commands
        _commands.pg_ctl(["-w", "stop", "-m", "fast"], pgdata=pg)
    except Exception:
        pass


def status(args) -> None:
    from .settings import CLI, LAUNCHER

    port = _running_port(args)
    h = _health(port)
    if h:
        since = f" · {_since(h['started'])} 부터" if h.get("started") else ""
        print(f"  ● 실행 중 → http://127.0.0.1:{port}  (PID {h.get('pid', '?')}{since} · 버전 {h.get('version')})")
        print(f"    끄기: {CLI} stop")
        return
    other = _listener(port)
    if other:
        print(f"  ○ Baton-less 가 응답하지 않습니다. 포트 {port} 를 쓰는 프로그램: {other.name()} (PID {other.pid})")
        print(f"    멈춘 Baton-less 라면: {CLI} stop --force")
    else:
        print(f"  ○ 실행 중이 아닙니다(포트 {port}).  켜기: {LAUNCHER}")
        if pg := _leftover_db():
            print(f"    [주의] 강제로 꺼진 뒤 내장 DB 가 남아 있습니다({pg}). 정리: {CLI} stop")
    raise SystemExit(3)


def stop(args) -> None:
    import time

    import httpx

    from .settings import CLI

    port = _running_port(args)
    h = _health(port)
    proc = None if h else _listener(port)
    if h:
        try:
            token = _token_file(port).read_text(encoding="utf-8").strip() if _token_file(port).exists() else ""
            r = httpx.post(f"http://127.0.0.1:{port}/api/shutdown", headers={"X-Baton-Stop": token}, timeout=5, trust_env=False)
            if r.status_code != 200:
                print(f"  끄지 못했습니다: {r.json().get('detail', r.status_code)}")
                raise SystemExit(1)
        except httpx.HTTPError:
            pass  # 끄는 중에 연결이 끊길 수 있다
        print(f"  끄는 중… (PID {h.get('pid', '?')})", flush=True)
        for _ in range(60):
            if not _health(port) and not _listener(port):
                break
            time.sleep(0.5)
        else:
            print(f"  30초 안에 꺼지지 않았습니다. 강제로 끄려면: {CLI} stop --force")
            raise SystemExit(1)
    elif proc and args.force:
        print(f"  응답이 없어 강제로 끕니다: {proc.name()} (PID {proc.pid})", flush=True)
        for p in proc.children(recursive=True) + [proc]:
            try:
                p.kill()
            except Exception:
                pass
    elif proc:
        print(f"  포트 {port} 의 프로그램({proc.name()}, PID {proc.pid})이 Baton-less 로 응답하지 않습니다.")
        print(f"  멈춘 Baton-less 가 맞으면: {CLI} stop --force")
        raise SystemExit(1)
    elif not _leftover_db():
        print(f"  실행 중이 아닙니다(포트 {port}).")
        return
    for _ in range(10):  # 정상 종료면 내장 DB 도 곧 멈춘다 — 그래도 남으면(강제 종료 흔적) 정리
        if not _leftover_db():
            break
        time.sleep(0.5)
    if pg := _leftover_db():
        _stop_db(pg)
        print("  남아 있던 내장 DB 를 정리했습니다.")
    print("  껐습니다.")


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


def _prepare_lan(s) -> None:
    """같은 망에 열기: 접근 코드가 없으면 만들어 .env 에 적는다(알려 준 사람만 들어오게). 같은 프로젝트를 함께 보려고 여는 것이므로
    작업공간은 나누지 않는다(자동일 때 — 공개 웹 체험판은 나눈다)."""
    import secrets

    from . import envfile

    if not s.app.access_code:
        s.app.access_code = secrets.token_hex(4)
        try:
            envfile.set_value("APP_ACCESS_CODE", s.app.access_code)
        except OSError:
            print("    [주의] .env 에 쓰지 못해 이번 실행에만 이 코드를 씁니다.", flush=True)
    if s.app.isolate_projects == "auto":
        s.app.isolate_projects = "false"


def _print_lan(port: int, s) -> None:
    from . import workspace

    urls = [f"http://{ip}:{port}" for ip in lan_addresses()]
    if not urls:
        return
    print("  같은 망의 다른 PC 브라우저에서: " + "  ".join(urls), flush=True)
    print("    · 처음 한 번 Windows 방화벽 창이 뜨면 '개인 네트워크' 허용을 누르세요(안 뜨면 이 포트의 인바운드를 허용).", flush=True)
    if s.app.access_code:
        print(f"    · 접근 코드: {s.app.access_code}  — 함께 쓸 사람에게 알려 주세요(바꾸기: .env 의 APP_ACCESS_CODE).", flush=True)
    else:
        print("    · 접근 코드가 없어 같은 망의 누구나 들어올 수 있습니다 — .env 에 APP_ACCESS_CODE 를 정하세요.", flush=True)
    if workspace.enabled():
        print("    · 브라우저마다 작업공간이 나뉩니다. 같은 과에서 함께 쓰려면 .env 에 ISOLATE_PROJECTS=false.", flush=True)
    print(flush=True)


def _open_when_ready(url: str) -> None:
    """서버가 응답하면 기본 브라우저로 연다(run.bat · run.sh 가 쓴다). 앱 창(Baton-less.exe)으로 켰으면 창이 열므로 브라우저는 열지 않는다."""
    import threading
    import time
    import webbrowser

    import httpx

    from .settings import DESKTOP

    def wait():
        for _ in range(240):
            try:
                if httpx.get(f"{url}/api/health", timeout=2, trust_env=False).status_code == 200:
                    if DESKTOP:
                        print(f"  준비됐습니다 → {url} (앱 창)", flush=True)
                    else:
                        print(f"\n  준비됐습니다 → {url}\n"
                              "  브라우저가 안 열리면 위 주소를 Chrome·Edge 주소창에 넣으세요.\n"
                              "  이 창은 쓰는 동안 켜 두고, 다 쓰면 그냥 닫으세요(X). 자료는 남아 있습니다.\n", flush=True)
                    if not DESKTOP and not os.environ.get("BATON_NO_BROWSER"):  # 실행 파일 시험(scripts/build_exe.py --check)은 브라우저를 열지 않는다
                        webbrowser.open(url)
                    _after_ready()
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
    threading.Thread(target=wait, daemon=True).start()


def _after_ready() -> None:
    """창에 지금 실행 상태를 알리고, 빠진 모델을 뒤에서 받기 시작한다."""
    from . import prepare

    try:
        prepare.print_status()
        prepare.start()
    except Exception:  # noqa: BLE001 — 안내·미리 받기가 실패해도 앱은 그대로 쓴다
        logging.getLogger(__name__).warning("실행 상태를 만들지 못했습니다", exc_info=True)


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
        _stop_db(target)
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
    sub.add_parser("status", help="실행 중인지 확인")
    sp = sub.add_parser("stop", help="실행 중인 앱 끄기(정상 종료)")
    sp.add_argument("--force", action="store_true", help="응답이 없으면 그 포트의 프로세스를 강제로 끄고 내장 DB 를 정리")
    args = parser.parse_args()
    if args.cmd in ("status", "stop"):
        logging.getLogger("httpx").setLevel(logging.WARNING)  # 상태 확인 요청 기록은 남기지 않는다
    {"download-model": download_model, "download-llm": download_llm, "ask": ask, "reset": reset,
     "status": status, "stop": stop}.get(args.cmd, serve)(args)


if __name__ == "__main__":
    main()
