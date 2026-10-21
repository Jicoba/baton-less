"""AI 경로 검증(실제 API 호출 없이 가짜 공급자 사용)."""
import pytest

from app.handover.generate import Evidence, llm_items
from app.llm.base import LLMProvider, LLMResponse


def _ev(eid, text, kind="official"):
    return Evidence(eid, 1, 1, "계획.hwpx", "문단 1", kind, text, "계획")


def test_llm_items_verification_flags():
    evidence = [_ev("E1", "총 예산은 48,000,000원이며 11. 16.~11. 27. 교육을 운영함"), _ev("E2", "강사료는 작년과 같은 것 같음", "memo")]
    data = {"items": [
        {"text": "총 예산 48,000,000원으로 11월 16일부터 교육 운영", "evidence": ["E1"], "certainty": "high", "month": 0, "day": 0, "recurrence": "none"},
        {"text": "총 예산 60,000,000원으로 증액됨", "evidence": ["E1"], "certainty": "high", "month": 0, "day": 0, "recurrence": "none"},
        {"text": "강사 섭외 완료", "evidence": ["E9"], "certainty": "high", "month": 0, "day": 0, "recurrence": "none"},
        {"text": "강사료 단가 확인 필요(개인 메모)", "evidence": ["E2"], "certainty": "low", "month": 0, "day": 0, "recurrence": "none"},
    ], "missing": ""}
    items = llm_items(data, evidence, "overview")
    assert items[0].flags == [] and items[0].citations[0]["chunk_id"] == 1
    assert "unverified" in items[1].flags and "60000000" in items[1].data["unverified"]
    assert "unverified" in items[2].flags and not items[2].citations
    assert "memo_only" in items[3].flags and "uncertain" in items[3].flags


def test_llm_items_schedule_fields():
    evidence = [_ev("E1", "대관 가능 여부를 2026. 10. 31.(토)까지 회신")]
    data = {"items": [{"text": "대강당 대관 회신 확인", "evidence": ["E1"], "certainty": "high", "month": 10, "day": 31, "recurrence": "once"}], "missing": ""}
    it = llm_items(data, evidence, "schedule")[0]
    assert it.data["month"] == 10 and it.data["day"] == 31 and it.data["display"] == "10월 31일"


class FakeProvider(LLMProvider):
    provider_name = "fake"
    seen: list[str] = []

    def generate(self, system, user, json_schema=None, max_tokens=None):
        FakeProvider.seen.append(user)
        # 프롬프트에 들어온 가명 토큰을 그대로 돌려준다(모델이 토큰을 옮겨 쓰는 상황).
        import re
        tokens = re.findall(r"⟦[^⟧]+⟧", user)
        return LLMResponse(text="", model="fake-1", provider="fake",
                           data={"answer": f"{' '.join(tokens)} 에게 연락하세요 [E1]", "evidence": ["E1"], "found": True})


def _db_or_skip():
    try:
        from app.db import SessionLocal, init_db
        init_db(retries=1)
        return SessionLocal()
    except Exception as e:  # DB 가 없으면 통합 테스트는 건너뛴다
        pytest.skip(f"PostgreSQL 미연결: {e}")


def test_gateway_pseudonymizes_external_and_restores(monkeypatch):
    db = _db_or_skip()
    from app.llm import gateway

    monkeypatch.setattr(gateway, "llm_chain", lambda db, override=None: ["claude"])
    monkeypatch.setattr(gateway, "build_provider", lambda key, prof, timeout: FakeProvider(key, prof, timeout))
    user = "[근거]\n[E1] 시설관리과 박지훈 주무관(010-1234-5678, park.jh@gaon.example.kr) 대관 담당"
    res = gateway.call_llm(db, "test", "시스템", user, {"type": "object"}, use_cache=False)
    sent = FakeProvider.seen[-1]
    assert "010-1234-5678" not in sent and "박지훈" not in sent and "park.jh@" not in sent
    assert "⟦인물_1⟧" in sent
    assert "박지훈" in res.data["answer"] and "010-1234-5678" in res.data["answer"]
    assert res.pii_replaced >= 3 and res.profile == "claude"
    db.close()


def test_gateway_rules_profile_returns_rules(monkeypatch):
    db = _db_or_skip()
    from app.llm import gateway

    monkeypatch.setattr(gateway, "llm_chain", lambda db, override=None: ["rules"])
    res = gateway.call_llm(db, "test", "s", "u")
    assert res.is_rules and res.data is None
    db.close()


def test_gateway_falls_back_on_error(monkeypatch):
    db = _db_or_skip()
    from app.llm import gateway
    from app.llm.base import LLMError

    class Broken(LLMProvider):
        def generate(self, *a, **k):
            raise LLMError("API 키가 올바르지 않습니다.")

    monkeypatch.setattr(gateway, "llm_chain", lambda db, override=None: ["claude", "rules"])
    monkeypatch.setattr(gateway, "build_provider", lambda key, prof, timeout: Broken(key, prof, timeout))
    res = gateway.call_llm(db, "test", "s", "u", use_cache=False)
    assert res.is_rules and "API 키" in res.notice
    db.close()
