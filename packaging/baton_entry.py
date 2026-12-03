"""실행 파일 하나(Baton-less.exe)의 앱 서버 진입점 — PyInstaller 로 묶은 baton.exe 가 이것을 돈다(packaging/baton.spec).

Baton-less.exe(앱 창 실행기, packaging/desktop/)가 묶음을 자료 폴더에 풀고 이 baton.exe 를 창 없이 켠 뒤(BATON_DESKTOP=1),
준비되면 앱 창(WebView2)에 화면을 띄운다. 브라우저는 열지 않고, 창을 닫으면 실행기가 끈다. 인터넷 확인은 run.bat 과 같다.

  Baton-less.exe                         켜기(앱 창)
  Baton-less.exe lan                     같은 망의 다른 PC 도 들어오게(접근 코드를 만들어 줌 — 화면 [설정 → 앱]에서도 켬)
  Baton-less.exe offline · online        인터넷을 쓰지 않음 · 인터넷 확인을 건너뜀
  Baton-less.exe --port 8010             포트를 정해서
  Baton-less.exe status · stop · reset   켜져 있는지 · 끄기 · 처음 상태로(app/__main__.py 의 명령과 같음 — 명령 창에 붙어 돈다)
  Baton-less.exe serve                   창 없이 서버만 켜고 기본 브라우저로 연다(서버 PC 용)
  Baton-less.exe llm-server [lan]        묶음 안의 LLM 서버(화면 [설정 → LLM 서버]의 [서버 켜기]가 씀, Ollama 필요)

쓰는 자료(.env · data/ · llm-server/)는 BATON_HOME(실행기가 정함 — 실행 파일 옆 Baton-less-data)에 둔다(app/settings.py).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_COMMANDS = {"status", "stop", "reset", "ask", "download-model", "download-llm"}


def _bundle() -> Path:
    """읽기만 하는 묶음 폴더(baton.exe 가 있는 곳). 묶지 않고 돌리면 저장소 루트."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))


def _online() -> bool:
    """모델 저장소(Hugging Face)에 닿는가 — run.bat 의 판별과 같다. 기관의 TLS 검사 프록시 뒤에서도(truststore)."""
    import httpx

    try:
        from app.hf import _verify

        verify = _verify()
    except Exception:  # noqa: BLE001 — 인증서 저장소를 못 읽으면 기본값으로
        verify = True
    try:
        httpx.head("https://huggingface.co/", timeout=httpx.Timeout(5, connect=4), verify=verify)
        return True
    except httpx.HTTPError:
        return False


def app_argv(argv: list[str]) -> list[str]:
    """app/__main__.py 의 인자로. --port · --host 는 명령 앞에 와야 하므로(`stop --port 8010` → `--port 8010 stop`) 앞으로 옮긴다."""
    front, rest, i = [], [], 0
    while i < len(argv):
        if argv[i] in ("--port", "--host") and i + 1 < len(argv):
            front += argv[i:i + 2]
            i += 2
            continue
        rest.append(argv[i])
        i += 1
    return [*front, *rest]


def serve_plan(argv: list[str]) -> tuple[list[str], dict[str, str], bool]:
    """켜기: run.bat 의 옵션(lan · cpu · offline · online)을 (baton 인자, 더할 환경변수, 인터넷 확인 여부)로 옮긴다."""
    out, env, check_net = ["--open"], {}, True
    for a in argv:
        low = a.lower()
        if low == "lan":
            out += ["--host", "0.0.0.0"]
            env["BATON_LAN"] = "1"  # 화면 [설정 → 앱]이 '켤 때 lan 으로 켬'을 알 수 있게
        elif low == "cpu":
            env.update(LLM_DEVICE="cpu", BATON_DEVICE="cpu")
        elif low == "offline":
            env.update(OFFLINE="true", BATON_NET="forced")
            check_net = False
        elif low == "online":
            check_net = False
        elif low != "serve":
            out.append(a)
    return out, env, check_net


def _run_app(argv: list[str]) -> None:
    from app.__main__ import main

    sys.argv = ["baton", *app_argv(argv)]
    main()


def _run_llm_server(argv: list[str]) -> None:
    """묶음 안의 llm-server(소스 그대로 묶음)를 돌린다. 쓰는 자료는 자료 폴더의 llm-server/ 에."""
    from app.settings import HOME_DIR

    os.environ.setdefault("LLM_SERVER_HOME", str(HOME_DIR / "llm-server"))
    Path(os.environ["LLM_SERVER_HOME"]).mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(_bundle() / "llm-server"))
    from server.__main__ import main  # noqa: E402 — 위에서 경로를 더한 뒤

    main(argv)


def main() -> None:
    import faulthandler

    if sys.stderr is not None:  # 네이티브 라이브러리가 죽으면(접근 위반 등) 어디서인지 창에 남긴다
        faulthandler.enable()
    argv = sys.argv[1:]
    if argv and argv[0] == "llm-server":
        _run_llm_server(argv[1:])
        return
    if any(a in APP_COMMANDS for a in argv):
        _run_app(argv)
        return
    out, env, check_net = serve_plan(argv)
    os.environ.update(env)
    if check_net and os.environ.get("OFFLINE", "").lower() not in ("1", "true", "yes", "on"):
        print("  인터넷 확인 중…", flush=True)
        if _online():
            os.environ["BATON_NET"] = "ok"
        else:  # 모델 내려받기만 쓰지 않는다 — 나머지는 그대로(run.bat 과 같음)
            os.environ.update(OFFLINE="true", BATON_NET="blocked")
    _run_app(out)


if __name__ == "__main__":
    main()
