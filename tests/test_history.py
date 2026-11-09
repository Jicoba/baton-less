"""기록 관리: 질의응답 기록(이전 기록 더 보기 · 하나 지우기 · 오래된 것 · 모두) · 작업 현황(목록에서 지우기 · 오래된 기록 정리)
· 검색 순위 다시 매기기(재정렬 모델이 없으면 원래 순위)."""
import datetime as dt

from app import jobs, rerank
from app.db import SessionLocal
from app.models import HandoverQuestion, Job, QALog

NOW = dt.datetime.now(dt.timezone.utc)


def test_qa_history_paging_delete_and_clear(client):
    pid = client.post("/api/projects", json={"name": "기록 정리 시험"}).json()["id"]
    db = SessionLocal()
    try:
        rows = [QALog(project_id=pid, question=f"질문 {i}", answer="답", created_at=NOW - dt.timedelta(days=40 if i < 2 else 0))
                for i in range(5)]
        db.add_all(rows)
        db.commit()
        ids = [r.id for r in rows]
        link = HandoverQuestion(project_id=pid, source="successor", key=f"qa:{ids[0]}", question="질문 0", qa_log_id=ids[0])
        db.add(link)
        db.commit()
        link_id = link.id
    finally:
        db.close()

    first = client.get(f"/api/projects/{pid}/qa", params={"limit": 2}).json()
    assert [a["id"] for a in first] == [ids[4], ids[3]]
    rest = client.get(f"/api/projects/{pid}/qa", params={"before": ids[3], "limit": 10}).json()
    assert [a["id"] for a in rest] == [ids[2], ids[1], ids[0]]
    assert client.get(f"/api/projects/{pid}/qa/stats").json() == {"total": 5, "older": 2, "older_days": 30}

    assert client.delete(f"/api/projects/{pid}/qa", params={"older_than_days": 0}).status_code == 400
    assert client.delete(f"/api/projects/{pid}/qa", params={"older_than_days": 30}).json() == {"deleted": 2}
    db = SessionLocal()
    try:  # 전임자 질문함에 넣은 질문은 남고 기록과의 연결만 끊긴다
        q = db.get(HandoverQuestion, link_id)
        assert q is not None and q.qa_log_id is None and q.question == "질문 0"
    finally:
        db.close()

    assert client.delete(f"/api/qa/{ids[4]}").json() == {"deleted": 1}
    assert client.delete(f"/api/qa/{ids[4]}").status_code == 404
    assert client.delete(f"/api/projects/{pid}/qa").json() == {"deleted": 2}
    assert client.get(f"/api/projects/{pid}/qa").json() == []


def test_finished_jobs_can_be_hidden_and_old_ones_pruned(client, project):
    db = SessionLocal()
    try:
        recent = Job(project_id=project, kind="qa", status="done", message="끝", finished_at=NOW)
        old = Job(project_id=project, kind="qa", status="done", message="끝", finished_at=NOW - dt.timedelta(days=jobs.KEEP_DAYS + 1))
        running = Job(project_id=project, kind="qa", status="running", message="도는 중")
        db.add_all([recent, old, running])
        db.commit()
        rid, oid, run_id = recent.id, old.id, running.id
    finally:
        db.close()
    try:
        shown = {j["id"] for j in client.get("/api/jobs").json()["jobs"]}
        assert rid in shown and run_id in shown
        # 진행 중인 작업은 숨기지 않는다 · 숨긴 작업도 결과 주소로는 열린다
        assert client.post("/api/jobs/hide", json={"ids": [rid, run_id]}).json() == {"hidden": 1}
        shown = {j["id"] for j in client.get("/api/jobs").json()["jobs"]}
        assert rid not in shown and run_id in shown
        assert client.get(f"/api/jobs/{rid}").status_code == 200
        assert client.post("/api/jobs/hide", json={"ids": []}).status_code == 422

        db = SessionLocal()
        try:
            assert jobs.prune(db) >= 1
            assert db.get(Job, oid) is None and db.get(Job, rid) is not None
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.get(Job, run_id).status = "failed"
            db.commit()
        finally:
            db.close()


def test_rerank_keeps_order_without_model():
    """시험은 재정렬을 끈다(conftest RERANK=off) — 그때는 원래 순위 그대로, 이유를 남긴다."""
    assert not rerank.get_reranker().allowed()
    hits = ["가", "나", "다"]
    out, info = rerank.rerank("질문", hits, text=str)
    assert out == hits and info["used"] is False


def test_rerank_orders_by_model_score(monkeypatch, client, project, docs):
    rr = rerank.get_reranker()
    monkeypatch.setattr(rr, "ready", lambda: True)
    # 가짜 모델: '대관' 이 든 후보를 위로
    monkeypatch.setattr(rr, "scores", lambda q, ps, batch=8: [1.0 if "대관" in p else 0.0 for p in ps])
    out, info = rerank.rerank("질문", ["강사료", "대관 기한", "교재"], text=str)
    assert out[0] == "대관 기한" and out[1:] == ["강사료", "교재"] and info["used"]

    # 질의응답: 한 가지를 묻는 질문은 다시 매기고, 업무 전체를 묻는 질문은 매기지 않는다(근거가 한쪽으로 쏠리지 않게)
    a = client.post(f"/api/projects/{project}/qa", json={"question": "대강당 대관은 언제까지 확정해야 하나요?", "profile": "none"}).json()
    assert a["trace"]["rerank"] is True
    broad = client.post(f"/api/projects/{project}/qa", json={"question": "앞으로 해야 할 일 정리해줘", "profile": "none"}).json()
    assert broad["trace"]["rerank"] is False

    r = client.get(f"/api/projects/{project}/search", params={"q": "대관 기한"}).json()
    assert r["reranked"] is True and "대관" in r["hits"][0]["text"]
    assert client.get(f"/api/projects/{project}/search", params={"q": "대관 기한", "mode": "keyword"}).json()["reranked"] is False

    db = SessionLocal()
    try:
        for row in db.query(QALog).filter(QALog.project_id == project, QALog.question.in_(
                ["대강당 대관은 언제까지 확정해야 하나요?", "앞으로 해야 할 일 정리해줘"])).order_by(QALog.id.desc()).limit(2):
            db.delete(row)  # 다른 시험이 보는 '마지막 질문' 을 흐트러뜨리지 않게
        db.commit()
    finally:
        db.close()
