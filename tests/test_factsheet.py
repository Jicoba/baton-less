"""상용 API 비용 절감: 프롬프트 캐싱 · 경량 모델 사실표(출처 유지) · 응답 저장 · 어림 사용료. 실제 API 를 부르지 않는다."""
import json
import re

import pytest

from app import llm
from app.db import SessionLocal
from app.demo import DEMO_INFO
from app.handover import draft, factsheet
from app.llm import cache as response_cache
from app.llm.base import LLMError, LLMResponse
from app.models import Chunk, LLMCache, LLMCall, Project
from app.settings import get_settings
from tests.test_llm import _mock_claude, _sse


def _claude_usage(text: str, read: int, written: int, plain: int = 30) -> bytes:
    return _sse([
        {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                                              "content": [], "stop_reason": None, "stop_sequence": None,
                                              "usage": {"input_tokens": plain, "output_tokens": 1, "cache_read_input_tokens": read,
                                                        "cache_creation_input_tokens": written}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 100}},
        {"type": "message_stop"},
    ])


@pytest.fixture
def no_stored(monkeypatch):
    monkeypatch.setattr(get_settings().llm, "response_cache_hours", 0)


# ───────────── 프롬프트 캐싱 ─────────────

def test_long_system_is_cached_short_is_not(client, monkeypatch, no_stored):
    """짧은 지시에 표시하면 최소 길이에 못 미쳐 소용없고, 긴 지시(사실표)에만 붙인다."""
    seen = {}
    _mock_claude(monkeypatch, _claude_usage("답", 0, 0), seen)
    llm.generate("물음", system="짧은 지시", profile="claude", fallback=False)
    assert isinstance(seen["body"]["system"], str)
    long_system = "초안 작성 규칙 " * 150
    llm.generate("물음", system=long_system, profile="claude", fallback=False)
    block = seen["body"]["system"][0]
    assert block["cache_control"] == {"type": "ephemeral"} and block["text"].startswith("초안 작성 규칙")


def test_cache_usage_is_counted_and_priced(client, monkeypatch, no_stored):
    """input_tokens 는 입력 전체로 맞추고, 캐시 읽기·쓰기 값으로 어림 사용료를 낸다."""
    _mock_claude(monkeypatch, _claude_usage("답", read=6000, written=1000), {})
    r = llm.generate("물음", system="지시", profile="claude", fallback=False)
    assert r.input_tokens == 7030 and r.cached_tokens == 6000 and r.cache_write_tokens == 1000
    want = (30 * 4 + 6000 * 0.20 + 1000 * 5 + 100 * 20) / 1_000_000
    assert r.cost_usd == pytest.approx(want)
    db = SessionLocal()
    row = db.query(LLMCall).order_by(LLMCall.id.desc()).first()
    assert row.cached_tokens == 6000 and row.cost_usd == pytest.approx(want) and not row.from_cache
    db.close()


def test_small_output_limit_is_raised_for_thinking_models(client, monkeypatch, no_stored):
    """max_tokens 는 생각까지 포함한다 — 분류(200) 같은 낮은 값이면 답이 잘린다."""
    seen = {}
    _mock_claude(monkeypatch, _claude_usage("답", 0, 0), seen)
    llm.generate("물음", profile="claude", fallback=False, max_tokens=200)
    assert seen["body"]["max_tokens"] >= 4000


def test_pii_notice_does_not_change_the_prefix(client, monkeypatch, no_stored):
    """개인정보 유무로 시스템 지시가 달라지면 캐시가 맞지 않는다 — 섹션마다 같아야 한다."""
    seen = []
    m = llm.get_llm("claude")
    monkeypatch.setattr(m, "generate", lambda messages, system="", schema=None, max_tokens=None: seen.append(system) or LLMResponse("답", "m"))
    llm.generate("개인정보 없는 물음", system="같은 지시", profile="claude", fallback=False)
    llm.generate("010-0123-4567 로 연락", system="같은 지시", profile="claude", fallback=False)
    assert seen[0] == seen[1]


# ───────────── 기능별 모델 ─────────────

def test_bulk_tasks_go_to_light_partner(client, monkeypatch):
    monkeypatch.setitem(llm._override, "key", "claude")
    assert llm.task_key("draft") == "claude" and llm.task_key("qa") == "claude"
    for task in ("summary", "classify", "facts"):
        assert llm.task_key(task) == "claude-light" and llm.task_source(task) == "light"
    assert "claude-light" not in {o["key"] for o in llm.options()}  # 초안·질의응답 AI 로 고르는 목록에는 없다
    for name, prof in get_settings().llm.profiles.items():
        if prof.light:
            light = get_settings().llm.profiles[prof.light]
            assert light.role == "light" and light.api_key_env == prof.api_key_env, name  # 같은 키로 돈다
            assert light.price.input < prof.price.input, name


# ───────────── 응답 저장 ─────────────

SECRET = "김민수 주무관(010-0123-4567)에게 회신"


def _echo(calls):
    def fake(messages, system="", schema=None, max_tokens=None):
        calls.append(messages[0]["content"])
        return LLMResponse("답: " + messages[0]["content"], "claude-opus-5-5", input_tokens=500, output_tokens=50)
    return fake


def test_same_request_is_not_sent_twice(client, monkeypatch):
    calls = []
    monkeypatch.setattr(llm.get_llm("claude"), "generate", _echo(calls))
    question = f"{SECRET} — 저장 시험 {id(calls)}"
    first = llm.generate(question, system="지시", profile="claude", fallback=False)
    second = llm.generate(question, system="지시", profile="claude", fallback=False)
    assert len(calls) == 1 and second.text == first.text
    assert first.cost_usd > 0 and second.cost_usd == 0
    assert "김민수" in second.text and "010-0123-4567" in second.text  # 꺼낼 때 원래 값으로 되돌린다
    db = SessionLocal()
    stored = db.query(LLMCache).order_by(LLMCache.at.desc()).first()
    assert "010-0123-4567" not in stored.text and "김민수" not in stored.text  # 저장소에는 가명처리된 그대로
    assert db.query(LLMCall).order_by(LLMCall.id.desc()).first().from_cache
    db.close()


def test_changing_the_model_or_request_calls_again(client, monkeypatch):
    calls = []
    monkeypatch.setattr(llm.get_llm("claude"), "generate", _echo(calls))
    q = f"요청 달라짐 시험 {id(calls)}"
    llm.generate(q, system="지시", profile="claude", fallback=False)
    llm.generate(q + " 더", system="지시", profile="claude", fallback=False)
    llm.generate(q, system="다른 지시", profile="claude", fallback=False)
    monkeypatch.setattr(llm.get_llm("claude").profile, "effort", "high")
    llm.generate(q, system="지시", profile="claude", fallback=False)
    assert len(calls) == 4


def test_lab_and_fresh_really_call(client, monkeypatch):
    """기능 시험실은 실제 호출을 재고, '새로 받기'는 저장한 응답을 쓰지 않는다."""
    calls = []
    monkeypatch.setattr(llm.get_llm("claude"), "generate", _echo(calls))
    q = f"시험실 시험 {id(calls)}"
    llm.generate(q, profile="claude", fallback=False)
    with llm.capture() as captured:
        llm.generate(q, profile="claude", fallback=False)
    with llm.no_cache():
        llm.generate(q, profile="claude", fallback=False)
    assert len(calls) == 3 and captured[0]["cost_usd"] > 0


def test_fresh_answer_replaces_the_stored_one(client, monkeypatch):
    """새로 받은 답을 저장해야 다음 번에 옛 답으로 돌아가지 않는다."""
    answers = iter(["첫 답", "새 답"])
    monkeypatch.setattr(llm.get_llm("claude"), "generate",
                        lambda messages, system="", schema=None, max_tokens=None: LLMResponse(next(answers), "m", input_tokens=1, output_tokens=1))
    q = f"새로 받기 시험 {id(answers)}"
    assert llm.generate(q, profile="claude", fallback=False).text == "첫 답"
    with llm.no_cache():
        assert llm.generate(q, profile="claude", fallback=False).text == "새 답"
    assert llm.generate(q, profile="claude", fallback=False).text == "새 답"


def test_stored_answers_go_with_the_project(client, monkeypatch):
    calls = []
    monkeypatch.setattr(llm.get_llm("claude"), "generate", _echo(calls))
    pid = client.post("/api/projects", json={"name": "지울 프로젝트"}).json()["id"]
    llm.generate(f"프로젝트 시험 {id(calls)}", profile="claude", fallback=False, project_id=pid)
    db = SessionLocal()
    assert db.query(LLMCache).filter_by(project_id=pid).count() == 1
    db.close()
    client.delete(f"/api/projects/{pid}")
    db = SessionLocal()
    assert db.query(LLMCache).filter_by(project_id=pid).count() == 0
    db.close()


def test_rate_limit_ignores_stored_answers(client, monkeypatch):
    calls = []
    monkeypatch.setattr(llm.get_llm("claude"), "generate", _echo(calls))
    q = f"한도 시험 {id(calls)}"
    llm.generate(q, profile="claude", fallback=False)
    monkeypatch.setattr(get_settings().llm, "calls_per_hour", 1)
    assert llm.generate(q, profile="claude", fallback=False).cost_usd == 0  # 저장한 응답은 호출이 아니다
    with pytest.raises(LLMError, match="한도"):
        llm.generate(q + " 새 요청", profile="claude", fallback=False)


# ───────────── 사실표 ─────────────

_HEADER = re.compile(r"^\[(E\d+)\] .*$", re.M)


def _fake_light(log, invented=True):
    """경량 모델 대역: 근거마다 첫 문장을 사실로 뽑고, 원문에 없는 숫자가 든 사실을 하나 섞는다."""
    def fake(messages, system="", schema=None, max_tokens=None):
        assert system.startswith(factsheet.SYSTEM_FACTS[:20]) and schema == factsheet.FACTS_SCHEMA
        prompt = messages[0]["content"]
        log.append(prompt)
        facts = []
        parts = _HEADER.split(prompt.split("[근거]\n", 1)[1])
        for eid, body in zip(parts[1::2], parts[2::2]):
            line = next((ln.strip() for ln in body.splitlines() if len(ln.strip()) > 8), "")
            if line:
                facts.append({"text": line[:80], "evidence": [eid]})
        if invented and facts:
            facts.append({"text": "총 예산은 987,654,321원임", "evidence": [facts[0]["evidence"][0]]})
        return LLMResponse("", "claude-haiku-5-5", data={"facts": facts}, input_tokens=2000, output_tokens=300)
    return fake


def _fake_writer(systems):
    """플래그십 대역: 사실표에서 그 섹션 묶음의 사실을 그대로 옮긴다."""
    def fake(messages, system="", schema=None, max_tokens=None):
        title = re.search(r"\[작성할 항목\] (.+)", messages[0]["content"]).group(1).strip()
        systems.append((title, system, messages[0]["content"]))
        block = (system + "\n" + messages[0]["content"]).split(f"## {title}\n", 1)
        rows = re.findall(r"^- (?:\(개인메모\) )?(.+) \[([E\d,]+)\]$", block[1].split("\n\n")[0], re.M) if len(block) > 1 else []
        items = [{"text": text, "evidence": ids.split(","), "certainty": "medium", "month": 0, "day": 0, "recurrence": "none"} for text, ids in rows[:5]]
        return LLMResponse("", "claude-opus-5-5", data={"items": items, "missing": ""}, input_tokens=3000, output_tokens=400)
    return fake


@pytest.fixture
def fake_models(client, monkeypatch, no_stored):
    facts, writes = [], []
    monkeypatch.setattr(llm.get_llm("claude-light"), "generate", _fake_light(facts))
    monkeypatch.setattr(llm.get_llm("claude"), "generate", _fake_writer(writes))
    return facts, writes


def _run(project, profile="claude", keys=None):
    db = SessionLocal()
    try:
        return draft.generate(db, db.get(Project, project), DEMO_INFO, profile, keys)
    finally:
        db.close()


def test_pipeline_keeps_citations_to_real_chunks(project, fake_models):
    facts, writes = fake_models
    results = _run(project)
    assert facts and writes
    ai = [r for r in results if r.generated_by != "rules"]
    assert ai and all(r.generated_by.startswith("claude:") for r in ai)
    db = SessionLocal()
    for r in ai:
        written = [it for it in r.items if it["origin"] == "llm"]
        assert written, r.key
        for it in written:
            assert it["citations"], it["text"]  # 모든 생성 문장에 출처
            assert "unverified" not in it["flags"], it["text"]
            for c in it["citations"]:
                chunk = db.get(Chunk, c["chunk_id"])
                assert chunk is not None and chunk.document_id == c["document_id"]
    db.close()


def test_invented_facts_never_reach_the_flagship(project, fake_models):
    _, writes = fake_models
    _run(project)
    assert writes and all("987,654,321" not in system + message for _, system, message in writes)


def test_writer_sees_only_its_own_section(project, fake_models):
    """다른 묶음의 사실이 섞이면 출처 일치가 떨어진다(측정 — docs/11)."""
    _, writes = fake_models
    _run(project)
    for title, system, message in writes:
        assert "[사실표]\n" not in system and f"## {title}" in message and message.count("## ") == 1
    assert all(system.startswith(factsheet.SYSTEM_WRITE[:20]) and "[문체 본보기]" in system for _, system, _ in writes)


def test_sections_share_one_cacheable_prefix_and_first_goes_alone(project, fake_models):
    """캐시는 앞부분이 글자까지 같아야 맞는다. 첫 AI 섹션을 먼저 끝내야 나머지가 사실표를 다시 쓰지 않고 읽는다."""
    _, writes = fake_models
    _run(project)
    assert len({system for _, system, _ in writes}) == 1 and len(writes) > 1
    first_ai = next(s.title for s in get_settings().handover.sections if draft.uses_ai(s, "claude"))
    assert writes[0][0] == first_ai
    assert len(writes[0][1]) >= llm.claude.CACHE_MIN_CHARS  # 캐시 표시가 붙을 만큼 길다


def test_light_model_reads_wider_than_flagship_would(project, fake_models):
    facts, _ = fake_models
    _run(project)
    most = max(len(_HEADER.findall(p)) for p in facts)
    assert most > get_settings().handover.evidence_count


def test_section_without_facts_does_not_call_flagship(project, client, monkeypatch, no_stored):
    writes = []
    monkeypatch.setattr(llm.get_llm("claude-light"), "generate",
                        lambda messages, system="", schema=None, max_tokens=None: LLMResponse("", "h", data={"facts": []}))
    monkeypatch.setattr(llm.get_llm("claude"), "generate", _fake_writer(writes))
    results = _run(project)
    assert not writes and all(r.generated_by == "rules" for r in results)
    ai_keys = {sec.key for sec in get_settings().handover.sections if draft.uses_ai(sec, "claude")}
    assert all("사실을 찾지 못해" in r.notice for r in results if r.key in ai_keys)  # 조용히 규칙으로 대신하지 않는다


def test_all_facts_rejected_falls_back_to_direct(project, client, monkeypatch, no_stored):
    """뽑은 사실이 대조에서 모두 걸리면 경량 모델을 믿을 수 없다 — 원문을 플래그십에 바로 보낸다."""
    systems = []

    def bad(messages, system="", schema=None, max_tokens=None):
        return LLMResponse("", "h", data={"facts": [{"text": "예산 987,654,321원", "evidence": ["E1"]}]})

    def direct(messages, system="", schema=None, max_tokens=None):
        systems.append(system)
        return LLMResponse("", "m", data={"items": [], "missing": "없음"})
    monkeypatch.setattr(llm.get_llm("claude-light"), "generate", bad)
    monkeypatch.setattr(llm.get_llm("claude"), "generate", direct)
    _run(project, keys=["overview"])
    assert systems and systems[0].startswith(draft.SYSTEM_DRAFT[:20])


def test_light_failure_falls_back_to_sending_evidence_directly(project, client, monkeypatch, no_stored):
    """경량 모델이 안 되면 플래그십이 원문을 바로 읽는다(사실표 없이도 초안은 나온다)."""
    systems = []

    def down(messages, system="", schema=None, max_tokens=None):
        raise LLMError("경량 모델 오류")

    def direct(messages, system="", schema=None, max_tokens=None):
        systems.append(system)
        eid = re.search(r"\[(E\d+)\]", messages[0]["content"]).group(1)
        line = next(ln for ln in messages[0]["content"].split("[근거]\n", 1)[1].splitlines()[1:] if len(ln.strip()) > 8)
        return LLMResponse("", "m", data={"items": [{"text": line.strip()[:60], "evidence": [eid], "certainty": "medium", "month": 0, "day": 0, "recurrence": "none"}], "missing": ""})
    monkeypatch.setattr(llm.get_llm("claude-light"), "generate", down)
    monkeypatch.setattr(llm.get_llm("claude"), "generate", direct)
    results = _run(project)
    assert systems and all(s.startswith(draft.SYSTEM_DRAFT[:20]) for s in systems)
    assert any(r.generated_by != "rules" for r in results)


def test_whole_sheet_mode_for_comparison(project, fake_models, monkeypatch):
    monkeypatch.setattr(get_settings().handover, "sheet_scope", "whole")
    _, writes = fake_models
    results = _run(project)
    assert writes and all("[사실표]\n" in system and "[사실표]\n" not in message for _, system, message in writes)
    assert any(r.generated_by != "rules" for r in results)


def test_when_factsheet_is_used(client, monkeypatch):
    cfg = get_settings().handover
    monkeypatch.setattr(cfg, "factsheet", "auto")
    assert factsheet.enabled("claude") and factsheet.enabled("openai") and factsheet.enabled("gemini")
    assert not factsheet.enabled("none") and not factsheet.enabled(None)
    assert not factsheet.enabled("mypc")  # LLM 서버는 입력을 줄일 까닭이 적고 두 번 부르면 느리다
    assert not factsheet.enabled("gemma3-1b")  # 작은 모델
    assert not factsheet.enabled("claude-light")  # 경량 모델이 곧 작성자면 나눌 까닭이 없다
    monkeypatch.setattr(cfg, "factsheet", "off")
    assert not factsheet.enabled("claude")
    monkeypatch.setattr(cfg, "factsheet", "on")
    assert factsheet.enabled("mypc") and factsheet.light_for("mypc") == "mypc"


def test_personal_data_is_masked_in_the_sheet_call(project, client, monkeypatch, no_stored):
    """사실표를 거쳐도 상용 API 로는 가명처리한 글만 나간다."""
    sent = []

    def light(messages, system="", schema=None, max_tokens=None):
        sent.append(messages[0]["content"])
        return _fake_light([], invented=False)(messages, system, schema, max_tokens)

    def writer(messages, system="", schema=None, max_tokens=None):
        sent.append(system + messages[0]["content"])
        return _fake_writer([])(messages, system, schema, max_tokens)
    monkeypatch.setattr(llm.get_llm("claude-light"), "generate", light)
    monkeypatch.setattr(llm.get_llm("claude"), "generate", writer)
    _run(project, keys=["issues", "tips"])
    assert sent
    blob = json.dumps(sent, ensure_ascii=False)
    assert not re.search(r"010-\d{4}-\d{4}", blob)


def test_stored_cache_module_key_changes_with_schema():
    prof = get_settings().llm.profiles["claude"]
    a = response_cache.request_key(prof, "s", [{"role": "user", "content": "q"}], {"a": 1}, None)
    b = response_cache.request_key(prof, "s", [{"role": "user", "content": "q"}], {"a": 2}, None)
    assert a != b
