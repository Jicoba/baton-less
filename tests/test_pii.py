"""[3단계] 개인정보 탐지·비식별화(규칙 단위)."""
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
    t = types("연락처 010-1234-5678, 사무실 (02)2100-3456, 메일 kim.ms@example.go.kr")
    assert ("MOBILE", "010-1234-5678") in t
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
    assert ("PERSON", "윤가람") in types("과정: AI 기초 | 강사명: 윤가람 | 소속: 가온대학교 | 연락처: 010-3412-7781")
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
    text = "담당자: 박지훈 010-1234-5678 park@example.go.kr 900101-1234568"
    deid = Deidentifier({"PERSON": "mask", "MOBILE": "mask", "EMAIL": "mask", "RRN": "redact"})
    out = deid.apply(text, D.detect(text))
    assert "박*훈" in out and "010-****-5678" in out and "p***@example.go.kr" in out
    assert "[주민등록번호]" in out and "1234568" not in out


def test_pseudonym_is_consistent():
    deid = Deidentifier({"PERSON": "pseudonym", "MOBILE": "keep"})
    a = deid.apply("담당자: 박지훈 010-1234-5678", D.detect("담당자: 박지훈 010-1234-5678"))
    b = deid.apply("성명: 최유진", D.detect("성명: 최유진"))
    c = deid.apply("담당자: 박지훈", D.detect("담당자: 박지훈"))
    assert a == "담당자: [인물1] 010-1234-5678"
    assert b == "성명: [인물2]" and c == "담당자: [인물1]"
    assert [r["pseudonym"] for r in deid.pseudonym_table] == ["[인물1]", "[인물2]"]
    assert all("박지훈" not in r["masked"] for r in deid.pseudonym_table)


def test_false_positives_found_in_real_work_files():
    """실제 업무자료 시험에서 나온 오탐 유형(값은 합성): 직위 앞 일반 낱말·회사 이름, 승인번호, 프로그램 판 번호."""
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
