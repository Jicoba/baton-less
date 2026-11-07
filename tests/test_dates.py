"""일정 오탐 시험: 날짜처럼 보이지만 일정이 아닌 표현은 인수인계서·업무 달력에 들어가면 안 되고, 진짜 일정은 그대로 찾아야 한다."""
import datetime as dt

import pytest

from app.handover.dates import find_dates, supports
from app.handover.draft import Evidence, _year_window, ai_items
from app.handover.facts import Fact
from app.settings import get_settings
from tests.conftest import wait_job


def tasks(text: str) -> list[tuple[int, int | None]]:
    """일정으로 남는 (월, 일)."""
    return [(d.month, d.day) for d in find_dates(text) if d.month and not d.is_doc_date]


# 사용자가 실제로 겪은 오탐(2026-11-07)
@pytest.mark.parametrize("text", [
    "2/2",                                  # 사례 1: 슬래시로 나눈 값
    "(2/2)",
    "쪽 2/2",
    "개인정보보호법(시행 2024. 3. 15)",        # 사례 2: 법령 날짜
    "개인정보 보호법 [시행 2024. 3. 15.] [법률 제19234호, 2023. 3. 14., 일부개정]",
    "Kanana (2.1~8B)",                      # 사례 3: 버전·모델 크기의 범위
])
def test_reported_false_positives(text):
    assert tasks(text) == []


@pytest.mark.parametrize("text", [
    # 분수 · 쪽 번호 · 값 나열
    "1/2 보조", "자부담 1/2,", "3/4 분기 실적", "2/3 이상 출석", "1/10", "5/10 달성", "7/24 운영", "출석 5/20", "정원 25/30", "3/5 4/5 2/7",
    "p.3/15", "3/15쪽", "1/4분기",
    # 버전 · 모델 · 소수 · 수치 범위
    "EXAONE 3.5.", "exaone3.5-7.8b", "Gemma 4 12B", "버전 2.1.)", "v3.12", "Ver 2.5.", "모델 3.5.", "평점 4.5.", "표 3.2.", "그림 1.2,",
    "3.5~4.5%", "1.2~1.5배", "3.1~3.8GHz", "2.5~3.0억 원", "1.2-3.4", "2.1~2.8", "3.5~7.8", "평균 3.1~3.5 수준",
    # 번호 · 주소 · 파일 이름 · 생년월일
    "공고 제2024-12-15호", "2024-12-1456", "문서번호 2024-12-15-001", "https://a.kr/2024/03/15/news", "www.a.kr/2024.3.15", "회의록_2026-03-15.hwp",
    "생년월일 1985. 3. 15.", "(1999. 3. 15.)", "1999년 3월 15일",
    # 법령 · 규정 · 공문 인용
    "이 규정은 2024년 3월 15일부터 시행한다.", "부칙 <제1234호, 2024. 3. 15.>", "「개인정보 보호법」(2024. 3. 15.)", "2023. 3. 14. 일부개정", "2024. 1. 5. 제정",
    "행정안전부고시 제2024-10호(2024. 1. 5.)", "디지털혁신과-152(2026. 1. 15.)", "공문(2026. 1. 15.)", "운영지침(2024. 3. 15.)", "3월 15일 개정",
    # 문서 날짜 · 기준일
    "작성일 2026. 3. 15.", "최종 수정 3월 15일", "2024년 3월 말 기준", "10월 현재", "3월 15일자 공문", "Rev. 2024-03-15", "결재일자: 2026-01-15",
    # 이력 · 비교 · 공휴일
    "입사일 2024. 3. 1.", "2019년 3월 1일 임용", "지난 6월 보고", "작년 3월", "10월 대비", "광복절(8월 15일)", "3월 15일 기준",
    # 달처럼 보이는 말 · 표 머리 · 긴 사업 기간
    "3월분 급여", "5월호", "12월급", "1월 | 2월 | 3월 | 4월 | 5월 | 6월",
    "사업 기간은 2026년 1월부터 12월까지이며", "계약기간 2026. 1. 1. ~ 12. 31.",
    # 코드 검토에서 찾은 오탐
    "교육 3.5~4.5 시간", "회의 3.1~3.5 시간 소요", "교육 3.5~4.5", "교육 만족도 4.2~4.8", "재적 11/15", "찬성 10/12", "지방비 1/2~2/3 부담",
    "버전 26.1.2.", "13. 3. 1. 세부 계획", "14. 1. 2. 개요", "Python 3.12까지 지원", "수치 2.5까지 증가", "일자: 2026. 3. 15.", "3. 2. 보고서",
    "승인일자: 2024-03-01", "신청일자: 2025-06-07 | 처리일자: 2025-06-09", "구분 | 계약일자: 2026-01-02",  # 표의 지난 기록
])
def test_not_a_schedule(text):
    assert tasks(text) == [], text


@pytest.mark.parametrize("text,expected", [
    ("2026. 3. 15.(금)까지 제출", (3, 15)),
    ("2026년 3월 15일 회의", (3, 15)),
    ("2026-03-15 회의", (3, 15)),
    ("3월 15일 교육", (3, 15)),
    ("11. 2.까지", (11, 2)),
    ("(11. 2.)", (11, 2)),
    ("1. 26.", (1, 26)),
    ("3.15.(금)", (3, 15)),
    ("3.15.까지", (3, 15)),
    ("3/15까지 제출", (3, 15)),
    ("10/28까지 회신", (10, 28)),
    ("2/2까지 회신", (2, 2)),           # 분수처럼 생겨도 '까지'가 있으면 날짜
    ("3/15(금)", (3, 15)),
    ("일시: 2/2", (2, 2)),
    ("5/20 회의", (5, 20)),
    ("교재 납품 11/6", (11, 6)),
    ("대관 공문 회신 확인 (10/28까지", (10, 28)),
    ("- [ ] 11/5 3차 교육운영위원회 자료 준비", (11, 5)),   # 모의데이터 업무_TODO.md
    ("- [ ] 교재 130부 납품 확인 (11/6)", (11, 6)),
    ("3/15 강사 섭외 완료", (3, 15)),
    ("'24. 3. 15. 보고", (3, 15)),
    ("3. 16.~3. 27. 교육", (3, 16)),
    ("3. 16.~27.", (3, 16)),
    ("3.16~3.27 교육", (3, 16)),
    ("모집 3/16~3/27", (3, 16)),
    ("9월 중 교육", (9, None)),
    ("매년 6월 성과평가", (6, None)),
    ("3월 말까지 보고", (3, None)),
    ("개정 지침 2027. 1. 1. 시행 예정", (1, 1)),  # 앞으로 바뀌는 법령은 후임자가 챙길 일
    ("지침 개정 3월 15일까지 완료", (3, 15)),
    ("2027. 3. 1. 임용 예정", (3, 1)),
    ("5월부터 교육 시작", (5, None)),
    ("OECD 회의 3. 15.(월)", (3, 15)),
    ("신청 기간 3.16~3.27", (3, 16)),
    # 다른 낱말의 끝 글자는 앞말 규칙에 걸리지 않는다
    ("회의장 3. 15.(월)", (3, 15)), ("위원장 3. 15.(월) 보고", (3, 15)), ("과장 3. 15.까지 제출", (3, 15)), ("협조 3. 15.까지", (3, 15)),
    ("요청 사항 3. 15.까지 제출", (3, 15)), ("계약 3. 15.(월) 체결", (3, 15)), ("협약 3. 15.까지", (3, 15)), ("이번 3. 15.(월) 회의", (3, 15)),
    ("선정 결과 발표 3. 15.(월)", (3, 15)), ("일정표 3. 15.까지", (3, 15)), ("교육장 3. 16.~20.", (3, 16)), ("행사장 3. 16.~3. 20.", (3, 16)),
    # 행사 날짜는 문서 날짜가 아니다
    ("일자 2026. 3. 15. 회의", (3, 15)), ("개최일자 5월 20일", (5, 20)), ("납품일자 2026. 5. 10.", (5, 10)), ("행사 일자 5/20", (5, 20)), ("마감일자 3월 15일", (3, 15)),
    ("접수일 3월 15일까지", (3, 15)), ("보고일: 5월 10일까지", (5, 10)), ("시스템 업데이트 3월 15일 예정", (3, 15)), ("교육일자: 2026. 4. 2.", (4, 2)),
    # 법령 낱말이 들어 있어도 행사다
    ("4월 1일 개정 지침 설명회", (4, 1)), ("교육 시행 5월 1일", (5, 1)), ("제3호 안건 3월 15일 심의", (3, 15)), ("제2026-1호 3월 15일 회의", (3, 15)),
    ("현충일 추념식 6월 6일", (6, 6)), ("어린이날 행사 5월 5일", (5, 5)),
    ("3월 15일 임용자 교육", (3, 15)), ("6월 1일 승진자 과정", (6, 1)), ("12월 31일 퇴직자 교육", (12, 31)), ("3월 2일 입학식 준비", (3, 2)),
    # 강한 근거가 먼저다
    ("5/10 회의", (5, 10)), ("4/5 교육", (4, 5)), ("3/4 교육 예정", (3, 4)), ("6/7 출장", (6, 7)), ("9/10 납품 예정", (9, 10)), ("- 4/5 교육 준비", (4, 5)),
    ("11/5 인천 출장", (11, 5)), ("11/5 대회의실", (11, 5)), ("11/5 장관 보고", (11, 5)), ("11/5 개막식", (11, 5)), ("11/5 면접", (11, 5)), ("12/15 명예퇴직 교육", (12, 15)),
    ("ISP 3.15.까지 제출", (3, 15)), ("ISMS 3.15.(월) 심사", (3, 15)), ("Zoom 5/20 회의", (5, 20)),
    # 기간
    ("3.16(월)~3.20(금)", (3, 16)), ("10.1~10.5", (10, 1)), ("3.16~3.20", (3, 16)), ("교육 3.16~3.20, 수료율 90%", (3, 16)), ("3.2-3.6 접수", (3, 2)),
    # 표 칸 · 끝 점 없는 꼴 · 뒤에 오는 말
    ("3. 2. 회의", (3, 2)), ("회의 3. 2. 14:00", (3, 2)), ("3. 15. 까지", (3, 15)), ("3. 15.에 개최", (3, 15)), ("4. 1. 시행 예정", (4, 1)), ("3.15(월)", (3, 15)),
    ("12.31까지", (12, 31)), ("6. 30까지", (6, 30)), ("교육 일정 | 3. 2. | 대강당", (3, 2)), ("| 교육 | 3.2. | 담당 |", (3, 2)), ("회의 개최 | 3. 2. | 대강당", (3, 2)),
    ("3·6·9·12월 말까지 보고", (6, None)),
])
def test_real_schedules_stay(text, expected):
    assert expected in tasks(text), text


def test_range_keeps_both_ends():
    d = find_dates("2026.3.2.~3.6. 접수")[0]
    assert (d.month, d.day, d.end_month, d.end_day) == (3, 2, 3, 6)
    d = find_dates("행사장 3. 16.~3. 20.")[0]
    assert (d.day, d.end_day) == (16, 20)
    assert find_dates("3.16(월)~3.20(금)")[0].end_day == 20


def test_month_list_makes_one_mention_each():
    assert [d.month for d in find_dates("분기 보고 3·6·9·12월 말") if d.month] == [3, 6, 9, 12]
    assert [d.month for d in find_dates("보고 3월·6월·9월·12월") if d.month] == [3, 6, 9, 12]
    assert all(d.part == "말" for d in find_dates("분기 보고 3·6·9·12월 말"))


def test_doc_dates_explain_why():
    d = find_dates("개인정보보호법(시행 2024. 3. 15)")[0]
    assert d.is_doc_date and d.extra["skip"] == "법령"
    assert find_dates("작성일 2026. 3. 15.")[0].extra["skip"] == "문서 날짜"
    assert find_dates("생년월일 1985. 3. 15.")[0].extra["skip"] == "이력"


def test_month_plan_row_stays_but_header_row_does_not():
    assert len(tasks("1월 계획수립, 2월 모집, 3월 교육, 4월 평가, 5월 정산, 6월 보고")) == 6
    assert tasks("구분 | 1월 | 2월 | 3월 | 4월 | 5월 | 6월 | 7월") == []


def test_short_period_stays_and_range_merges():
    d = find_dates("2026. 9. 21.(월) ~ 10. 2.(금) 교육생 모집")[0]
    assert (d.month, d.day, d.end_month, d.end_day) == (9, 21, 10, 2)
    assert tasks("3월부터 5월까지 모집") == [(3, None), (5, None)]


def test_supports_checks_ai_dates_against_the_source():
    assert supports(["2026. 3. 15.(금)까지 제출"], 3, 15) == "task"
    assert supports(["3. 16.~3. 27. 교육"], 3, 20) == "task"          # 기간 안의 날
    assert supports(["개인정보보호법(시행 2024. 3. 15)"], 3, 15) == "doc"
    assert supports(["Kanana (2.1~8B)"], 2, 1) == ""                   # 날짜가 아니다
    assert supports(["2/2"], 2, 2) == ""
    assert supports(["9월 중 교육"], 9, None) == "task"
    assert supports(["위원회 개최일자 3월 15일"], 3, 15) == "task"     # 행사 날짜를 지우지 않는다
    assert supports(["회의 개최 | 3. 2. | 대강당"], 3, 2) == "task"
    assert supports(["분기 보고(3·6·9·12월)"], 6, None) == "task"
    assert supports(["3. 16.~5. 2. 교육"], 4, None) == "task"


def _evidence(text: str) -> Evidence:
    return Evidence(eid="E1", chunk_id=1, document_id=1, seg=0, label="1쪽", title="문서", rel_path="a.hwpx", kind="official", heading="", text=text)


def _schedule_section():
    return next(s for s in get_settings().handover.sections if s.builder == "schedule")


def test_ai_schedule_is_checked_against_the_source():
    """AI 가 법령 시행일을 옮기면 빼고, 원문에 없는 날짜면 '검증 필요'로 표시한다(모델 출력을 믿지 않는다)."""
    sec = _schedule_section()
    law = _evidence("개인정보보호법(시행 2024. 3. 15)에 따라 개인정보를 처리한다.")
    assert ai_items({"items": [{"text": "개인정보보호법 시행", "evidence": ["E1"], "month": 3, "day": 15}]}, [law], sec) == []
    model = _evidence("Kanana (2.1~8B) 모델을 검토한다.")
    out = ai_items({"items": [{"text": "Kanana 모델 검토", "evidence": ["E1"], "month": 2, "day": 1}]}, [model], sec)
    assert out and "unverified" in out[0]["flags"]
    # AI 가 자기 문장에 날짜를 써도 근거에 법령 날짜로만 있으면 뺀다
    law2 = _evidence("개인정보보호법(시행 2024. 3. 15.) 개정 대응")
    assert ai_items({"items": [{"text": "3월 15일 개인정보보호법 개정 대응", "evidence": ["E1"], "month": 3, "day": 15}]}, [law2], sec) == []
    # 몇 해 전의 일 · 먼 목표는 연간 일정이 아니다
    old = _evidence("2019. 3. 15. 위원회 회의 개최")
    assert ai_items({"items": [{"text": "위원회 회의", "evidence": ["E1"], "month": 3, "day": 15}]}, [old], sec) == []
    far = _evidence("2035년 3월 탄소중립 목표 달성")
    assert ai_items({"items": [{"text": "탄소중립 목표", "evidence": ["E1"], "month": 3}]}, [far], sec) == []
    # 반복하는 일의 대표 달은 표시하지 않는다
    quarterly = _evidence("분기별 실적을 보고한다.")
    out = ai_items({"items": [{"text": "분기별 실적 보고", "evidence": ["E1"], "month": 3, "recurrence": "quarterly"}]}, [quarterly], sec)
    assert out and "unverified" not in out[0]["flags"]
    real = _evidence("하반기 교육은 2026. 11. 16.(월)부터 운영한다.")
    out = ai_items({"items": [{"text": "하반기 교육 운영", "evidence": ["E1"], "month": 11, "day": 16}]}, [real], sec)
    assert out and "unverified" not in out[0]["flags"]


def test_future_line_does_not_wipe_this_years_schedule():
    """'2028년 준공 예정' 한 줄이 올해 일정을 지우면 안 된다."""
    today = dt.date(2026, 11, 7)
    facts = [Fact("event", 1, 0, None, "", "", {"year": y}) for y in (2026, 2026, 2028)]
    first, last = _year_window(facts, today)
    assert first <= 2026 <= last and 2028 <= last
    first, _ = _year_window([Fact("event", 1, 0, None, "", "", {"year": 2023})], today)
    assert first == 2022  # 예전 자료만 올린 프로젝트는 그 해를 기준으로


def test_false_dates_never_reach_handover_or_calendar(client):
    """올린 파일에 오탐 사례가 있어도 인수인계서·업무 달력에 들어가지 않고, 진짜 일정은 들어간다(전체 흐름)."""
    lines = [
        "자료 구분 2/2", "자부담 비율 1/2, 시군비 1/2", "분기 실적 3/4 분기", "페이지 7/24",
        "개인정보보호법(시행 2024. 3. 15)을 준수한다.", "「공공기록물 관리법」 [시행 2023. 7. 4.] [법률 제19234호, 2023. 1. 3., 일부개정]",
        "이 지침은 2025년 1월 2일부터 시행한다.", "검토 모델: Kanana (2.1~8B), EXAONE 3.5 (2.4~7.8B), Gemma 3.5.", "정확도 3.5~4.5% 개선",
        "작성일 2026. 2. 3.", "2026년 2월 말 기준 현황", "공고 제2026-4-9호", "생년월일 1985. 6. 7.", "사업 기간은 2026년 1월부터 12월까지이다.",
        "구분 | 1월 | 2월 | 3월 | 4월 | 5월 | 6월",
        "위원회 자료를 2026. 10. 13.(화)까지 제출한다.",
    ]
    pid = client.post("/api/projects", json={"name": "오탐 시험"}).json()["id"]
    body = "\n\n".join(lines).encode("utf-8")
    r = client.post(f"/api/projects/{pid}/files", files=[("files", ("메모.txt", body)), ("paths", (None, "메모.txt"))])
    assert r.status_code == 200, r.text
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"
    r = client.post(f"/api/projects/{pid}/handover/generate", json={"profile": "none"})
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    h = client.get(f"/api/projects/{pid}/handover").json()
    sched = next(s for s in h["content"]["sections"] if s["key"] == "schedule")["items"]
    dates = {(it["data"].get("month"), it["data"].get("day")) for it in sched if "missing" not in it["flags"]}
    assert dates == {(10, 13)}, [it["text"] for it in sched]
    cal = client.get(f"/api/projects/{pid}/calendar").json()
    assert {int(m) for m, items in cal["months"].items() if items} == {10}
    client.delete(f"/api/projects/{pid}")
