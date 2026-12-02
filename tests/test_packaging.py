"""실행 파일 하나(Baton-less.exe): 진입점의 옵션 옮기기 · 쓰는 자료 폴더(BATON_HOME) · 묶음에 넣을 자료.

실행 파일을 실제로 만들어 켜 보는 시험은 오래 걸려 여기서 하지 않는다: uv run python scripts/build_exe.py --check
"""
import importlib.util
import json
import os
import re
import subprocess
import sys

from app.settings import ROOT_DIR


def _entry():
    spec = importlib.util.spec_from_file_location("baton_entry", ROOT_DIR / "packaging" / "baton_entry.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_entry_maps_run_bat_options():
    e = _entry()
    assert e.serve_plan([]) == (["--open"], {}, True)
    out, env, check = e.serve_plan(["lan", "cpu", "--port", "8010"])
    assert out == ["--open", "--host", "0.0.0.0", "--port", "8010"] and env["LLM_DEVICE"] == "cpu" and check
    out, env, check = e.serve_plan(["offline"])
    assert env == {"OFFLINE": "true", "BATON_NET": "forced"} and not check
    assert e.serve_plan(["online"])[2] is False
    # 명령의 --port 는 앞으로(app/__main__.py 의 인자 순서)
    assert e.app_argv(["stop", "--port", "8010", "--force"]) == ["--port", "8010", "stop", "--force"]
    assert e.app_argv(["status"]) == ["status"]


def test_home_dir_follows_baton_home(tmp_path):
    """실행기가 정한 자료 폴더(BATON_HOME)에 .env · data/ 를 둔다 — 묶음 안(ROOT_DIR)은 읽기만."""
    code = ("import json; from app import envfile; from app.settings import HOME_DIR, ROOT_DIR, get_settings;"
            "s = get_settings(); print(json.dumps({'home': str(HOME_DIR), 'root': str(ROOT_DIR), 'data': str(s.data_path),"
            "'models': str(s.models_path), 'env': str(envfile.ENV_PATH)}))")
    env = {k: v for k, v in os.environ.items() if k not in ("DATA_DIR", "MODELS_DIR")}
    env["BATON_HOME"] = str(tmp_path)
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT_DIR, env=env, capture_output=True, text=True, encoding="utf-8", check=True)
    got = json.loads(out.stdout.strip().splitlines()[-1])
    home = str(tmp_path.resolve())
    assert got["home"] == home and got["root"] == str(ROOT_DIR)
    assert got["data"] == str(tmp_path.resolve() / "data") and got["models"].startswith(home)
    assert got["env"] == str(tmp_path.resolve() / ".env")


def test_spec_bundles_files_the_app_reads():
    """앱이 실행 중에 읽는 파이썬 밖의 파일(app/ 안의 JSON · SKILL.md 등)과 화면·데모·LLM 서버는 묶음에 넣는다."""
    spec = (ROOT_DIR / "packaging" / "baton.spec").read_text(encoding="utf-8")
    call = spec[spec.index("datas = as_data(tracked("):]
    bundled = re.findall(r'"([^"]+)"', call[:call.index("))")])
    files = subprocess.run(["git", "ls-files", "app"], cwd=ROOT_DIR, capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    missing = [f for f in files if not f.endswith(".py") and not any(f == b or f.startswith(b + "/") for b in bundled)]
    assert not missing, f"packaging/baton.spec 의 tracked(...)에 더하세요: {missing}"
    for need in ("config.yaml", "web", "demo", "사용안내.html", "llm-server/server", "llm-server/web", "llm-server/catalog.yaml"):
        assert need in bundled, need
    assert "pginstall" in spec
    assert 'contents_directory="."' in spec  # 풀었을 때 경로를 짧게(Windows 260자)


def test_launcher_and_build_agree():
    """실행기(C#)와 만들기 스크립트가 같은 판 표시 파일 이름을 쓴다."""
    cs = (ROOT_DIR / "packaging" / "launcher" / "Launcher.cs").read_text(encoding="utf-8")
    build = (ROOT_DIR / "scripts" / "build_exe.py").read_text(encoding="utf-8")
    assert 'BuildEntry = "baton-build.txt"' in cs and 'BUILD_ENTRY = "baton-build.txt"' in build
    assert '"Baton-less-data"' in cs and 'Path.Combine(dir, "baton.exe")' in cs
