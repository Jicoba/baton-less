"""버전 비교 · 업무매뉴얼 버전: 다른 모델이 쓴 문장 짝짓기, 모델 표시, 버전 저장, 파일 내보내기, 옮기기 파일 왕복."""
import io
import zipfile

from app import package
from app.db import SessionLocal
from app.handover import versions
from app.models import ManualVersion, Project
from tests.test_handover import _generate, wait_job


def _item(text, **kw):
    return {"id": kw.pop("id", ""), "text": text, "citations": kw.pop("citations", []), **kw}


def _cite(doc, chunk):
    return {"document_id": doc, "chunk_id": chunk, "seg": chunk, "label": f"{chunk}쪽", "rel_path": f"폴더/문서{doc}.pdf"}


def _content(items, by="rules", key="tasks", title="담당 업무"):
    return {"sections": [{"key": key, "title": title, "generated_by": by, "items": items}]}


def test_same_meaning_by_another_model_pairs_up():
    """글자가 많이 달라도 같은 근거 문장이면 짝을 짓고, 관계없는 문장은 한쪽에만 있다고 본다."""
    a = _content([_item("강사 위촉 계약은 매년 2월까지 체결해야 함", citations=[_cite(1, 7)]),
                  _item("연수원 대강당 대관 신청은 연수 3주 전에 합니다", citations=[_cite(2, 3)])])
    b = _content([_item("매년 2월까지 강사 위촉 계약을 체결합니다", citations=[_cite(1, 7)]),
                  _item("예산 집행 결과는 분기마다 보고합니다", citations=[_cite(3, 1)])], by="claude:claude-opus-5-5")
    r = versions.compare(a, b)
    assert r["summary"] == {"same": 0, "changed": 1, "only_a": 1, "only_b": 1, "sources_changed": 0}
    rows = {x["type"]: x for x in r["sections"][0]["rows"]}
    assert rows["changed"]["a"]["text"].startswith("강사") and rows["changed"]["b"]["text"].startswith("매년")
    assert rows["changed"]["same_sources"] is True
    assert rows["only_a"]["a"]["text"].startswith("연수원") and rows["only_b"]["b"]["text"].startswith("예산")


def test_identical_text_is_same_and_source_change_is_reported():
    a = _content([_item("연수 일정은 3월에 공지합니다", citations=[_cite(1, 1)])])
    b = _content([_item("연수  일정은 3월에 공지합니다", citations=[_cite(1, 2)])])
    r = versions.compare(a, b)
    assert r["summary"]["same"] == 1 and r["summary"]["sources_changed"] == 1


def test_small_edit_shows_word_marks_and_rewrite_does_not():
    """조금 고친 문장은 낱말 표시, 거의 새로 쓴 문장은 표시 없이 나란히(글자 표시가 오히려 읽기 어렵다)."""
    small = versions.compare(_content([_item("연수 신청은 3월 15일까지 받습니다", id="x")]), _content([_item("연수 신청은 3월 20일까지 받습니다", id="x")]))
    ops = small["sections"][0]["rows"][0]["ops"]
    assert ["delete", "15"] in ops and ["insert", "20"] in ops
    far = versions.compare(_content([_item("가나다라마바사아자차", id="y")]), _content([_item("전혀 다른 내용으로 고쳤습니다", id="y")]))
    assert far["sections"][0]["rows"][0]["type"] == "changed" and far["sections"][0]["rows"][0]["ops"] is None


def test_row_order_follows_both_versions():
    a = _content([_item("첫째 항목은 공문 접수입니다"), _item("둘째 항목은 왼쪽에만 있는 내용으로 길게 적습니다"), _item("셋째 항목은 결과 보고입니다")])
    b = _content([_item("첫째 항목은 공문 접수입니다"), _item("셋째 항목은 결과 보고입니다")])
    rows = versions.compare(a, b)["sections"][0]["rows"]
    assert [r["type"] for r in rows] == ["same", "only_a", "same"]


def test_section_in_one_version_only_is_kept():
    a = {"sections": [{"key": "old", "title": "옛 섹션", "generated_by": "rules", "items": [_item("옛 내용")]}]}
    b = {"sections": [{"key": "new", "title": "새 섹션", "generated_by": "rules", "items": [_item("새 내용")]}]}
    secs = {s["key"]: s for s in versions.compare(a, b)["sections"]}
    assert secs["old"]["in_a"] and not secs["old"]["in_b"] and secs["new"]["in_b"] and not secs["new"]["in_a"]


def test_models_of_names_each_model_and_prefers_ai():
    content = {"sections": [{"key": "a", "generated_by": "rules", "items": [_item("1"), _item("2"), _item("3")]},
                            {"key": "b", "generated_by": "claude:claude-opus-5-5", "items": [_item("4")]}]}
    models = versions.models_of(content)
    assert [m["ref"] for m in models] == ["rules", "claude:claude-opus-5-5"]
    assert models[0]["label"] == "규칙" and "claude-opus-5-5" in models[1]["label"] and "외부 API" in models[1]["label"]
    assert versions.main_model(models)["ref"] == "claude:claude-opus-5-5"
    assert versions.main_model(versions.models_of(_content([_item("1")])))["ref"] == "rules"


def test_handover_versions_api_compare(client, project):
    if not client.get(f"/api/projects/{project}/handover").json().get("exists"):
        _generate(client, project)
    _generate(client, project)
    data = client.get(f"/api/projects/{project}/handover/versions").json()
    assert len(data["versions"]) >= 2 and data["current"] == data["versions"][0]["version_no"]
    top = data["versions"][0]
    assert top["main_model"]["label"] == "규칙" and top["stats"]["items"] and top["chars"]
    b, a = top["version_no"], data["versions"][1]["version_no"]
    r = client.get(f"/api/projects/{project}/handover/compare", params={"a": a, "b": b}).json()
    assert r["a"]["version_no"] == a and r["b"]["version_no"] == b and r["sections"]
    assert r["summary"]["same"] > 0 and r["summary"]["only_a"] == 0  # 규칙 초안을 다시 만들면 항목이 같다
    assert client.get(f"/api/projects/{project}/handover/compare", params={"a": 99999, "b": b}).status_code == 404
    h = client.get(f"/api/projects/{project}/handover").json()
    assert h["revisions"][0]["models"][0]["label"] == "규칙"


def _make_manual(client, project, level="new"):
    job = client.post(f"/api/projects/{project}/manual", json={"level": level, "profile": "none"}).json()["job"]
    done = wait_job(client, job["id"])
    assert done["status"] == "done"
    return done["result"]["manual"]


def test_manual_is_saved_as_versions_and_exported(client, project):
    if not client.get(f"/api/projects/{project}/handover").json().get("exists"):
        _generate(client, project)
    before = client.get(f"/api/projects/{project}/manual").json()["versions"]
    m1 = _make_manual(client, project, "new")
    m2 = _make_manual(client, project, "expert")
    assert m2["version_no"] == m1["version_no"] + 1 and m1["first_week"][0]["title"] and m1["first_week"][0]["text"]
    data = client.get(f"/api/projects/{project}/manual").json()
    assert data["latest"]["version_no"] == m2["version_no"] and len(data["versions"]) == len(before) + 2
    assert data["versions"][0]["main_model"]["label"] == "규칙" and data["versions"][0]["level"] == "expert"
    old = client.get(f"/api/projects/{project}/manual/versions/{m1['version_no']}").json()
    assert old["level"] == "new" and old["first_week"] == m1["first_week"]
    assert client.get(f"/api/projects/{project}/manual/versions/99999").status_code == 404

    r = client.get(f"/api/projects/{project}/manual/compare", params={"a": m1["version_no"], "b": m2["version_no"]}).json()
    assert r["sections"][0]["key"] == "first_week" and r["summary"]["only_a"] > 0  # 신규는 '업무 개요 읽기' 가 더 있다

    md = client.get(f"/api/projects/{project}/manual/export", params={"format": "md", "version": m1["version_no"]})
    assert md.status_code == 200 and "## 첫 주에 할 일" in md.text and "출처:" in md.text and f"v{m1['version_no']}" in md.text
    assert ".md" in md.headers["content-disposition"] or "md" in md.headers["content-disposition"]
    hwpx = client.get(f"/api/projects/{project}/manual/export")
    assert hwpx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(hwpx.content)) as zf:
        xml = zf.read("Contents/section0.xml").decode("utf-8")
    assert "첫 주에 할 일" in xml and "달마다 할 일" in xml and "꼭 챙길 점" in xml and m2["first_week"][0]["title"] in xml

    pack = client.get(f"/api/projects/{project}/handover/package")
    with zipfile.ZipFile(io.BytesIO(pack.content)) as zf:
        assert "후임자_업무매뉴얼.hwpx" in zf.namelist()


def test_manual_versions_travel_with_package(client, project):
    if not client.get(f"/api/projects/{project}/handover").json().get("exists"):
        _generate(client, project)
    made = _make_manual(client, project)
    db = SessionLocal()
    try:
        buf = io.BytesIO()
        package.export_package(db, db.get(Project, project), buf)
        buf.seek(0)
        new, _ = package.import_package(db, buf)
        try:
            rows = db.query(ManualVersion).filter_by(project_id=new.id).order_by(ManualVersion.version_no).all()
            assert rows and rows[-1].version_no == made["version_no"]
            refs = [r for s in rows[-1].content["first_week"] for r in s["refs"]]
            assert any(r.get("document_id") for r in refs)
            old = {r.get("document_id") for s in made["first_week"] for r in s["refs"]} - {None}
            assert not old & ({r.get("document_id") for r in refs} - {None})  # 가져온 프로젝트의 문서 번호로 바뀐다
        finally:
            db.delete(new)
            db.commit()
    finally:
        db.close()


def test_ai_classify_targets_only_uncertain_documents(client, project, monkeypatch):
    """확신도를 재기 전에 올린 문서(kind_conf 없음)까지 '애매함'으로 치면 전부 AI 로 보내 사용료가 몇 배가 된다."""
    from app.handover import summarize
    from app.models import Document

    db = SessionLocal()
    try:
        docs = db.query(Document).filter_by(project_id=project, status="done").order_by(Document.id).limit(3).all()
        assert len(docs) == 3
        saved = {d.id: dict(d.meta or {}) for d in docs}
        old = {d.id: dict(d.meta or {}) for d in db.query(Document).filter_by(project_id=project, status="done")}
        everyone = db.query(Document).filter_by(project_id=project, status="done").all()
        for d in everyone:  # 나머지는 규칙이 확실하게 분류한 문서
            d.meta = {**(d.meta or {}), "kind": "official", "kind_by": "rule", "kind_conf": 0.9}
        no_conf, low, unknown = docs
        no_conf.meta = {k: v for k, v in {**no_conf.meta}.items() if k != "kind_conf"}
        low.meta = {**low.meta, "kind_conf": 0.3}
        unknown.meta = {**unknown.meta, "kind": "unknown", "kind_conf": 0.0}
        db.commit()
        asked = []

        class Reply:
            data = {"kind": "memo", "reason": "합성"}
            model = "가짜"

        def fake(prompt, **kw):
            asked.append(prompt)
            return Reply()

        monkeypatch.setattr(summarize.llm, "generate", fake)
        monkeypatch.setattr(summarize.llm, "task_key", lambda t: "claude")
        r = summarize.classify_with_ai(db, project)
        assert r["targets"] == 2 and len(asked) == 2  # 확신도가 낮은 문서 · 미분류만
        assert not any(no_conf.rel_path in p for p in asked)
    finally:
        db.rollback()
        for d in db.query(Document).filter_by(project_id=project):
            if d.id in old:
                d.meta = old[d.id]
        db.commit()
        db.close()


def test_prompt_format_follows_the_requested_form():
    """일정 섹션처럼 자동 추출 참고가 있어도 JSON 을 요청하면 JSON 으로 답하라고 적는다(모순된 지시는 작은 모델의 형식을 깨뜨린다)."""
    from types import SimpleNamespace

    from app.handover.draft import build_prompt

    ctx, sec = SimpleNamespace(info={}), SimpleNamespace(title="시기별 할 일", guide="")
    hints = [{"data": {"display": "3월"}, "text": "공고"}]
    assert "JSON" in build_prompt(ctx, sec, [], hints) and "'- 문장 [E1]'" not in build_prompt(ctx, sec, [], hints)
    assert "'- 문장 [E1]'" in build_prompt(ctx, sec, [], hints, lines=True)
