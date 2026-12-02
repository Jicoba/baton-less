"""AI 연결: LLM 서버(OpenAI 호환) 요청 형식 · 모델 목록·응답 확인 · AI 없음 제한(capabilities · 409)
· 문서 요약 · 자료 분류 AI 보정. 외부 상용 AI API 는 없다. 실제 서버는 부르지 않는다(가짜 응답)."""
import json

import httpx
import pytest

from app import llm
from app.llm import capabilities
from app.llm.openai_compat import _ping_cache
from app.settings import get_settings
from tests.conftest import wait_job

KEYS = ("BATON_LLM_API_KEY",)
SERVER_URL = "http://127.0.0.1:8100/v1"
SERVER_MODEL = "exaone3.5:7.8b"


@pytest.fixture
def clean(monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    _ping_cache.clear()
    yield
    llm.set_active(None)
    for t in llm.TASKS:
        llm.set_task(t, None)
    _ping_cache.clear()


def _chat(content: str, model: str = "m") -> httpx.Response:
    return httpx.Response(200, json={"model": model, "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


@pytest.fixture
def server(monkeypatch):
    """mypc 를 이 PC 의 가짜 LLM 서버로 맞춘다(개발 PC .env 의 BATON_LLM_* 와 무관하게). 다른 서버 주소(Ollama 직접 연결)는 응답하지 않는다.
    seen['post'] 에 마지막 요청(주소, 본문, 머리글)이 남는다. post 에서 돌려줄 답은 seen['reply'] 로 바꾼다."""
    prof = get_settings().llm.profiles["mypc"]
    before = (prof.base_url, prof.model)
    llm.update_profile("mypc", base_url=SERVER_URL, model=SERVER_MODEL)
    seen: dict = {"reply": lambda body: _chat('{"answer": "서버 답"}', body["model"])}

    def fake_get(url, headers=None, timeout=None):
        if "127.0.0.1:81" not in url:
            raise httpx.ConnectError("연결 거부")
        seen.setdefault("get", []).append((url, headers))
        return httpx.Response(200, json={"object": "list", "data": [{"id": SERVER_MODEL, "object": "model"}]})

    def fake_post(url, json=None, headers=None, timeout=None):
        seen["post"] = (url, json, headers)
        return seen["reply"](json)

    monkeypatch.setattr("app.llm.openai_compat.httpx.get", fake_get)
    monkeypatch.setattr("app.llm.openai_compat.httpx.post", fake_post)
    _ping_cache.clear()
    yield seen
    llm.update_profile("mypc", base_url=before[0], model=before[1])
    _ping_cache.clear()


def test_server_request_shape(client, server, clean):
    schema = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
    r = llm.generate("질문", system="답하세요.", schema=schema, profile="mypc", fallback=False)
    url, body, headers = server["post"]
    assert url.endswith("/v1/chat/completions") and "127.0.0.1" in url
    assert "Authorization" not in headers  # 이 PC 의 서버는 키 없이
    assert body["model"] == SERVER_MODEL and body["max_tokens"] and "max_completion_tokens" not in body
    assert "reasoning_effort" not in body and body["response_format"]["type"] == "json_schema"
    assert r.data == {"answer": "서버 답"} and not r.external and r.kind == "server"
    assert llm.get_llm("mypc").who.startswith("LLM 서버")


def test_no_commercial_api_profiles():
    """외부 상용 AI API(Claude · ChatGPT · Gemini)는 고를 수 없다 — 모델은 이 PC 나 직접 띄운 서버에서만 돈다."""
    s = get_settings()
    assert {p.kind for p in s.llm.profiles.values()} <= {"local", "server", "none"}
    assert {p.provider for p in s.llm.profiles.values()} <= set(llm.PROVIDERS)
    assert not any(p.external for p in s.embedding.profiles.values())
    assert not ({"claude", "openai", "gemini"} & set(s.llm.profiles))
    assert {p.kind for p in s.embedding.profiles.values()} <= {"local", "server", "none"}


def test_unknown_active_falls_back_to_none(monkeypatch, clean):
    """예전 판에서 .env 에 남긴 외부 API 이름(LLM_ACTIVE=claude)은 없는 프로필 — AI 없이로 본다."""
    monkeypatch.setattr(get_settings().llm, "active", "claude")
    assert llm.active_key() == "none" and llm.task_key("draft") == "none"


def test_none_blocks_every_ai_feature(client, clean):
    caps = client.get("/api/ai/capabilities").json()
    assert caps["any"] is False and set(caps["features"]) == set(capabilities.FEATURES)
    for f in caps["features"].values():
        assert f["available"] is False and f["alternative"] and f["reason"] == capabilities.NO_AI


def test_server_makes_features_available(client, server, clean):
    llm.set_active("mypc")
    caps = capabilities.capabilities()
    assert caps["all"] and caps["features"]["draft"]["model"]["key"] == "mypc"
    # 기능별 AI 를 응답하지 않는 서버로 정하면 그 기능만 막힌다(폴백이 없을 때)
    llm.set_task("summary", "local-server")
    caps = capabilities.capabilities()
    assert not caps["features"]["summary"]["available"] and caps["features"]["qa"]["available"]
    assert "서버 응답 없음" in caps["features"]["summary"]["reason"]


def test_choosing_active_resets_task_choices(client, server, monkeypatch, clean):
    """연결 방식(지금 쓰는 AI)을 바꾸면 기능별 AI 도 모두 그 AI 를 따른다 — 'AI 없이'인데 기능만 AI 로 도는 일이 없게."""
    llm.set_active("mypc")
    llm.set_task("qa", "mypc")
    llm.set_task("draft", "mypc")
    monkeypatch.setitem(get_settings().llm.tasks, "review", "mypc")  # 설정 파일로 정한 기능도 덮는다
    r = client.put("/api/settings/ai/active", json={"key": "none"}).json()
    assert set(r["tasks_changed"]) >= {llm.TASKS["qa"], llm.TASKS["draft"], llm.TASKS["review"]}
    assert all(t["profile"] == "none" for t in r["tasks"])
    assert r["capabilities"]["any"] is False
    # 그대로 두라고 하면 기능별 AI 는 손대지 않는다
    llm.set_task("qa", "mypc")
    r = client.put("/api/settings/ai/active", json={"key": "none", "keep_tasks": True}).json()
    assert r["tasks_changed"] == [] and next(t for t in r["tasks"] if t["key"] == "qa")["profile"] == "mypc"
    # [모두 지금 쓰는 AI 따르기]
    r = client.put("/api/settings/ai/tasks/follow").json()
    assert r["tasks_changed"] == [llm.TASKS["qa"]] and r["capabilities"]["any"] is False


def test_ai_endpoints_return_409_without_ai(client, project, monkeypatch, clean):
    def refuse(*a, **k):
        raise httpx.ConnectError("연결 거부")

    monkeypatch.setattr("app.llm.openai_compat.httpx.get", refuse)
    llm.set_active("local-server")  # 꺼진 서버 → 쓸 수 없음
    r = client.post(f"/api/projects/{project}/handover/generate", json={})
    assert r.status_code == 409 and r.json()["code"] == "ai_required" and r.json()["feature"] == "draft"
    assert "규칙 초안" in r.json()["detail"]
    assert client.post(f"/api/projects/{project}/qa", json={"question": "교재 납품은 언제까지?"}).status_code == 409
    assert client.post(f"/api/projects/{project}/classify-ai", json={}).status_code == 409
    did = client.get(f"/api/projects/{project}/documents").json()[0]["id"]
    assert client.post(f"/api/documents/{did}/summary", json={}).status_code == 409
    # 규칙(AI 없이)으로 명시하면 그대로 동작한다
    ok = client.post(f"/api/projects/{project}/qa", json={"question": "교재 납품은 언제까지?", "profile": "none"})
    assert ok.status_code == 200 and ok.json()["mode"] == "rules"


def _fake_server(monkeypatch, models: list[dict], seen: dict):
    def fake_get(url, headers=None, timeout=None):
        seen.setdefault("get", []).append((url, headers))
        return httpx.Response(200, json={"object": "list", "data": models})

    def fake_post(url, json=None, headers=None, timeout=None):
        seen["post"] = (url, json, headers)
        return _chat('{"answer": "서버 답"}', json["model"])

    monkeypatch.setattr("app.llm.openai_compat.httpx.get", fake_get)
    monkeypatch.setattr("app.llm.openai_compat.httpx.post", fake_post)


def test_mypc_server_models_and_choice(client, monkeypatch, clean):
    seen: dict = {}
    models = [{"id": "exaone3.5:7.8b", "object": "model", "fit": "gpu", "family": "EXAONE"},
              {"id": "gemma4:12b-it-qat", "object": "model", "fit": "gpu", "family": "Gemma"}]
    _fake_server(monkeypatch, models, seen)
    monkeypatch.setenv("BATON_LLM_API_KEY", "bl-test-key")
    monkeypatch.setattr("app.envfile.set_value", lambda *a, **k: None)  # 이 PC 의 .env 를 건드리지 않는다
    prof = get_settings().llm.profiles["mypc"]
    before = (prof.base_url, prof.model)
    llm.update_profile("mypc", base_url="http://127.0.0.1:8100/v1", model="exaone3.5:7.8b")  # 이 PC .env 의 BATON_LLM_* 와 무관하게
    try:
        r = client.get("/api/settings/ai/remote-models").json()
        assert [m["id"] for m in r["models"]] == ["exaone3.5:7.8b", "gemma4:12b-it-qat"] and r["models"][0]["fit"] == "gpu"
        assert seen["get"][0][0].endswith("/v1/models") and seen["get"][0][1]["Authorization"] == "Bearer bl-test-key"
        assert capabilities.model_state("mypc").available  # 서버가 응답하고 고른 모델이 있다
        res = llm.generate("담당 김민수 주무관 010-0123-4567 에게 물어볼 것", profile="mypc", fallback=False)
        assert not res.external and "010-0123-4567" in json.dumps(seen["post"][1]["messages"], ensure_ascii=False)  # 이 PC 의 서버 → 원문 그대로

        st = client.put("/api/settings/ai/server", json={"base_url": "http://192.168.0.10:8100", "model": "gemma4:12b-it-qat"})
        assert st.status_code == 200, st.text
        assert prof.base_url == "http://192.168.0.10:8100/v1" and prof.model == "gemma4:12b-it-qat"
        row = next(x for x in st.json()["profiles"] if x["key"] == "mypc")
        assert row["kind"] == "server" and row["external"] and not row["same_pc"]  # 화면에서는 그대로 'LLM 서버'
        assert client.put("/api/settings/ai/server", json={"base_url": "ftp://x"}).status_code == 400
        res = llm.generate("담당 김민수 주무관 010-0123-4567 에게 물어볼 것", profile="mypc", fallback=False)
        sent = json.dumps(seen["post"][1]["messages"], ensure_ascii=False)
        assert res.text and seen["post"][1]["model"] == "gemma4:12b-it-qat"
        assert res.external and res.pii_replaced and "010-0123-4567" not in sent  # 다른 PC 의 서버 → 가명처리
        _ping_cache.clear()
        llm.update_profile("mypc", model="없는모델:1b")
        st = capabilities.model_state("mypc")
        assert not st.available and "없는모델" in st.reason
    finally:
        llm.update_profile("mypc", base_url=before[0], model=before[1])


def test_server_external_auto_by_address():
    """LLM 서버(external: auto)는 주소가 이 PC 면 원문 그대로, 다른 PC·인터넷이면 가명처리. 화면 묶음(kind)은 늘 server."""
    from app.settings import LLMProfile, is_same_pc_url

    same = ("http://127.0.0.1:8100/v1", "http://localhost:8100/v1", "http://[::1]:8100/v1", "http://host.docker.internal:8100/v1", "")
    assert all(is_same_pc_url(u) for u in same)
    assert not any(is_same_pc_url(u) for u in ("http://192.168.0.10:8100/v1", "https://abc.trycloudflare.com/v1"))
    p = LLMProfile(provider="openai_compat", server=True, external="auto", base_url="http://127.0.0.1:8100/v1")
    assert not p.external and p.kind == "server"
    p.base_url = "http://192.168.0.10:8100/v1"  # 화면에서 주소를 바꾸면(update_profile) 바로 따라간다
    assert p.external and p.kind == "server"
    assert not LLMProfile(provider="openai_compat", server=True, external=False, base_url="http://10.0.0.5/v1").external
    assert LLMProfile(provider="openai_compat", server=True, external="true", base_url="http://127.0.0.1/v1").external
    profiles = get_settings().llm.profiles
    assert profiles["mypc"].external_mode == "auto" and profiles["mypc"].kind == "server"


def test_model_label_names_model_and_place():
    """답·화면에 보이는 모델 이름은 '모델 · 도는 곳' — 프로필 이름(mypc)만 보이지 않게."""
    before = (get_settings().llm.profiles["mypc"].base_url, get_settings().llm.profiles["mypc"].model)
    try:
        llm.update_profile("mypc", base_url="http://127.0.0.1:8100/v1")
        assert llm.model_label("mypc:qwen3.5:9b") == "qwen3.5:9b · 이 PC LLM 서버"
        llm.update_profile("mypc", base_url="http://192.168.0.10:8100/v1")
        assert llm.model_label("mypc:qwen3.5:9b") == "qwen3.5:9b · 다른 PC LLM 서버"
    finally:
        llm.update_profile("mypc", base_url=before[0], model=before[1])
    assert llm.model_label("exaone3.5-2.4b:onnx-community/EXAONE-3.5-2.4B-Instruct") == "EXAONE 3.5 2.4B · 이 PC 바로 실행"
    assert llm.model_label("") == ""


def test_mypc_server_down_is_blocked(client, clean, monkeypatch):
    def refuse(*a, **k):
        raise httpx.ConnectError("연결 거부")

    monkeypatch.setattr("app.llm.openai_compat.httpx.get", refuse)
    llm.set_active("mypc")
    caps = capabilities.capabilities()
    assert not caps["any"] and "서버 응답 없음" in caps["features"]["qa"]["reason"]
    # 꺼진 서버의 모델 목록은 오류 응답 대신 이유를 싣는다(화면 콘솔에 오류가 남지 않게)
    r = client.get("/api/settings/ai/remote-models")
    assert r.status_code == 200 and r.json()["models"] == [] and "연결 거부" in r.json()["error"]


def test_server_pings_run_together(monkeypatch):
    """꺼진 서버가 여럿이어도 기다림이 쌓이지 않게 한꺼번에 확인하고, 이 PC 주소는 연결을 짧게 기다린다."""
    import threading
    import time

    from app.llm.openai_compat import SAME_PC_CONNECT

    seen: list = []
    lock = threading.Lock()

    def slow_refuse(url, headers=None, timeout=None):
        with lock:
            seen.append((url, timeout))
        time.sleep(0.3)
        raise httpx.ConnectError("연결 거부")

    monkeypatch.setattr("app.llm.openai_compat.httpx.get", slow_refuse)
    _ping_cache.clear()
    servers = [k for k, p in get_settings().llm.profiles.items() if p.kind == "server" and p.provider != "none"]
    assert len(servers) >= 2
    t0 = time.monotonic()
    capabilities.warm_pings()
    assert len(seen) == len(servers) and time.monotonic() - t0 < 0.3 * len(servers) - 0.1  # 하나씩이면 0.3초 × 서버 수
    assert all(t.connect == SAME_PC_CONNECT for u, t in seen if "127.0.0.1" in u or "localhost" in u)
    _ping_cache.clear()


@pytest.fixture
def small_project(client):
    """요약·분류 시험용 작은 프로젝트(공용 시험 프로젝트의 분류를 바꾸지 않게 따로 만든다)."""
    pid = client.post("/api/projects", json={"name": "AI 기능 시험"}).json()["id"]
    files = [("files", ("교재_납품_계획.txt", "교재 인쇄는 2026. 11. 6.까지 130부 납품한다.\n담당: 디지털혁신과".encode())),
             ("files", ("자료.txt", "참고".encode()))]
    paths = [("paths", (None, "교재_납품_계획.txt")), ("paths", (None, "자료.txt"))]
    assert client.post(f"/api/projects/{pid}/files", files=files + paths).status_code == 200
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"
    yield pid
    client.delete(f"/api/projects/{pid}")


def test_summary_and_classify_with_ai(client, small_project, server, monkeypatch, clean):
    project = small_project
    llm.set_active("mypc")
    docs = client.get(f"/api/projects/{project}/documents").json()
    doc = next(d for d in docs if d["filename"] == "교재_납품_계획.txt")
    segs = client.get(f"/api/documents/{doc['id']}").json()["segments"]
    first = segs[0]["text"]

    def reply(body):
        system = body["messages"][0]["content"]
        if "성격을 하나로" in system:
            return _chat('{"kind": "official", "reason": "추진계획 문서"}')
        content = {"one_line": "교육 추진계획입니다.",
                   "points": [{"text": f"{first[:40]}", "refs": ["S1"]}, {"text": "예산은 99,999,999원입니다.", "refs": ["S1"]}],
                   "actions": ["교재 납품 확인 [S1]"]}
        return _chat(json.dumps(content, ensure_ascii=False))

    server["reply"] = reply
    job = client.post(f"/api/documents/{doc['id']}/summary", json={}).json()["job"]
    done = wait_job(client, job["id"])
    assert done["status"] == "done", done
    s = done["result"]["summary"]
    assert s["one_line"] and s["points"][0]["citations"][0]["sid"] == "S1"
    assert "unverified" in s["points"][1]["flags"] and "99999999" in "".join(s["points"][1]["missing"]).replace(",", "")
    assert client.get(f"/api/documents/{doc['id']}/summary").json()["summary"]["one_line"] == s["one_line"]

    job = client.post(f"/api/projects/{project}/classify-ai", json={"all": True}).json()["job"]
    done = wait_job(client, job["id"])
    assert done["status"] == "done" and done["result"]["classify"]["checked"] >= 1
