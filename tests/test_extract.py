"""[1단계] 형식별 추출기."""
from pathlib import Path

from app.extract import extract
from app.extract.base import table_to_segments
from tests import fixtures

MOCK = Path(__file__).resolve().parents[1] / "demo" / "mock_data" / "가온시_디지털교육_업무폴더"


def _run(path: Path):
    return extract(path.read_bytes(), path.name)


def _texts(ex):
    return [s.text for s in ex.result.segments]


def test_hwp_binary_paragraphs_and_tables():
    """한컴오피스로 저장한 실제 HWP 5.0 모의 파일: 문단·표·머리행."""
    ex = _run(MOCK / "01_계획" / "2026_디지털역량팀_업무분장_및_비상연락망.hwp")
    assert not ex.error, ex.error
    assert ex.format == "hwp" and ex.result.meta["hwp_version"].startswith("5.")
    texts = _texts(ex)
    assert texts[0] == "2026년 디지털역량팀 업무분장 및 비상연락망"
    assert "성명: 김도윤 | 휴대전화: 010-0398-2264 | 이메일: kim.dy@gaon.example.kr | 비고: 11월 인사이동 예정" in texts
    labels = {s.label for s in ex.result.segments}
    assert {"문단 1", "표 1 머리행", "표 2 3행"} <= labels


def test_hwp_misnamed_hwpx_is_sniffed(tmp_path):
    p = fixtures.make_hwpx(tmp_path / "실은HWPX.hwp", ["확장자만 hwp 인 문서"])
    ex = _run(p)
    assert ex.format == "hwpx" and not ex.error


def test_hwpx_paragraphs_and_table(tmp_path):
    p = fixtures.make_hwpx(tmp_path / "계획.hwpx", ["2026년 교육 추진계획", "신청 마감은 2월 27일까지"],
                           table=[["구분", "일정"], ["상반기", "3월"], ["하반기", "9월"]])
    ex = _run(p)
    assert not ex.error
    texts = _texts(ex)
    assert texts[0] == "2026년 교육 추진계획"
    assert "상반기: 3월" in texts  # 2열 항목형 표
    labels = [s.label for s in ex.result.segments]
    assert labels[0] == "문단 1" and any(lb.startswith("표 1") for lb in labels)


def test_hwpx_rejects_xml_entity_attack(tmp_path):
    """올린 HWPX 안의 엔티티 정의(XML 폭탄·외부 개체)는 읽지 않고 사유를 돌려준다."""
    import zipfile
    p = tmp_path / "bomb.hwpx"
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><x>&b;</x>'
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("Contents/section0.xml", bomb)
    ex = _run(p)
    assert ex.error and "허용하지 않는" in ex.error


def test_docx_heading_paragraph_table(tmp_path):
    ex = _run(fixtures.make_docx(tmp_path / "계획.docx"))
    assert not ex.error
    segs = ex.result.segments
    assert segs[0].kind == "heading"
    assert any(s.text == "구분: 상반기 | 일정: 3월 중 | 담당: 김민수 주무관" for s in segs)
    assert any(s.label == "표 1 2행" for s in segs)


def test_xlsx_header_detection_and_cell_range(tmp_path):
    ex = _run(fixtures.make_xlsx(tmp_path / "연락처.xlsx"))
    assert not ex.error
    row = next(s for s in ex.result.segments if "박지훈" in s.text)
    assert row.text == "기관: ○○교육원 | 성명: 박지훈 | 직위: 팀장 | 전화: 044-201-1234 | 이메일: park@example.go.kr"
    assert row.label == "연락처!A4:E4"
    budget = next(s for s in ex.result.segments if "강사료" in s.text)
    assert "예산(원): 12000000" in budget.text and budget.loc["sheet"] == "예산"


def test_pdf_pages(tmp_path):
    ex = _run(fixtures.make_pdf(tmp_path / "회의록.pdf"))
    assert not ex.error, ex.error
    segs = ex.result.segments
    assert any("회신 대기" in s.text and s.label == "1쪽" for s in segs)
    assert any("11월 5일" in s.text and s.label == "2쪽" for s in segs)


def test_txt_cp949_and_list_items(tmp_path):
    p = tmp_path / "인수인계_메모.txt"
    p.write_text("업무 메모\n\n- [ ] 3월 교육 강사 섭외\n- 대강당은 시설팀 최유진 주무관과 협의\n\n일반 문단입니다.\n이어지는 줄",
                 encoding="cp949")
    ex = _run(p)
    assert not ex.error
    texts = _texts(ex)
    assert "- [ ] 3월 교육 강사 섭외" in texts
    assert "일반 문단입니다.\n이어지는 줄" in texts
    assert ex.result.segments[1].label == "3행"


def test_csv_rows_with_sheet_range(tmp_path):
    p = tmp_path / "일정.csv"
    p.write_text("일자,행사,장소\n2026-03-10,상반기 교육,대강당\n", encoding="utf-8-sig")
    ex = _run(p)
    assert not ex.error
    row = next(s for s in ex.result.segments if "상반기" in s.text)
    assert row.text == "일자: 2026-03-10 | 행사: 상반기 교육 | 장소: 대강당"
    assert row.label == "일정!A2:C2"


def test_eml_with_attachment(tmp_path):
    xlsx = fixtures.make_xlsx(tmp_path / "a.xlsx")
    ex = _run(fixtures.make_eml(tmp_path / "회신.eml", attachment=xlsx))
    assert not ex.error
    segs = ex.result.segments
    assert segs[0].kind == "email_header" and "박지훈" in segs[0].text
    assert any("10월 31일까지 회신" in s.text for s in segs)
    att = [s for s in segs if s.loc.get("attachment")]
    assert att and att[0].label.startswith("첨부(연락처.xlsx)")


def test_unsupported_and_broken(tmp_path):
    assert "지원하지 않는" in extract(b"MP4", "영상.mp4").error
    assert extract(b"PNG", "그림.png").needs_ocr  # 그림은 OCR 이 있어야 읽음(없으면 실패 대신 '제외')
    assert extract(b"not a zip", "broken.hwpx").error
    assert extract(b"not ole", "broken.hwp").error


def test_table_caption_row():
    segs = table_to_segments([["금주 진행업무", "", ""], ["업무내용", "완결여부", "비고"], ["교육 공고", "완료", ""]], {}, "표 1")
    assert segs[0].text == "금주 진행업무"
    assert segs[-1].text == "[금주 진행업무] 업무내용: 교육 공고 | 완결여부: 완료"


def test_all_mock_files_extract_or_explain():
    """모의데이터 폴더의 모든 파일이 추출되거나, 실패 사유를 사람이 읽을 수 있게 돌려준다."""
    files = [p for p in MOCK.rglob("*") if p.is_file()]
    assert len(files) >= 17
    for p in files:
        ex = _run(p)
        assert ex.result.segments or ex.error, p


def test_odt_official_document_body(tmp_path):
    """업무관리시스템에서 내려받은 공문 본문(ODT): 머리 표·제목·띄어쓰기·글상자·병합 칸."""
    ex = _run(fixtures.make_odt(tmp_path / "(본문) 계약 의뢰.odt"))
    assert ex.format == "odt" and not ex.error, ex.error
    texts = _texts(ex)
    assert "하반기 교육장 대관 협조 요청" in texts
    assert "1. 대관 기간:  2026. 1. 1.~12. 31." in texts or "1. 대관 기간: 2026. 1. 1.~12. 31." in texts
    assert "붙임 참조" in texts  # 글상자 안 문단
    assert any(s.kind == "heading" for s in ex.result.segments)
    assert any("소회의실" in t and "300" in t for t in texts)
    labels = {s.label for s in ex.result.segments}
    assert {"표 1 1행", "문단 1"} <= labels and any(x.startswith("표 2 ") for x in labels)


def test_pptx_slides_in_presentation_order(tmp_path):
    ex = _run(fixtures.make_pptx(tmp_path / "요약장표.pptx"))
    assert ex.format == "pptx" and not ex.error, ex.error
    segs = ex.result.segments
    assert [s.text for s in segs[:2]] == ["첫 장 제목", "요약\n둘째 줄"]  # 슬라이드 목록 순서(파일 번호 아님)
    assert segs[0].kind == "heading" and segs[0].label == "슬라이드 1"
    assert any(s.label.startswith("슬라이드 2 표1") and "교육용 노트북" in s.text and "4,500만원" in s.text for s in segs)


def test_encrypted_office_and_scanned_pdf_reasons(tmp_path):
    from app.extract import _encrypted_ooxml

    assert not _encrypted_ooxml(fixtures.make_xlsx(tmp_path / "a.xlsx").read_bytes())
    # 글자 없는 PDF(스캔 문서와 같음)
    from reportlab.pdfgen import canvas
    pdf = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(pdf))
    c.rect(50, 50, 400, 600)
    c.save()
    ex = _run(pdf)
    assert "스캔 이미지로 추정" in ex.error
