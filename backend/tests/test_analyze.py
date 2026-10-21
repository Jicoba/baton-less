from app.analyze.classify import classify_document
from app.analyze.contacts import extract_contacts, merge_contacts
from app.analyze.dates import find_dates
from app.analyze.issues import issue_signal, uncertainty_cues
from app.index.chunker import make_chunks
from app.index.tokenize import build_tsquery, tokens
from app.pii import PIIDetector

D = PIIDetector()


def _dm(text):
    return [(d.year, d.month, d.day, d.part, d.recurrence, d.deadline) for d in find_dates(text)]


def test_full_date_deadline():
    r = _dm("신청서는 2026. 2. 27.(금)까지 제출")
    assert r == [(2026, 2, 27, "", "once", True)]


def test_korean_month_day_and_month_part():
    assert _dm("3월 15일 개강") == [(None, 3, 15, "", "once", False)]
    assert _dm("9월 중 하반기 교육 실시") == [(None, 9, None, "중", "once", False)]


def test_yearly_and_quarterly():
    assert _dm("매년 6월 성과평가 실시") == [(None, 6, None, "", "yearly", False)]
    r = find_dates("분기별 실적 보고(3월, 6월, 9월, 12월 말)")
    assert {d.month for d in r} == {3, 6, 9, 12} and all(d.recurrence == "quarterly" for d in r)


def test_range_and_dot_style():
    r = find_dates("접수 기간: 3. 2.(월) ~ 3. 13.(금)")
    assert r[0].month == 3 and r[0].day == 2 and r[0].end_day == 13


def test_year_month():
    r = find_dates("2026년 4월 시행 예정")
    assert r[0].year == 2026 and r[0].month == 4 and r[0].day is None


def test_not_dates():
    assert not find_dates("3개월 소요, 12345원, 제3조")
    assert not find_dates("2026년 예산 12억")


def test_doc_date_flag():
    r = find_dates("시행일자 2026. 1. 5.")
    assert r and r[0].is_doc_date


def test_issue_signal():
    s = issue_signal("시청 대강당 대관은 회신 대기 중이며 10월 31일까지 확정 필요", has_deadline=True)
    assert s and s.category == "WAIT"
    assert issue_signal("상반기 교육 정산 완료") is None
    assert issue_signal("정산 미완료, 보완 필요").category == "ACTION"


def test_uncertainty():
    assert uncertainty_cues("강사료 단가는 작년과 같은 것 같음")
    assert not uncertainty_cues("강사료 단가는 시간당 20만원")


def test_classify():
    assert classify_document("업무/인수인계_메모.txt", "txt", ["- [ ] 강사 섭외"]).kind == "memo"
    assert classify_document("2026_교육_추진계획.hwpx", "hwpx", ["문서번호 교육-123", "수신자: 내부결재"]).kind == "official"
    assert classify_document("참고/개인정보보호법_시행령.pdf", "pdf", ["제1조(목적) 이 영은"]).kind == "reference"
    assert classify_document("메일/회신.eml", "eml", ["보낸 사람: x"]).kind == "email"


def test_contacts_kv_row_and_free_text():
    c = extract_contacts("기관: ○○교육원 | 성명: 박지훈 | 직위: 팀장 | 전화: 044-201-1234 | 이메일: park@example.go.kr", D)
    assert c[0].name == "박지훈" and c[0].title == "팀장" and c[0].org == "○○교육원" and c[0].phones == ["044-201-1234"]
    c2 = extract_contacts("대강당 대관은 시설팀 최유진 주무관(02-2133-5678)과 협의", D)
    assert c2[0].name == "최유진" and c2[0].title == "주무관" and c2[0].org == "시설팀" and c2[0].phones == ["02-2133-5678"]
    assert "협의" in c2[0].role


def test_merge_contacts_conflict():
    a = extract_contacts("성명: 최유진 | 전화: 02-2133-5678", D)[0]
    b = extract_contacts("성명: 최유진 | 전화: 02-2133-9999", D)[0]
    merged = merge_contacts([(a, {"doc": 1}), (b, {"doc": 2})])
    assert merged[0]["conflicts"] and len(merged[0]["sources"]) == 2


def test_tokens_bigram():
    t = tokens("회신대기 중인 교육장")
    assert "회신" in t and "대기" in t and "교육" in t
    assert build_tsquery("회신 대기") == "회신 | 대기"


def test_chunker_page_split():
    segs = [
        {"ord": 0, "kind": "heading", "text": "제목", "label": "1쪽", "loc": {"page": 1}},
        {"ord": 1, "kind": "paragraph", "text": "가" * 300, "label": "1쪽", "loc": {"page": 1}},
        {"ord": 2, "kind": "paragraph", "text": "나" * 300, "label": "2쪽", "loc": {"page": 2}},
    ]
    chunks = make_chunks(segs, 700)
    assert len(chunks) == 2 and chunks[0].label == "1쪽" and chunks[1].label == "2쪽" and chunks[1].heading == "제목"
