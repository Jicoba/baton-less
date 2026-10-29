"""명령: baton-llm [--host 0.0.0.0] [--port 8100] · baton-llm lan · baton-llm new-key · baton-llm check · status · stop

  (인수 없음)  서버 실행 → http://127.0.0.1:8100 (상태 화면), API 는 /v1 — 이 PC 의 Baton-less 만 씀(키 없어도 됨)
  lan          다른 PC 도 이 PC 를 LLM 서버로 쓰게 켠다(= --host 0.0.0.0). API 키가 없으면 하나 만들고 접속 주소를 보여 준다
  new-key      API 키를 하나 만들어 .env 의 LLM_SERVER_API_KEYS 에 더한다(다른 PC·웹 체험판이 쓸 키)
  check        엔진(Ollama) 연결 · GPU · 설치된 모델과 이 PC 적합성을 보여 준다
  status       켜져 있는지(주소·PID·켠 시각·엔진·불러온 모델) 확인
  stop         켜져 있는 서버를 끈다(정상 종료). --force: 응답이 없으면 그 포트의 프로세스를 강제로. Ollama 는 끄지 않는다
"""
from __future__ import annotations

import argparse
import asyncio
import ipaddress
import os
import secrets
import sys

from .config import ROOT


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def new_key() -> str:
    env = ROOT / ".env"
    key = "bl-" + secrets.token_urlsafe(32)
    lines = env.read_text(encoding="utf-8-sig").splitlines() if env.exists() else []
    out, done = [], False
    for line in lines:
        if line.strip().startswith("LLM_SERVER_API_KEYS="):
            cur = line.split("=", 1)[1].strip()
            out.append(f"LLM_SERVER_API_KEYS={cur + ',' if cur else ''}{key}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"LLM_SERVER_API_KEYS={key}")
    env.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")
    print(f"새 API 키를 {env} 에 더했습니다(서버를 다시 켜면 적용).\n\n  {key}\n")
    print("Baton-less 쪽 .env 에는 BATON_LLM_API_KEY=<위 키> 를 넣으세요(또는 화면 [AI 설정 → LLM 서버]).")
    return key


def print_lan(port: int) -> None:
    """다른 PC 의 Baton-less 가 넣을 주소(같은 망)와 터널 안내."""
    from .app import lan_addresses

    urls = [f"http://{ip}:{port}/v1" for ip in lan_addresses()]
    print("\n  다른 PC 의 Baton-less → [AI 설정 → LLM 서버]에 넣을 주소: " + ("  ".join(urls) or "(내부 IP 를 찾지 못함 — ipconfig 로 확인)"))
    print("    · API 키: .env 의 LLM_SERVER_API_KEYS(여럿이면 하나) — 상태 화면 [연결 정보]에도 있습니다.")
    print("    · 처음 한 번 Windows 방화벽 창이 뜨면 '개인 네트워크' 허용을 누르세요.")
    print(f"    · 같은 망 밖(인터넷)에서는 터널을 쓰세요: cloudflared tunnel --url http://localhost:{port}  → 나온 https://…/v1\n")


def check() -> int:
    from .app import _describe, runtime
    from .hardware import detect

    r = runtime()
    hw = detect(force=True)
    print(f"GPU: {', '.join(f'{g.name} {g.total_gb}GB' for g in hw.gpus) or '없음(CPU 로 실행)'} · RAM {hw.ram_total_gb}GB")

    async def run():
        try:
            print(f"엔진: {r.engine.name} {await r.engine.version()} ({r.settings.engine_url or r.settings.ollama_url})")
            installed, running = await r.engine.installed(), await r.engine.running()
        except Exception as e:  # noqa: BLE001
            print(f"엔진에 연결하지 못했습니다: {e}")
            return 1
        print(f"설치된 모델 {len(installed)}개")
        for name in installed:
            d = _describe(name, installed, running)
            print(f"  - {name:40s} {d['fit_label']:12s} 필요 {d['need_gb']}GB {'(불러옴)' if d['loaded'] else ''}")
        return 0
    return asyncio.run(run())


def _health(port: int) -> dict | None:
    import httpx

    try:
        r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=3)
        return r.json() if r.status_code == 200 and "engine" in r.json() else None
    except (httpx.HTTPError, ValueError):
        return None


def _listener(port: int):
    import psutil

    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid:
                return psutil.Process(c.pid)
    except (psutil.Error, OSError):
        pass
    return None


def _token_file(port: int):
    from .config import get_settings

    return get_settings().data_dir / f"stop-{port}.token"


def status(port: int) -> int:
    import datetime as dt

    h = _health(port)
    if h:
        since = dt.datetime.fromtimestamp(h["started"]).strftime("%m-%d %H:%M") if h.get("started") else "?"
        engine = f"{h['engine']} {'연결됨' if h.get('ok') else '응답 없음 — ' + str(h.get('engine_version'))}"
        print(f"  ● 실행 중 → http://127.0.0.1:{port}  (PID {h.get('pid', '?')} · {since} 부터 · 엔진 {engine} · 불러온 모델 {h.get('loaded', 0)}개)")
        print("    끄기: uv run baton-llm stop")
        return 0
    other = _listener(port)
    if other:
        print(f"  ○ LLM 서버가 응답하지 않습니다. 포트 {port} 를 쓰는 프로그램: {other.name()} (PID {other.pid})")
        print("    멈춘 LLM 서버라면: uv run baton-llm stop --force")
    else:
        print(f"  ○ 실행 중이 아닙니다(포트 {port}).  켜기: run.bat 또는 uv run baton-llm")
    return 3


def stop(port: int, force: bool) -> int:
    import time

    import httpx

    h = _health(port)
    if h:
        tf = _token_file(port)
        try:
            r = httpx.post(f"http://127.0.0.1:{port}/shutdown", timeout=5,
                           headers={"X-Baton-Stop": tf.read_text(encoding="utf-8").strip() if tf.exists() else ""})
            if r.status_code != 200:
                print(f"  끄지 못했습니다: {r.json().get('detail', r.status_code)}")
                return 1
        except httpx.HTTPError:
            pass  # 끄는 중에 연결이 끊길 수 있다
        print(f"  끄는 중… (PID {h.get('pid', '?')})", flush=True)
        for _ in range(60):
            if not _health(port) and not _listener(port):
                print("  껐습니다(Ollama 는 그대로 — 모델 메모리는 Ollama 가 몇 분 뒤 내립니다).")
                return 0
            time.sleep(0.5)
        print("  30초 안에 꺼지지 않았습니다. 강제로 끄려면: uv run baton-llm stop --force")
        return 1
    proc = _listener(port)
    if not proc:
        print(f"  실행 중이 아닙니다(포트 {port}).")
        return 0
    if not force:
        print(f"  포트 {port} 의 프로그램({proc.name()}, PID {proc.pid})이 LLM 서버로 응답하지 않습니다.")
        print("  멈춘 LLM 서버가 맞으면: uv run baton-llm stop --force")
        return 1
    print(f"  응답이 없어 강제로 끕니다: {proc.name()} (PID {proc.pid})")
    for p in proc.children(recursive=True) + [proc]:
        try:
            p.kill()
        except Exception:
            pass
    _token_file(port).unlink(missing_ok=True)
    print("  껐습니다.")
    return 0


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="baton-llm", description="Baton LLM 서버")
    p.add_argument("command", nargs="?", choices=["serve", "lan", "new-key", "check", "status", "stop"], default="serve")
    p.add_argument("--host", default=None, help="받을 주소(기본 127.0.0.1, 같은 망·터널 공개는 0.0.0.0)")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--force", action="store_true", help="stop: 응답이 없으면 그 포트의 프로세스를 강제로 끈다")
    a = p.parse_args(argv)
    if a.command == "new-key":
        new_key()
        return
    if a.command == "lan":
        a.host = a.host or "0.0.0.0"
    if a.host:
        os.environ["LLM_SERVER_HOST"] = a.host
    if a.port:
        os.environ["LLM_SERVER_PORT"] = str(a.port)
    from .config import get_settings

    s = get_settings()
    if a.command == "check":
        sys.exit(check())
    if a.command == "status":
        sys.exit(status(s.port))
    if a.command == "stop":
        sys.exit(stop(s.port, a.force))
    if _health(s.port):
        print(f"이미 실행 중입니다 → http://127.0.0.1:{s.port}  (끄려면: uv run baton-llm stop)")
        return
    if not _is_loopback(s.host) and not s.api_keys:
        if a.command != "lan":
            print("이 PC 밖에서 받으려면(--host 0.0.0.0) API 키가 있어야 합니다. `baton-llm lan` 으로 켜면 키를 만들어 줍니다.")
            sys.exit(2)
        os.environ["LLM_SERVER_API_KEYS"] = new_key()  # .env 는 이미 읽었으므로 이번 실행에도 바로 쓴다
        get_settings.cache_clear()
        s = get_settings()
    import uvicorn

    print(f"Baton LLM 서버: http://127.0.0.1:{s.port}  (API: /v1 · 엔진 {s.engine} · 키 {len(s.api_keys)}개)"
          "  — 끄기: 이 창에서 Ctrl+C, 다른 창에서 uv run baton-llm stop")
    if not _is_loopback(s.host):
        print_lan(s.port)
    from .app import app

    server = uvicorn.Server(uvicorn.Config(app, host=s.host, port=s.port, log_level="info", proxy_headers=False))
    app.state.server = server  # /shutdown(baton-llm stop)이 정상 종료를 요청할 때 쓴다
    app.state.stop_token = secrets.token_urlsafe(24)
    token_file = _token_file(s.port)
    try:
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(app.state.stop_token, encoding="utf-8")
    except OSError:
        app.state.stop_token = ""  # 열쇠를 남기지 못하면 baton-llm stop 은 쓰지 못한다(Ctrl+C 는 그대로)
    try:
        server.run()
    finally:
        token_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
