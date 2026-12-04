"""전체 흐름(내장 PostgreSQL + API): 폴더 업로드 → 처리 → 검색 → 개인정보 검토 → 비식별본 내려받기 → 자가 점검.

client·project 픽스처는 conftest.py 에 있다.
"""
import io
import re
import zipfile
from pathlib import Path

from tests.conftest import MOCK


def test_documents_processed(client, project):
    docs = client.get(f"/api/projects/{project}/documents").json()
    by_status = {}
    for d in docs:
        by_status.setdefault(d["status"], []).append(d["filename"])
    assert len(by_status["done"]) == 16 and not by_status.get("failed")
    # OCR 꺼짐(시험 기본): 그림은 올릴 때, 스캔 PDF 는 처리 때 '제외'
    assert {"교육_포스터_시안.png", "~$교육_결과보고.docx", "이전_생성본.txt", "[스캔] 교육장_대관_결과_알림.pdf"} == set(by_status["skipped"])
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
        # 한글·워드 비식별본은 HWPX(압축 안의 XML), PDF 는 글자 층이 없는 그림 PDF
        hwpx_names = [n for n in names if n.endswith(".hwpx")]
        assert len(hwpx_names) == 6 and any(n.endswith("업무분장_및_비상연락망_비식별.hwpx") for n in hwpx_names)
        for n in hwpx_names:
            with zipfile.ZipFile(io.BytesIO(zf.read(n))) as hz:
                everything += b"".join(hz.read(x) for x in hz.namelist() if x.endswith(".xml"))
        pdf_names = [n for n in names if n.endswith(".pdf")]
        assert len(pdf_names) == 3
        import pdfplumber
        for n in pdf_names:
            with pdfplumber.open(io.BytesIO(zf.read(n))) as pdf:
                assert not "".join(pg.extract_text() or "" for pg in pdf.pages).strip(), n
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(zf.read(xlsx)))
        cells = " ".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value)
    for secret in ("900101", "010-0398-2264", "김도윤", "박지훈"):
        assert secret.encode() not in everything, secret
    assert "[인물".encode() in everything
    assert "윤가람" not in cells and "[인물" in cells


def test_admin_roadmap_is_optional(client, monkeypatch, tmp_path):
    from app import roadmap as rm

    assert client.get("/api/admin/roadmap").json()["stages"] == []  # 개발 자료가 없으면 비어 있다
    path = tmp_path / "roadmap.yaml"
    path.write_text("stages:\n  - id: A\n    items:\n      - {status: done}\n      - {status: ready}\n", encoding="utf-8")
    monkeypatch.setattr(rm, "roadmap_path", lambda: path)
    got = client.get("/api/admin/roadmap").json()
    assert got["summary"]["total"] == 2 and got["summary"]["counts"]["ready"] == 1 and got["stages"][0]["status"] == "doing"


def test_admin_checks(client, project):
    results = {c["id"]: c for c in client.post("/api/admin/checks", json={"names": []}).json()}
    for name in ("db", "zip", "extract_hwp", "extract_hwpx", "extract_pdf", "extract_excel", "pii_detect", "pii_deid",
                 "pii_pdf", "hwpx_export", "embed_catalog", "catalog", "original"):
        assert results[name]["status"] == "ok", results[name]
    for name in ("demo", "markdown", "search_ops", "compare", "mock_pii"):
        assert results[name]["status"] == "skip", results[name]  # 시험 환경은 데모를 불러오지 않음
    system = client.get("/api/admin/system").json()
    assert system["database"]["pgvector"]


def test_workspace_isolation(client, project, monkeypatch):
    """웹 체험판(작업공간 격리): 브라우저마다 자기 프로젝트만 보고, 다른 브라우저의 프로젝트·문서·작업은 '없음'(404)이다.
    보관 기간이 지난 작업공간 프로젝트는 지운다. 내 PC 실행(격리 꺼짐)은 그대로."""
    import datetime as dt

    from fastapi.testclient import TestClient

    from app.db import SessionLocal
    from app.main import app
    from app.models import Document, Project
    from app.settings import get_settings

    monkeypatch.setattr(get_settings().app, "isolate_projects", "true")
    a, b = TestClient(app), TestClient(app)
    assert a.get("/api/session").status_code == 200 and "baton_ws" in a.cookies
    b.get("/api/session")
    pa = a.post("/api/projects", json={"name": "A 의 업무"}).json()["id"]
    assert [p["id"] for p in a.get("/api/projects").json()] == [pa]
    assert pa not in [p["id"] for p in b.get("/api/projects").json()]
    assert b.get(f"/api/projects/{pa}").status_code == 404 and a.get(f"/api/projects/{pa}").status_code == 200
    assert b.get(f"/api/projects/{project}").status_code == 404  # 공용(내 PC) 프로젝트도 보이지 않는다
    doc = SessionLocal().query(Document).filter(Document.project_id == project).first()
    assert b.get(f"/api/documents/{doc.id}").status_code == 404
    assert b.get(f"/api/projects/{project}/handover").status_code == 404

    monkeypatch.setattr(get_settings().app, "project_ttl_days", 7)
    db = SessionLocal()
    db.get(Project, pa).created_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)
    db.commit()
    db.close()
    assert a.get("/api/projects").json() == []  # 보관 기간이 지나 지워짐
    monkeypatch.setattr(get_settings().app, "isolate_projects", "false")
    assert client.get(f"/api/projects/{project}").status_code == 200


def test_upload_rules_skipped_and_project_limit(client, monkeypatch):
    """큰 폴더·외장 저장장치: 올리기 전 규칙, 내용 없이 '제외'만 남기기, 프로젝트 총량 한도(413)."""
    from app.settings import get_settings

    pid = client.post("/api/projects", json={"name": "한도 시험"}).json()["id"]
    rules = client.get(f"/api/projects/{pid}/upload-rules").json()
    assert "hwp" in rules["extensions"] and "zip" in rules["extensions"] and "png" not in rules["extensions"]
    assert rules["files"] == 0 and rules["max_project_mb"] > 0 and "$RECYCLE.BIN" in rules["exclude_dirs"]

    r = client.post(f"/api/projects/{pid}/skipped", json={"files": [
        {"path": "업무/영상/교육.mp4", "size": 3_000_000_000, "reason": "지원하지 않는 형식(.mp4)"},
        {"path": "업무/백업/a.backup_20240101", "size": 10},
        {"path": "업무/계획.hwp", "size": 99, "reason": "읽지 못함(장치 분리·권한)"}]})
    assert r.status_code == 200 and r.json()["skipped"] == 3, r.text
    docs = {d["filename"]: d for d in client.get(f"/api/projects/{pid}/documents").json()}
    assert docs["교육.mp4"]["status"] == "skipped" and "mp4" in docs["교육.mp4"]["error"]
    assert docs["계획.hwp"]["error"].startswith("읽지 못함")
    assert client.get(f"/api/projects/{pid}/upload-rules").json()["files"] == 0  # 제외 파일은 총량·개수에 세지 않음

    monkeypatch.setattr(get_settings().app, "max_project_mb", 1)
    big = ("files", ("큰.txt", b"a" * (1024 * 1024 + 1)))
    r = client.post(f"/api/projects/{pid}/files", files=[big, ("paths", (None, "업무/큰.txt"))])
    assert r.status_code == 413 and "MAX_PROJECT_MB" in r.json()["detail"]
    client.delete(f"/api/projects/{pid}")


def test_screen_addresses_open_the_app(client):
    """화면 주소를 직접 넣거나 새로 고쳐도 앱이 열리고, 화면이 아닌 주소는 404 다."""
    for path in ("/", "/brain", "/settings", "/admin", "/p/1", "/p/1/handover", "/p/1/doc/3?seg=2", "/p/1/compare/2/3"):
        r = client.get(path)
        assert r.status_code == 200 and re.search(r'src="/static/~[0-9a-f]{10}/js/app\.js"', r.text), path
    assert client.get("/없는주소").status_code == 404
    assert client.get("/api/없는주소").status_code == 404


def test_screen_files_are_never_served_stale(client):
    """화면 파일은 쓸 때마다 바뀌었는지 묻게 하고(no-cache), index.html 은 판 표시가 붙은 주소로 부른다 —
    앱을 새 판으로 바꾼 뒤 브라우저 · 앱 창이 예전에 받아 둔 화면 파일을 그대로 쓰지 않게."""
    page = client.get("/").text
    ver = re.search(r'src="/static/(~[0-9a-f]{10})/js/app\.js"', page).group(1)
    assert '"/static/js/' not in page and '"/static/css/' not in page
    for url in (f"/static/{ver}/js/app.js", f"/static/{ver}/css/style.css", "/static/js/app.js"):
        r = client.get(url)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", url
    assert client.get(f"/static/{ver}/js/app.js").content == client.get("/static/js/app.js").content
    assert client.get(f"/static/{ver}/../main.py").status_code == 404  # 화면 폴더 밖은 열지 않는다


def test_links_use_real_paths():
    """주소에 # 을 쓰지 않는다 — 옮기는 일은 web/js/nav.js 를 거친다."""
    web = Path(__file__).parents[1] / "web"
    for f in [web / "index.html", *web.rglob("*.js")]:
        text = f.read_text(encoding="utf-8")
        assert "location.hash =" not in text and "hashchange" not in text, f.name
        assert 'href="#/' not in text and "`#/" not in text and '"#/"' not in text, f.name
