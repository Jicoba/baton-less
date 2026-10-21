from app.pii import PIIDetector, Pseudonymizer, mask_text

D = PIIDetector()


def types(text, **kw):
    return [(m.type, m.value) for m in D.detect(text, **kw)]


def test_rrn_with_checksum_and_new_format():
    # 검증번호가 맞는 합성 번호와, 2020년 이후 형식(검증번호 없음) 모두 탐지
    assert ("RRN", "900101-1234568") in types("주민번호 900101-1234568 확인")
    found = D.detect("900101-1234567")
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
    t = types("시설팀 최유진 주무관과 협의, 담당자: 박지훈, 김민수팀장 결재")
    names = {v for k, v in t if k == "PERSON"}
    assert {"최유진", "박지훈"} <= names
    assert "김민수" in names


def test_person_in_table_row():
    t = types("과정: AI 기초 | 강사명: 윤가람 | 소속: 가온대학교 | 연락처: 010-3412-7781")
    assert ("PERSON", "윤가람") in t
    assert not [v for k, v in types("과정: 생성형 AI 심화 | 강사명: 미정") if k == "PERSON"]


def test_person_stopwords():
    t = types("정책팀장 보고, 정보 담당 확인, 기획팀 주무관 회의, 교육 담당자 지정")
    assert not [v for k, v in t if k == "PERSON"]


def test_known_names_second_pass():
    t = types("최유진에게 전달", known_names=["최유진"])
    assert ("PERSON", "최유진") in t


def test_mask_text():
    text = "담당자: 박지훈 010-1234-5678 park@example.go.kr 900101-1234568"
    masked = mask_text(text, D.detect(text))
    assert "박*훈" in masked and "010-****-5678" in masked and "p***@example.go.kr" in masked
    assert "900101-1******" in masked and "1234568" not in masked


def test_pseudonymize_roundtrip_and_non_restorable():
    p = Pseudonymizer(D)
    sent = p.apply("담당자: 박지훈(010-1234-5678), 주민번호 900101-1234568")
    assert "박지훈" not in sent and "010-1234-5678" not in sent and "900101" not in sent
    assert "⟦인물_1⟧" in sent and "⟦휴대전화_1⟧" in sent
    reply = "⟦인물_1⟧ 담당자에게 ⟦휴대전화_1⟧ 로 연락하세요. 번호 ⟦주민번호_1⟧"
    restored = p.restore(reply)
    assert "박지훈" in restored and "010-1234-5678" in restored
    assert "900101-1******" in restored  # 주민번호는 복원하지 않고 마스킹
    # 같은 값은 같은 토큰
    assert p.apply("박지훈") == "⟦인물_1⟧"
