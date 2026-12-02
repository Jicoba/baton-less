"""테스트 환경: 임시 data 폴더(내장 DB)·임베딩 끔·LLM 끔·데모 끔. 설정을 읽기 전에 환경변수를 정한다.

client·project 픽스처는 여러 시험 파일이 함께 쓴다(모의데이터를 한 번만 올려 처리).
"""
import os
import tempfile
import time
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="baton_test_")
os.environ["DATA_DIR"] = _TMP
os.environ["EMBED_ACTIVE"] = os.environ.get("TEST_EMBED_ACTIVE", "none")
os.environ["LOAD_DEMO"] = "false"
os.environ["APP_ACCESS_CODE"] = ""
os.environ["APP_ADMIN_CODE"] = "admin"
os.environ["OFFLINE"] = "false"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
os.environ["MODELS_DIR"] = os.environ.get("TEST_MODELS_DIR", "")  # 받아 둔 모델로 시험하려면 data/models
os.environ["LLM_ACTIVE"] = "none"
os.environ["OCR_ENGINE"] = os.environ.get("TEST_OCR_ENGINE", "off")  # 켜면 모델을 받으러 감
os.environ["RERANK"] = os.environ.get("TEST_RERANK", "off")  # 켜면 검색 순위 모델을 받으러 감(받아 둔 모델: TEST_MODELS_DIR)
os.environ["LLM_CALLS_PER_HOUR"] = "0"
os.environ["DEV_DOCS_DIR"] = ""

MOCK = Path(__file__).resolve().parents[1] / "demo" / "mock_data"


@pytest.fixture
def server_ready(monkeypatch):
    """LLM 서버(mypc)를 '쓸 수 있는 AI'로 판정되게 한다(서버 응답 확인을 가짜로). 호출은 각 시험이 llm.generate 를 바꿔 가짜로 한다."""
    from app.llm.openai_compat import OpenAILLM, _ping_cache

    monkeypatch.setattr(OpenAILLM, "ping", lambda self, force=False: (True, "응답함(시험)"))
    _ping_cache.clear()
    yield "mypc"
    _ping_cache.clear()


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        assert c.post("/api/session/admin", json={"code": "admin"}).status_code == 200  # 관리자 화면 시험용
        yield c


def wait_job(client, job_id, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.3)
    raise AssertionError("작업이 끝나지 않았습니다")


@pytest.fixture(scope="session")
def project(client):
    """모의데이터 폴더 전체를 올려 처리한 프로젝트 id."""
    pid = client.post("/api/projects", json={"name": "시험 프로젝트"}).json()["id"]
    files = [p for p in sorted(MOCK.rglob("*")) if p.is_file()]
    multipart = [("files", (p.name, p.read_bytes())) for p in files]
    paths = [("paths", (None, p.relative_to(MOCK).as_posix())) for p in files]
    r = client.post(f"/api/projects/{pid}/files", files=multipart + paths)
    assert r.status_code == 200, r.text
    summary = r.json()
    assert summary["added"] == len(files) and summary["skipped"] == 3  # PNG·임시파일·outputs 폴더
    job = client.post(f"/api/projects/{pid}/process").json()["job"]
    final = wait_job(client, job["id"])
    assert final["status"] == "done", final
    return pid


@pytest.fixture(scope="session")
def docs(client, project):
    """파일 이름 → 문서 정보."""
    return {d["filename"]: d for d in client.get(f"/api/projects/{project}/documents").json()}
