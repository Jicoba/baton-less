"""LLM 연결 계층: 가명처리·복원, Claude·ChatGPT 요청 형식(가짜 서버), 폴백, 이 PC 모델 생성 순서, 관리자 API.

실제 외부 API 는 부르지 않는다(키가 있어도 지운다). 이 PC 모델 실제 생성 시험은 모델 파일이 있을 때만 돈다:
  TEST_MODELS_DIR=data/models uv run pytest tests/test_llm.py -k real_local
"""
import json

import httpx
import pytest

from app import llm
from app.llm.base import LLMError, schema_example
from app.llm.local import CHAT_FORMATS, LocalLLM
from app.pii import PIIDetector, Pseudonymizer
from app.settings import get_settings

NAME, PHONE, RRN = "박지훈", "010-0398-2264", "900101-1234568"
SECRET_TEXT = f"전임자 {NAME} 주무관({PHONE})에게 인계받음. 주민등록번호 {RRN}. {NAME}에게 회신."
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


@pytest.fixture
def no_real_keys(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)


def test_pseudonymizer_round_trip():
    p = Pseudonymizer(PIIDetector(), restore_types=["PERSON", "MOBILE"])
    sent = p.apply_all([SECRET_TEXT, f"{NAME} 확인"])
    assert all(v not in s for s in sent for v in (NAME, PHONE, RRN))
    assert sent[1] == "[인물1] 확인"  # 다른 글에서 문맥으로 찾은 이름도 바꾼다
    back = p.restore("[인물 1] 주무관 [휴대전화1] / [주민번호1]")
    assert back == f"{NAME} 주무관 {PHONE} / 900101-1******"  # 주민번호는 되돌리지 않고 부분 가림
    assert p.restore_obj({"a": ["[인물1]"]}) == {"a": [NAME]}


def test_chat_formats():
    msgs = [{"role": "user", "content": "질문"}]
    assert CHAT_FORMATS["gemma"][0](msgs, "지시") == "<bos><start_of_turn>user\n지시\n\n질문<end_of_turn>\n<start_of_turn>model\n"
    assert CHAT_FORMATS["exaone"][0](msgs, "지시") == "[|system|]지시[|endofturn|]\n[|user|]질문\n[|assistant|]"
    assert schema_example(SCHEMA) == {"answer": "..."}


class _FakeTok:
    def decode(self, ids, skip_special_tokens=True):
        return " ".join(map(str, ids))


class _FakeValue:
    def __init__(self, arr):
        self.arr = arr

    def numpy(self):
        return self.arr


class _FakeIO:
    def __init__(self):
        self.feeds, self.outputs = {}, []

    def bind_cpu_input(self, name, val):
        self.feeds[name] = val

    def bind_ortvalue_input(self, name, val):
        self.feeds[name] = val.numpy()

    def bind_output(self, name, device):
        pass

    def get_outputs(self):
        return self.outputs


class _FakeSession:
    """KV 캐시 길이와 attention_mask 를 확인하며 정해 둔 토큰(3, 4, 4, 끝)을 낸다."""

    def __init__(self, script):
        self.script, self.calls = list(script), []

    def io_binding(self):
        return _FakeIO()

    def run_with_iobinding(self, io):
        io.outputs = [_FakeValue(a) for a in self.run(None, io.feeds)]

    def run(self, _names, feeds):
        import numpy as np

        n = feeds["input_ids"].shape[1]
        past = feeds["past_key_values.0.key"].shape[2]
        assert feeds["attention_mask"].shape == (1, past + n)
        self.calls.append(n)
        logits = np.zeros((1, n, 6), dtype=np.float32)
        logits[0, -1, self.script.pop(0)] = 5.0
        return [logits, np.zeros((1, 1, past + n, 2), dtype=np.float32)]


def _fake_local(script, chunk_vocab=6):
    import numpy as np

    m = LocalLLM("fake", get_settings().llm.profiles["gemma3-1b"])
    m._session, m._tokenizer = _FakeSession(script), _FakeTok()
    m._kv = {"past_key_values.0.key": ([1, 1, 0, 2], np.float32)}
    m._seq_axis = {"past_key_values.0.key": 2}
    m._outputs, m._extra_inputs, m._stop_ids, m._vocab = ["logits", "present.0.key"], {"attention_mask"}, {0}, chunk_vocab
    return m


def test_local_decode_loop_kv_cache_and_stop():
    m = _fake_local([3, 4, 4, 0])
    out, _prefill_s, finished, _ = m._decode([1, 2, 2, 5], max_new=10)
    assert out == [3, 4, 4] and finished
    assert m._session.calls[0] == 4 and m._session.calls[1:] == [1, 1, 1]  # 입력을 한 번에 읽고 한 토큰씩
    m = _fake_local([3, 3, 3, 3])
    out, _, finished, _ = m._decode([1], max_new=2)
    assert out == [3, 3] and not finished  # 출력 한도


def test_local_prefix_kv_reuse():
    """직전 입력과 앞부분(32토큰 이상)이 같으면 그만큼 KV 캐시를 다시 쓰고 나머지만 읽는다."""
    m = _fake_local([3, 0, 4, 0, 5, 0])
    ids = list(range(1, 41))
    out, _, _, reused = m._decode(ids, max_new=5)
    assert out == [3] and reused == 0 and m._session.calls == [40, 1]
    out, _, _, reused = m._decode(ids[:36] + [70, 80], max_new=5)
    assert out == [4] and reused == 36 and m._session.calls[2:] == [2, 1]  # 새 두 토큰만 읽음
    out, _, _, reused = m._decode(ids[:10] + [90] * 30, max_new=5)
    assert out == [5] and reused == 0  # 같은 앞부분이 짧으면 처음부터


def test_local_long_input_is_reported_not_truncated(monkeypatch):
    m = _fake_local([0])
    monkeypatch.setattr(m, "prompt_tokens", lambda *_a, **_k: list(range(5000)))
    with pytest.raises(LLMError, match="입력이 너무 깁니다"):
        m.generate([{"role": "user", "content": "긴 글"}])


def test_openai_request_is_pseudonymized_and_restored(client, monkeypatch, no_real_keys):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    seen = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, body=json, headers=headers)
        content = '{"answer": "[인물1] 주무관([휴대전화1])에게 [주민번호1] 확인 요청"}'
        return httpx.Response(200, json={"model": "gpt-6-luna", "choices": [{"message": {"content": content},
                              "finish_reason": "stop"}], "usage": {"prompt_tokens": 50, "completion_tokens": 20}})

    monkeypatch.setattr("app.llm.openai_compat.httpx.post", fake_post)
    r = llm.generate(SECRET_TEXT, system="요약하세요.", schema=SCHEMA, profile="openai", task="시험", fallback=False)
    body = json.dumps(seen["body"], ensure_ascii=False)
    assert all(v not in body for v in (NAME, PHONE, RRN)), "개인정보가 외부로 나갔습니다"
    assert "[인물1]" in body and "가명" in seen["body"]["messages"][0]["content"]
    assert seen["url"].endswith("/chat/completions") and seen["headers"]["Authorization"] == "Bearer test-key"
    assert seen["body"]["max_completion_tokens"] and seen["body"]["response_format"]["type"] == "json_schema"
    assert seen["body"]["reasoning_effort"] == "medium" and "temperature" not in seen["body"]
    assert r.data == {"answer": f"{NAME} 주무관({PHONE})에게 900101-1****** 확인 요청"}
    assert r.pii_replaced == 4 and r.external and r.input_tokens == 50
    recent = client.get("/api/llm").json()["recent"]
    assert recent[0]["profile"] == "openai" and recent[0]["ok"] and recent[0]["pii_replaced"] == 4


def _sse(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events).encode()


def _claude_stream(text: str, stop_reason: str = "end_turn") -> bytes:
    return _sse([
        {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                                              "content": [], "stop_reason": None, "stop_sequence": None,
                                              "usage": {"input_tokens": 30, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None}, "usage": {"output_tokens": 12}},
        {"type": "message_stop"},
    ])


def _mock_claude(monkeypatch, body: bytes, seen: dict):
    import anthropic
    import httpx2

    def handler(request):
        seen["headers"], seen["body"] = dict(request.headers), json.loads(request.content)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    m = llm.get_llm("claude")
    client = anthropic.Anthropic(api_key="test-key", max_retries=0,
                                 http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)))
    monkeypatch.setattr(m, "_client", client)
    return m


def test_claude_request_shape_and_restore(client, monkeypatch, no_real_keys):
    seen = {}
    _mock_claude(monkeypatch, _claude_stream('{"answer": "[인물1] 주무관에게 회신"}'), seen)
    r = llm.generate(SECRET_TEXT, system="요약하세요.", schema=SCHEMA, profile="claude", fallback=False)
    sent = json.dumps(seen["body"], ensure_ascii=False)
    assert all(v not in sent for v in (NAME, PHONE, RRN))
    assert "server-side-fallback-2026-07-01" in seen["headers"].get("anthropic-beta", "")
    assert seen["body"]["fallbacks"] == "default" and seen["body"]["model"] == "claude-opus-5-5"
    assert seen["body"]["output_config"] == {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert "temperature" not in seen["body"] and seen["body"]["stream"] is True
    assert r.data == {"answer": f"{NAME} 주무관에게 회신"} and r.output_tokens == 12


def test_refusal_falls_back_to_next_model(client, monkeypatch, no_real_keys):
    seen = {}
    _mock_claude(monkeypatch, _claude_stream("", stop_reason="refusal"), seen)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.llm.openai_compat.httpx.post", lambda *a, **k: httpx.Response(
        200, json={"choices": [{"message": {"content": "대체 모델 답"}, "finish_reason": "stop"}]}))
    monkeypatch.setattr(get_settings().llm, "fallback", ["openai"])
    r = llm.generate("질문", profile="claude")
    assert r.profile == "openai" and r.text == "대체 모델 답"
    assert r.attempts[0]["profile"] == "claude" and "거절" in r.notice


def test_unavailable_and_errors(client, no_real_keys):
    with pytest.raises(llm.LLMUnavailable):
        llm.generate("질문", profile="none")
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        llm.generate("질문", profile="claude", fallback=False)


def test_llm_admin_api(client, no_real_keys):
    st = client.get("/api/llm").json()
    keys = {p["key"]: p for p in st["profiles"]}
    assert {"claude", "openai", "gemma3-1b", "exaone3.5-2.4b", "none"} <= set(keys)
    assert keys["claude"]["kind"] == "api" and keys["claude"]["status"]["state"] == "error"
    assert keys["gemma3-1b"]["kind"] == "local" and keys["gemma3-1b"]["max_context"] == 4096
    assert st["active"] == "none"
    changed = client.put("/api/llm/active", json={"key": "gemma3-1b"}).json()
    assert changed["active"] == "gemma3-1b" and changed["overridden"]
    assert client.get("/api/admin/system").json()["llm"]["active"] == "gemma3-1b"
    assert client.put("/api/llm/active", json={"key": None}).json()["active"] == "none"
    assert client.put("/api/llm/active", json={"key": "없는모델"}).status_code == 400
    assert client.post("/api/llm/test", json={"profile": "none"}).status_code == 400
    r = client.post("/api/llm/test", json={"profile": "claude"})
    assert r.status_code == 502 and "ANTHROPIC_API_KEY" in r.json()["detail"]
    assert client.post("/api/llm/claude/download").status_code == 400  # 이 PC 모델이 아님
    checks = {c["id"]: c for c in client.post("/api/admin/checks", json={"names": ["llm", "llm_pii"]}).json()}
    assert checks["llm_pii"]["status"] == "ok" and checks["llm"]["status"] == "warn"  # AI 미사용 설정


def test_real_local_model():
    """모델 파일이 있으면 실제로 생성한다(TEST_MODELS_DIR 로 data/models 를 가리킬 때)."""
    m = llm.get_llm("gemma3-1b")
    if not m.is_downloaded():
        pytest.skip("gemma3-1b 모델 파일이 없습니다(TEST_MODELS_DIR=data/models 로 실행).")
    r = llm.generate("대한민국의 수도는? 한 단어로만 답하세요.", profile="gemma3-1b", max_tokens=16, fallback=False)
    assert "서울" in r.text and r.kind == "local" and not r.external
    js = llm.generate("'디지털역량팀은 11월 30일까지 대관을 마친다'에서 담당 부서는?", schema=SCHEMA, profile="gemma3-1b",
                      max_tokens=60, fallback=False)
    assert isinstance(js.data, dict) and "answer" in js.data
    # 같은 지시문으로 이어 물으면 앞부분 KV 캐시를 다시 쓴다 — 캐시 없이 처음부터 읽은 결과와 같아야 한다
    system = "당신은 공공기관 업무를 돕는 보조자입니다. 질문에 짧게 답하고, 모르면 모른다고 답합니다. " * 3
    llm.generate("가온시 대강당 대관은 어느 부서 소관인가요? 시설관리과입니다. 맞나요?", system=system, profile="gemma3-1b",
                 max_tokens=24, fallback=False)
    cached = llm.generate("인수인계서는 누가 승인하나요?", system=system, profile="gemma3-1b", max_tokens=24, fallback=False)
    assert cached.extra["reused_tokens"] >= 32
    m._prefix = None
    fresh = llm.generate("인수인계서는 누가 승인하나요?", system=system, profile="gemma3-1b", max_tokens=24, fallback=False)
    assert fresh.extra["reused_tokens"] == 0 and fresh.text == cached.text
