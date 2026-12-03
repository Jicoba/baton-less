"""이 PC 의 LLM 서버(llm-server/) 켜고 끄기 — 화면 [설정 → LLM 서버]의 [서버 켜기]·[끄기]와 모델 관리.

llm-server\\run.bat 을 따로 누르지 않아도 되게, 앱이 같은 일을 뒤에서 한다:
  1. Ollama 가 꺼져 있으면 `ollama serve` 를 켠다(설치돼 있지 않으면 설치 안내를 돌려준다)
  2. llm-server 폴더에서 `uv run baton-llm` 을 창 없이 띄운다(처음에는 패키지를 받느라 1~2분) — 출력은 llm-server/data/server.log
     실행 파일 하나(Baton-less.exe)로 켰으면 묶음 안의 서버를 `baton.exe llm-server` 로 띄우고, 쓰는 자료(.env · data)는
     자료 폴더의 llm-server/ 에 둔다(LLM_SERVER_HOME — packaging/baton_entry.py).
서버는 앱과 따로 도는 프로그램이라 앱을 꺼도 계속 돈다(끄기는 [서버 끄기] 또는 llm-server 의 `baton-llm stop`).
켤 수 있는 것은 이 PC 에서 연 화면뿐이다(app/api/ai.py 가 can_change_settings 로 막는다).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from ..settings import DESKTOP, FROZEN, HOME_DIR, ROOT_DIR

LLM_DIR = ROOT_DIR / "llm-server"                            # 서버 코드 · catalog.yaml · 상태 화면(실행 파일이면 묶음 안)
SERVER_HOME = HOME_DIR / "llm-server" if FROZEN else LLM_DIR  # 서버의 .env · data/(실행 파일이면 자료 폴더 안)
DATA_DIR = SERVER_HOME / "data"
LOG_FILE = DATA_DIR / "server.log"
PORTS = range(8100, 8110)
OLLAMA_URL = "http://127.0.0.1:11434/api/version"
OLLAMA_DOWNLOAD = "https://ollama.com/download"

_lock = threading.Lock()
_proc: dict = {"p": None, "started": 0.0}


def _quiet() -> dict:
    """창 없이 · 앱과 따로(앱을 꺼도 서버는 남는다). 앱 창(Baton-less.exe)은 창을 닫을 때 그 안의 프로세스를 함께 끝내는
    작업 개체로 앱을 감싸므로, 서버·Ollama 는 거기서 빠져나와야 남는다(실행기가 빠져나가기를 허락해 둠 — packaging/desktop/Native.cs).
    DETACHED_PROCESS(콘솔 없음)는 쓰지 않는다: 콘솔이 없는 서버가 nvidia-smi · Ollama 실행기 같은 콘솔 프로그램을 부르면
    부를 때마다 새 콘솔 창이 떴다 사라진다. CREATE_NO_WINDOW 는 창 없는 콘솔을 따로 만들어 그 아래 프로그램이 물려받는다."""
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        if DESKTOP:
            flags |= subprocess.CREATE_BREAKAWAY_FROM_JOB
        return {"creationflags": flags}
    return {"start_new_session": True}


def _uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    for p in (ROOT_DIR / "runtime" / "tools" / "uv.exe", ROOT_DIR / "runtime" / "tools" / "uv"):  # run.bat 이 받아 둔 실행 도구
        if p.exists():
            return str(p)
    return None


def _ollama() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(local) if local.exists() else None


def _ollama_running() -> bool:
    try:
        return httpx.get(OLLAMA_URL, timeout=1.5, trust_env=False).status_code == 200  # 기관 프록시를 거치지 않게(127.0.0.1)
    except httpx.HTTPError:
        return False


def _port() -> int | None:
    """켜진 서버의 번호: 켜져 있는 동안 서버가 남기는 번호 파일, 없으면 기본 8100 만 본다
    (Windows 는 꺼진 포트의 거절도 늦게 알려 줘 여러 번호를 두드리면 화면이 몇 초씩 기다린다)."""
    try:
        candidates = [int((DATA_DIR / "port").read_text(encoding="utf-8").strip())]
    except (OSError, ValueError):
        candidates = [PORTS[0]]
    for port in candidates:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=httpx.Timeout(1.5, connect=0.5), trust_env=False).status_code == 200:
                return port
        except httpx.HTTPError:
            continue
    return None


def _log_tail(lines: int = 12) -> str:
    try:
        text = LOG_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def status() -> dict:
    port = _port()
    p = _proc["p"]
    alive = p is not None and p.poll() is None
    out = {"available": LLM_DIR.is_dir(), "running": port is not None, "port": port,
           "starting": port is None and alive, "ollama": bool(_ollama()), "ollama_running": _ollama_running(),
           "uv": FROZEN or bool(_uv()), "download": OLLAMA_DOWNLOAD}
    if port is None and p is not None and not alive:  # 켜다가 멈췄으면 까닭을 보인다
        out["error"] = f"서버가 켜지지 않았습니다(종료 코드 {p.returncode})."
        out["log"] = _log_tail()
    elif out["starting"]:
        out["elapsed"] = round(time.monotonic() - _proc["started"])
        out["log"] = _log_tail(4)
    return out


def start(lan: bool = False) -> dict:
    """lan: 다른 PC 도 이 서버를 쓰게(0.0.0.0) — 서버가 API 키가 없으면 만들어 .env 에 남긴다(baton-llm lan)."""
    with _lock:
        if not LLM_DIR.is_dir():
            raise RuntimeError("llm-server 폴더가 없습니다.")
        if _port() is not None:
            return status()
        p = _proc["p"]
        if p is not None and p.poll() is None:
            return status()  # 켜는 중
        uv = None if FROZEN else _uv()
        if not FROZEN and not uv:
            raise RuntimeError("실행 도구(uv)를 찾지 못했습니다. llm-server 폴더의 run.bat 으로 한 번 켜 주세요.")
        ollama = _ollama()
        if not ollama:
            raise RuntimeError(f"이 PC 에 Ollama 가 없습니다. {OLLAMA_DOWNLOAD} 에서 설치한 뒤 다시 누르세요"
                               "(LLM 서버는 Ollama 로 오픈모델을 돌립니다).")
        env = dict(os.environ)
        env["PATH"] = str(Path(ollama).parent) + os.pathsep + env.get("PATH", "")
        if (ROOT_DIR / "runtime" / "ready.txt").exists():  # 폴더째 옮긴 PC: 받아 둔 것만 쓴다(run.bat 과 같게)
            env.setdefault("UV_OFFLINE", "1")
            env.setdefault("UV_PYTHON_DOWNLOADS", "never")
        if not _ollama_running():
            subprocess.Popen([ollama, "serve"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, **_quiet())
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not (SERVER_HOME / ".env").exists() and (LLM_DIR / ".env.example").exists():
            shutil.copyfile(LLM_DIR / ".env.example", SERVER_HOME / ".env")
        if FROZEN:  # 묶음 안의 서버(packaging/baton_entry.py 의 llm-server 명령) — 쓰는 자료는 자료 폴더에
            env["LLM_SERVER_HOME"] = str(SERVER_HOME)
            cmd = [sys.executable, "llm-server"]
        else:
            cmd = [uv, "run", "baton-llm"]
        if lan:
            cmd.append("lan")
        log = open(LOG_FILE, "w", encoding="utf-8")  # noqa: SIM115 — 자식 프로세스가 계속 쓴다
        try:
            _proc["p"] = subprocess.Popen(cmd, cwd=LLM_DIR, env=env, stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=subprocess.STDOUT, **_quiet())
        finally:
            log.close()
        _proc["started"] = time.monotonic()
        return status()


def admin(method: str, path: str, body: dict | None = None, timeout: float = 15.0) -> dict:
    """켜져 있는 이 PC 의 LLM 서버 관리 API(/admin/...)를 대신 부른다 — 화면 [설정 → LLM 서버]가 서버 상태 화면을 따로 열지 않고
    모델 받기·불러오기·기본 모델·시험을 하게. 서버는 이 PC(127.0.0.1)에서 온 관리 요청을 키 없이 받는다."""
    port = _port()
    if port is None:
        raise RuntimeError("LLM 서버가 꺼져 있습니다. 먼저 [서버 켜기]를 누르세요.")
    try:
        r = httpx.request(method, f"http://127.0.0.1:{port}{path}", json=body, timeout=timeout, trust_env=False)
    except httpx.HTTPError as e:
        raise RuntimeError(f"LLM 서버에 닿지 못했습니다: {e}") from e
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text[:200]
        raise RuntimeError(str(detail or f"LLM 서버 오류({r.status_code})"))
    return r.json()


def api_key() -> str:
    """다른 PC 가 이 서버를 쓸 때 넣는 키(서버 .env 의 LLM_SERVER_API_KEYS 첫 값). 없으면 빈 글."""
    try:
        text = (SERVER_HOME / ".env").read_text(encoding="utf-8-sig")
    except OSError:
        return ""
    for line in text.splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "LLM_SERVER_API_KEYS":
            keys = [k.strip() for k in value.split(",") if k.strip()]
            return keys[0] if keys else ""
    return ""


def stop() -> dict:
    """서버가 켤 때 이 PC 에 남긴 열쇠로 정상 종료를 요청한다(baton-llm stop 과 같다). Ollama 는 그대로 둔다."""
    port = _port()
    if port is None:
        return status()
    try:
        token = (DATA_DIR / f"stop-{port}.token").read_text(encoding="utf-8").strip()
    except OSError as e:
        raise RuntimeError("이 앱이 켠 서버가 아니라 끌 열쇠가 없습니다 — 서버 창에서 Ctrl+C 로 끄세요.") from e
    try:
        httpx.post(f"http://127.0.0.1:{port}/shutdown", headers={"x-baton-stop": token}, timeout=5, trust_env=False)
    except httpx.HTTPError:
        pass
    for _ in range(20):
        if _port() is None:
            break
        time.sleep(0.5)
    return status()
