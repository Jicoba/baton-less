"""개인정보 탐지·비식별화(규칙 단위)."""
from app.pii import Deidentifier, PIIDetector

D = PIIDetector()


def types(text, **kw):
    return [(m.type, m.value) for m in D.detect(text, **kw)]


def test_rrn_with_checksum_and_new_format():
    assert ("RRN", "900101-1234568") in types("주민번호 900101-1234568 확인")
    found = D.detect("900101-1234567")  # 2020년 이후 형식(검증번호 없음)도 탐지하되 신뢰도는 낮춘다
    assert found and found[0].type == "RRN" and found[0].confidence < 0.99
    assert types("외국인 900101-5234567")[0][0] == "FRN"


def test_phone_email_card():
    t = types("연락처 010-0234-5678, 사무실 (02)2100-3456, 메일 kim.ms@example.go.kr")
    assert ("MOBILE", "010-0234-5678") in t
    assert any(x[0] == "PHONE" for x in t)
    assert ("EMAIL", "kim.ms@example.go.kr") in t
    assert ("CARD", "4111-1111-1111-1111") in types("카드 4111-1111-1111-1111")
    assert not [x for x in types("문서번호 1234-5678-9012-3456") if x[0] == "CARD"]  # Luhn 불일치


def test_account_requires_context():
    assert ("ACCOUNT", "123-456-789012") in types("입금 계좌: 농협 123-456-789012")
    assert not types("문서번호 123-456-789012 참조")


def test_dates_are_not_pii():
    assert not types("2026-03-15 회의, 2026. 3. 15. 시행, 사업기간 2026.01.01~2026.12.31")


def test_person_by_title_and_context():
    names = {v for k, v in types("시설팀 최유진 주무관과 협의, 담당자: 박지훈, 김민수팀장 결재") if k == "PERSON"}
    assert {"최유진", "박지훈", "김민수"} <= names


def test_person_in_table_row():
    assert ("PERSON", "윤가람") in types("과정: AI 기초 | 강사명: 윤가람 | 소속: 가온대학교 | 연락처: 010-0734-7781")
    assert not [v for k, v in types("과정: 생성형 AI 심화 | 강사명: 미정") if k == "PERSON"]


def test_person_stopwords():
    assert not [v for k, v in types("정책팀장 보고, 정보 담당 확인, 기획팀 주무관 회의, 교육 담당자 지정") if k == "PERSON"]


def test_known_names_second_pass():
    assert ("PERSON", "최유진") in types("최유진에게 전달", known_names=["최유진"])
    assert ("PERSON", "박지훈") in types("시설관리과 박지훈입니다.", known_names=["박지훈"])
    assert not types("박지훈련 과정", known_names=["박지훈"])  # 다른 낱말의 일부는 이름이 아니다


def test_review_rules_include_and_exclude():
    text = "가온에듀 담당 한결 과장, 담당자: 박지훈"
    t = types(text, include=[("PERSON", "한결")], exclude={("PERSON", "박지훈")})
    assert ("PERSON", "한결") in t
    assert ("PERSON", "박지훈") not in t


def test_deidentify_methods():
    text = "담당자: 박지훈 010-0234-5678 park@example.go.kr 900101-1234568"
    deid = Deidentifier({"PERSON": "mask", "MOBILE": "mask", "EMAIL": "mask", "RRN": "redact"})
    out = deid.apply(text, D.detect(text))
    assert "박*훈" in out and "010-****-5678" in out and "p***@example.go.kr" in out
    assert "[주민등록번호]" in out and "1234568" not in out


def test_pseudonym_is_consistent():
    deid = Deidentifier({"PERSON": "pseudonym", "MOBILE": "keep"})
    a = deid.apply("담당자: 박지훈 010-0234-5678", D.detect("담당자: 박지훈 010-0234-5678"))
    b = deid.apply("성명: 최유진", D.detect("성명: 최유진"))
    c = deid.apply("담당자: 박지훈", D.detect("담당자: 박지훈"))
    assert a == "담당자: [인물1] 010-0234-5678"
    assert b == "성명: [인물2]" and c == "담당자: [인물1]"
    assert [r["pseudonym"] for r in deid.pseudonym_table] == ["[인물1]", "[인물2]"]
    assert all("박지훈" not in r["masked"] for r in deid.pseudonym_table)


def test_common_false_positives():
    """업무 문서에 흔한 오탐 유형(값은 합성): 직위 앞 일반 낱말·회사 이름, 승인번호, 프로그램 판 번호."""
    from app.pii import PIIDetector

    det = PIIDetector()

    def found(text, kind):
        return [m.value for m in det.detect(text) if m.type == kind]

    assert found("결제조건 : 현금결제 담당자 : 김가온 대리", "PERSON") == ["김가온"]
    assert found("기관은 정규 교수 및 교직원을 1로 계산", "PERSON") == []
    assert found("상 호 : 주식회사 가온 대표 이사 : 이나래", "PERSON") == []
    assert found("타사 기술에 대해 전적으로 책임을 집니다", "PERSON") == []
    assert found("성명: 허준", "PERSON") == ["허준"] and found("남궁민수 주무관", "PERSON") == ["남궁민수"]
    assert found("전자세금계산서 승인번호 20261008-41000000-12345678", "CARD") == []
    assert found("카드번호 4111-1111-1111-1111", "CARD") == ["4111-1111-1111-1111"]
    assert found("품목: ImageMagick 7.1.1.47-1 harfbuzz", "IP") == [] and found("웹한글 v1.0.10.80", "IP") == []
    assert found("서버 IP 192.168.0.10 접속", "IP") == ["192.168.0.10"]


# ── 외부 AI 로 보내는 글: 놓치면 개인정보가 나간다(값은 모두 합성) ──

def _pseudo(*texts, known=()):
    from app.pii import PIIDetector
    from app.pii.deidentify import Pseudonymizer

    return Pseudonymizer(PIIDetector(broad=True), ["PERSON", "ADDRESS"], known_names=known).apply_all(list(texts))


def test_table_cell_after_header_is_a_name():
    assert ("PERSON", "윤가람") in types("성명 | 윤가람 | 소속 | 가온시청")
    assert not [v for k, v in types("성명 | 소속 | 직위") if k == "PERSON"]  # 머리글 줄


def test_title_before_name_and_contact_after_name():
    assert ("PERSON", "최유진") in types("담당 주무관 최유진 확인")
    assert ("PERSON", "오세린") in types("팀장: 오세린")
    assert ("PERSON", "한서준") in types("한서준(주무관)")
    assert ("PERSON", "강하늘") in types("문의 강하늘 010-0123-4567")
    assert ("PERSON", "배수아") in types("연락처 배수아 / bae.sa@gaon.example.kr")
    assert ("PERSON", "이나래") in types("전임자: 이나래")
    assert ("PERSON", "윤가람") in types("성명(법인명 및 대표자 성명): 윤가람 | 생년월일(법인번호)")  # 서식의 괄호 설명


def test_spaced_label_and_name():
    assert ("PERSON", "윤 가 람") in types("성 명 : 윤 가 람")
    assert ("PERSON", "홍 길 동") in types("담 당 자 홍 길 동")


def test_birth_date_needs_label():
    assert ("BIRTH", "1985.03.07") in types("생년월일: 1985.03.07")
    assert ("BIRTH", "850307") in types("생년월일 | 850307 | 주소")
    assert ("BIRTH", "1985. 3. 7.") in types("1985. 3. 7.생")
    assert ("BIRTH", "1985. 03. 07") in types("생년월일(법인번호): 1985. 03. 07 (남)")
    assert not [v for k, v in types("2026. 3. 7. 회의 개최, 공고일 2026.03.07") if k == "BIRTH"]  # 업무 날짜는 아니다


def test_external_text_hides_cell_names_addresses_and_birth():
    sent = _pseudo("번호 | 윤가람 | 010-0123-4567\n"
                   "신청인 주소: 세종특별자치시 가람로 12-3, 101동 202호\n"
                   "민원 회신: 경기도 가온시 누리대로 100 으로 발송\n"
                   "한누리대로 2130 방문\n"
                   "성 명 윤 가 람 · 생년월일 1985.03.07")[0]
    for value in ("윤가람", "윤 가 람", "010-0123-4567", "가람로 12-3", "누리대로 100", "한누리대로 2130", "1985.03.07"):
        assert value not in sent, value
    assert "[인물" in sent and "[주소" in sent and "[생년월일" in sent


def test_external_text_hides_plain_rrn_card_and_name_lists():
    sent = _pseudo("주민번호 9001011234567 | 외국인 등록번호 9001015234567\n"
                   "법인카드 1234-5678-9012-3456 사용\n"
                   "참석자: 김민수·이지은·박지성(외부)\n"
                   "회의록(정민아 작성)")[0]
    for value in ("9001011234567", "9001015234567", "1234-5678-9012-3456", "김민수", "이지은", "박지성", "정민아"):
        assert value not in sent, value
    # 인수인계서 문체(~임)로 끝난 이름: AI 가 쓴 항목이 질의응답·매뉴얼 근거로 다시 나간다
    sent = _pseudo("성과보고는 서민재 주무관 담당이며, 대체 근무자는 이하늘임. 전임 담당은 박지훈이었음",
                   known=["이하늘", "박지훈", "서민재"])[0]
    assert "이하늘" not in sent and "박지훈" not in sent and "서민재" not in sent
    assert ("PERSON", "이하늘") in types("대체 근무자는 이하늘임", known_names=["이하늘"])
    kept = _pseudo("품목코드 8801234567890 · 문서번호 1234-5678-9012-3456 · 상반기, 하반기 운영")[0]
    assert "8801234567890" in kept and "1234-5678-9012-3456" in kept and "상반기, 하반기" in kept  # 문맥 없는 번호·낱말


def test_general_detection_stays_narrow_for_the_pii_screen():
    """화면의 개인정보 목록은 넓히지 않는다: 표 칸의 낱말 · 문맥 없는 주소는 외부 전송 때만 가린다."""
    assert not [v for k, v in types("구분 | 신청서 | 제출") if k == "PERSON"]
    assert not [v for k, v in types("경기도 가온시 누리대로 100 방문") if k == "ADDRESS"]


def test_name_known_in_project_is_hidden_everywhere():
    sent = _pseudo("김도윤이 회신함. 김도윤주무관 확인. 파일: 인수인계_메모_김도윤.txt", known=["김도윤"])[0]
    assert "김도윤" not in sent and sent.count("[인물1]") == 3
    kept = _pseudo("김도윤련 과정", known=["김도윤"])[0]
    assert kept == "김도윤련 과정"  # 다른 낱말의 일부는 그대로


def test_broad_names_are_restored_in_the_answer():
    from app.pii import PIIDetector
    from app.pii.deidentify import Pseudonymizer

    p = Pseudonymizer(PIIDetector(broad=True), ["PERSON", "ADDRESS"])
    sent = p.apply_all(["담당 | 윤가람 | 세종로 12 · 생년월일 1985.03.07"])[0]
    token = next(t for t in ("[인물1]",) if t in sent)
    addr = "[주소1]" if "[주소1]" in sent else ""
    out = p.restore(f"{token} 담당, {addr} 방문, [생년월일1] 확인")
    assert "윤가람" in out and "세종로 12" in out
    assert "1985.03.07" not in out  # 생년월일은 되돌리지 않는다


def test_llm_generate_masks_names_found_elsewhere_in_project(client, project, monkeypatch):
    """프로젝트의 다른 문서에서 이름으로 확인한 값은 문맥 없이 나와도 외부로 나가지 않는다."""
    from app import llm
    from app.db import SessionLocal
    from app.pii.service import project_names

    db = SessionLocal()
    try:
        names = project_names(db, project)
    finally:
        db.close()
    assert names, "모의데이터에 이름이 있어야 한다"
    name = sorted(names)[0]
    seen = {}

    class Fake(llm.LLM):
        def status(self):
            return {"state": "ready", "message": ""}

        def generate(self, messages, system="", schema=None, max_tokens=None):
            seen["text"] = messages[0]["content"]
            return llm.LLMResponse(text="[인물1] 확인", model="가짜")

    monkeypatch.setitem(llm.PROVIDERS, "anthropic", Fake)
    monkeypatch.setitem(llm._cache, "claude", Fake("claude", llm.get_settings().llm.profiles["claude"], 5))
    monkeypatch.setattr(llm.response_cache, "enabled", lambda: False)
    r = llm.generate(f"{name}가 회신함", profile="claude", fallback=False, project_id=project)
    assert name not in seen["text"] and "[인물1]" in seen["text"]
    assert name in r.text
