import os
from pathlib import Path

import pytest

from app.extract.base import table_to_segments
from app.extract.registry import extract_path
from tests import fixtures


def _texts(ex):
    return [s.text for s in ex.result.segments]


def test_hwpx_paragraphs_and_table(tmp_path):
    p = fixtures.make_hwpx(
        tmp_path / "계획.hwpx",
        ["2026년 교육 추진계획", "신청 마감은 2월 27일까지"],
        table=[["구분", "일정"], ["상반기", "3월"], ["하반기", "9월"]],
    )
    ex = extract_path(p)
    assert not ex.error
    texts = _texts(ex)
    assert texts[0] == "2026년 교육 추진계획"
    assert "구분: 상반기" not in texts  # 2열 항목형 표로 판단
    assert any("상반기: 3월" == t for t in texts)
    labels = [s.label for s in ex.result.segments]
    assert labels[0] == "문단 1" and any(l.startswith("표 1") for l in labels)


def test_docx_heading_paragraph_table(tmp_path):
    ex = extract_path(fixtures.make_docx(tmp_path / "계획.docx"))
    assert not ex.error
    segs = ex.result.segments
    assert segs[0].kind == "heading"
    assert any("구분: 상반기 | 일정: 3월 중 | 담당: 김민수 주무관" == s.text for s in segs)
    assert any(s.label == "표 1 2행" for s in segs)


def test_xlsx_header_detection_and_cell_range(tmp_path):
    ex = extract_path(fixtures.make_xlsx(tmp_path / "연락처.xlsx"))
    assert not ex.error
    segs = ex.result.segments
    row = next(s for s in segs if "박지훈" in s.text)
    assert row.text == "기관: ○○교육원 | 성명: 박지훈 | 직위: 팀장 | 전화: 044-201-1234 | 이메일: park@example.go.kr"
    assert row.label == "연락처!A4:E4"
    budget = next(s for s in segs if "강사료" in s.text)
    assert "예산(원): 12000000" in budget.text and budget.loc["sheet"] == "예산"


def test_pdf_pages(tmp_path):
    ex = extract_path(fixtures.make_pdf(tmp_path / "회의록.pdf"))
    assert not ex.error, ex.error
    segs = ex.result.segments
    assert any("회신 대기" in s.text and s.label == "1쪽" for s in segs)
    assert any("11월 5일" in s.text and s.label == "2쪽" for s in segs)


def test_txt_memo_list_items(tmp_path):
    p = tmp_path / "인수인계_메모.txt"
    p.write_text("업무 메모\n\n- [ ] 3월 교육 강사 섭외\n- 대강당은 시설팀 최유진 주무관과 협의\n\n일반 문단입니다.\n이어지는 줄", encoding="cp949")
    ex = extract_path(p)
    assert not ex.error
    texts = _texts(ex)
    assert "- [ ] 3월 교육 강사 섭외" in texts
    assert "일반 문단입니다.\n이어지는 줄" in texts
    assert ex.result.segments[1].label == "3행"


def test_csv(tmp_path):
    p = tmp_path / "일정.csv"
    p.write_text("일자,행사,장소\n2026-03-10,상반기 교육,대강당\n", encoding="utf-8-sig")
    ex = extract_path(p)
    assert not ex.error
    assert "일자: 2026-03-10 | 행사: 상반기 교육 | 장소: 대강당" in _texts(ex)


def test_eml_with_attachment(tmp_path):
    xlsx = fixtures.make_xlsx(tmp_path / "a.xlsx")
    ex = extract_path(fixtures.make_eml(tmp_path / "회신.eml", attachment=xlsx))
    assert not ex.error
    segs = ex.result.segments
    assert segs[0].kind == "email_header" and "박지훈" in segs[0].text
    assert any("10월 31일까지 회신" in s.text for s in segs)
    att = [s for s in segs if s.loc.get("attachment")]
    assert att and att[0].label.startswith("첨부(연락처.xlsx)")


def test_unsupported_and_broken(tmp_path):
    p = tmp_path / "x.zip"
    p.write_bytes(b"PK")
    assert "지원하지 않는" in extract_path(p).error
    q = tmp_path / "broken.hwpx"
    q.write_bytes(b"not a zip")
    assert extract_path(q).error


def test_table_caption_row():
    segs = table_to_segments([["금주 진행업무", "", ""], ["업무내용", "완결여부", "비고"], ["교육 공고", "완료", ""]], {}, "표 1")
    assert segs[0].text == "금주 진행업무"
    assert segs[-1].text == "[금주 진행업무] 업무내용: 교육 공고 | 완결여부: 완료"


HWP_DIR = os.environ.get("HWP_SAMPLE_DIR")


@pytest.mark.skipif(not HWP_DIR, reason="HWP_SAMPLE_DIR 에 실제 HWP 샘플이 있을 때만 실행")
def test_hwp_samples():
    files = list(Path(HWP_DIR).glob("*.hwp"))
    assert files
    for f in files:
        ex = extract_path(f)
        assert ex.error or ex.result.segments, f
