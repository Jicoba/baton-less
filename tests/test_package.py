"""[S11-9] 프로젝트 꾸러미: 전임자 PC 에서 내보내 후임자 PC(다른 DB 번호)로 가져와도 원본·검색·인수인계서 출처가 그대로."""
import io
import json
import zipfile

from tests.conftest import wait_job


def test_package_roundtrip_keeps_sources(client, project):
    # 전임자: 규칙 초안을 만들고 질의응답 기록을 남긴 뒤 내보낸다
    r = client.post(f"/api/projects/{project}/handover/generate", json={"profile": "none"})
    assert r.status_code == 200, r.text
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    src = client.get(f"/api/projects/{project}/handover").json()
    client.post(f"/api/projects/{project}/qa", json={"question": "대관 신청은 언제까지 하나요?", "profile": "none"})
    r = client.get(f"/api/projects/{project}/package")
    assert r.status_code == 200 and "baton.zip" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["format"] == "baton-package" and manifest["counts"]["originals"] >= 16
        body = json.loads(zf.read("project.json"))
        cites = [c for s in body["handover"]["content"]["sections"] for it in s["items"] for c in it["citations"]]
        assert cites and all(c["document_id"] is None and "_doc" in c for c in cites)  # DB 번호 대신 파일 경로

    # 후임자: 가져오면 새 프로젝트(새 번호) — 출처가 같은 파일·같은 청크를 가리킨다
    up = client.post("/api/projects/import-package", files={"file": ("인계.baton.zip", r.content, "application/zip")})
    assert up.status_code == 200, up.text
    out = up.json()
    pid = out["project"]["id"]
    assert pid != project and out["project"]["name"].endswith("(가져옴)")
    if out["job"]:
        wait_job(client, out["job"]["id"])
    docs_a = {d["rel_path"]: d for d in client.get(f"/api/projects/{project}/documents").json()}
    docs_b = {d["rel_path"]: d for d in client.get(f"/api/projects/{pid}/documents").json()}
    assert docs_a.keys() == docs_b.keys()
    assert all(docs_b[k]["status"] == docs_a[k]["status"] for k in docs_a)
    dst = client.get(f"/api/projects/{pid}/handover").json()
    a = [c for s in src["content"]["sections"] for it in s["items"] for c in it["citations"]]
    b = [c for s in dst["content"]["sections"] for it in s["items"] for c in it["citations"]]
    assert len(a) == len(b)
    by_id_b = {d["id"]: k for k, d in docs_b.items()}
    by_id_a = {d["id"]: k for k, d in docs_a.items()}
    assert all(by_id_b.get(y["document_id"]) == by_id_a.get(x["document_id"]) for x, y in zip(a, b) if x["document_id"])
    assert any(y["chunk_id"] for y in b) and not any(y.get("_doc") for y in b)
    one = next(d for d in docs_b.values() if d["ext"] == "hwp")
    original = client.get(f"/api/documents/{one['id']}/original")
    assert original.status_code == 200 and len(original.content) == one["size"]  # 원본 그대로
    hits = client.get(f"/api/projects/{pid}/search", params={"q": "대관", "mode": "keyword"}).json()
    assert hits["hits"]
    client.delete(f"/api/projects/{pid}")


def test_package_rejects_other_files(client):
    bad = client.post("/api/projects/import-package", files={"file": ("x.zip", b"not a zip", "application/zip")})
    assert bad.status_code == 400 and "꾸러미" in bad.json()["detail"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": "other"}))
    other = client.post("/api/projects/import-package", files={"file": ("y.zip", buf.getvalue(), "application/zip")})
    assert other.status_code == 400
