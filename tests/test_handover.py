"""인수인계서: 규칙 초안(출처·충돌·누락 표시) → 검토 저장 → 승인·게시 → 버전 비교·복원 → 내보내기 → 달력 · 질의응답 · 업무매뉴얼.

AI 경로는 app.llm.generate 를 가짜로 바꿔 근거 번호 → 출처, 숫자 대조('검증 필요')를 확인한다(외부 API 를 부르지 않는다).
"""
import datetime as dt
import io
import zipfile

import pytest

from app import llm
from app.settings import get_settings
from app.handover.dates import find_dates
from app.handover.draft import parse_lines
from app.handover.facts import issue_signal
from app.handover.verify import unsupported_facts
from app.handover.export import calendar_ics
from tests.conftest import wait_job


def _generate(client, pid, **body):
    r = client.post(f"/api/projects/{pid}/handover/generate", json={"profile": "none", **body})
    assert r.status_code == 200, r.text
    job = wait_job(client, r.json()["job"]["id"])
    assert job["status"] == "done", job
    return client.get(f"/api/projects/{pid}/handover").json()


def _section(h, key):
    return next(s for s in h["content"]["sections"] if s["key"] == key)


def test_date_and_issue_rules():
    d = find_dates("2026. 10. 31.(금)까지 대관 확정 회신")[0]
    assert (d.month, d.day, d.deadline) == (10, 31, True)
    assert find_dates("매년 6월 성과평가")[0].recurrence == "yearly"
    assert find_dates("시행일자 2026. 1. 15.")[0].is_doc_date
    assert issue_signal("위탁운영사 회신 대기 중")[0] == "WAIT"
    assert unsupported_facts("10월 28일까지 300명 모집", ["10. 31.까지 300명"]) == ["10월 28일"]
    # 이 PC 모델의 줄 형식 응답
    d = parse_lines("다음과 같습니다.\n- 대강당 대관 회신 확인 필요함 [E1, E3]\n2) 강사 계약 11월 2일까지 완료 예정 (E2)\n"
                    "- 없음: 지시 근거 없음")
    assert d["items"] == [{"text": "대강당 대관 회신 확인 필요함", "evidence": ["E1", "E3"], "certainty": "medium"},
                          {"text": "강사 계약 11월 2일까지 완료 예정", "evidence": ["E2"], "certainty": "medium"}]
    assert d["missing"] == "지시 근거 없음"


def test_rules_draft_with_sources(client, project):
    h = _generate(client, project, info={"task": "디지털 교육 운영", "predecessor": "김도윤"})
    assert h["exists"] and h["status"] == "draft" and h["version_no"] == 1
    keys = [s["key"] for s in h["content"]["sections"]]
    standard = [s.key for s in get_settings().handover.sections]  # 사이에 추천 섹션이 낄 수 있다(test_section_plan.py)
    assert [k for k in keys if k in standard][:3] == ["overview", "tasks", "issues"] and "contacts" in keys and "schedule" in keys
    # 근거가 있는 항목은 모두 출처(문서 · 위치 · 인용)를 가진다(처리 제외 파일만 든 폴더는 위치 안내만)
    for sec in h["content"]["sections"]:
        for it in sec["items"] if sec["key"] != "folders" else []:
            if "missing" not in it["flags"]:
                assert it["citations"], (sec["key"], it["text"])
                c = it["citations"][0]
                assert c["document_id"] and c["rel_path"]
    uncited = sum(1 for sec in h["content"]["sections"] for it in sec["items"] if not it["citations"])
    assert h["stats"]["items"] > 20 and h["stats"]["cited"] == h["stats"]["items"] - uncited and uncited <= 6
    sched = _section(h, "schedule")["items"]
    assert any(it["data"].get("month") == 10 for it in sched)
    # 대관 확정 기한: 공문(10. 31.) ↔ 메일·메모(10. 28.) 충돌
    assert any("conflict" in it["flags"] and it["data"].get("conflicts") for it in sched)
    contacts = _section(h, "contacts")["items"]
    assert contacts and all("김도윤" not in it["text"] for it in contacts)  # 전임자 본인은 연락망에서 뺀다
    assert any(c["kind"] == "memo" for it in _section(h, "tips")["items"] for c in it["citations"])
    folders = _section(h, "folders")["items"]
    assert any("01_계획" in it["text"] for it in folders)
    docs = client.get(f"/api/projects/{project}/documents").json()
    kinds = {d["filename"]: d["meta"].get("kind") for d in docs if d["status"] == "done"}
    assert kinds["업무_TODO.md"] == "memo" and "official" in kinds.values()


def test_review_approve_publish_diff_restore(client, project):
    h = client.get(f"/api/projects/{project}/handover").json()
    if not h.get("exists"):
        h = _generate(client, project)
    sections = h["content"]["sections"]
    issues = next(s for s in sections if s["key"] == "issues")
    first = issues["items"][0]
    edited = dict(first, text=first["text"] + " (전임자 확인: 11월 첫 주까지 회신 예정)", review="confirmed")
    new_item = {"text": "후임자는 첫 주에 위탁운영사 담당자와 인사할 것", "citations": []}
    payload = [dict(issues, items=[edited, new_item, *issues["items"][1:]], review="reviewed")]
    r = client.put(f"/api/projects/{project}/handover", json={"sections": payload, "author": "김도윤", "comment": "현안 보완"})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["status"] == "in_review" and saved["version_no"] == h["version_no"] + 1
    sec = next(s for s in saved["content"]["sections"] if s["key"] == "issues")
    assert sec["review"] == "reviewed" and sec["items"][0]["review"] == "confirmed"
    assert sec["items"][0]["data"]["original_text"] == first["text"] and sec["items"][1]["origin"] == "user"

    d = client.get(f"/api/projects/{project}/handover/diff", params={"a": h["version_no"]}).json()
    assert d["summary"]["changed"] >= 1 and d["summary"]["added"] >= 1

    assert client.post(f"/api/projects/{project}/handover/status", json={"action": "publish", "author": "김도윤"}).status_code == 400
    assert client.post(f"/api/projects/{project}/handover/status", json={"action": "approve", "author": ""}).status_code == 400
    # 승인 전 점검: 규칙 초안에는 확인하지 않은 충돌(대관 기한·연락처)과 누락이 남아 있다 → 사유 없이는 승인 못 함
    ready = client.get(f"/api/projects/{project}/handover/readiness").json()
    assert not ready["ok"] and any("conflict" in b["flags"] for b in ready["blocking"])
    r = client.post(f"/api/projects/{project}/handover/status", json={"action": "approve", "author": "김도윤"})
    assert r.status_code == 409 and "확인하지 않은" in r.json()["detail"]
    ok = client.post(f"/api/projects/{project}/handover/status",
                     json={"action": "approve", "author": "김도윤", "override": "충돌 기한은 후임자와 함께 확인 예정"}).json()
    assert ok["status"] == "approved" and ok["approved_by"] == "김도윤" and "사유" in ok["revisions"][0]["comment"]
    pub = client.post(f"/api/projects/{project}/handover/status", json={"action": "publish", "author": "김도윤"}).json()
    assert pub["status"] == "published" and pub["published_version"] == pub["version_no"]

    back = client.post(f"/api/projects/{project}/handover/restore", json={"version_no": h["version_no"], "author": "김도윤"}).json()
    assert back["status"] == "in_review" and back["published_version"] == pub["published_version"]
    assert [r["action"] for r in back["revisions"]][:3] == ["restore", "publish", "approve"]

    hwpx = client.get(f"/api/projects/{project}/handover/export", params={"format": "hwpx", "published": True})
    assert hwpx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(hwpx.content)) as zf:
        xml = "".join(zf.read(n).decode("utf-8", "ignore") for n in zf.namelist() if n.endswith(".xml"))
    assert "사무 인계·인수서" in xml and "전임자 확인: 11월 첫 주까지" in xml and "출처" in xml  # 게시한 버전의 내용
    md = client.get(f"/api/projects/{project}/handover/export", params={"format": "md"}).text
    assert md.startswith("# 사무 인계·인수서") and "출처:" in md


def test_calendar_qa_manual_rules(client, project):
    if not client.get(f"/api/projects/{project}/handover").json().get("exists"):
        _generate(client, project)
    cal = client.get(f"/api/projects/{project}/calendar").json()
    assert sum(len(v) for v in cal["months"].values()) >= 5
    a = client.post(f"/api/projects/{project}/qa", json={"question": "대강당 대관은 언제까지 확정해야 하나요?", "profile": "none"}).json()
    assert a["mode"] == "rules" and a["found"] and a["citations"] and "[E" in a["answer"]
    assert any(c["document_id"] for c in a["citations"])
    hist = client.get(f"/api/projects/{project}/qa").json()
    assert hist[0]["question"].startswith("대강당")
    assert client.post(f"/api/qa/{hist[0]['id']}/feedback", json={"value": "up"}).json()["ok"]
    job = client.post(f"/api/projects/{project}/manual", json={"level": "new", "profile": "none"}).json()["job"]
    done = wait_job(client, job["id"])
    m = done["result"]["manual"]
    assert done["status"] == "done" and m["mode"] == "rules" and m["first_week"] and m["monthly"]


def test_ai_draft_section_with_verification(client, project, monkeypatch):
    """가짜 AI: 근거 E1 을 인용한 항목은 출처가 붙고, 근거에 없는 숫자는 '검증 필요'로 표시된다."""
    seen = {}

    def fake_generate(prompt=None, *, system="", schema=None, profile=None, task="", project_id=None, **kw):
        seen.setdefault("tasks", []).append(task)
        assert "[E1]" in prompt and "JSON" in prompt and schema is not None
        data = {"items": [{"text": "교육생 모집 공고 게시 필요함", "evidence": ["E1"], "certainty": "high", "month": 0, "day": 0,
                           "recurrence": "none"},
                          {"text": "예산 98765432원 확보 필요함", "evidence": ["E1"], "certainty": "high", "month": 0, "day": 0,
                           "recurrence": "none"}], "missing": ""}
        return llm.LLMResult(text="{}", data=data, profile="claude", model="fake-model", kind="api", external=True)

    monkeypatch.setattr(llm, "generate", fake_generate)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # 쓸 수 있는 AI 로 판정되게(호출은 가짜)
    monkeypatch.setattr(get_settings().handover, "factsheet", "off")  # 근거를 바로 보내는 경로(사실표는 test_factsheet.py)
    h = _generate(client, project, profile="claude", sections=["overview"])
    sec = _section(h, "overview")
    assert sec["generated_by"] == "claude:fake-model" and seen["tasks"] == ["초안·담당 사무"]
    ok, bad = sec["items"][:2]  # AI 항목 뒤에는 AI 가 빠뜨린 규칙 항목이 붙는다
    assert ok["origin"] == "llm" and ok["citations"] and "unverified" not in ok["flags"]
    assert "unverified" in bad["flags"] and "98765432" in bad["data"]["unverified"]
    # 다른 섹션(사람이 고친 것 포함)은 그대로
    assert any(s["key"] == "issues" for s in h["content"]["sections"])


@pytest.mark.parametrize("name", ["ANTHROPIC_API_KEY"])
def test_ai_settings_key_roundtrip(client, monkeypatch, tmp_path, name):
    from app import envfile

    monkeypatch.setattr(envfile, "ENV_PATH", tmp_path / ".env")
    monkeypatch.delenv(name, raising=False)
    st = client.get("/api/settings/ai").json()
    assert st["can_edit"] and any(k["name"] == name and not k["set"] for k in st["keys"])
    r = client.put("/api/settings/ai/key", json={"name": name, "value": "dummy-value-0000-abcd"}).json()
    k = next(k for k in r["keys"] if k["name"] == name)
    assert k["set"] and k["masked"].endswith("abcd") and "dummy-value" not in str(r)  # 키 값은 돌려주지 않는다
    assert (tmp_path / ".env").read_text(encoding="utf-8").strip() == f"{name}=dummy-value-0000-abcd"
    assert client.put("/api/settings/ai/key", json={"name": "PATH", "value": "x"}).status_code == 400
    client.put("/api/settings/ai/key", json={"name": name, "value": ""})
    monkeypatch.delenv(name, raising=False)
    opts = client.get("/api/ai/options").json()
    assert any(o["key"] == "gemma3-1b" for o in opts["options"])


def test_docsys_connector_import(client):
    """문서시스템 연계(모의): 목록 → 골라 가져오기 → 폴더 투입과 같은 처리, 문서번호·성격이 남는다."""
    conns = client.get("/api/connectors").json()
    mock = next(c for c in conns if c["provider"] == "mock")
    listing = client.get(f"/api/connectors/{mock['key']}/documents", params={"q": "회의록"}).json()
    assert [d["doc_no"] for d in listing["documents"]] == ["디지털혁신과-790"]
    every = client.get(f"/api/connectors/{mock['key']}/documents").json()["documents"]
    pid = client.post("/api/projects", json={"name": "문서시스템 연계 시험"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/import", json={"connector": mock["key"], "ids": [d["id"] for d in every]})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == len(every)
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    docs = client.get(f"/api/projects/{pid}/documents").json()
    assert all(d["status"] == "done" for d in docs) and len(docs) == len(every)
    ref = next(d for d in docs if "운영지침" in d["filename"])
    plan = next(d for d in docs if d["meta"].get("source_doc_no") == "디지털혁신과-152")
    assert ref["meta"]["kind"] == "reference" and plan["meta"]["kind"] == "official"
    assert plan["rel_path"].startswith(listing["system"] + "/교육훈련 운영(2026)/")
    assert client.delete(f"/api/projects/{pid}").json()["ok"]


def test_regenerate_keeps_human_work_and_stale_saves(client, project):
    """다시 만들어도 사람이 고치거나 확인한 항목은 남는다. 옛 버전으로 저장하면 — 그사이 초안 생성만 있었으면 합쳐 저장하고,
    사람이 저장했으면 409(나중 저장이 앞 저장을 덮어쓰지 않게)."""
    h = client.get(f"/api/projects/{project}/handover").json()
    if not h.get("exists"):
        h = _generate(client, project)
    tips = _section(h, "tips")
    mine = {"text": "대강당은 9월 첫 주에 시설관리과에 가예약한다(전임자 직접 작성)", "citations": []}
    confirmed = dict(tips["items"][0], review="confirmed")
    put = lambda items, base: client.put(f"/api/projects/{project}/handover",  # noqa: E731
                                         json={"sections": [dict(tips, items=items)], "author": "김도윤", "base_version": base})
    r = put([confirmed, mine, *tips["items"][1:]], h["version_no"])
    assert r.status_code == 200, r.text
    v1 = r.json()
    v1_tips = _section(v1, "tips")["items"]

    h2 = _generate(client, project, sections=["tips"])  # 규칙으로 다시 만들기
    sec = _section(h2, "tips")
    assert sec["items"][0]["review"] == "confirmed" and "그대로 두었습니다" in sec["notice"]
    assert any(it["origin"] == "user" and "가예약" in it["text"] for it in sec["items"])

    # v1 을 보던 화면이 저장: 그사이 초안 생성만 있었다 → 고친 항목을 새 초안에 합쳐 저장
    edited = dict(v1_tips[2], text=v1_tips[2]["text"] + " (후임자에게 꼭 전달)")
    merged = client.put(f"/api/projects/{project}/handover",
                        json={"sections": [dict(tips, items=[*v1_tips[:2], edited, *v1_tips[3:]])], "author": "김도윤",
                              "base_version": v1["version_no"]})
    assert merged.status_code == 200, merged.text
    assert "AI 초안과 합쳐" in merged.json()["revisions"][0]["comment"]
    texts = [it["text"] for it in _section(merged.json(), "tips")["items"]]
    assert any(t.endswith("(후임자에게 꼭 전달)") for t in texts) and any("가예약" in t for t in texts)
    # 같은 v1 으로 또 저장: 그사이 사람이 저장했다 → 409, 승인도 마찬가지
    assert put(v1_tips, v1["version_no"]).status_code == 409
    r = client.post(f"/api/projects/{project}/handover/status",
                    json={"action": "approve", "author": "김도윤", "base_version": v1["version_no"]})
    assert r.status_code == 409


def test_ai_generate_saves_rules_draft_first(client, project, monkeypatch):
    """AI 를 고르면 규칙 초안을 먼저 버전으로 남기고(바로 검토), AI 결과는 끝나면 새 버전으로 합친다."""
    def fake_generate(prompt=None, *, system="", schema=None, profile=None, task="", project_id=None, **kw):
        assert "month" not in schema["properties"]["items"]["items"]["properties"]  # 일정이 아닌 섹션은 시기 칸 없음
        data = {"items": [{"text": "위탁운영사 강사 섭외 진행 상황 확인 필요함", "evidence": ["E1"], "certainty": "high"}],
                "missing": ""}
        return llm.LLMResult(text="{}", data=data, profile="claude", model="fake-model", kind="api", external=True)

    monkeypatch.setattr(llm, "generate", fake_generate)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # 쓸 수 있는 AI 로 판정되게(호출은 가짜)
    monkeypatch.setattr(get_settings().handover, "factsheet", "off")  # 근거를 바로 보내는 경로(사실표는 test_factsheet.py)
    before = client.get(f"/api/projects/{project}/handover").json().get("version_no", 0)
    h = _generate(client, project, profile="claude", sections=["issues"])
    revs = [r for r in h["revisions"] if r["version_no"] > before]
    assert [r["action"] for r in revs] == ["generate", "generate"] and "규칙 초안" in revs[-1]["comment"]
    assert _section(h, "issues")["generated_by"] == "claude:fake-model"


def test_stale_citation_after_reupload(client):
    """출처를 붙인 뒤 같은 경로에 내용이 다른 파일을 다시 올리면 그 출처에 '원문 바뀜'(stale)이 붙는다(저장 내용은 그대로)."""
    pid = client.post("/api/projects", json={"name": "원문 바뀜 시험"}).json()["id"]

    def upload(text: str):
        r = client.post(f"/api/projects/{pid}/files", files=[("files", ("메모.md", text.encode("utf-8"))),
                                                               ("paths", (None, "개인메모/업무_메모.md"))])
        assert r.status_code == 200, r.text
        assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"

    upload("# 업무 메모\n- [ ] 대강당 대관 회신 확인 필요(10월 28일까지)\n- 꼭 챙길 것: 매월 말일 실적 입력\n")
    h = _generate(client, pid)
    cites = [c for s in h["content"]["sections"] for it in s["items"] for c in it["citations"]]
    assert cites and all(c.get("sha") and not c.get("stale") for c in cites if c["document_id"])
    upload("# 업무 메모\n- 대관은 시설관리과와 확정함\n")
    after = client.get(f"/api/projects/{pid}/handover").json()
    cites = [c for s in after["content"]["sections"] for it in s["items"] for c in it["citations"] if c["document_id"]]
    assert cites and all(c["stale"] == "changed" for c in cites)
    assert client.get(f"/api/projects/{pid}/handover/readiness").json()["warnings"]["stale"] >= 1
    assert client.delete(f"/api/projects/{pid}").json()["ok"]


def test_question_box_auto_answer_apply_and_qa(client, project):
    """전임자 질문함: 초안의 빈 곳(충돌·누락 등)과 노하우 질문이 생기고, 답을 반영하면 항목이 바뀐다(출처: 전임자 답변).
    후임자가 자료로 답을 못 얻은 질문도 넣을 수 있고, 반영하지 않은 답도 질의응답 근거가 된다."""
    if not client.get(f"/api/projects/{project}/handover").json().get("exists"):
        _generate(client, project)
    data = client.get(f"/api/projects/{project}/questions").json()
    kinds = {q["kind"] for q in data["questions"]}
    assert {"conflict", "fixed"} <= kinds and data["counts"]["open"] >= 2
    conflict = next(q for q in data["questions"] if q["kind"] == "conflict" and q["status"] == "open")
    assert client.post(f"/api/questions/{conflict['id']}/apply", json={"by": "김도윤"}).status_code == 400  # 답 없이 반영 못 함
    client.post(f"/api/questions/{conflict['id']}/answer", json={"answer": "공문의 날짜가 맞음", "by": "김도윤"})
    assert client.post(f"/api/questions/{conflict['id']}/apply", json={"by": "김도윤"}).json()["status"] == "applied"
    h = client.get(f"/api/projects/{project}/handover").json()
    it = next(i for i in _section(h, conflict["section_key"])["items"] if i["id"] == conflict["item_id"])
    assert "전임자 확인: 공문의 날짜가 맞음" in it["text"] and "conflict" not in it["flags"] and it["review"] == "confirmed"
    assert it["citations"][-1]["kind"] == "interview" and h["revisions"][0]["comment"].startswith("전임자 답변 반영")

    a = client.post(f"/api/projects/{project}/qa", json={"question": "직원 출장비 정산 규정은 어떻게 되나요?", "profile": "none"}).json()
    q = client.post(f"/api/qa/{a['id']}/ask-predecessor", json={"by": "이하늘"}).json()
    assert q["source"] == "successor" and q["kind"] == "qa" and q["status"] == "open"
    assert client.get(f"/api/projects/{project}").json()["questions_open"] >= 1
    client.post(f"/api/questions/{q['id']}/answer", json={"answer": "출장비는 여비 규정에 따라 출장 뒤 5일 안에 정산함", "by": "김도윤"})
    again = client.post(f"/api/projects/{project}/qa", json={"question": "출장비 정산은 어떻게 하나요?", "profile": "none"}).json()
    assert any(c["kind"] == "interview" for c in again["citations"])


def test_successor_home_and_acknowledge(client):
    """게시 → 후임자 홈(30일 안 마감·현안·관계자) → 섹션마다 확인 → 인수 확인. 서명란(인계자·인수자·입회자)이 문서에 들어간다."""
    pid = client.post("/api/projects", json={"name": "인수 확인 시험"}).json()["id"]
    due = dt.date.today() + dt.timedelta(days=3)
    memo = f"# 업무 메모\n- [ ] 대강당 대관 회신 확인({due.month}월 {due.day}일까지)\n- 꼭 챙길 것: 매월 말일 실적 입력\n- 시설관리과 박지훈 주무관 031-8000-2314\n"
    r = client.post(f"/api/projects/{pid}/files", files=[("files", ("m.md", memo.encode("utf-8"))), ("paths", (None, "메모/업무_메모.md"))])
    assert r.status_code == 200
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"
    info = {"task": "교육 운영", "predecessor": "김도윤", "successor": "이하늘", "witness": "서민재 팀장", "date": "2026-11-01"}
    h = _generate(client, pid, info=info)
    assert h["info"]["witness"] == "서민재 팀장"
    st = lambda **b: client.post(f"/api/projects/{pid}/handover/status", json=b)  # noqa: E731
    assert st(action="acknowledge", author="이하늘").status_code == 400  # 게시 전
    assert st(action="approve", author="김도윤", override="시험").status_code == 200
    assert st(action="publish", author="김도윤").status_code == 200
    home = client.get(f"/api/projects/{pid}/successor").json()
    assert home["published"] and home["start"] == "2026-11-01"
    assert any(x["date"] == due.isoformat() and x["display"] for x in home["soon"])  # 오늘부터 30일 안
    keys = [s["key"] for s in home["acks"]["sections"]]
    assert keys and not home["acks"]["done"]
    assert st(action="acknowledge", author="이하늘").status_code == 409  # 확인하지 않은 섹션이 남음
    for k in keys:
        client.post(f"/api/projects/{pid}/handover/acks", json={"section_key": k, "by": "이하늘"})
    done = st(action="acknowledge", author="이하늘").json()
    assert done["status"] == "acknowledged" and done["revisions"][0]["action"] == "acknowledge"
    md = client.get(f"/api/projects/{pid}/handover/export", params={"format": "md", "published": True}).text
    assert "| 입회자 | 서민재 팀장 |" in md and "| 인수자 | 이하늘 |" in md
    assert client.delete(f"/api/projects/{pid}").json()["ok"]


def test_successor_downloads(client, project):
    """후임자용 내려받기: 업무 달력(ICS, 75바이트 줄 접기) · 연락망(엑셀) · 완료 보고(기안문) · 결과물 묶음(ZIP)."""
    import openpyxl

    if not client.get(f"/api/projects/{project}/handover").json().get("exists"):
        _generate(client, project)
    ics = client.get(f"/api/projects/{project}/calendar.ics")
    assert ics.status_code == 200 and ics.text.startswith("BEGIN:VCALENDAR\r\n")
    assert all(len(line.encode("utf-8")) <= 75 for line in ics.text.split("\r\n"))
    content = client.get(f"/api/projects/{project}/handover").json()["content"]
    assert "BEGIN:VALARM" in calendar_ics(content, {}, "달력", today=dt.date(dt.date.today().year, 1, 1))  # 마감 알림
    wb = openpyxl.load_workbook(io.BytesIO(client.get(f"/api/projects/{project}/handover/contacts.xlsx").content))
    rows = list(wb.active.iter_rows(values_only=True))
    assert rows[0][:3] == ("소속", "직", "성명") and any("박지훈" in str(r) for r in rows[1:])
    md = client.get(f"/api/projects/{project}/handover/report", params={"format": "md"}).text
    assert md.startswith("# 업무 인수인계 결과 보고") and "붙임" in md and "끝." in md and "| 인계자 |" in md
    pkg = zipfile.ZipFile(io.BytesIO(client.get(f"/api/projects/{project}/handover/package").content))
    names = pkg.namelist()
    assert {"업무_달력.ics", "연락망.xlsx", "인수인계_결과_보고.hwpx"} <= set(names) and any(n.endswith(".hwpx") and "인계" in n for n in names)


def test_handover_hwpx_official_layout():
    """인수인계서 한글 서식: 제목 선 · 요약 · 목차 · 장 번호 상자(Ⅰ) · □ 항목 · ※ 출처 번호 · 확인 표시 · 서명란 · 출처 자료(DB 없이 데모 AI 초안으로)."""
    import gzip
    import json

    from app.extract import extract
    from app.handover import hwpx_doc
    from app.handover.draft import FLAG_LABELS
    from app.handover.export import INFO_ROWS, sign_rows
    from app.handover.store import readiness
    from app.settings import ROOT_DIR

    content = json.loads(gzip.decompress((ROOT_DIR / "demo" / "handover_ai.json.gz").read_bytes()))["content"]
    info = {"org": "가온시", "task": "교육 운영", "predecessor": "김도윤", "successor": "이하늘", "date": "2026. 11. 13."}
    data = hwpx_doc.build("사무 인계·인수서", info, content, "v1", flag_labels=FLAG_LABELS, info_rows=INFO_ROWS,
                          blocking=readiness(content)["blocking"], sign=sign_rows(info))
    text = "\n".join(s.text for s in extract(data, "인수인계서.hwpx").result.segments)
    for want in ("사무 인계·인수서", "원문과 대조할 곳", "목 차", "Ⅰ. ", "□ ", "※ ①", "[충돌]", "위와 같이 사무를 인계·인수합니다.", "인수자",
                 "출처 자료", "문단 4~6"):
        assert want in text, want
    assert text.count("□ ") >= 50 and "문단 4 ~ 문단 6" not in text  # 위치는 줄여 쓴다


def test_saving_after_publish_keeps_acknowledgement_possible(client):
    """게시 뒤 정보만 고쳐도 상태가 그대로이고, 내용을 고쳐도 후임자는 게시한 버전으로 인수 확인을 끝낼 수 있다."""
    pid = client.post("/api/projects", json={"name": "게시 뒤 저장"}).json()["id"]
    memo = "# 업무 메모\n- 꼭 챙길 것: 매월 말일 실적 입력\n- 시설관리과 박지훈 주무관 031-8000-2314\n"
    client.post(f"/api/projects/{pid}/files", files=[("files", ("m.md", memo.encode("utf-8"))), ("paths", (None, "m.md"))])
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"
    h = _generate(client, pid)
    st = lambda **b: client.post(f"/api/projects/{pid}/handover/status", json=b)  # noqa: E731
    assert st(action="approve", author="김도윤", override="시험").status_code == 200
    h = st(action="publish", author="김도윤").json()
    published = h["published_version"]

    def body(h, **extra):
        return {"sections": [{"key": s["key"], "review": s.get("review"), "note": s.get("note") or "",
                              "items": [{"id": it["id"], "text": it["text"], "flags": it["flags"], "review": it["review"], "citations": it["citations"]}
                                        for it in s["items"]]} for s in h["content"]["sections"]],
                "info": h["info"], "author": "이하늘", "base_version": h["version_no"], **extra}

    # 인계·인수 정보만 저장 → 게시 상태 그대로
    h = client.put(f"/api/projects/{pid}/handover", json=body(h, info={**h["info"], "successor": "이하늘"})).json()
    assert h["status"] == "published" and h["info"]["successor"] == "이하늘"
    # 내용을 고침 → 검토 중, 후임자 화면은 게시한 버전 그대로
    edited = body(h)
    edited["sections"][0]["items"][0]["text"] += " (고침)"
    h = client.put(f"/api/projects/{pid}/handover", json=edited).json()
    assert h["status"] == "in_review" and h["published_version"] == published
    home = client.get(f"/api/projects/{pid}/successor").json()
    assert home["published"] and not any("(고침)" in it["text"] for s in home["sections"] for it in s["items"])
    # 내려받기: 기본(후임자)은 게시한 버전, current=true 면 고친 지금 버전
    def pack_md(**params):
        zf = zipfile.ZipFile(io.BytesIO(client.get(f"/api/projects/{pid}/handover/package", params=params).content))
        return zf.read(next(n for n in zf.namelist() if n.endswith(".md") and "보고" not in n)).decode("utf-8")
    assert "(고침)" not in pack_md() and f"v{published} (게시)" in pack_md()
    assert "(고침)" in pack_md(current="true") and "(게시)" not in pack_md(current="true")
    report_now = client.get(f"/api/projects/{pid}/handover/report", params={"format": "md", "current": "true"}).text
    assert f"v{h['version_no']}" in report_now
    # 그래도 후임자는 인수 확인을 끝낼 수 있고, 완료 보고에 남는다
    for s in home["acks"]["sections"]:
        client.post(f"/api/projects/{pid}/handover/acks", json={"section_key": s["key"], "by": "이하늘"})
    assert st(action="acknowledge", author="이하늘").status_code == 200
    acks = client.get(f"/api/projects/{pid}/handover/acks").json()
    assert acks["acknowledged"] and acks["acknowledged_by"] == "이하늘"
    after = client.get(f"/api/projects/{pid}/handover").json()
    assert after["status"] == "in_review"  # 전임자가 고치던 상태를 덮어쓰지 않는다
    again = client.put(f"/api/projects/{pid}/handover", json=edited | {"base_version": h["version_no"], "comment": "이어서"})
    assert again.status_code == 200  # 인수 확인 때문에 전임자의 저장이 막히지 않는다
    report = client.get(f"/api/projects/{pid}/handover/report", params={"format": "md"}).text
    assert "| 인수 확인 | 이하늘 ·" in report
    assert client.delete(f"/api/projects/{pid}").json()["ok"]


def test_upcoming_and_overdue_dates():
    """지난 한 번뿐인 일은 내년으로 넘기지 않고, 반년 넘게 지난 날은 내년 일로 본다."""
    from app.handover.dates import overdue_date, upcoming

    today = dt.date(2026, 11, 5)
    assert upcoming(11, 2, "once", None, today) is None
    assert upcoming(10, 2, "once", None, today) is None
    assert upcoming(11, 16, "once", None, today) == dt.date(2026, 11, 16)
    assert upcoming(11, None, "once", None, today) == dt.date(2026, 11, 1)  # 11월 중 — 이번 달이라 남김
    assert upcoming(1, 15, "once", None, today) == dt.date(2027, 1, 15)  # 곧 올 날은 해를 넘겨 본다
    assert upcoming(3, 15, "once", None, today) is None  # 먼 날은 올해의 지난 일
    assert upcoming(12, 20, "once", None, dt.date(2027, 1, 5)) is None  # 1월에 읽는 12월은 지난해
    assert overdue_date(12, 20, "once", None, dt.date(2027, 1, 5)) == dt.date(2026, 12, 20)
    assert upcoming(3, 10, "yearly", 2025, today) == dt.date(2027, 3, 10)  # 연도가 적힌 반복 일정도 다음 차례로
    assert upcoming(3, 1, "yearly", None, today) == dt.date(2027, 3, 1)
    assert upcoming(10, 2, "once", 2026, today) is None
    assert overdue_date(11, 2, "once", None, today) == dt.date(2026, 11, 2)
    assert overdue_date(11, 16, "once", None, today) is None
    assert overdue_date(11, 2, "yearly", None, today) is None
    assert overdue_date(1, 5, "once", None, today) is None  # 60일보다 오래됨


def test_calendar_file_skips_past_and_finished():
    today = dt.date(2026, 11, 5)
    item = lambda t, **d: {"id": t, "text": t, "flags": [], "citations": [], "data": d}  # noqa: E731
    content = {"sections": [{"key": "schedule", "items": [
        item("지난 마감", month=11, day=2, deadline=True), item("(완료) 끝난 일", month=12, day=1),
        item("앞으로 할 일", month=11, day=20), item("이번 달 중 할 일", month=11),
    ]}]}
    text = calendar_ics(content, {}, "달력", today=today)
    assert "지난 마감" not in text and "끝난 일" not in text
    assert "DTSTART;VALUE=DATE:20261120" in text and "DTSTART;VALUE=DATE:20261101" in text and "2027" not in text


def test_short_title_has_no_leftovers():
    from app.api.handover import short_title

    assert short_title("교재 인쇄는 11월 20일까지 납품 예정, 수량 130부") == "교재 인쇄는 납품 예정, 수량 130부"
    assert short_title("하반기 교육 운영(11. 1. ~ 11. 30.) · 가온에듀") == "하반기 교육 운영 · 가온에듀"
    assert not any(ord(c) < 32 for c in short_title("예산안, 11. 20. 까지 제출"))
