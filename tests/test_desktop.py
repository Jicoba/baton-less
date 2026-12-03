"""앱 창(Baton-less.exe)과 설정 화면: 창의 자동 로그인 · 설정 → 앱(같은 망 공유 · 폴더) · 설정 → LLM 서버(서버 관리 대신 부르기).

실행기(C#)를 실제로 켜는 시험은 오래 걸려 여기서 하지 않는다: uv run python scripts/build_exe.py --check
"""
import subprocess

import pytest
from fastapi.testclient import TestClient

from app import envfile
from app.llm import server_proc
from app.main import app
from app.settings import get_settings


@pytest.fixture
def here():
    """이 PC 에서 127.0.0.1 로 직접 연 화면(앱 창도 같다)."""
    return TestClient(app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8000")


@pytest.fixture
def other():
    """같은 망의 다른 PC 브라우저."""
    return TestClient(app, client=("192.168.0.20", 50000), base_url="http://192.168.0.10:8000")


@pytest.fixture
def code(monkeypatch):
    monkeypatch.setattr(get_settings().app, "access_code", "같은망코드")
    return "같은망코드"


def test_desktop_window_enters_without_access_code(client, here, code, monkeypatch):
    """창의 첫 주소에 실행기가 만든 열쇠가 맞으면 코드를 묻지 않고 들어간다. 틀린 열쇠 · 다른 PC 는 코드가 그대로 필요하다."""
    monkeypatch.setattr(app.state, "stop_token", "열쇠-1234", raising=False)
    assert here.get("/api/projects").status_code == 401
    r = here.get("/api/session/desktop", params={"key": "틀림", "next": "/settings"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings" and "set-cookie" not in r.headers
    assert here.get("/api/projects").status_code == 401
    r = here.get("/api/session/desktop", params={"key": "열쇠-1234", "next": "/settings?tab=app"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings?tab=app" and r.headers["cache-control"] == "no-store"
    assert here.get("/api/projects").status_code == 200
    # 다른 곳으로 보내는 next 는 받지 않는다
    assert here.get("/api/session/desktop", params={"key": "x", "next": "//evil.example"}, follow_redirects=False).headers["location"] == "/"


def test_desktop_key_does_not_work_from_another_pc(client, other, code, monkeypatch):
    monkeypatch.setattr(app.state, "stop_token", "열쇠-1234", raising=False)
    other.get("/api/session/desktop", params={"key": "열쇠-1234"}, follow_redirects=False)
    assert other.get("/api/projects").status_code == 401


def test_app_settings_lan_toggle_writes_env(client, here, monkeypatch, tmp_path):
    """같은 망 공유: .env 의 APP_HOST 로 남기고(다시 켜면 적용) 지금 상태(on)와 저장한 값(saved)을 따로 알려 준다."""
    monkeypatch.setattr(envfile, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("APP_HOST", "")
    st = here.get("/api/settings/app").json()
    assert st["lan"] == {"on": False, "saved": False, "forced": False, "urls": [], "has_code": False, "code": ""}
    assert {"home", "data", "models"} <= set(st["paths"]) and st["run"] and st["version"]
    st = here.put("/api/settings/app", json={"lan": True}).json()
    assert st["lan"]["saved"] is True and st["lan"]["on"] is False  # 다시 켤 때까지는 이 PC 에만
    assert "APP_HOST=0.0.0.0" in envfile.ENV_PATH.read_text(encoding="utf-8")
    here.put("/api/settings/app", json={"lan": False})
    assert "APP_HOST=0.0.0.0" not in envfile.ENV_PATH.read_text(encoding="utf-8")


def test_app_settings_hide_paths_and_code_from_other_pcs(client, other, code, monkeypatch):
    other.post("/api/session", json={"code": code})
    monkeypatch.setattr(get_settings().app, "host", "0.0.0.0")
    st = other.get("/api/settings/app").json()
    assert "paths" not in st and st["lan"]["on"] and st["lan"]["has_code"] and st["lan"]["code"] == ""
    assert other.post("/api/settings/app/open/home").status_code == 403  # 다른 PC 의 화면이 이 PC 에 창을 띄우지 않게
    assert other.put("/api/settings/app", json={"lan": False}).status_code == 403


def test_open_folder_only_known_folders(client, here, monkeypatch):
    opened = []
    monkeypatch.setattr("app.api.system.os.startfile", lambda p: opened.append(str(p)), raising=False)
    monkeypatch.setattr("app.api.system.subprocess.Popen", lambda cmd: opened.append(cmd[-1]))
    assert here.post("/api/settings/app/open/data").status_code == 200
    assert opened and opened[-1] == str(get_settings().data_path)
    assert here.post("/api/settings/app/open/secret").status_code == 404


def test_llm_server_tab_when_server_is_off(client, here, other, monkeypatch):
    """서버가 꺼져 있으면 상태만(관리 정보 없음). 모델 단추는 이 PC 화면에서만, 꺼져 있으면 까닭을 알려 준다."""
    monkeypatch.setattr(server_proc, "_port", lambda: None)
    monkeypatch.setattr(server_proc, "_ollama", lambda: None)
    monkeypatch.setattr(server_proc, "_ollama_running", lambda: False)
    st = here.get("/api/settings/llm-server").json()
    assert st["running"] is False and "admin" not in st and st["can_edit"] is True
    r = here.post("/api/settings/llm-server/pull", json={"model": "exaone3.5:7.8b"})
    assert r.status_code == 400 and "꺼져" in r.json()["detail"]
    assert here.post("/api/settings/llm-server/nope", json={"model": "x"}).status_code == 404
    assert other.get("/api/settings/llm-server").json()["can_edit"] is False


def test_llm_server_actions_go_to_the_server_admin_api(client, here, monkeypatch):
    calls = []

    def fake(method, path, body=None, timeout=15.0):
        calls.append((method, path, body))
        return {"ok": True, "ms": 10} if path != "/admin/state" else {"models": [], "urls": [], "config": {"host": "127.0.0.1", "keys": 0}}

    monkeypatch.setattr(server_proc, "admin", fake)
    monkeypatch.setattr(server_proc, "status", lambda: {"running": True, "port": 8100})
    monkeypatch.setattr(server_proc, "api_key", lambda: "bl-비밀키")
    assert here.get("/api/settings/llm-server").json()["key"] == "bl-비밀키"
    assert here.post("/api/settings/llm-server/load", json={"model": "gemma4:12b-it-qat"}).json()["ok"]
    here.post("/api/settings/llm-server/delete", json={"model": "hf.co/x/y:Q4"})
    assert calls[1] == ("POST", "/admin/load", {"model": "gemma4:12b-it-qat"})
    assert calls[2][:2] == ("DELETE", "/admin/models/hf.co%2Fx%2Fy%3AQ4")


def test_api_key_reads_server_env(tmp_path, monkeypatch):
    monkeypatch.setattr(server_proc, "SERVER_HOME", tmp_path)
    assert server_proc.api_key() == ""
    (tmp_path / ".env").write_text("LLM_SERVER_PORT=8100\nLLM_SERVER_API_KEYS= bl-첫째 ,bl-둘째\n", encoding="utf-8")
    assert server_proc.api_key() == "bl-첫째"


def test_llm_server_breaks_away_from_the_desktop_job(monkeypatch):
    """앱 창은 창을 닫을 때 자식 프로세스를 함께 끝낸다 — 앱과 따로 도는 LLM 서버 · Ollama 는 빠져나와야 남는다."""
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows 작업 개체")
    monkeypatch.setattr(server_proc, "DESKTOP", True)
    assert server_proc._quiet()["creationflags"] & subprocess.CREATE_BREAKAWAY_FROM_JOB
    monkeypatch.setattr(server_proc, "DESKTOP", False)  # 개발 실행(uv run baton)은 다른 작업 개체 안일 수 있어 빠져나가기를 청하지 않는다
    assert not server_proc._quiet()["creationflags"] & subprocess.CREATE_BREAKAWAY_FROM_JOB


def test_llm_server_keeps_a_hidden_console(tmp_path):
    """콘솔이 없는(DETACHED) 서버가 nvidia-smi 같은 콘솔 프로그램을 부르면 그때마다 새 콘솔 창이 깜빡인다.
    창 없는 콘솔(CREATE_NO_WINDOW)을 주면 그 아래 프로그램이 물려받아 창이 생기지 않는다 — 손자 프로세스로 잰다."""
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows 콘솔")
    flags = server_proc._quiet()["creationflags"]
    assert flags & subprocess.CREATE_NO_WINDOW and not flags & subprocess.DETACHED_PROCESS
    grand = "import ctypes; print(ctypes.windll.kernel32.GetConsoleWindow())"
    child = ("import subprocess, sys; r = subprocess.run([sys.executable, '-c', %r], capture_output=True, text=True);"
             "open(sys.argv[1], 'w').write(r.stdout)") % grand
    out = tmp_path / "hwnd.txt"
    subprocess.run([sys.executable, "-c", child, str(out)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=60, **server_proc._quiet())
    assert out.read_text().strip() == "0"  # 손자에게 콘솔 창이 없다
