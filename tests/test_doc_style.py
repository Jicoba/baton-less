"""한글 서식: 올린 양식(HWPX)에서 글꼴·기호·들여쓰기를 읽고, 인수인계서·업무매뉴얼을 그 서식으로 쓴다."""
import io
import re
import zipfile

from app.handover import doc_style, hwpx_doc
from app.handover.export import FLAG_LABELS, INFO_ROWS, sign_rows, style_sample


def _template() -> bytes:
    """개조식 보고서 양식(모의): 제목 · Ⅰ. 장 · □ 항목 · (말머리) · - 세부 · * 덧붙임(맑은 고딕) · 표(맑은 고딕, 머리행 음영)."""
    from hwpx import HwpxDocument

    d = HwpxDocument.new()
    s = d.styles
    big, head = s.ensure_run(size=20, font="HY헤드라인M", bold=True), s.ensure_run(size=16, font="HY헤드라인M")
    body, note, cell = s.ensure_run(size=15, font="휴먼명조"), s.ensure_run(size=13, font="맑은 고딕"), s.ensure_run(size=11, font="맑은 고딕")

    def para(text, run, left=0.0, indent=0.0):
        p = d.add_paragraph(text, char_pr_id_ref=run)
        s.apply_paragraph_format(paragraphs=[p], indent_left_mm=left, first_line_indent_mm=indent, alignment="JUSTIFY")

    para("2026년 정보보호 업무 계획", big)
    para("Ⅰ. 추진 배경", head)
    for t in ("□ 개인정보 보호 시스템 운영", "□ 정보보안 점검 정례화", "□ 보안 교육"):
        para(t, body, 0, -6)
        para("(추진 시기) 2026. 1. ~ 12.", body, 3)
        para("- (PC 필터) 개인정보 파일 점검", body, 5, -4)
        para("* 내려받은 파일은 7일 뒤 지운다", note, 9, -3)
    para("Ⅱ. 추진 계획", head)
    t = d.add_table(3, 2)
    for r, row in enumerate([["구분", "내용"], ["1분기", "점검"], ["2분기", "교육"]]):
        for c, text in enumerate(row):
            p = t.cell(r, c).paragraphs[0]
            p.clear_text()
            p.add_run(text, char_pr_id_ref=cell)
            if r == 0:
                t.set_cell_shading(r, c, "#D9D9D9")
    return d.to_bytes()


def _xml(data: bytes) -> tuple[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("Contents/header.xml").decode("utf-8"), zf.read("Contents/section0.xml").decode("utf-8")


def test_learn_reads_levels_fonts_and_marks():
    st = doc_style.learn(_template(), "정보보호_계획.hwpx")
    r = st["roles"]
    assert (r["item"]["font"], r["item"]["size"], r["item"]["mark"]) == ("휴먼명조", 15, "□")
    assert r["item"]["indent"] == -6  # 내어쓰기(mm)
    assert (r["sub"]["mark"], r["sub"]["left"]) == ("-", 5)
    assert (r["note"]["font"], r["note"]["size"], r["note"]["mark"]) == ("맑은 고딕", 13, "*")
    assert (r["table"]["font"], r["table"]["size"]) == ("맑은 고딕", 11)
    assert r["table_head"]["fill"] == "#D9D9D9"
    assert (r["chapter"]["font"], r["chapter"]["size"]) == ("HY헤드라인M", 16) and st["chapter_num"] == "roman"
    assert r["title"]["size"] == 20 and "title" in st["found"]
    assert st["labels"] and not st["band"] and st["key"] == "file" and st["name"] == "정보보호_계획"
    assert set(st["found"]) >= {"chapter", "item", "sub", "note", "table", "table_head"}
    # 서식만 남긴다 — 양식의 글은 어디에도 담지 않는다
    assert "개인정보 파일 점검" not in repr(st) and "추진 배경" not in repr(st)


def test_learn_rejects_non_hwpx():
    for data, name in ((b"plain text", "a.hwpx"), (b"PK\x03\x04broken", "a.hwpx")):
        try:
            doc_style.learn(data, name)
        except doc_style.StyleError as e:
            assert "HWPX" in str(e)
        else:
            raise AssertionError("HWPX 가 아닌데 읽었다")


def test_normalize_clamps_untrusted_values():
    st = doc_style.normalize({"key": "file", "roles": {"item": {"font": "휴먼명조<script>", "size": 500, "mark": "□□□□□", "color": "red",
                                                                "line": 5, "left": "x"}}})
    it = st["roles"]["item"]
    assert it["font"] == "휴먼명조script" and it["size"] == 40 and it["mark"] == "□□□" and it["color"] == "#000000"
    assert it["line"] == 80 and it["left"] == doc_style.DEFAULT["roles"]["item"]["left"]
    assert set(st["roles"]) == set(doc_style.ROLES)
    assert doc_style.normalize(None)["key"] == "default" and doc_style.normalize({})["band"] is True


def test_label_of_only_short_heads():
    assert doc_style.label_of("현재 상태: 회신 대기") == ("현재 상태", "회신 대기")
    assert doc_style.label_of("디지털혁신과(디지털역량팀): 계획 수립") is None  # 괄호 든 기관 이름
    assert doc_style.label_of("회의 시각 10:30 확정") is None and doc_style.label_of("https://example.kr") is None


def test_build_uses_style_fonts_marks_and_labels():
    st = doc_style.learn(_template(), "양식.hwpx")
    info = hwpx_doc.SAMPLE_INFO
    data = hwpx_doc.build("사무 인계·인수서", info, hwpx_doc.SAMPLE_CONTENT, "v1", flag_labels=FLAG_LABELS, info_rows=INFO_ROWS,
                          blocking=[], sign=sign_rows(info), style=st)
    head, body = _xml(data)
    assert 'face="휴먼명조"' in head and 'face="맑은 고딕"' in head and 'face="HY헤드라인M"' in head
    text = "".join(re.findall(r"<hp:t>([^<]*)</hp:t>", body))
    assert "Ⅰ. 담당 사무" in text  # 장 띠가 아니라 양식의 장 제목 문단
    assert "(업무명) 공무원 디지털 역량 교육 운영" in text and "(현재 상태) 학습관리시스템" in text  # 개조식 말머리
    assert "* 출처: 01_계획/교육_추진계획.hwpx" not in text and "* 출처: 교육_추진계획.hwpx" in text
    # 기본 서식은 그대로: 장 띠 · ※ 출처 · 함초롬
    head2, body2 = _xml(hwpx_doc.build("사무 인계·인수서", info, hwpx_doc.SAMPLE_CONTENT, "v1", flag_labels=FLAG_LABELS,
                                       info_rows=INFO_ROWS, blocking=[], sign=sign_rows(info)))
    text2 = "".join(re.findall(r"<hp:t>([^<]*)</hp:t>", body2))
    assert "※ 출처: 교육_추진계획.hwpx" in text2 and "업무명: 공무원" in text2 and 'face="함초롬바탕"' in head2


def test_new_paragraphs_do_not_inherit_page_break():
    """새 문단은 앞 문단의 모양을 이어받는다 — 장 제목의 쪽 나눔이 항목마다 붙으면 항목이 한 쪽에 하나씩 된다."""
    data = style_sample(doc_style.REPORT, "handover")
    head, body = _xml(data)
    breaks = {m.group(1) for m in re.finditer(r'<hh:paraPr [^>]*id="(\d+)"[^>]*>(?:(?!</hh:paraPr>).)*pageBreakBefore="1"', head, re.S)}
    used = re.findall(r'<hp:p [^>]*paraPrIDRef="(\d+)"', body)
    assert sum(1 for u in used if u in breaks) == 1  # 첫 장 제목 하나만


def test_manual_sample_is_outline():
    head, body = _xml(style_sample(doc_style.REPORT, "manual"))
    text = "".join(re.findall(r"<hp:t>([^<]*)</hp:t>", body))
    assert "□ 업무 시스템 계정 받기" in text and "- 학습관리시스템 관리자 권한" in text and "* 출처: 교육_추진계획.hwpx" in text


def test_doc_style_api_and_package(client):
    pid = client.post("/api/projects", json={"name": "서식 시험"}).json()["id"]
    got = client.get(f"/api/projects/{pid}/doc-style").json()
    assert got["current"]["key"] == "default" and not got["chosen"] and [p["key"] for p in got["presets"]] == ["default", "report"]

    learned = client.post(f"/api/projects/{pid}/doc-style/learn", files={"file": ("기관_양식.hwpx", _template(), "application/octet-stream")})
    assert learned.status_code == 200, learned.text
    st = learned.json()
    assert st["roles"]["item"]["font"] == "휴먼명조" and st["notes"]
    assert client.get(f"/api/projects/{pid}/doc-style").json()["chosen"] is False  # 읽기만 하고 저장은 [정하기]에서

    bad = client.post(f"/api/projects/{pid}/doc-style/learn", files={"file": ("메모.txt", b"hello", "text/plain")})
    assert bad.status_code == 400 and "HWPX" in bad.json()["detail"]

    saved = client.put(f"/api/projects/{pid}/doc-style", json={"style": st}).json()
    assert saved["chosen"] and saved["current"]["name"] == "기관_양식"

    sample = client.post(f"/api/projects/{pid}/doc-style/sample", json={"doc": "manual"})
    assert sample.status_code == 200 and sample.content[:2] == b"PK"
    assert 'face="휴먼명조"' in _xml(sample.content)[0]

    # 다른 프로젝트에서 고를 수 있다
    other = client.post("/api/projects", json={"name": "서식 시험 2"}).json()["id"]
    assert any(o["name"] == "기관_양식" for o in client.get(f"/api/projects/{other}/doc-style").json()["others"])

    # 옮기기 파일로 함께 옮겨진다
    pkg = client.get(f"/api/projects/{pid}/package")
    assert pkg.status_code == 200
    up = client.post("/api/projects/import-package", files={"file": ("서식.baton.zip", pkg.content, "application/zip")}).json()
    moved = client.get(f"/api/projects/{up['project']['id']}/doc-style").json()
    assert moved["chosen"] and moved["current"]["roles"]["note"]["font"] == "맑은 고딕"

    # 기본 서식으로 되돌리기
    assert client.put(f"/api/projects/{pid}/doc-style", json={"style": {}}).json()["chosen"] is False
