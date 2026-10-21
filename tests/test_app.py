"""전체 흐름(내장 PostgreSQL + API): 폴더 업로드 → 처리 → 검색 → 개인정보 검토 → 비식별본 내려받기 → 자가 점검."""
import io
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

MOCK = Path(__file__).resolve().parents[1] / "demo" / "mock_data"


@pytest.fixture(scope="module")
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def _wait(client, job_id, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.3)
    raise AssertionError("작업이 끝나지 않았습니다")


@pytest.fixture(scope="module")
def project(client):
    pid = client.post("/api/projects", json={"name": "시험 프로젝트"}).json()["id"]
    files = [p for p in sorted(MOCK.rglob("*")) if p.is_file()]
    multipart = [("files", (p.name, p.read_bytes())) for p in files]
    paths = [("paths", (None, p.relative_to(MOCK).as_posix())) for p in files]
    r = client.post(f"/api/projects/{pid}/files", files=multipart + paths)
    assert r.status_code == 200, r.text
    summary = r.json()
    assert summary["added"] == len(files) and summary["skipped"] == 3  # PNG·임시파일·outputs 폴더
    job = client.post(f"/api/projects/{pid}/process").json()["job"]
    final = _wait(client, job["id"])
    assert final["status"] == "done", final
    return pid


def test_documents_processed(client, project):
    docs = client.get(f"/api/projects/{project}/documents").json()
    by_status = {}
    for d in docs:
        by_status.setdefault(d["status"], []).append(d["filename"])
    assert len(by_status["done"]) == 15 and not by_status.get("failed")
    assert {"교육_포스터_시안.png", "~$교육_결과보고.docx", "이전_생성본.txt"} == set(by_status["skipped"])
    hwp = next(d for d in docs if d["ext"] == "hwp")
    detail = client.get(f"/api/documents/{hwp['id']}").json()
    assert any(s["label"] == "표 2 3행" and s["pii"] for s in detail["segments"])
    original = client.get(f"/api/documents/{hwp['id']}/original")
    assert original.content == (MOCK / hwp["rel_path"]).read_bytes()  # 원본 그대로 보관


def test_keyword_search_with_location_and_mask(client, project):
    res = client.get(f"/api/projects/{project}/search", params={"q": "대강당 대관", "mode": "keyword"}).json()
    assert res["hits"], res
    top = res["hits"][0]
    assert "대관" in top["rel_path"] or "대관" in top["text"]
    assert top["label"]
    masked = client.get(f"/api/projects/{project}/search", params={"q": "비상연락망 휴대전화", "mode": "keyword"}).json()
    text = " ".join(h["text"] for h in masked["hits"])
    assert "010-0398-2264" not in text and "010-****-2264" in text
    raw = client.get(f"/api/projects/{project}/search", params={"q": "비상연락망 휴대전화", "mode": "keyword", "mask": False}).json()
    assert "010-0398-2264" in " ".join(h["text"] for h in raw["hits"])


def test_vector_mode_without_embeddings_falls_back(client, project):
    res = client.get(f"/api/projects/{project}/search", params={"q": "교육장 빌리기", "mode": "vector"}).json()
    assert res["notice"]  # 임베딩을 끈 시험 환경: 키워드로 대신하고 알린다


def test_pii_review_and_export(client, project):
    summary = client.get(f"/api/projects/{project}/pii").json()
    types = {t["type"]: t["count"] for t in summary["types"]}
    assert types["RRN"] >= 1 and types["MOBILE"] >= 4 and types["PERSON"] >= 10
    # 이름 재탐지: '대체 근무자: 김도윤'처럼 문맥 없는 자리도 찾는다
    kim = next(v for v in summary["values"] if v["value"] == "김도윤")
    assert "name_pass" in kim["methods"]
    # 오탐 제외 → 프로젝트 전체에서 빠진다
    after = client.post(f"/api/projects/{project}/pii/rules", json={"action": "exclude", "finding_id": kim["sample_id"]}).json()
    assert not [v for v in after["values"] if v["value"] == "김도윤"]
    rule_id = after["rules"][0]["id"]
    restored = client.delete(f"/api/projects/{project}/pii/rules/{rule_id}").json()
    assert [v for v in restored["values"] if v["value"] == "김도윤"]
    # 직접 지정
    inc = client.post(f"/api/projects/{project}/pii/rules", json={"action": "include", "pii_type": "PERSON", "value": "가온에듀"}).json()
    assert any(v["value"] == "가온에듀" and "manual" in v["methods"] for v in inc["values"])

    z = client.get(f"/api/projects/{project}/pii/export")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        names = zf.namelist()
        assert "비식별_처리보고서.csv" in names and "가명_대응표.csv" in names
        xlsx = next(n for n in names if n.endswith("강사_섭외_현황_비식별.xlsx"))
        memo = next(n for n in names if "인수인계_메모" in n)
        assert "김도윤" not in memo  # 파일 이름의 이름도 바꾼다
        everything = b"".join(zf.read(n) for n in names if n.endswith((".txt", ".csv")))
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(zf.read(xlsx)))
        cells = " ".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value)
    for secret in ("900101", "010-0398-2264", "김도윤", "박지훈"):
        assert secret.encode() not in everything, secret
    assert "윤가람" not in cells and "[인물" in cells


def test_admin_roadmap_and_checks(client, project):
    roadmap = client.get("/api/admin/roadmap").json()
    assert roadmap["summary"]["total"] > 20 and roadmap["stages"][0]["id"] == "S0"
    results = {c["id"]: c for c in client.post("/api/admin/checks", json={"names": []}).json()}
    for name in ("db", "zip", "extract_hwp", "extract_hwpx", "extract_pdf", "extract_excel", "pii_detect", "pii_deid"):
        assert results[name]["status"] == "ok", results[name]
    assert results["demo"]["status"] == "skip"  # 시험 환경은 데모를 불러오지 않음
    system = client.get("/api/admin/system").json()
    assert system["database"]["pgvector"]
