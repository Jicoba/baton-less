"""인수인계서: 규칙 초안(출처·충돌·누락 표시) → 검토 저장 → 승인·게시 → 판 비교·복원 → 내보내기 → 달력 · 질의응답 · 업무매뉴얼.

AI 경로는 app.llm.generate 를 가짜로 바꿔 근거 번호 → 출처, 숫자 대조('검증 필요')를 확인한다(외부 API 를 부르지 않는다).
"""
import io
import zipfile

import pytest

from app import llm
from app.handover.dates import find_dates
from app.handover.facts import issue_signal
from app.handover.verify import unsupported_facts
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


def test_rules_draft_with_sources(client, project):
    h = _generate(client, project, info={"task": "디지털 교육 운영", "predecessor": "김도윤"})
    assert h["exists"] and h["status"] == "draft" and h["version_no"] == 1
    keys = [s["key"] for s in h["content"]["sections"]]
    assert keys[:3] == ["overview", "tasks", "issues"] and "contacts" in keys and "schedule" in keys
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
    ok = client.post(f"/api/projects/{project}/handover/status", json={"action": "approve", "author": "김도윤"}).json()
    assert ok["status"] == "approved" and ok["approved_by"] == "김도윤"
    pub = client.post(f"/api/projects/{project}/handover/status", json={"action": "publish", "author": "김도윤"}).json()
    assert pub["status"] == "published" and pub["published_version"] == pub["version_no"]

    back = client.post(f"/api/projects/{project}/handover/restore", json={"version_no": h["version_no"], "author": "김도윤"}).json()
    assert back["status"] == "in_review" and back["published_version"] == pub["published_version"]
    assert [r["action"] for r in back["revisions"]][:3] == ["restore", "publish", "approve"]

    hwpx = client.get(f"/api/projects/{project}/handover/export", params={"format": "hwpx", "published": True})
    assert hwpx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(hwpx.content)) as zf:
        xml = "".join(zf.read(n).decode("utf-8", "ignore") for n in zf.namelist() if n.endswith(".xml"))
    assert "사무 인계·인수서" in xml and "전임자 확인: 11월 첫 주까지" in xml and "출처" in xml  # 게시판 내용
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
