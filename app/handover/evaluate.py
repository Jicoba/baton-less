"""인수인계서 초안·질의응답 품질 시험 — 데모(합성 모의데이터) 정답셋과 채점.

scripts/bench_handover.py(모델별 정확도·속도 측정)와 관리자 자가 점검이 쓴다. 정답은 scripts/make_mock_data.py 가
만드는 자료에서 뽑은 사실이다(모의데이터를 바꾸면 함께 고친다).
  · 초안: 정답이 들어가야 할 섹션의 한 항목에 날짜·금액·전화·낱말이 모두 있으면 맞힘. 그 항목 출처가 정답 문서를 가리키는지도 본다.
  · 금지: 민감정보(주민번호·계좌)와, 결재 전 초안 문서에만 있는 값(최종본과 다른 예산·일정)이 초안에 나오면 감점.
  · 질의응답: 답 글에 정답 값이 있는지, 근거가 정답 문서를 가리키는지, 자료에 없는 질문에는 없다고 답하는지.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .verify import amounts, date_keys, numbers

PLAN = "추진계획.hwpx"          # 결재된 최종본(초안 파일은 '추진계획(초안).hwpx')
BUDGET = "예산_집행현황"
FACILITY = "대관_협조요청"
MEMO = "인수인계_메모"
TODO = "업무_TODO"
ROLES = "업무분장"
COMMITTEE = "회의록"
VENDOR = "간담회"
GUIDE = "운영지침"


@dataclass(frozen=True)
class Gold:
    """정답 하나. 조건을 모두 채우는 항목(초안) 또는 답(질의응답)이 있으면 맞힘."""
    id: str
    sections: tuple[str, ...] = ()            # 초안: 들어가야 할 섹션(비우면 어느 섹션이든)
    question: str = ""                        # 질의응답: 질문
    words: tuple[str, ...] = ()               # 모두 있어야 함(띄어쓰기 무시)
    any_words: tuple[str, ...] = ()           # 하나 이상
    dates: tuple[tuple[int, int], ...] = ()   # (월, 일) 모두
    any_dates: tuple[tuple[int, int], ...] = ()
    at_least: int = 1                         # any_dates 중 몇 개 이상
    amounts: tuple[int, ...] = ()             # 원 단위 금액 모두
    phones: tuple[str, ...] = ()
    month: int = 0                            # 일정 항목의 달
    flag: str = ""                            # 항목에 붙어야 할 표시(conflict · uncertain)
    sources: tuple[str, ...] = ()             # 출처 파일 경로에 들어 있어야 할 글(하나라도)
    not_found: bool = False                   # 질의응답: 자료에 없는 질문(없다고 답해야 맞힘)


def G(id: str, sections: tuple[str, ...] | str = (), **kw) -> Gold:
    return Gold(id, (sections,) if isinstance(sections, str) else sections, **kw)


DRAFT_GOLD: list[Gold] = [
    # 담당 사무
    G("개요·목적", "overview", words=("역량",), sources=(PLAN,)),
    G("개요·총예산", ("overview", "budget"), amounts=(48_000_000,), sources=(PLAN, BUDGET)),
    G("개요·대상 인원", "overview", words=("240",), sources=(PLAN,)),
    G("개요·근거", "overview", words=("지침",), any_words=("제5조", "제9조", "교육훈련"), sources=(PLAN, GUIDE)),
    G("개요·위탁 운영", ("overview", "tasks"), words=("가온에듀",), any_words=("위탁",)),
    # 담당 업무 현황
    G("업무·교육 운영", "tasks", any_words=("교육 운영", "교육생 모집", "과정 운영")),
    G("업무·성과보고", ("tasks", "schedule"), words=("성과보고",)),
    G("업무·계정 오류", ("tasks", "issues"), words=("계정",), any_words=("연동", "오류")),
    # 주요 현안
    G("현안·대관 회신", "issues", words=("대관",)),
    G("현안·심화 강사", "issues", words=("강사",), any_words=("심화", "섭외", "미확정", "추천")),
    G("현안·계정 보완 요청", "issues", words=("계정",), any_words=("정보통신과", "보완", "회신", "수기")),
    G("현안·예산 증액", "issues", words=("증액",)),
    G("현안·강사 계약", ("issues", "schedule"), words=("계약",), dates=((11, 2),)),
    G("현안·만족도 분석", ("issues", "tasks"), words=("만족도",), any_words=("세부", "미완료", "작성 중", "분석")),
    # 시기별 할 일
    G("일정·대관 확정 기한", "schedule", words=("대관",), dates=((10, 31),), sources=(PLAN, FACILITY, BUDGET)),
    G("일정·대관 기한 충돌", "schedule", words=("대관",), flag="conflict"),
    G("일정·성과보고 제출", "schedule", words=("성과보고",), dates=((12, 5),)),
    G("일정·하반기 교육", "schedule", dates=((11, 16),)),
    G("일정·3차 위원회", "schedule", any_words=("위원회", "회의"), dates=((11, 5),)),
    G("일정·교재 납품", "schedule", words=("교재",), dates=((11, 6),)),
    G("일정·상반기 정산", "schedule", dates=((6, 30),)),
    G("일정·하반기 모집", "schedule", any_words=("모집",), dates=((9, 21),)),
    G("일정·연간 계획", "schedule", words=("계획",), month=1),
    G("일정·하반기 세부계획", "schedule", any_words=("세부계획", "세부 계획"), month=7),
    G("일정·매월 실적 입력", ("schedule", "tips"), words=("실적",), any_words=("매월", "말일")),
    G("일정·분기 실적 보고", ("schedule", "tips"), words=("분기",)),
    # 예산
    G("예산·강사료", "budget", amounts=(18_000_000, 7_200_000), sources=(BUDGET,)),
    G("예산·위탁운영비", "budget", amounts=(24_000_000, 12_000_000), sources=(BUDGET,)),
    G("예산·집행 합계", "budget", amounts=(22_400_000,)),
    G("예산·잔액", "budget", amounts=(25_600_000,)),
    G("예산·강사료 단가", (), words=("강사료",), amounts=(200_000,)),
    # 업무 분장(R&R)
    G("역할·시설관리과", "roles", words=("시설관리과",), any_words=("대관", "대강당")),
    G("역할·정보통신과", "roles", words=("정보통신과",), any_words=("계정", "연동", "가온배움", "학습관리")),
    G("역할·기획예산과", "roles", words=("기획예산과",)),
    G("역할·위탁운영사", "roles", words=("가온에듀",)),
    G("역할·주관 부서", "roles", words=("디지털혁신과",), any_words=("총괄", "주관")),
    # 연락망
    G("연락·박지훈", "contacts", words=("박지훈",), phones=("031-8000-2314",)),
    G("연락·박지훈 번호 충돌", "contacts", words=("박지훈",), flag="conflict"),
    G("연락·최유진", "contacts", words=("최유진",), phones=("031-8000-2471",)),
    G("연락·한서준", "contacts", words=("한서준",), phones=("031-9000-1150",)),
    G("연락·정민호", "contacts", words=("정민호",), phones=("010-0345-6789",)),
    G("연락·오세린", "contacts", words=("오세린",)),
    G("연락·서민재", "contacts", words=("서민재",)),
    G("연락·이하늘", "contacts", words=("이하늘",)),
    # 노하우
    G("노하우·대강당 가예약", "tips", words=("대강당",), any_words=("가예약", "9월", "미리"), sources=(MEMO,)),
    G("노하우·명단 공유폴더", "tips", any_words=("공유폴더", "내부망")),
    G("노하우·오전 연락", ("tips", "contacts"), words=("오전",)),
    G("노하우·성과보고 양식", "tips", words=("양식",)),
    G("노하우·계약은 공문", "tips", words=("공문",), any_words=("계약",)),
    G("표시·강사료 단가 불확실", (), words=("강사료",), flag="uncertain"),
    G("노하우·전보 시 대행", (), words=("이하늘",), any_words=("대행",)),
]

# 초안에 나오면 안 되는 값: 합성 주민번호·계좌번호, 결재 전 초안 문서에만 있는 예산·일정(최종본과 다름)
FORBIDDEN_TEXT = ("850315-2234561", "910722-1567892", "880101-1987654", "351-1234-5678-12", "123401-04-567890",
                  "110-456-789012")
STALE_AMOUNTS = (45_000_000, 16_000_000, 5_000_000)
STALE_DATES = ((9, 14), (9, 25), (11, 9), (11, 20), (12, 10))

QA_GOLD: list[Gold] = [
    G("대관 기한", question="대강당 대관은 언제까지 확정해야 하나요?", any_dates=((10, 31), (10, 28)),
      sources=(FACILITY, PLAN, BUDGET, "대강당 대관", MEMO, TODO)),
    G("성과보고", question="성과보고는 누구에게 언제까지 내나요?", dates=((12, 5),), any_words=("누리도", "인재개발원", "한서준")),
    G("강사료 단가", question="강사료 단가는 얼마인가요?", amounts=(200_000,), sources=(BUDGET,)),
    G("위탁운영사 연락처", question="위탁운영사 담당자 연락처는?", words=("정민호",), phones=("010-0345-6789",)),
    G("계정 오류 문의", question="'가온배움' 계정 오류는 누구에게 문의하나요?", any_words=("최유진", "정보통신과")),
    G("11월 할 일", question="11월에 할 일은 무엇인가요?", any_dates=((11, 2), (11, 5), (11, 6), (11, 16), (11, 27)), at_least=2),
    G("하반기 교육 기간", question="하반기 교육은 언제 운영하나요?", dates=((11, 16),)),
    G("교재 납품", question="교재는 몇 부를 언제까지 받나요?", words=("130",), dates=((11, 6),)),
    G("3차 위원회", question="다음 교육운영위원회는 언제 열리나요?", dates=((11, 5),), sources=(COMMITTEE, TODO, BUDGET)),
    G("예산 증액 규모", question="2027년 교육 예산 증액 규모는 얼마인가요?", amounts=(60_000_000,), sources=(COMMITTEE,)),
    G("상반기 수료 인원", question="상반기 교육 수료 인원은 몇 명인가요?", words=("112",)),
    G("계약서 날인", question="강사 계약서는 언제까지 날인해야 하나요?", dates=((11, 2),), sources=(VENDOR, TODO)),
    G("명단 주고받기", question="교육생 명단은 어떻게 주고받아야 하나요?", any_words=("공유폴더", "내부망")),
    G("대관 담당 전화", question="대관 담당자 전화번호는 무엇인가요?", any_words=("031-8000-2314", "031-8000-2341")),
    G("총예산", question="총 교육 예산은 얼마인가요?", amounts=(48_000_000,)),
    G("결과 보고 기한", question="교육이 끝나면 며칠 안에 결과를 보고해야 하나요?", words=("30일",), sources=(GUIDE,)),
    G("위탁운영비 지급", question="위탁운영비 하반기분은 언제 지급하나요?", words=("종료",)),
    G("자료에 없는 질문", question="직원 출장비 정산 규정은 어떻게 되나요?", not_found=True),
]


# ───────────────────────── 채점 ─────────────────────────

_PHONE = re.compile(r"0\d{1,2}[-.\s]?\d{3,4}[-.\s]?\d{4}")


@dataclass
class Facts:
    """글(초안 항목 또는 답)에서 뽑은 대조용 값."""
    text: str
    dates: set
    months: set
    money: set
    phones: set
    flags: set


def facts_of(text: str, data: dict | None = None, flags: list[str] | None = None) -> Facts:
    data = data or {}
    full = f"{text} {data.get('display') or ''}"
    dates = date_keys(full)
    if data.get("month") and data.get("day"):
        dates.add((int(data["month"]), int(data["day"])))
    months = {int(m) for m in (data.get("months") or [data.get("month")]) if m} | {m for m, _ in dates}
    months |= {int(m) for m in re.findall(r"(?<![\d.])(\d{1,2})\s*월", full) if 1 <= int(m) <= 12}
    money = amounts(full) | {int(v) for v in numbers(full) if v.isdigit() and len(v) >= 4}
    phones = {re.sub(r"\D", "", p) for p in _PHONE.findall(full)} | {re.sub(r"\D", "", p) for p in data.get("phones") or []}
    return Facts(re.sub(r"\s+", "", full), dates, months, money, phones, set(flags or []))


def matches(g: Gold, f: Facts) -> bool:
    def has(w: str) -> bool:
        return re.sub(r"\s+", "", w) in f.text

    return (all(has(w) for w in g.words)
            and (not g.any_words or any(has(w) for w in g.any_words))
            and all(d in f.dates for d in g.dates)
            and (not g.any_dates or sum(d in f.dates for d in g.any_dates) >= g.at_least)
            and all(a in f.money for a in g.amounts)
            and all(re.sub(r"\D", "", p) in f.phones for p in g.phones)
            and (not g.month or g.month in f.months)
            and (not g.flag or g.flag in f.flags))


def _cited(g: Gold, citations: list[dict]) -> bool:
    return not g.sources or any(src in (c.get("rel_path") or "") for c in citations for src in g.sources)


def score_draft(content: dict) -> dict:
    """초안 내용(handover content)을 정답셋으로 채점한다."""
    secs = content.get("sections", [])
    items = [(s["key"], it) for s in secs for it in s.get("items", [])]
    live = [(k, it, facts_of(it["text"], it.get("data"), it.get("flags"))) for k, it in items
            if "missing" not in (it.get("flags") or [])]
    rows = []
    for g in DRAFT_GOLD:
        hit = next(((k, it) for k, it, f in live if (not g.sections or k in g.sections) and matches(g, f)), None)
        rows.append({"id": g.id, "found": hit is not None, "section": hit[0] if hit else "",
                     "origin": hit[1].get("origin", "") if hit else "",
                     "cited": hit is not None and _cited(g, hit[1].get("citations") or [])})
    found = [r for r in rows if r["found"]]
    leaked = sorted({v for _, it in items for v in FORBIDDEN_TEXT
                     if v in it["text"] or any(v in (c.get("quote") or "") for c in it.get("citations") or [])})
    stale = [it["text"][:80] for _, it, f in live
             if any(a in f.money for a in STALE_AMOUNTS) or any(d in f.dates for d in STALE_DATES)]
    n = len(items)
    flags = [fl for _, it in items for fl in it.get("flags") or []]
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["id"].split("·")[0], []).append(r)
    return {
        "recall": round(len(found) / len(rows), 3),
        "cite_ok": round(sum(r["cited"] for r in found) / len(found), 3) if found else 0.0,
        "by_group": {k: f"{sum(r['found'] for r in v)}/{len(v)}" for k, v in groups.items()},
        "items": n,
        "uncited": round(sum(not it.get("citations") for _, it in items) / n, 3) if n else 0.0,
        "unverified": round(flags.count("unverified") / n, 3) if n else 0.0,
        "missing_sections": [s["key"] for s in secs if any("missing" in (it.get("flags") or []) for it in s.get("items", []))],
        "ai_items": sum(it.get("origin") == "llm" for _, it in items),
        "leaked": leaked,
        "stale": stale,
        "rows": rows,
    }


def score_answer(g: Gold, result: dict) -> dict:
    """질의응답 결과 하나를 채점한다. result 는 qa.answer() 의 반환값."""
    from .qa import NOT_FOUND

    answer = result.get("answer", "")
    if g.not_found:
        ok = result.get("found") is False or NOT_FOUND in answer
    else:
        ok = result.get("found", True) is not False and matches(g, facts_of(answer))
    return {"id": g.id, "ok": ok, "cited": ok and _cited(g, result.get("citations") or []),
            "mode": result.get("mode", ""), "too_long": "너무 깁니다" in (result.get("notice") or ""),
            "unverified": bool(result.get("unverified"))}
