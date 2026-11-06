"""일정 표현 찾기(규칙): 문장 속 날짜·시기 표현을 월·일·반복 주기로 정리한다.

예) '2026. 3. 15.(금)까지 제출' → 3월 15일, 마감
    '매년 6월 성과평가'        → 6월, 매년
    '9월 중 하반기 교육'        → 9월 중
시행일자·작성일·관련 문서 인용 날짜는 할 일이 아니므로 is_doc_date 로 구분한다.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

_DOW = r"(?:\s?\([월화수목금토일](?:요일)?\))?"
_FULL = re.compile(rf"(?<!\d)(20\d{{2}})\s*[.\-/년]\s*(\d{{1,2}})\s*[.\-/월]\s*(\d{{1,2}})\s*(?:일|\.)?{_DOW}")
_MD_KO = re.compile(rf"(?<![\d.])(\d{{1,2}})\s*월\s*(\d{{1,2}})\s*일{_DOW}")
# '3. 15.(금)', '6. 30.까지', '(11. 2.)' — 개조식 번호('1. 2. 개요')와 헷갈리지 않게 뒤에 오는 말을 본다.
_MD_DOT = re.compile(r"(?<![\d.])(\d{1,2})\.\s?(\d{1,2})\.(?=\s?\([월화수목금토일]\)|까지|부터|\s?[~∼〜]|\)|,|\s?마감|\s?예정|\s?중|$)")
_MD_SLASH = re.compile(r"(?<![\d/.])(\d{1,2})/(\d{1,2})(?![\d/])(?=\s*(?:까지|에|일|\)|,|\s|$))")
_DOC_REF = re.compile(r"[가-힣A-Za-z]+-\d+\s*,\s*$")
_MD_RANGE_DOT = re.compile(r"(?<![\d.])(\d{1,2})\.\s?(\d{1,2})\.?\s?(?:\([월화수목금토일]\))?\s?[~∼〜-]\s?(?:(\d{1,2})\.\s?)?(\d{1,2})\.?")
_YM = re.compile(r"(?<!\d)(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(초|초순|상순|중순|중|하순|말)?(?!\s*\d)")
_MONTH = re.compile(r"(?<![\d.])(\d{1,2})\s*월\s*(초|초순|상순|중순|중|하순|말|말일)?(?![\d일])")
_YEARLY = re.compile(r"매년\s*(\d{1,2})\s*월")
_MONTHLY = re.compile(r"매월\s*(\d{1,2}\s*일|초|말|말일|첫째\s*주|마지막\s*주)?")
_QUARTER = re.compile(r"(분기별|매\s*분기|분기마다|분기\s*1회)")
_HALF = re.compile(r"(상반기|하반기|반기별|반기\s*1회)")
_WEEKLY = re.compile(r"매주\s*([월화수목금토일])요일")
_DEADLINE = re.compile(r"(까지|마감|기한|제출|완료\s*예정|회신\s*기한|신청\s*기간)")
_DOCDATE_CUE = re.compile(r"(시행일자|작성일|등록일|생산일자|기안일|보고일|기준일|일자\s*[:：]|기준일\s*[:：])\s*$")

PART_LABELS = {"초": "초", "초순": "초", "상순": "초", "중순": "중순", "중": "중", "하순": "말", "말": "말", "말일": "말"}
RECURRENCE_LABEL = {"yearly": "매년", "monthly": "매월", "quarterly": "분기", "half": "반기", "weekly": "매주", "once": ""}


@dataclass
class DateMention:
    month: int
    day: int | None = None
    year: int | None = None
    part: str = ""  # 초 | 중 | 중순 | 말
    recurrence: str = "once"  # once | yearly | monthly | quarterly | half | weekly
    deadline: bool = False
    end_month: int | None = None
    end_day: int | None = None
    text: str = ""
    start: int = 0
    end: int = 0
    is_doc_date: bool = False
    extra: dict = field(default_factory=dict)

    def display(self) -> str:
        s = ""
        if self.recurrence == "yearly":
            s += "매년 "
        if self.year and self.recurrence == "once":
            s += f"{self.year}년 "
        if self.month:
            s += f"{self.month}월"
        if self.day:
            s += f" {self.day}일"
        elif self.part:
            s += f" {self.part}"
        if self.end_day:
            s += f" ~ {self.end_month or self.month}월 {self.end_day}일"
        return s.strip() or RECURRENCE_LABEL.get(self.recurrence, "")


def _valid(m: int, d: int | None = None) -> bool:
    if not 1 <= m <= 12:
        return False
    if d is None:
        return True
    try:
        dt.date(2024, m, d)  # 윤년 기준
        return True
    except ValueError:
        return False


def find_dates(text: str) -> list[DateMention]:
    out: list[DateMention] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= s or a >= e for s, e in taken)

    def add(dm: DateMention) -> None:
        tail = text[dm.end: dm.end + 12]
        dm.deadline = dm.deadline or bool(_DEADLINE.match(tail.strip()) or _DEADLINE.search(tail[:8]))
        before = text[max(0, dm.start - 24): dm.start]
        # 시행일자 같은 문서 날짜, '(디지털혁신과-152, 2026. 1. 15.)' 같은 관련 문서 인용,
        # '(2026. 10. 15. 기준)', '(…, 2026. 10. 20. 작성)' 같은 작성·기준일은 할 일이 아니다.
        dm.is_doc_date = bool(_DOCDATE_CUE.search(before[-12:]) or _DOC_REF.search(before)
                              or re.match(r"\s*(기준|작성|현재|생산)", tail))
        out.append(dm)
        taken.append((dm.start, dm.end))

    for m in _FULL.finditer(text):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid(mo, d):
            add(DateMention(month=mo, day=d, year=y, text=m.group(0), start=m.start(), end=m.end()))
    for m in _MD_RANGE_DOT.finditer(text):
        if not free(m.start(), m.end()):
            continue
        mo, d = int(m.group(1)), int(m.group(2))
        emo = int(m.group(3)) if m.group(3) else mo
        ed = int(m.group(4))
        if _valid(mo, d) and _valid(emo, ed) and (emo, ed) >= (mo, d):
            add(DateMention(month=mo, day=d, end_month=emo, end_day=ed, text=m.group(0), start=m.start(), end=m.end()))
    for pattern in (_MD_KO, _MD_DOT, _MD_SLASH):
        for m in pattern.finditer(text):
            if not free(m.start(), m.end()):
                continue
            mo, d = int(m.group(1)), int(m.group(2))
            if _valid(mo, d):
                add(DateMention(month=mo, day=d, text=m.group(0), start=m.start(), end=m.end()))
    for m in _YM.finditer(text):
        if not free(m.start(), m.end()):
            continue
        y, mo = int(m.group(1)), int(m.group(2))
        if _valid(mo):
            add(DateMention(month=mo, year=y, part=PART_LABELS.get(m.group(3) or "", ""), text=m.group(0),
                            start=m.start(), end=m.end()))
    for m in _YEARLY.finditer(text):
        mo = int(m.group(1))
        if _valid(mo):
            # '매년 6월' 뒤에 오는 '6월'은 같은 표현이므로 함께 차지한다.
            dm = DateMention(month=mo, recurrence="yearly", text=m.group(0), start=m.start(), end=m.end())
            part = _MONTH.match(text, m.start(1))
            if part and part.group(2):
                dm.part = PART_LABELS.get(part.group(2), "")
                dm.end = part.end()
            if free(dm.start, dm.end):
                add(dm)
    for m in _MONTH.finditer(text):
        if not free(m.start(), m.end()):
            continue
        mo = int(m.group(1))
        if not _valid(mo):
            continue
        # 'n개월', '3월분' 같은 표현 제외
        nxt = text[m.end(): m.end() + 1]
        if nxt in ("분", "부", "호") or text[max(0, m.start() - 1): m.start()] in ("개",):
            continue
        add(DateMention(month=mo, part=PART_LABELS.get(m.group(2) or "", ""), text=m.group(0), start=m.start(), end=m.end()))

    # 반복 주기 표현(날짜와 별개로 붙는 수식어)
    rec = None
    if _QUARTER.search(text):
        rec = "quarterly"
    elif _HALF.search(text) and re.search(r"(반기별|반기\s*1회)", text):
        rec = "half"
    elif _MONTHLY.search(text):
        rec = "monthly"
    elif "매년" in text or "연례" in text or "정기" in text:
        rec = "yearly"
    if rec:
        for dm in out:
            if dm.recurrence == "once" and not dm.is_doc_date:
                dm.recurrence = rec
    # 같은 달의 구체적인 날짜가 있으면 '3월' 같은 월만 있는 표현은 중복이므로 뺀다(예: '시기: 3월 | … 3. 16.~3. 27.').
    dated_months = {dm.month for dm in out if dm.day and not dm.is_doc_date}
    out = [dm for dm in out if dm.day or dm.part or dm.month not in dated_months or dm.recurrence != "once"]
    # '매월 말일까지' 같은 매월 반복은 다른 날짜와 함께 있어도 따로 남긴다.
    mm = _MONTHLY.search(text)
    if out and mm and mm.group(1) and not any(dm.recurrence == "monthly" for dm in out):
        out.append(DateMention(month=0, recurrence="monthly", part=PART_LABELS.get(mm.group(1).strip(), ""),
                               text=mm.group(0), start=mm.start(), end=mm.end(),
                               deadline=bool(_DEADLINE.search(text[mm.end(): mm.end() + 6]))))
    if not out:
        if w := _WEEKLY.search(text):
            out.append(DateMention(month=0, recurrence="weekly", text=w.group(0), start=w.start(), end=w.end(),
                                   extra={"weekday": w.group(1)}))
        elif (mm := _MONTHLY.search(text)) and mm.group(1):
            out.append(DateMention(month=0, recurrence="monthly", text=mm.group(0), start=mm.start(), end=mm.end()))
        elif q := _QUARTER.search(text):
            out.append(DateMention(month=0, recurrence="quarterly", text=q.group(0), start=q.start(), end=q.end()))
    out.sort(key=lambda d: d.start)
    # '2026. 9. 21.(월) ~ 10. 2.(금)' 처럼 두 날짜가 물결표로 이어지면 기간 하나로 합친다.
    merged: list[DateMention] = []
    for dm in out:
        prev = merged[-1] if merged else None
        if (prev and prev.day and dm.day and prev.end_day is None and dm.year in (None, prev.year)
                and text[prev.end:dm.start].strip() in ("~", "∼", "〜", "-", "–")):
            prev.end_month, prev.end_day, prev.end = dm.month, dm.day, dm.end
            prev.text = text[prev.start:dm.end]
            prev.deadline = prev.deadline or dm.deadline
            continue
        merged.append(dm)
    return merged


def sentence_around(text: str, start: int, end: int, limit: int = 160) -> str:
    """날짜 표현이 들어 있는 문장(또는 표 행)을 돌려준다."""
    if len(text) <= limit:
        return text.strip()
    left = max(text.rfind("\n", 0, start), text.rfind(". ", 0, start), text.rfind("다.", 0, start))
    rights = [p for p in (text.find("\n", end), text.find(". ", end), text.find("다.", end)) if p != -1]
    right = min(rights) if rights else len(text)
    sent = text[left + 1 if left >= 0 else 0: right + (2 if right < len(text) else 0)].strip()
    if len(sent) > limit:
        a = max(0, start - limit // 2)
        sent = ("…" if a > 0 else "") + text[a: a + limit].strip() + "…"
    return sent


def display_of(month: int | None, day: int | None, recurrence: str = "once", part: str = "") -> str:
    """AI 가 준 월·일·주기를 화면 표시 글로 만든다."""
    if not month:
        return RECURRENCE_LABEL.get(recurrence, "")
    s = f"{RECURRENCE_LABEL.get(recurrence, '')} {month}월".strip()
    if day:
        return f"{s} {day}일"
    return f"{s} {part}".strip()


def next_occurrence(month: int, day: int | None, start: dt.date, year: int | None = None) -> dt.date | None:
    """시기별 할 일의 (월, 일)을 start(인계일) 뒤 처음 오는 날짜로. 일이 없으면 그달 1일.
    연도가 적힌 한 번뿐인 일이 이미 지났으면 None(해마다 하는 일은 다음 해로 넘긴다)."""
    try:
        when = dt.date(year or start.year, month, day or 1)
    except ValueError:
        return None
    if when < start:
        if year:
            return None
        when = when.replace(year=when.year + 1)
    return when


def is_finished(text: str) -> bool:
    """이미 끝난 일로 적힌 항목('(완료) …')."""
    return text.lstrip().startswith("(완료)")


NEAR_DAYS = 92  # 연도 없는 날짜가 이만큼 안쪽이면 해를 넘겨 본다


def _yearless(month: int, day: int | None, today: dt.date) -> dt.date:
    """연도 없는 날짜를 오늘에 맞춘다. 12월에 읽는 '1월 15일'은 내년, 1월에 읽는 '12월 20일'은 지난해로 보고,
    그보다 먼 날은 올해로 본다(11월에 읽는 '3월 15일'은 올해의 지난 일)."""
    when = dt.date(today.year, month, day or 1)
    if when < today and (when.replace(year=when.year + 1) - today).days <= NEAR_DAYS:
        return when.replace(year=when.year + 1)
    if when > today and (today - when.replace(year=when.year - 1)).days <= NEAR_DAYS:
        return when.replace(year=when.year - 1)
    return when


def upcoming(month: int, day: int | None, recurrence: str, year: int | None, today: dt.date) -> dt.date | None:
    """달력 파일·후임자 홈에 넣을 날짜: 오늘부터 처음 오는 날. 한 번뿐인 일이 지났으면 None(내년으로 넘기지 않는다).
    반복하는 일은 다음 차례로 넘긴다. 일이 없는 일(11월 중)은 그달 안에는 남긴다."""
    try:
        this_month = not day and (year or today.year, month) == (today.year, today.month)
        if this_month:
            return dt.date(today.year, month, 1)
        if (recurrence or "once") != "once":
            return next_occurrence(month, day, today)
        when = dt.date(year, month, day or 1) if year else _yearless(month, day, today)
    except ValueError:
        return None
    return when if when >= today else None


def overdue_date(month: int, day: int | None, recurrence: str, year: int | None, today: dt.date, within: int = 60) -> dt.date | None:
    """기한이 지난 한 번뿐인 일의 날짜(최근 within 일 안). 그 밖은 None."""
    if not day or (recurrence or "once") != "once":
        return None
    try:
        when = dt.date(year, month, day) if year else _yearless(month, day, today)
    except ValueError:
        return None
    return when if 0 < (today - when).days <= within else None
