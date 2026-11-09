"""백그라운드 작업: 질의응답을 작업으로 돌리기 · 함께 돌아도 되는 작업은 프로젝트를 잠그지 않음 · 작업 현황 목록."""
import time

from app import jobs
from app.api.handover import QA_QUEUE
from app.db import SessionLocal
from app.jobs import PARALLEL, active_job, start_job
from app.models import Job, Project
from tests.conftest import wait_job


def test_background_qa_is_a_job_and_lands_in_history(client, project):
    r = client.post(f"/api/projects/{project}/qa", json={"question": "대강당 대관은 언제까지 확정해야 하나요?", "profile": "none",
                                                          "background": True})
    assert r.status_code == 200, r.text
    job = r.json()["job"]
    assert job["kind"] == "qa" and job["meta"]["question"].startswith("대강당") and job["project_id"] == project
    done = wait_job(client, job["id"])
    assert done["status"] == "done", done
    a = done["result"]["answer"]
    assert a["mode"] == "rules" and a["citations"] and a["id"]
    assert isinstance(a["created_at"], str)  # 작업 결과는 JSON 으로 저장된다
    hist = client.get(f"/api/projects/{project}/qa").json()
    assert hist[0]["id"] == a["id"]  # 화면을 떠나도 질문 기록에 남는다


def test_jobs_list_shows_running_and_recent_without_results(client, project):
    job = client.post(f"/api/projects/{project}/qa", json={"question": "강사료 단가는 얼마인가요?", "profile": "none",
                                                            "background": True}).json()["job"]
    wait_job(client, job["id"])
    out = client.get("/api/jobs").json()
    assert "prepare" in out
    row = next(j for j in out["jobs"] if j["id"] == job["id"])
    assert row["project_name"] == "시험 프로젝트" and row["status"] == "done" and "result" not in row
    mine = client.get("/api/jobs", params={"project_id": project}).json()["jobs"]
    assert mine and all(j["project_id"] == project for j in mine)
    assert client.get("/api/jobs", params={"project_id": 999999}).status_code == 404


def test_parallel_jobs_do_not_lock_the_project(client, project):
    """질의응답 작업이 도는 중에도 프로젝트 작업(초안 등)을 시작할 수 있고, '처리 중' 으로 보이지 않는다."""
    assert "qa" in PARALLEL
    db = SessionLocal()
    try:
        fake = Job(project_id=project, kind="qa", status="running", message="시험", meta={"question": "시험"})
        db.add(fake)
        db.commit()
        assert active_job(db, project) is None
        assert client.get(f"/api/projects/{project}").json()["job"] is None
        ran = start_job(db, project, "test", lambda s, prog: {"message": "끝"}, "시험 작업")
        assert wait_job(client, ran.id)["status"] == "done"
    finally:
        fake.status = "failed"
        db.commit()
        db.close()


def test_background_questions_are_capped_per_project(client, project):
    """질문은 프로젝트 잠금 없이 줄 서므로 한 프로젝트에서 답하는 중인 질문 수에 한도를 둔다."""
    db = SessionLocal()
    fakes = [Job(project_id=project, kind="qa", status="queued", message="시험") for _ in range(QA_QUEUE)]
    try:
        db.add_all(fakes)
        db.commit()
        r = client.post(f"/api/projects/{project}/qa", json={"question": "강사료 단가는?", "profile": "none", "background": True})
        assert r.status_code == 429 and "답하는 중인 질문" in r.json()["detail"]
    finally:
        for f in fakes:
            f.status = "failed"
        db.commit()
        db.close()


def test_job_runner_survives_project_deleted_mid_job(client):
    """질문에 답하는 사이 프로젝트를 지워도(작업 기록이 함께 지워짐) 실행기가 멈추지 않고 작업 수를 되돌린다."""
    pid = client.post("/api/projects", json={"name": "지울 프로젝트"}).json()["id"]
    before = jobs._unfinished[0]

    def fn(s, prog):
        s.delete(s.get(Project, pid))
        s.commit()
        prog(0.5, "지운 뒤")
        return {"message": "끝"}

    db = SessionLocal()
    try:
        job_id = start_job(db, pid, "qa", fn, "시험").id
    finally:
        db.close()
    end = time.time() + 15
    while jobs._unfinished[0] > before and time.time() < end:
        time.sleep(0.1)
    assert jobs._unfinished[0] == before
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
