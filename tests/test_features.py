"""마크다운 변환 · 문서 비교 · 검색 연산자 · PDF/HWPX 비식별본 · 관리자 목록(DB) · 임베딩 모델 고르기."""
import io
import zipfile

import pdfplumber

from app.diff import compare, similar_names, version_stem
from app.embed_catalog import _fit, memory
from app.export import Block, to_hwpx, to_markdown
from app.extract import extract
from app.search import parse_query
from app.settings import get_settings


# ───────────────────────── DB 없이 ─────────────────────────

def test_parse_query_operators():
    q = parse_query('대관 "10. 31." -메일 형식:한글,pdf 폴더:추진')
    assert q.text == "대관 10. 31."
    assert q.phrases == ["10. 31."] and q.excludes == ["메일"]
    assert q.exts == ["hwp", "hwpx", "pdf"] and q.paths == ["추진"]
    plain = parse_query("2026-10 일정 회신-대기")  # 낱말 안의 '-'는 빼기가 아니다
    assert plain.text == "2026-10 일정 회신-대기" and not plain.operators


def test_version_stem_and_similar_names():
    assert version_stem("01_계획/2026_추진계획(초안).hwpx") == version_stem("2026_추진계획.hwpx")
    assert version_stem("안전관리_계획_v2.docx") == "안전관리계획"  # '안'으로 시작하는 낱말은 지우지 않는다
    found = similar_names("a/추진계획.hwpx", [(1, "a/추진계획(최종).hwpx"), (2, "b/예산현황.xlsx")])
    assert [i for i, _ in found] == [1]


def test_compare_blocks_and_cells():
    left = [("문단 1", "총 예산 45,000,000원", None), ("표 1 2행", "항목: 강사료 | 금액: 16,000,000", ["강사료", "16,000,000"]),
            ("문단 2", "끝.", None)]
    right = [("문단 1", "총 예산 48,000,000원", None), ("표 1 2행", "항목: 강사료 | 금액: 18,000,000", ["강사료", "18,000,000"]),
             ("문단 2", "끝.", None), ("문단 3", "정보통신과 협조", None)]
    res = compare(left, right, header_right={1: ["항목", "금액"]})
    assert res["counts"] == {"equal": 1, "change": 2, "delete": 0, "insert": 1}
    table_row = res["rows"][1]
    assert table_row["cells"] == [{"column": "금액", "old": "16,000,000", "new": "18,000,000"}]
    assert ["del", "6"] in table_row["left"]["spans"] and ["ins", "8"] in table_row["right"]["spans"]


def test_markdown_and_hwpx_from_blocks():
    blocks = [Block("group", "1쪽"), Block("heading", "□ 추진 일정"), Block("paragraph", "○ 매월 말일 실적 입력"),
              Block("table", rows=[["시기", "내용"], ["10월", "대관 | 확정"]], header=True, caption="표 제목")]

    class Doc:  # to_markdown 이 쓰는 속성만
        ext, meta = "pdf", {"page_count": 1}

    md = to_markdown(Doc(), blocks, "계획", "01_계획/계획.pdf")
    assert "# 계획" in md and "## 1쪽" in md and "### □ 추진 일정" in md
    assert "| 시기 | 내용 |\n|---|---|\n| 10월 | 대관 \\| 확정 |" in md  # 칸 안의 '|'는 이스케이프
    data = to_hwpx(blocks, "계획(비식별)", "원본: 01_계획/계획.pdf")
    ex = extract(data, "계획.hwpx")
    assert not ex.error
    assert [s.loc.get("cells") for s in ex.result.segments if s.kind == "table_row"] == [["시기", "내용"], ["10월", "대관 | 확정"]]


def test_memory_and_fit():
    mem = memory()
    assert mem["total_gb"] > 0 and mem["pc_class"] in (8, 16, 32)
    p = get_settings().embedding.profiles["kure-v1"]
    small_pc = {"available_gb": 3.0, "pc_class": 8}
    big_pc = {"available_gb": 10.0, "pc_class": 16}
    assert _fit(p, p.info.ram_mb, small_pc, 0)[0] == "tight"   # 8GB PC: 16GB 권장 모델은 '빠듯함'
    assert _fit(p, p.info.ram_mb, big_pc, 0)[0] == "ok"
    assert _fit(p, p.info.ram_mb, {"available_gb": 1.0, "pc_class": 8}, 0)[0] == "no"


# ───────────────────────── API(모의데이터 프로젝트) ─────────────────────────

def test_markdown_api(client, project, docs):
    plan = docs["2026_디지털AI역량강화_교육_추진계획.hwpx"]
    md = client.get(f"/api/documents/{plan['id']}/markdown").json()
    assert md["filename"].endswith(".md") and "| 사업 기간 | 2026. 1. ~ 12. |" in md["markdown"]
    roles = docs["2026_디지털역량팀_업무분장_및_비상연락망.hwp"]
    raw = client.get(f"/api/documents/{roles['id']}/markdown").json()["markdown"]
    deid = client.get(f"/api/documents/{roles['id']}/markdown", params={"deid": True}).json()["markdown"]
    assert "010-0398-2264" in raw and "010-0398-2264" not in deid and "[인물" in deid
    z = client.get(f"/api/projects/{project}/markdown")  # 기본은 비식별
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        names = zf.namelist()
        assert "목차.md" in names and sum(n.endswith(".md") for n in names) == 16 + 1
        everything = "".join(zf.read(n).decode("utf-8") for n in names)
    for secret in ("010-0398-2264", "900101", "김도윤"):
        assert secret not in everything, secret


def test_compare_api(client, docs):
    final = docs["2026_디지털AI역량강화_교육_추진계획.hwpx"]
    draft = docs["2026_디지털AI역량강화_교육_추진계획(초안).hwpx"]
    similar = client.get(f"/api/documents/{final['id']}/similar").json()
    assert similar and similar[0]["id"] == draft["id"]
    res = client.get(f"/api/documents/{draft['id']}/compare/{final['id']}").json()
    assert res["counts"]["change"] >= 3 and res["counts"]["insert"] >= 2  # 정보통신과 행·협조 문단이 최종본에만
    cells = [c for r in res["rows"] for c in r.get("cells", [])]
    assert any(c["old"].startswith("200명") or "200명" in c["old"] for c in cells)
    masked = client.get(f"/api/documents/{draft['id']}/compare/{final['id']}", params={"deid": True}).json()
    assert "김도윤" not in str(masked["rows"])


def test_search_operators_api(client, project):
    res = client.get(f"/api/projects/{project}/search",
                     params={"q": '대관 "10. 31." 형식:hwpx', "mode": "keyword"}).json()
    assert res["hits"] and res["operators"]["exts"] == ["hwpx"]
    assert all(h["ext"] == "hwpx" and "10. 31." in h["text"] for h in res["hits"])
    minus = client.get(f"/api/projects/{project}/search", params={"q": "대관 -대강당", "mode": "keyword"}).json()
    assert minus["hits"] and all("대강당" not in h["text"] for h in minus["hits"])
    folder = client.get(f"/api/projects/{project}/search", params={"q": "회의 폴더:03_회의", "mode": "keyword"}).json()
    assert folder["hits"] and all("03_회의" in h["rel_path"] for h in folder["hits"])
    bad = client.get(f"/api/projects/{project}/search", params={"q": "형식:pdf", "mode": "keyword"})
    assert bad.status_code == 400


def test_pdf_deidentified_and_inline(client, docs):
    recruit = docs["하반기_교육생_모집_공고.pdf"]
    r = client.get(f"/api/documents/{recruit['id']}/deidentified")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    with pdfplumber.open(io.BytesIO(r.content)) as pdf:
        assert not "".join(p.extract_text() or "" for p in pdf.pages).strip()  # 글자 층 없음
    inline = client.get(f"/api/documents/{recruit['id']}/original", params={"inline": True})
    assert inline.headers["content-type"] == "application/pdf" and inline.headers["content-disposition"] == "inline"
    roles = docs["2026_디지털역량팀_업무분장_및_비상연락망.hwp"]
    h = client.get(f"/api/documents/{roles['id']}/deidentified")
    assert h.headers["content-type"] == "application/hwp+zip"
    ex = extract(h.content, "x.hwpx")
    text = " ".join(s.text for s in ex.result.segments)
    assert "010-0398-2264" not in text and "010-****-2264" in text and "비상연락망" in text


def test_catalog_api(client):
    cat = client.get("/api/admin/catalog").json()
    assert len(cat["stack"]) > 20 and cat["flow"]
    stack = {s["id"]: s for s in cat["stack"]}
    assert stack["stack.fastapi"]["version"]  # 설치된 버전을 읽어 보여 준다
    sid = "stack.fastapi"
    changed = client.patch(f"/api/admin/catalog/{sid}", json={"status": "planned"}).json()
    assert changed["status"] == "planned" and changed["source"] == "user"
    assert client.patch(f"/api/admin/catalog/{sid}", json={"status": "모름"}).status_code == 400
    reset = client.post(f"/api/admin/catalog/{sid}/reset").json()
    assert reset["source"] == "seed" and reset["status"] == stack[sid]["status"]
    assert client.delete(f"/api/admin/catalog/{sid}").status_code == 400  # 기본 항목은 지우지 않는다
    ref = client.post("/api/admin/catalog", json={"kind": "ref", "category": "오픈소스·도구", "title": "시험 자료"}).json()
    new = client.post("/api/admin/catalog", json={"kind": "feature", "parent": ref["id"], "title": "시험 기능",
                                                 "data": {"how": "설명", "x": {"중첩": "무시"}}}).json()
    assert new["status"] == "todo" and new["data"] == {"how": "설명"}
    changed = client.patch(f"/api/admin/catalog/{new['id']}", json={"status": "doing", "data": {"note": "시험"}}).json()
    assert changed["status"] == "doing" and changed["data"]["note"] == "시험"
    assert client.post("/api/admin/catalog", json={"kind": "feature", "parent": "ref.없음", "title": "x"}).status_code == 400
    bad_url = client.patch(f"/api/admin/catalog/{ref['id']}", json={"data": {"url": "javascript:alert(1)"}})
    assert bad_url.status_code == 400  # 링크로 그리는 주소는 http(s) 만
    assert client.delete(f"/api/admin/catalog/{new['id']}").json()["ok"]
    assert client.delete(f"/api/admin/catalog/{ref['id']}").json()["ok"]


def test_embedding_catalog_and_switch(client):
    cat = client.get("/api/admin/embedding").json()
    assert cat["active"] == "none" and cat["memory"]["total_gb"] > 0
    keys = {p["key"]: p for p in cat["profiles"]}
    assert {"e5-small", "e5-small-ko", "kosimcse", "kure-v1"} <= set(keys)
    assert keys["kure-v1"]["fit"] in ("ok", "tight", "no") and keys["kure-v1"]["info"]["korean"]
    assert "openai-small" not in keys and all(p["kind"] in ("local", "server", "none") for p in keys.values())  # 외부 상용 API 없음
    assert client.put("/api/admin/embedding", json={"key": "없는모델", "rebuild": False}).status_code == 400
    try:
        switched = client.put("/api/admin/embedding", json={"key": "e5-small", "rebuild": False}).json()
        assert switched["active"] == "e5-small" and switched["overridden"] and switched["started"] is None
        assert client.get("/api/admin/system").json()["embedding"]["active"] == "e5-small"
    finally:
        back = client.put("/api/admin/embedding", json={"key": None, "rebuild": False}).json()
    assert back["active"] == "none" and not back["overridden"]
    assert client.post("/api/admin/embedding/eval").status_code == 400  # 임베딩 미사용
