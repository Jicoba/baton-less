"""제공 키(app/keybox.py): 운영자 키를 암호화해 둔 파일을 안내받은 코드로 열어, 키가 없는 API 자리에만 쓴다.
그리고 상용 API 오류 문구 · 이 PC 의 LLM 서버 켜고 끄기. 상용 API 는 부르지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest

from app import envfile, keybox

KEYS = {"ANTHROPIC_API_KEY": "sk-ant-test-" + "a" * 30, "OPENAI_API_KEY": "sk-test-" + "b" * 30}
CODE = "ABCDE-FGHJK-LMNPQ-RSTUV"
NEXT_WEEK = (dt.date.today() + dt.timedelta(days=7)).isoformat()


def test_seal_opens_only_with_the_code_and_until_cannot_be_edited():
    blob = keybox.seal(KEYS, CODE, NEXT_WEEK)
    text = json.dumps(blob)
    assert all(v not in text for v in KEYS.values()) and CODE not in text  # 저장소에는 암호문만
    assert keybox.open_blob(blob, "abcde fghjk lmnpq rstuv") == KEYS          # 띄어쓰기·소문자로 옮겨 적어도 열린다
    with pytest.raises(ValueError, match="코드가 맞지 않습니다"):
        keybox.open_blob(blob, "ABCDE-FGHJK-LMNPQ-RSTUW")
    with pytest.raises(ValueError):
        keybox.open_blob(blob | {"until": "2099-12-31"}, CODE)                 # 기한을 늘리면 열리지 않는다


@pytest.fixture
def box(monkeypatch, tmp_path):
    """임시 제공 키 파일 · 임시 .env, 시험이 끝나면 환경변수를 되돌린다."""
    f = tmp_path / "provided_keys.json"
    f.write_text(json.dumps(keybox.seal(KEYS, CODE, NEXT_WEEK)), encoding="utf-8")
    monkeypatch.setattr(keybox, "FILE", f)
    monkeypatch.setattr(envfile, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setitem(keybox._state, "keys", {})
    for name in (*keybox.NAMES, keybox.CODE_ENV):
        monkeypatch.delenv(name, raising=False)
    return f


def test_apply_fills_only_empty_key_slots(box, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-mine-" + "c" * 30)
    monkeypatch.setenv(keybox.CODE_ENV, CODE)
    assert keybox.apply() == ["ANTHROPIC_API_KEY"]  # 내 키가 있는 API 는 그대로
    assert keybox.in_use("ANTHROPIC_API_KEY") and not keybox.in_use("OPENAI_API_KEY")
    # 마지막 날이 지나면 열지 않고 까닭을 남긴다
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    box.write_text(json.dumps(keybox.seal(KEYS, CODE, "2000-01-01")), encoding="utf-8")
    assert keybox.apply() == [] and "까지였습니다" in keybox.info()["error"] and not keybox.in_use("ANTHROPIC_API_KEY")


def test_screen_code_turns_provided_keys_on_and_off(client, box, monkeypatch):
    from app import llm

    monkeypatch.delitem(llm._cache, "claude", raising=False)
    assert client.get("/api/settings/ai").json()["provided"]["available"]
    assert client.put("/api/settings/ai/provided", json={"code": "WRONG-CODE0-00000-00000"}).status_code == 400
    st = client.put("/api/settings/ai/provided", json={"code": CODE.lower()}).json()
    assert st["provided"]["unlocked"] and "BATON_PROVIDED_CODE=ABCDEFGHJKLMNPQRSTUV" in envfile.ENV_PATH.read_text(encoding="utf-8")
    key = next(k for k in st["keys"] if k["name"] == "ANTHROPIC_API_KEY")
    assert key["provided"] and not key["set"] and key["masked"] == ""  # 운영자 키의 끝자리도 보이지 않는다
    claude = next(p for p in st["profiles"] if p["key"] == "claude")
    assert claude["available"] and claude["provided"] and "제공 키" in claude["status"]["message"]
    # 내 키를 넣으면 내 키, 지우면 다시 제공 키
    r = client.put("/api/settings/ai/key", json={"name": "ANTHROPIC_API_KEY", "value": "sk-ant-mine-" + "d" * 30})
    assert r.status_code == 200, r.text
    st = r.json()
    assert not next(k for k in st["keys"] if k["name"] == "ANTHROPIC_API_KEY")["provided"]
    st = client.put("/api/settings/ai/key", json={"name": "ANTHROPIC_API_KEY", "value": ""}).json()
    assert next(k for k in st["keys"] if k["name"] == "ANTHROPIC_API_KEY")["provided"]
    # 끄면 제공 키로 채운 자리만 비운다
    st = client.put("/api/settings/ai/provided", json={"code": ""}).json()
    assert not st["provided"]["unlocked"] and not next(p for p in st["profiles"] if p["key"] == "claude")["available"]
    assert "BATON_PROVIDED_CODE=\n" in envfile.ENV_PATH.read_text(encoding="utf-8")  # 코드를 지운다


def test_no_credit_provider_is_shown_and_blocked(client, box, monkeypatch):
    """크레딧이 떨어진 제공 키(no_credit)는 쓸 수 없음으로 보이고, 남은 것만 '쓸 수 있음'으로 안내한다. 내 키를 넣으면 다시 쓴다."""
    from app import llm

    for k in ("claude", "openai"):
        monkeypatch.delitem(llm._cache, k, raising=False)
    box.write_text(json.dumps(keybox.seal(KEYS, CODE, NEXT_WEEK) | {"no_credit": ["ANTHROPIC_API_KEY"]}), encoding="utf-8")
    st = client.put("/api/settings/ai/provided", json={"code": CODE}).json()  # 암호 밖의 표시라 코드는 그대로 열린다
    assert st["provided"]["no_credit"] == ["ANTHROPIC_API_KEY"] and st["provided"]["usable"] == ["OPENAI_API_KEY"]
    prof = {p["key"]: p for p in st["profiles"]}
    assert not prof["claude"]["available"] and "크레딧" in prof["claude"]["reason"] and "ChatGPT" in prof["claude"]["reason"]
    assert prof["openai"]["available"] and prof["openai"]["provided"]
    st = client.put("/api/settings/ai/key", json={"name": "ANTHROPIC_API_KEY", "value": "sk-ant-mine-" + "d" * 30}).json()
    assert next(p for p in st["profiles"] if p["key"] == "claude")["available"]


def test_gemini_list_error_body_becomes_clear_message():
    """Gemini 는 오류를 [{"error": …}] 목록으로 준다 — 읽다가 터지지 않고 크레딧 소진을 알린다."""
    from app.llm.base import LLMError
    from app.llm.openai_compat import _raise_for

    resp = httpx.Response(402, json=[{"error": {"code": 402, "message": "Your prepayment credits are depleted.", "status": "RESOURCE_EXHAUSTED"}}])
    with pytest.raises(LLMError, match="크레딧"):
        _raise_for(resp, "Gemini API")
    with pytest.raises(LLMError, match="호출 한도"):
        _raise_for(httpx.Response(429, json={"error": {"message": "slow down", "code": "rate_limit_exceeded"}}), "OpenAI API")
    with pytest.raises(LLMError, match="크레딧"):
        _raise_for(httpx.Response(429, json={"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}}), "OpenAI API")


def test_llm_server_power_only_from_this_pc(client, monkeypatch):
    """[서버 켜기]·[끄기]는 이 PC 에서 연 화면만 — 다른 PC·터널에서 이 PC 의 프로그램을 띄우지 않는다."""
    from app.api import ai
    from app.llm import server_proc

    calls = []
    monkeypatch.setattr(server_proc, "start", lambda: calls.append("start") or {"running": False, "starting": True})
    monkeypatch.setattr(server_proc, "stop", lambda: calls.append("stop") or {"running": False})
    monkeypatch.setattr(ai, "same_pc", lambda request: False)
    assert client.post("/api/settings/ai/server/start").status_code == 403 and not calls
    monkeypatch.setattr(ai, "same_pc", lambda request: True)
    assert client.post("/api/settings/ai/server/start").json()["starting"] and calls == ["start"]
    assert client.post("/api/settings/ai/server/reboot").status_code == 404
    monkeypatch.undo()
    # Ollama 가 없는 PC: 서버를 띄우지 않고 설치 안내를 돌려준다
    monkeypatch.setattr(server_proc, "_port", lambda: None)
    monkeypatch.setattr(server_proc, "_uv", lambda: "uv")
    monkeypatch.setattr(server_proc, "_ollama", lambda: None)
    monkeypatch.setattr(server_proc.subprocess, "Popen", lambda *a, **k: pytest.fail("띄우면 안 됨"))
    with pytest.raises(RuntimeError, match="Ollama"):
        server_proc.start()
