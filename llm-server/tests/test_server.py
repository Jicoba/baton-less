"""Baton LLM 서버: 적합성 판정 · 인증(키·이 PC·터널 머리글) · OpenAI↔Ollama 변환 · 모델 목록 · 대화 · 관리.
실제 Ollama 는 부르지 않는다(가짜 응답을 엔진의 transport 로 끼운다)."""
import json
import os
import tempfile

import httpx
import pytest

os.environ.update(LLM_SERVER_API_KEYS="bl-test-key", LLM_SERVER_DATA=tempfile.mkdtemp(prefix="baton_llm_"),
                  DEFAULT_MODEL="", LLM_ENGINE="ollama")

from server import app as srv  # noqa: E402
from server.catalog import Catalog, Entry, judge  # noqa: E402
from server.config import ROOT  # noqa: E402
from server.engines import ollama_to_openai, openai_to_ollama  # noqa: E402
from server.hardware import GPU, Hardware  # noqa: E402

GB = 1024**3
PC16 = Hardware([GPU("RTX 4070 Ti SUPER", 16.0, 1.0)], 32.0, 20.0, 12)
INSTALLED = {"exaone3.5:7.8b": {"name": "exaone3.5:7.8b", "size": int(4.8 * GB), "details": {"parameter_size": "7.8B"}},
             "gemma4:12b-it-qat": {"name": "gemma4:12b-it-qat", "size": int(7.2 * GB), "details": {"parameter_size": "12B"}},
             "exaone3.5:32b": {"name": "exaone3.5:32b", "size": int(19 * GB), "details": {"parameter_size": "32B"}}}


def test_fit_on_16gb_pc():
    cat = Catalog(ROOT / "catalog.yaml")
    fits = {m: judge(cat.get(m), PC16).fit for m in ("exaone3.5:7.8b", "gemma4:12b-it-qat", "gpt-oss:20b", "exaone3.5:32b",
                                                     "gemma4:31b-it-qat", "qwen3.5:35b")}
    assert fits["exaone3.5:7.8b"] == "gpu" and fits["gemma4:12b-it-qat"] == "gpu" and fits["gpt-oss:20b"] == "gpu"
    assert fits["exaone3.5:32b"] == "partial" and fits["qwen3.5:35b"] == "partial"
    assert judge(Entry(id="huge", size_gb=60, params_b=120), PC16).fit == "no"
    no_gpu = Hardware([], 16.0, 8.0, 8)
    assert judge(cat.get("exaone3.5:2.4b"), no_gpu).fit == "partial"  # GPU 없으면 CPU 로(느림)
    gov = {e.family for e in cat.entries.values() if e.gov}
    assert {"EXAONE", "Gemma", "GPT-OSS", "Llama", "Solar", "HyperCLOVA X"} <= gov


def test_request_translation():
    body = {"model": "m", "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": [{"type": "text", "text": "질문"}]}],
            "max_completion_tokens": 300, "temperature": 0.2,
            "response_format": {"type": "json_schema", "json_schema": {"name": "o", "schema": {"type": "object"}}}}
    req = openai_to_ollama(body, 16384, "30m", "toggle")
    assert req["options"] == {"num_ctx": 16384, "num_predict": 300, "temperature": 0.2}
    assert req["format"] == {"type": "object"} and req["messages"][1]["content"] == "질문" and req["think"] is False
    assert openai_to_ollama({**body, "reasoning_effort": "high"}, 8192, "5m", "level")["think"] == "high"
    out = ollama_to_openai({"message": {"content": "답"}, "done_reason": "length", "prompt_eval_count": 10, "eval_count": 20,
                            "eval_duration": 2e9}, "m")
    assert out["choices"][0]["finish_reason"] == "length" and out["usage"]["total_tokens"] == 30
    assert out["x_timings"]["tokens_per_s"] == 10.0


@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    srv.rt = None
    seen: dict = {"chat": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": list(INSTALLED.values())})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "exaone3.5:7.8b", "size": int(6 * GB), "size_vram": int(6 * GB)}]})
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.13"})
        if request.url.path == "/api/chat":
            body = json.loads(request.content)
            seen["chat"].append(body)
            if body["stream"]:
                lines = [{"message": {"content": "안"}, "done": False}, {"message": {"content": "녕"}, "done": False},
                         {"message": {"content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 2}]
                return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())
            return httpx.Response(200, json={"message": {"content": "{\"answer\": \"확인\"}"}, "done_reason": "stop",
                                             "prompt_eval_count": 12, "eval_count": 6, "eval_duration": 6e8})
        if request.url.path == "/api/show":
            name = json.loads(request.content)["model"]
            return httpx.Response(200, json={"capabilities": ["completion", "thinking"] if "gemma4" in name else ["completion"]})
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={"done": True})
        return httpx.Response(404, json={"error": "없음"})

    monkeypatch.setattr(srv, "detect", lambda force=False: PC16)
    with TestClient(srv.app) as c:
        srv.runtime().engine.transport = httpx.MockTransport(handler)
        c.seen = seen
        yield c


AUTH = {"Authorization": "Bearer bl-test-key"}


def test_auth_rules(client):
    assert client.get("/health").json()["ok"] is True  # 상태 확인은 키 없이(모델 이름은 주지 않음)
    assert client.get("/v1/models").status_code == 401  # 키를 정했으면 이 PC 에서도 키가 필요
    assert client.get("/v1/models", headers={"Authorization": "Bearer wrong-key"}).status_code == 401
    assert client.get("/admin/state").status_code == 200  # 관리 화면은 이 PC 에서 열 수 있다
    # 터널·프록시를 거치면 이 PC 로 보지 않는다
    assert client.get("/admin/state", headers={"X-Forwarded-For": "203.0.113.5"}).status_code == 401
    assert client.get("/admin/state", headers={"Cf-Connecting-Ip": "203.0.113.5", **AUTH}).status_code == 200


def test_models_list_hides_oversize_and_marks_fit(client):
    data = client.get("/v1/models", headers=AUTH).json()["data"]
    ids = [m["id"] for m in data]
    assert "exaone3.5:7.8b" in ids and "gemma4:12b-it-qat" in ids
    by = {m["id"]: m for m in data}
    assert by["exaone3.5:7.8b"]["fit"] == "gpu" and by["exaone3.5:7.8b"]["loaded"] and by["exaone3.5:7.8b"]["gov"]
    assert by["exaone3.5:32b"]["fit"] == "partial"  # 일부 CPU 는 기본 허용
    assert data[0]["default"] and data[0]["id"] == "exaone3.5:7.8b"  # 권장 모델이 기본


def test_chat_and_stream(client):
    body = {"model": "gemma4:12b-it-qat", "messages": [{"role": "user", "content": "질문"}], "max_tokens": 100,
            "response_format": {"type": "json_schema", "json_schema": {"name": "o", "schema": {"type": "object"}}}}
    r = client.post("/v1/chat/completions", json=body, headers=AUTH)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["object"] == "chat.completion" and out["choices"][0]["message"]["content"] == '{"answer": "확인"}'
    sent = client.seen["chat"][-1]
    assert sent["options"]["num_ctx"] == 16384 and sent["options"]["num_predict"] == 100 and sent["format"] == {"type": "object"}
    assert sent["think"] is False  # 사고 모델(Gemma 4)은 기본으로 사고를 꺼서 출력 한도를 본문에 쓴다
    # 모델을 비우면 기본 모델(사고 없는 모델이면 think 를 보내지 않는다)
    r = client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "x"}]}, headers=AUTH)
    assert r.json()["model"] == "exaone3.5:7.8b"
    assert "think" not in client.seen["chat"][-1]
    # 없는 모델
    assert client.post("/v1/chat/completions", json={"model": "없는:1b", "messages": []}, headers=AUTH).status_code == 404
    with client.stream("POST", "/v1/chat/completions", json={**body, "stream": True}, headers=AUTH) as s:
        text = "".join(s.iter_text())
    assert '"content": "안"' in text and text.strip().endswith("data: [DONE]") and '"usage"' in text
    req = client.get("/admin/state").json()["requests"]
    assert req[0]["status"] == "ok" and req[0]["completion_tokens"] == 2 and all(r["client"] for r in req)


def test_admin_actions(client):
    st = client.get("/admin/state").json()
    by = {m["id"]: m for m in st["models"]}
    assert by["exaone3.5:7.8b"]["measured_fit"] == "gpu" and st["hardware"]["vram_total_gb"] == 16.0
    assert client.post("/admin/default", json={"model": "gemma4:12b-it-qat"}).json()["default_model"] == "gemma4:12b-it-qat"
    assert client.get("/admin/state").json()["default_model"] == "gemma4:12b-it-qat"
    assert client.post("/admin/load", json={"model": "gemma4:12b-it-qat"}).json()["ok"]
    assert client.post("/admin/load", json={"model": "llama3.1:8b"}).status_code == 404  # 설치 안 됨
    # 메모리 부족 판정 모델은 받지 않는다
    srv.runtime().catalog.entries["huge:120b"] = Entry(id="huge:120b", size_gb=70, params_b=120)
    assert client.post("/admin/pull", json={"model": "huge:120b"}).status_code == 400
    t = client.post("/admin/test", json={"model": "", "prompt": "안녕"}).json()
    assert t["text"] and t["model"] == "gemma4:12b-it-qat"


def test_lan_command_makes_key_and_listens_on_network(monkeypatch, tmp_path, capsys):
    """baton-llm lan: 키가 없으면 하나 만들어(.env) 바로 쓰고 0.0.0.0 으로 켠다 — 다른 PC 가 이 PC 를 LLM 서버로 쓰는 경우."""
    import uvicorn

    from server import __main__ as cli
    from server.config import get_settings

    ran: dict = {}
    monkeypatch.setattr(cli, "ROOT", tmp_path)  # 개발 PC 의 llm-server/.env 를 건드리지 않는다
    class FakeServer:  # 실제로 포트를 열지 않는다
        def __init__(self, config):
            ran.update(host=config.host)

        def run(self):
            pass

    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    monkeypatch.setattr(cli, "_health", lambda port: None)  # 개발 PC 에 서버가 켜져 있어도 새로 켜는 흐름을 시험
    monkeypatch.setattr(cli, "_token_file", lambda port: tmp_path / "stop.token")
    monkeypatch.setenv("LLM_SERVER_API_KEYS", "")
    monkeypatch.setenv("LLM_SERVER_HOST", "127.0.0.1")
    get_settings.cache_clear()
    try:
        cli.main(["lan"])
        key = (tmp_path / ".env").read_text(encoding="utf-8").strip().split("=", 1)[1]
        assert ran["host"] == "0.0.0.0" and key.startswith("bl-") and get_settings().api_keys == [key]
        assert "/v1" in capsys.readouterr().out  # 다른 PC 가 넣을 주소를 보여 준다
        with pytest.raises(SystemExit):  # lan 이 아닌 0.0.0.0 은 여전히 키를 먼저 만들라고 멈춘다
            monkeypatch.setenv("LLM_SERVER_API_KEYS", "")
            get_settings.cache_clear()
            cli.main(["--host", "0.0.0.0"])
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
