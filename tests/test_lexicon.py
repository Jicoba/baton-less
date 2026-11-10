"""업무 의미 사전: 문서에 없는 말로 물어도(앞으로 챙길 일 · 정기 업무 · 주의할 일 …) 질문 유형을 가리고,
관리자 화면에서 고친 표현이 다음 질문부터 바로 쓰이며, 기본값으로 되돌릴 수 있다."""
import datetime as dt

import pytest

from app.handover import intent, lexicon, plan

TODAY = dt.date(2026, 11, 10)


def test_base_dictionary_is_valid():
    data = lexicon.merged({})
    ids = {c["id"] for c in data["categories"]}
    sections = {s.key for s in plan.catalog()}
    for c in data["categories"]:
        assert c["user_expressions"], c["id"]
        assert set(c.get("related") or []) <= ids, c["id"]
        assert set(c.get("sections") or {}) <= sections, c["id"]
        lexicon.clean_category(c["id"], c, ids, sections)  # 관리자 화면의 검사도 통과한다
    assert [s["id"] for s in data["statuses"]][0] == "done"
    lex = lexicon.build(data)
    assert all(c.cue is not None for c in lex.categories) and len(lex.version) == 8


# 업무 인수인계에서 자주 묻는 추상적인 질문(문서에 그 말이 없다) — 유형과 '업무 전체 질문' 여부
@pytest.mark.parametrize("question, key, broad", [
    ("앞으로 해야 할 일 정리해줘.", "future_tasks", True),
    ("내가 챙겨야 할 것은 뭐야?", "future_tasks", True),       # '내가' 는 주제가 아니다
    ("다음 담당자가 이어서 할 일은?", "future_tasks", True),
    ("인수인계 받을 업무", "future_tasks", True),
    ("회신을 받은 다음 해야 할 일은?", "future_tasks", True),
    ("아직 마무리되지 않은 업무는?", "progress", True),
    ("미완료 업무 알려줘", "progress", True),
    ("추후 확인해야 할 사항은?", "review", True),
    ("확인·검토할 일", "review", True),
    ("주기적으로 처리해야 하는 업무는?", "periodic", True),
    ("매달 해야 하는 일은?", "periodic", True),
    ("정기적으로 제출하는 자료는?", "periodic", True),
    ("현재 주의해야 할 업무는?", "risks", True),
    ("문제될 사항은?", "risks", True),
    ("지연되고 있는 업무는?", "risks", True),
    ("협조가 필요한 일", "coordination", True),
    ("제출해야 할 자료와 일정은?", "schedule", True),
    # 주제가 있는 질문은 넓히지 않는다
    ("강사료 단가는 얼마인가요?", "general", False),
    ("교재 납품 확인은 어떻게 하나요?", "general", False),
    ("개인정보 유의 사항은?", "risks", False),
])
def test_abstract_questions(question, key, broad):
    it = intent.analyze(question, TODAY)
    assert (it.key, it.broad) == (key, broad), it


@pytest.mark.parametrize("text, status", [
    ("- [ ] 교재 130부 납품 확인", "pending"),
    ("- [x] 상반기 결과보고", "done"),
    ("상반기 교육 결과보고 완료함", "done"),
    ("강사 계약서 날인은 2주 전까지 완료 필요", "planned"),   # '완료 필요'는 완료가 아니다
    ("정보통신과에 보완 요청함(회신 대기 중)", "pending"),
    ("매월 말일까지 실적 입력", "periodic"),
    ("하반기 성과보고", None),                                # '하반기'는 '반기'(정기)가 아니다
    ("이 지침은 운영에 필요한 사항을 정한다", None),           # '필요한'은 할 일이 아니다
])
def test_status_expressions(text, status):
    st = lexicon.build(lexicon.merged({})).status_of(text)
    assert (st.id if st else None) == status


def test_expand_uses_category_queries_and_related():
    it = intent.analyze("주기적으로 처리해야 하는 업무는?", TODAY)
    qs = intent.expand("주기적으로 처리해야 하는 업무는?", it)
    assert qs[0] == "주기적으로 처리해야 하는 업무는?" and len(qs) == intent.MAX_QUERIES
    assert any("매월" in q for q in qs[1:]) and any("향후" in q for q in qs)  # 주 유형 3개 + 연관(앞으로 할 일) 1개


def test_admin_edits_apply_at_once_and_reset(client):
    q = "감사 대비 자료는 뭐가 있어?"
    assert client.post("/api/admin/lexicon/try", json={"question": q}).json()["intent"] == "general"
    body = {"label": "감사 대비", "user_expressions": ["감사 대비", "감사 준비"], "document_expressions": ["감사", "지적 사항", "시정"],
            "broad": True, "skip_done": True, "related": ["review", "없는유형"], "sections": {"issues": 0.4, "nope": 1}}
    try:
        r = client.put("/api/admin/lexicon/categories/audit_prep", json=body)
        assert r.status_code == 200, r.text
        cat = next(c for c in r.json()["categories"] if c["id"] == "audit_prep")
        assert cat["related"] == ["review"] and cat["sections"] == {"issues": 0.4} and not cat["builtin"]
        t = client.post("/api/admin/lexicon/try", json={"question": q}).json()
        assert t["intent"] == "audit_prep" and t["broad"] and t["matched"][0]["expression"] == "감사 대비"
        assert any("감사" in x and "지적" in x for x in t["queries"])  # 검색어를 비우면 자료 표현을 묶어 찾는다
        # 기본 유형을 고치면 '고침', 되돌리면 기본값
        base = next(c for c in r.json()["categories"] if c["id"] == "periodic")
        r = client.put("/api/admin/lexicon/categories/periodic", json=base | {"user_expressions": [*base["user_expressions"], "달마다 반복"]})
        assert next(c for c in r.json()["categories"] if c["id"] == "periodic")["changed"]
    finally:
        client.delete("/api/admin/lexicon/categories/audit_prep")
        client.delete("/api/admin/lexicon/categories/periodic")
    data = client.get("/api/admin/lexicon").json()
    assert all(c["id"] != "audit_prep" for c in data["categories"])
    assert not next(c for c in data["categories"] if c["id"] == "periodic")["changed"]
    assert intent.analyze(q).key == "general"


def test_admin_rejects_bad_values(client):
    r = client.put("/api/admin/lexicon/categories/bad", json={"label": "x", "user_expressions": ["re:(열린 괄호"]})
    assert r.status_code == 400 and "정규식" in r.json()["detail"]
    assert client.put("/api/admin/lexicon/categories/Bad!", json={"label": "x", "user_expressions": ["a"]}).status_code == 400
    assert client.put("/api/admin/lexicon/categories/empty", json={"label": "x", "user_expressions": []}).status_code == 400
    assert all(c["id"] not in ("bad", "empty") for c in client.get("/api/admin/lexicon").json()["categories"])


def test_admin_words_and_statuses(client):
    try:
        r = client.put("/api/admin/lexicon/words", json={"synonyms": {"감사": ["감사원", "지적 사항"]}, "ignore_words": ["어쩌다", "두 낱말"]})
        assert r.status_code == 200 and r.json()["words_changed"]
        assert r.json()["ignore_words"] == ["어쩌다"]  # 띄어 쓴 말은 낱말 하나가 아니다
        assert "어쩌다" not in intent.words("어쩌다 감사 자료")
        assert intent.expand("감사 자료", intent.analyze("감사 자료"), ["감사"])[1].endswith("감사원 지적 사항")
        r = client.put("/api/admin/lexicon/statuses/caution", json={"label": "유의", "expressions": ["유의", "명심"]})
        assert next(s for s in r.json()["statuses"] if s["id"] == "caution")["changed"]
        assert client.put("/api/admin/lexicon/statuses/unknown", json={"label": "x", "expressions": ["a"]}).status_code == 400
    finally:
        client.delete("/api/admin/lexicon/words")
        client.delete("/api/admin/lexicon/statuses/caution")
    data = client.get("/api/admin/lexicon").json()
    assert not data["words_changed"] and "명심" not in next(s for s in data["statuses"] if s["id"] == "caution")["expressions"]


def test_lexicon_api_needs_admin(client):
    from fastapi.testclient import TestClient

    from app.main import app

    anon = TestClient(app)
    assert anon.get("/api/admin/lexicon").status_code == 403
    assert anon.put("/api/admin/lexicon/words", json={"synonyms": {}, "ignore_words": []}).status_code == 403
