"""질의응답 질문 살피기: 업무 전체를 묻는 질문('앞으로 해야 할 일 정리해줘')은 낱말 대조로 막지 않고 의도로 근거를 고른다.
질문 낱말이 자료에 그대로 없어도 근거가 있으면 AI 가 뜻으로 판단하고(AI 없이는 '찾을 수 없음'), 어떻게 찾았는지 trace 로 남긴다."""
import datetime as dt

import pytest

from app.handover import intent
from tests.conftest import wait_job

TODAY = dt.date(2026, 11, 9)


@pytest.mark.parametrize("question, key, broad", [
    ("앞으로 해야 할 일 정리해줘", "future_tasks", True),
    ("후속 조치가 뭐야?", "future_tasks", True),
    ("아직 회신받지 못한 업무는?", "progress", True),
    ("전임자가 처리하다 만 업무는?", "progress", True),
    ("이번 달에 제출해야 하는 자료는?", "schedule", True),
    ("11월에 할 일은 무엇인가요?", "future_tasks", True),
    ("대강당 대관은 언제까지 확정해야 하나요?", "schedule", False),
    ("강사료 단가는 얼마인가요?", "general", False),
    ("주차 등록은 어떻게 하나요?", "general", False),
])
def test_analyze(question, key, broad):
    it = intent.analyze(question, TODAY)
    assert (it.key, it.broad) == (key, broad), it


def test_words_drop_request_endings():
    # '정리해줘' 는 부탁하는 말 — 핵심 낱말로 세면 자료에 없어 늘 '찾을 수 없음'이 됐다
    assert intent.words("앞으로 해야 할 일 정리해줘") == []
    assert intent.words("강사료 단가 알려줘") == ["강사료", "단가"]
    assert intent.analyze("이번 달에 제출할 것", TODAY).months == {11}
    assert intent.analyze("다음 달 일정", dt.date(2026, 12, 1)).months == {1}


def test_expand_is_bounded_and_keeps_question():
    it = intent.analyze("앞으로 해야 할 일 정리해줘")
    qs = intent.expand("앞으로 해야 할 일 정리해줘", it)
    assert qs[0] == "앞으로 해야 할 일 정리해줘" and 1 < len(qs) <= intent.MAX_QUERIES
    general = intent.analyze("강사료 단가는 얼마인가요?")
    assert intent.expand("강사료 단가는 얼마인가요?", general) == ["강사료 단가는 얼마인가요?"]  # 낱말이 다 있으면 넓히지 않는다
    assert len(intent.expand("출장 규정은?", intent.analyze("출장 규정은?"), ["출장", "규정"])) == 2  # 비슷한 말로 한 번


@pytest.fixture(scope="module")
def todo_project(client):
    """할 일·회신 대기·끝난 일이 섞인 메모 하나로 규칙 초안을 만든 프로젝트."""
    pid = client.post("/api/projects", json={"name": "할 일 질문 시험"}).json()["id"]
    memo = ("# 업무 메모\n- [ ] 대강당 대관 공문 회신 대기(11월 20일까지 확인)\n- [ ] 성과보고서 제출 예정(12월 5일까지)\n"
            "- 상반기 교육 결과보고 완료함\n- 꼭 챙길 것: 매월 말일 실적 입력\n")
    r = client.post(f"/api/projects/{pid}/files", files=[("files", ("m.md", memo.encode("utf-8"))), ("paths", (None, "메모/업무_메모.md"))])
    assert r.status_code == 200
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"
    r = client.post(f"/api/projects/{pid}/handover/generate", json={"profile": "none"})
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    return pid


def test_broad_question_answers_without_ai(client, todo_project):
    a = client.post(f"/api/projects/{todo_project}/qa", json={"question": "앞으로 해야 할 일 정리해줘", "profile": "none"}).json()
    assert a["found"] is True and a["mode"] == "rules", a
    assert "앞으로 할 일" in a["answer"] and "회신" in a["answer"]
    t = a["trace"]
    assert t["intent"] == "future_tasks" and t["broad"] and t["queries"] > 1 and t["handover"] >= 1 and t["status"] == "EVIDENCE_FOUND"
    hist = client.get(f"/api/projects/{todo_project}/qa").json()
    assert hist[0]["trace"]["intent"] == "future_tasks" and hist[0]["found"] is True  # 기록에도 남는다


def test_broad_answer_groups_by_status_and_drops_done(client, todo_project):
    """AI 없이: 상태 표현(회신 대기 · 정기 · 예정)으로 묶어 보이고, 완료로 적힌 일은 할 일 목록에 넣지 않는다."""
    a = client.post(f"/api/projects/{todo_project}/qa", json={"question": "내가 챙겨야 할 것은 뭐야?", "profile": "none"}).json()
    assert a["found"] is True and a["trace"]["intent"] == "future_tasks" and a["trace"]["intent_label"] == "앞으로 할 일"
    assert "【진행·회신 대기】" in a["answer"] and "회신 대기" in a["answer"]
    assert "완료함" not in a["answer"]
    assert a["trace"]["lex"] and a["trace"]["v"] == "qa-3"
    p = client.post(f"/api/projects/{todo_project}/qa", json={"question": "주기적으로 처리해야 하는 업무는?", "profile": "none"}).json()
    assert p["trace"]["intent"] == "periodic" and "매월" in p["answer"]


def test_low_match_without_ai_is_not_found(client, todo_project):
    a = client.post(f"/api/projects/{todo_project}/qa", json={"question": "주차 등록은 어떻게 하나요?", "profile": "none"}).json()
    assert a["found"] is False and "자료에서 찾을 수 없습니다" in a["answer"]
    assert a["trace"]["status"] in ("LOW_RELEVANCE", "NO_RESULTS") and not a["trace"]["llm"]


def _fake_llm(monkeypatch, found: bool, answer: str):
    from app import llm
    from app.handover import qa

    seen = []

    def fake(prompt=None, **kw):
        seen.append(prompt)
        return llm.LLMResult(text=answer, data={"answer": answer, "evidence": ["E1"], "found": found}, profile=kw["profile"],
                             model="fake-model", kind="api", external=True)
    monkeypatch.setattr(qa.llm, "generate", fake)
    return seen


def test_low_match_calls_ai_to_judge_meaning(client, todo_project, monkeypatch):
    """질문 낱말이 자료에 없어도 근거가 있으면 AI 를 부른다(예전에는 'AI 호출 안 함'으로 끝났다) — 같은 뜻인지 먼저 판단하게 알린다."""
    from app.db import SessionLocal
    from app.handover import qa
    from app.models import Project

    seen = _fake_llm(monkeypatch, False, "자료에서 찾을 수 없습니다.")
    db = SessionLocal()
    try:
        a = qa.answer(db, db.get(Project, todo_project), "주차 등록은 어떻게 하나요?", "claude", log=False)
    finally:
        db.close()
    if a["trace"]["status"] == "NO_RESULTS":  # 근거가 하나도 없으면 부르지 않는다(읽을 것이 없다)
        assert not seen and a["mode"] == "skip"
        return
    assert seen and "그대로 나오지 않습니다" in seen[0], seen
    assert a["mode"] == "llm" and a["found"] is False and a["trace"]["status"] == "LOW_RELEVANCE"


def test_broad_question_gives_ai_the_task_guide(client, todo_project, monkeypatch):
    from app.db import SessionLocal
    from app.handover import qa
    from app.models import Project

    seen = _fake_llm(monkeypatch, True, "- 대강당 대관 회신 확인 · 11월 20일까지 · 담당 확인 필요 [E1]")
    db = SessionLocal()
    try:
        a = qa.answer(db, db.get(Project, todo_project), "앞으로 해야 할 일 정리해줘", "claude", log=False)
    finally:
        db.close()
    assert a["mode"] == "llm" and a["found"] is True and a["trace"]["status"] == "EVIDENCE_FOUND"
    prompt = seen[0]
    assert "[답하는 방식]" in prompt and "기한 미확인" in prompt and "상태 확인 필요" in prompt and "기준일" in prompt
    assert "[인수인계서]" in prompt or "(인수인계서)" in prompt  # 정리된 인수인계서 항목이 근거로 들어간다
    assert a["citations"] and a["citations"][0]["eid"] == "E1"


def test_evidence_marks_are_not_checked_as_values():
    from app.handover import qa

    # [E14] 의 14 를 '근거에 없는 숫자'로 잘못 표시하지 않는다
    assert "14" not in qa._EVID_MARK.sub("", "교재 납품은 11월 6일까지 [E14] (E3, E5) 확인 E12")
