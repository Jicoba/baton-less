"""실행: 포트를 쓰고 있으면 비어 있는 번호로 옮기고 알린다 · LLM 서버 번호 따라가기 · 같은 망 코드 · 배포용 ZIP 목록 · 실행 파일 규칙."""
import logging
import socket
import subprocess
from argparse import Namespace

import pytest

from app import __main__ as cli
from app import envfile, llm
from app.llm import openai_compat
from app.settings import ROOT_DIR, Settings, get_settings
from scripts import make_offline_bundle as bundle


@pytest.fixture
def busy_port():
    """이 시험 동안 다른 프로그램이 쓰는 포트."""
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        sk.listen()
        yield sk.getsockname()[1]


def test_pick_port_moves_to_next_free(busy_port, monkeypatch):
    monkeypatch.setattr(cli, "_health", lambda p: None)
    picked = cli._pick_port("127.0.0.1", busy_port, auto=True)
    assert picked.port > busy_port and not picked.running


def test_pick_port_uses_running_baton(busy_port, monkeypatch):
    monkeypatch.setattr(cli, "_health", lambda p: {"ok": True} if p == busy_port else None)
    picked = cli._pick_port("127.0.0.1", busy_port, auto=True)
    assert picked.port == busy_port and picked.running


def test_explicit_port_is_not_moved_but_suggests_one(busy_port, monkeypatch):
    monkeypatch.setattr(cli, "_health", lambda p: None)
    picked = cli._pick_port("127.0.0.1", busy_port, auto=False)
    assert picked.port == 0 and picked.free not in (0, busy_port)


def test_port_busy_sees_wildcard_listener():
    """윈도에서는 남이 0.0.0.0 으로 연 포트에도 127.0.0.1 로 붙을 수 있다 — 쓰고 있다고 봐야 한다."""
    with socket.socket() as sk:
        sk.bind(("0.0.0.0", 0))
        sk.listen()
        assert cli._port_busy("127.0.0.1", sk.getsockname()[1])


def test_serve_tells_when_moved(busy_port, monkeypatch, capsys):
    """옮겼으면 어느 번호로 왜 옮겼는지 창에 나온다."""
    import uvicorn

    monkeypatch.setattr(cli, "_health", lambda p: None)
    monkeypatch.setattr(cli, "_stop_db_on_window_close", lambda s: None)
    monkeypatch.setattr(cli, "_no_quick_edit", lambda: None)
    monkeypatch.setattr(cli, "_token_file", lambda port: ROOT_DIR / "data" / f"시험-{port}.token")
    monkeypatch.setattr(get_settings().app, "port", busy_port)
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.setattr(uvicorn.Server, "run", lambda self: None)
    cli.serve(Namespace(host="127.0.0.1", port="", open=False))
    out = capsys.readouterr().out
    assert f"포트 {busy_port}" in out and "번으로 켭니다" in out


def test_app_follows_llm_server_port(monkeypatch, tmp_path):
    """LLM 서버가 8100 을 못 써 8101 로 켜지면 같은 PC 의 앱이 따라간다. 다른 PC·다른 번호 주소는 그대로."""
    note = tmp_path / "port"
    note.write_text("8101", encoding="utf-8")
    monkeypatch.setattr(openai_compat, "LLM_SERVER_PORT_FILE", note)
    m = llm.get_llm("mypc")
    monkeypatch.setattr(m.profile, "base_url", "http://127.0.0.1:8100/v1")
    m.follow_server_port()
    assert m.profile.base_url == "http://127.0.0.1:8101/v1"
    monkeypatch.setattr(m.profile, "base_url", "http://192.168.0.10:8100/v1")
    m.follow_server_port()
    assert m.profile.base_url == "http://192.168.0.10:8100/v1"
    monkeypatch.setattr(m.profile, "base_url", "http://127.0.0.1:9000/v1")
    m.follow_server_port()
    assert m.profile.base_url == "http://127.0.0.1:9000/v1"


def test_lan_makes_access_code_and_shares_projects(monkeypatch, tmp_path, capsys):
    """run.bat lan: 코드 없이 같은 망에 열지 않는다(.env 에 적고 창에 보여 줌) · 같은 프로젝트를 함께 본다."""
    monkeypatch.setattr(envfile, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("APP_ACCESS_CODE", "")  # set_value 가 환경변수도 바꾼다 — 시험이 끝나면 되돌린다
    s = Settings.model_validate(get_settings().model_dump(by_alias=True))
    s.app.access_code, s.app.isolate_projects = "", "auto"
    cli._prepare_lan(s)
    code = s.app.access_code
    assert len(code) >= 8 and s.app.isolate_projects == "false"
    assert f"APP_ACCESS_CODE={code}" in envfile.ENV_PATH.read_text(encoding="utf-8")
    monkeypatch.setattr(cli, "lan_addresses", lambda: ["192.168.0.10"])
    cli._print_lan(8000, s)
    out = capsys.readouterr().out
    assert code in out and "http://192.168.0.10:8000" in out and "관리자" not in out


def test_bundle_never_takes_private_files():
    files = bundle.tracked_files()
    assert {"run.bat", "uv.lock", "scripts/launcher_messages.txt"} <= set(files)
    for f in files:
        assert f != ".env" and not f.startswith(("data/", "llm-server/data/", "runtime/", "dist/"))


BATCH_FILES = ["run.bat", "stop.bat", "llm-server/run.bat"]


@pytest.mark.parametrize("name", [*BATCH_FILES, "scripts/use_runtime.bat"])
def test_batch_files_stay_crlf(name):
    """LF 면 cmd 가 줄을 잘못 읽는 일이 있다."""
    raw = (ROOT_DIR / name).read_bytes()
    assert b"\r\n" in raw and not raw.replace(b"\r\n", b"").count(b"\n")


@pytest.mark.parametrize("name", BATCH_FILES)
def test_batch_files_set_utf8_first(name):
    """한글을 찍기 전에 코드 페이지를 맞춰야 한다."""
    assert (ROOT_DIR / name).read_bytes().decode("utf-8").splitlines()[1].startswith("chcp 65001")


@pytest.mark.parametrize("name", [*BATCH_FILES, "scripts/use_runtime.bat"])
def test_batch_bodies_stay_ascii(name):
    """cmd 는 UTF-8 배치를 읽다가 여러 바이트 글자 중간에서 줄을 잘라 나머지를 명령으로 실행한다 — 한글은 메시지 파일에 둔다.
    run.bat 맨 앞의 '압축 풀기' 안내만 예외: 압축을 안 풀고 열면 메시지 파일이 없고, 파일 앞쪽이라 잘릴 일이 없다."""
    raw = (ROOT_DIR / name).read_bytes()
    if name == "run.bat":
        head, _, raw = raw.partition(b":start")
        assert len(head) < 512
    assert raw.isascii(), [ln for ln in raw.splitlines() if not ln.isascii()][0].decode("utf-8")


@pytest.mark.parametrize("name", BATCH_FILES)
def test_batch_labels_and_messages_exist(name):
    """goto 대상과 찍는 안내가 모두 있어야 한다(없으면 그 경로에서 창이 그냥 닫히거나 말없이 넘어간다)."""
    import re

    text = (ROOT_DIR / name).read_text(encoding="utf-8")
    labels = set(re.findall(r"^:(\w+)", text, re.M))
    used = set(re.findall(r"(?:goto|call :)\s*:?(\w+)", text)) - {"eof"}
    assert used <= labels, used - labels
    messages = (ROOT_DIR / "scripts" / "launcher_messages.txt").read_text(encoding="utf-8")
    keys = {ln.split("|")[0] for ln in messages.splitlines() if "|" in ln and not ln.startswith("#")}
    said = set(re.findall(r"call :say (\w+)", text)) | set(re.findall(r'"%%a"=="(\w+)"', text))
    assert said <= keys, said - keys


def test_uv_lock_is_current():
    """run.bat 은 UV_FROZEN 으로 패키지를 맞추므로 잠금 파일이 pyproject 와 맞아야 한다."""
    r = subprocess.run(["uv", "lock", "--check", "--offline"], cwd=ROOT_DIR, capture_output=True, text=True, encoding="utf-8")
    if "offline" in (r.stderr or "").lower() and r.returncode != 0:
        pytest.skip("이 PC 캐시에 메타데이터가 없어 오프라인으로 확인할 수 없음")
    assert r.returncode == 0, r.stderr


def test_api_keys_stay_ascii_but_codes_may_be_korean(monkeypatch, tmp_path):
    """한글이 섞인 키는 HTTP 헤더를 만들다 죽는다. 접근 코드는 한글도 된다."""
    monkeypatch.setattr(envfile, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("APP_ACCESS_CODE", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with pytest.raises(ValueError):
        envfile.set_value("ANTHROPIC_API_KEY", "sk-한글섞임")
    envfile.set_value("APP_ACCESS_CODE", "한글코드")
    assert "APP_ACCESS_CODE=한글코드" in envfile.ENV_PATH.read_text(encoding="utf-8")


def test_owner_is_told_the_code_on_a_plain_run(monkeypatch, capsys):
    """run.bat lan 으로 코드가 생긴 뒤 그냥 run.bat 으로 켜도 자기 PC 에서 잠기지 않는다."""
    import uvicorn

    monkeypatch.setattr(cli, "_health", lambda p: None)
    monkeypatch.setattr(cli, "_port_busy", lambda h, p: False)
    monkeypatch.setattr(cli, "_stop_db_on_window_close", lambda s: None)
    monkeypatch.setattr(cli, "_no_quick_edit", lambda: None)
    monkeypatch.setattr(cli, "_open_when_ready", lambda url: None)
    monkeypatch.setattr(cli, "_token_file", lambda port: ROOT_DIR / "data" / f"시험-{port}.token")
    monkeypatch.setattr(get_settings().app, "access_code", "abcd1234")
    monkeypatch.setattr(uvicorn.Server, "run", lambda self: None)
    level = logging.getLogger().level
    try:
        cli.serve(Namespace(host="127.0.0.1", port="18999", open=True))
    finally:
        logging.getLogger().setLevel(level)
    assert "abcd1234" in capsys.readouterr().out
