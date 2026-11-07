"""일정 표현 찾기(규칙): 문장 속 날짜·시기 표현을 월·일·반복 주기로 정리한다.

예) '2026. 3. 15.(금)까지 제출' → 3월 15일, 마감
    '매년 6월 성과평가'        → 6월, 매년
    '9월 중 하반기 교육'        → 9월 중

두 단계로 거른다.
1) 날짜가 아닌 숫자는 처음부터 잡지 않는다: 분수·쪽 번호(2/2), 소수·버전·모델 크기(3.5, 2.1~8B, 3.5~4.5%), 번호(제2024-12-15호), 주소·파일 이름.
2) 날짜는 맞지만 할 일이 아니면 is_doc_date 로 표시한다(extra["skip"] 에 까닭): 법령 시행·개정일, 문서 작성일·기준일, 인용한 공문,
   생년월일·임용일 같은 이력, 비교 기준('지난 6월', '10월 대비'), 공휴일, 긴 사업 기간, 표 머리의 달 나열.
   '2027. 1. 1. 시행 예정'·'개정 3월 15일까지'처럼 앞으로 할 일은 남긴다.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

_DOW = r"(?:\s?\([월화수목금토일](?:요일)?\))?"
_NOT_IN_NUMBER = r"(?<![0-9A-Za-z_.\-/])"  # 다른 숫자·영문 낱말·경로에 붙은 숫자가 아니다(한글 뒤는 괜찮다: '기한3.15.')
_FULL = re.compile(rf"(?<![0-9A-Za-z_])((?:19|20)\d{{2}})\s*[.\-/년]\s*(\d{{1,2}})\s*[.\-/월]\s*(\d{{1,2}})(?!\d)\s*(?:일|\.)?{_DOW}")
# '24. 3. 15. — 달이 13 이상일 수 없으니 앞 수는 연도다
_SHORT_YEAR = re.compile(rf"{_NOT_IN_NUMBER}(['’]?)(\d{{2}})\.\s?(\d{{1,2}})\.\s?(\d{{1,2}})\.(?!\d){_DOW}")
_MD_KO = re.compile(rf"(?<![\d.])(\d{{1,2}})\s*월\s*(\d{{1,2}})\s*일{_DOW}")
# '3. 15.' · '3.15.' · '12.31' — 개조식 번호·소수와 모양이 같아 _dot_is_date 가 앞뒤 말을 본다.
_MD_DOT = re.compile(rf"{_NOT_IN_NUMBER}(\d{{1,2}})\.(\s?)(\d{{1,2}})(\.?)(?![\d.]){_DOW}")
_DOT_STRONG = re.compile(r"\s?\([월화수목금토일]|\s?까지|\s?부터|\s?[~∼〜]|\s?마감|\s?예정")
_EVENT_NOUN = r"(?:회의|교육|행사|개최|출장|납품|보고|공고|접수|신청|설명회|워크숍|점검|심사|평가|면담|방문|간담회|연수|시험|발표|제출)(?!서|록|비|료)"
_DOT_FOLLOW = re.compile(rf"\)|,|\s*\||\s?중|\s*$|에(?=\s|$)|\s+\d{{1,2}}:\d{{2}}|\s+(?:시행|개정|제정|공포|폐지)|\s+{_EVENT_NOUN}")
_DOT_STRONG_NO_DOT = re.compile(r"\s?\([월화수목금토일]|\s?까지|\s?부터|\s?마감|\s?예정")  # 끝 점이 없으면 물결표는 근거가 아니다('3.5~4.5%')
_MD_SLASH = re.compile(rf"{_NOT_IN_NUMBER}(\d{{1,2}})/(\d{{1,2}})(?![\d/])")
_MD_RANGE_DOT = re.compile(rf"{_NOT_IN_NUMBER}(?P<m1>\d{{1,2}})\.(?P<sp>\s?)(?P<d1>\d{{1,2}})(?P<dot1>\.?)\s?(?P<dow>\([월화수목금토일](?:요일)?\))?\s?(?P<sep>[~∼〜\-–])\s?"
                           rf"(?:(?P<m2>\d{{1,2}})\.\s?)?(?P<d2>\d{{1,2}})(?P<mark>\.|일)?(?!\d){_DOW}")
_MD_RANGE_SLASH = re.compile(rf"{_NOT_IN_NUMBER}(\d{{1,2}})/(\d{{1,2}})\s?(?:\([월화수목금토일](?:요일)?\))?\s?[~∼〜]\s?(?:(\d{{1,2}})/)?(\d{{1,2}})(일)?(?![\d/]){_DOW}")
_YM = re.compile(r"(?<![0-9A-Za-z_])((?:19|20)\d{2})\s*년\s*(\d{1,2})\s*월\s*(초|초순|상순|중순|중|하순|말)?(?!\s*\d)")
_MONTH = re.compile(r"(?<![\d.])(\d{1,2})\s*월\s*(초|초순|상순|중순|중|하순|말|말일)?(?![\d일])")
# '3·6·9·12월 말', '3월·6월·9월·12월' — 달마다 일정 하나
_MONTH_LIST = re.compile(r"(?<![\d.])\d{1,2}(?:월)?(?:\s*[·ㆍ,]\s*\d{1,2}(?:월)?)*\s*[·ㆍ,]\s*\d{1,2}월\s*(초|초순|상순|중순|중|하순|말|말일)?(?![\d일])")
_YEARLY = re.compile(r"매년\s*(\d{1,2})\s*월")
_MONTHLY = re.compile(r"매월\s*(\d{1,2}\s*일|초|말|말일|첫째\s*주|마지막\s*주)?")
_QUARTER = re.compile(r"(분기별|매\s*분기|분기마다|분기\s*1회)")
_HALF = re.compile(r"(상반기|하반기|반기별|반기\s*1회)")
_WEEKLY = re.compile(r"매주\s*([월화수목금토일])요일")
_DEADLINE = re.compile(r"(까지|마감|기한|제출|완료\s*예정|회신\s*기한|신청\s*기간)")

# ── 1) 날짜가 아닌 숫자 ──
_VERSION_BEFORE = re.compile(r"(?:(?<![A-Za-z])[vV](?:er(?:sion)?)?\.?|버전|릴리[스즈]|[Rr]elease|모델|[Mm]odel|개정판)\s*$")
_LATIN_WORD_BEFORE = re.compile(r"[A-Za-z][A-Za-z0-9\-_]*\s*[(\[]?\s*$")  # 'EXAONE 3.5', 'Kanana (2.1~8B)'
# 앞말: 다른 낱말의 끝 글자는 아니다('회의장 3. 15.', '협조 3. 15.', '계약 3. 15.', '일정표 3. 15.', '이번 3. 15.' 은 날짜)
_REF_BEFORE = re.compile(r"(?:(?<![가-힣])(?:표|그림|도표|사진|부록|별표|별지|붙임|참고|제|장|절|항|조|번|쪽|페이지|점수|평점|평균|비율|등급|약|최대|최소)|[Pp]\.|[Pp]age)\s*$")
# 뒷말(단위): 붙어 있거나, 띄었으면 분명한 단위만('3.5~4.5 시간'). 띈 낱말의 첫 글자로 판단하지 않는다('3.16~3.20 대강당').
_UNIT_AFTER = re.compile(r"\s?[%％]|[A-Za-z]{1,4}\b|(?:배|억|만(?!료)|천|백|원|점(?!검)|명|인(?!사)|개(?!최)|건|회(?!의)|대(?!관|상)|위(?!원|탁)|시간|분(?!기)|초|년|개월|주(?!관|간)|호|차|쪽|등(?!록))"
                         r"|\s+(?:시간|개월|주일|년|억|만\s*원|천\s*원|원|배|점|퍼센트|명)(?![가-힣])")
_DATE_WORD = re.compile(r"일정|기간|접수|신청|교육|모집|행사|운영|예정|까지|부터|회의|공고|일시|일자|날짜|제출|마감|개최|출장|납품|보고|점검|시기|연수|설명회|워크숍|심사")
_MEASURE_WORD = re.compile(r"평균|비율|점수|평점|증가|감소|수치|등급|성장|규모|용량|크기|배율|버전|모델|사양|성능|정확도|속도|만족도|달성률|율\s|%")
_FILE_AFTER = re.compile(r"[^\s|,;]{0,30}\.(?:hwpx?|pdf|xlsx?|xlsm|docx?|pptx?|odt|zip|txt|md|csv|eml|jpe?g|png)\b", re.I)
_URL_BEFORE = re.compile(r"(?:https?://|www\.)\S*$|[\\/][^\s\\/]*$")
_SLASH_ANY = re.compile(r"\d+/\d+")
_SLASH_STRONG_AFTER = re.compile(r"\s*(?:\([월화수목금토일](?:요일)?\)|까지|부터|마감|기한|제출|회신)")
_SLASH_LABEL_BEFORE = re.compile(r"(?:일시|일자|날짜|기한|마감|일정|시기|기간|회의일|행사일|개최일|제출일|회신일)\s*[:：]?\s*$")
_SLASH_NOUN_AFTER = re.compile(rf"\s*(?:{_EVENT_NOUN}|예정|일정)")
_SLASH_UNIT_ATTACHED = re.compile(r"(?:쪽|페이지|면|매|장|점|명|인|개|건|회|대|[A-Za-z])(?![가-힣])")
_SLASH_WORD_AFTER = re.compile(r"\s*(?:쪽|페이지|분기|이상|이하|이내|미만|초과|수준|비율|부담|정도|%|％)")
_SLASH_NOT_BEFORE = re.compile(r"(?:쪽|페이지|[Pp]\.?|[Pp]age|자부담|부담|비율|지분|분담|출석|참석|재적|찬성|반대|득표|성원|정원|인원|점수|달성|합계|총)\s*[:：]?\s*[(\[]?\s*$")
_LINE_START = re.compile(r"(?:^|\n)\s*(?:[-*•○□·]\s*)?(?:\[[ xX]?\]\s*)?$")  # 할 일 목록의 맨 앞: '- [ ] 11/5 위원회 자료 준비'
_SLASH_WEAK_AFTER = re.compile(r"\s*(?:$|에|일|\)|,)")
_HANGUL = re.compile(r"[가-힣]")

# ── 2) 날짜는 맞지만 할 일이 아닌 것 ──
_LAW_WORDS = r"시행|공포|제정|전부\s*개정|일부\s*개정|타법\s*개정|개정|폐지"
_LAW_BEFORE = re.compile(rf"(?P<open>[\[(<〈]\s*)?(?:{_LAW_WORDS}|발령)\s*[:：]?\s*(?P<close>[\[(<〈])?\s*$")
_LAW_AFTER = re.compile(rf"\s*[.,)\]>〉]*\s*(?:부터\s*)?(?:{_LAW_WORDS})")
# 연도 없는 날짜는 법령 낱말로 문장이 끝날 때만('3월 15일 개정'). '4월 1일 개정 지침 설명회'·'3월 1일 시행 교육'은 행사다.
_LAW_AFTER_END = re.compile(rf"\s*[.,)\]>〉]*\s*(?:부터\s*)?(?:{_LAW_WORDS})(?:일|한다|합니다|함|됨|된다|되었|되어|하였|했)?\s*(?:$|[,.)\]>〉|\[])")
_PLANNED = re.compile(r"\s*[.,)\]>〉]*\s*(?:부터\s*)?(?:[가-힣]{1,8}\s*)?(?:예정|계획)")  # '시행 예정', '업데이트 예정' — 앞으로 할 일
_LAW_NUMBER = re.compile(r"제\s*[\d\-]+\s*호\s*[,(\[<〈]\s*$")  # '[법률 제19234호, 2023. 3. 14.', '제2024-123호(2024. 3. 15.)'. '제3호 안건 3월 15일'은 아니다
_LAW_NAME = re.compile(r"(?:[가-힣]{2,}(?:법|법률|시행령|시행규칙|조례|규칙|규정|훈령|예규|고시|지침|요령|세칙|협약|가이드라인|편람)|」)\s*[(\[<〈]\s*$")
_ADDENDUM = re.compile(r"부칙\s*[<〈(\[]?[^>〉)\]]{0,20}$")
# 문서 자체의 날짜만. '개최일자'·'납품일자'·'마감일자'·'교육일자'는 일정이다.
_DOCDATE_CUE = re.compile(r"(?:시행일자?|작성일자?|등록일자?|생산일자|기안일자?|결재일자?|접수일자?|발송일자?|보고일자?|기준일자?|수정일자?|변경일자?|개정일자?|제정일자?|"
                          r"발행일자?|발간일자?|게시일자?|배포일자?|생성일자?|갱신일자?|최종\s*수정|최종\s*갱신|문서\s*일자|작성\s*[:：]|"
                          r"[Rr]ev\.?|[Dd]ate\s*[:：])\s*[:：]?\s*[(\[]?\s*$")
# 표·머리의 '○○일자:' 칸은 기록이다('승인일자:', '신청일자:', '일자:'). 행사를 뜻하는 말이 있을 때만 일정으로 본다('회의일자:', '납품일자:').
_DOC_FIELD = re.compile(r"([가-힣]{0,8})\s*일자\s*[:：]\s*$")
_EVENT_FIELD = re.compile(r"개최|회의|교육|행사|마감|납품|제출|시험|면접|출장|모집|공고|심사|평가|연수|설명회|착수|예정")
_DOC_REF = re.compile(r"[가-힣A-Za-z]+-\d+\s*[,(]\s*$")
_DOC_PAREN = re.compile(r"(?:공문|보도자료|기사|논문|회의록|공고문|통보문|통지서)\s*[(\[]\s*$")
_DOC_AFTER = re.compile(r"\s*[.,)\]]*\s*(?:기준|현재|작성(?!\s*(?:예정|필요))|생산|결재(?!\s*(?:예정|필요))|발행|게재|보도|자\s*(?:공문|문서|보고|발령|임용|인사|보도|기사|통보|시행)|자로|자$)")
_PERSON_BEFORE = re.compile(r"(?:생년월일|출생일?|생일|입사일?|임용일?|채용일?|전입일?|전출일?|퇴직일?|퇴사일?|승진일?|졸업일?|입학일?|취득일?|발령일?)\s*[:：]?\s*$")
_PERSON_AFTER = re.compile(r"\s*[.,)\]]*\s*(?:출생|생(?![가-힣])|입사|임용|채용|전입|전출|퇴직|퇴사|승진|졸업|입학|취득|발령)(?!\s*(?:자|식|예정|계획|필요|공고|시험|면접|심사|대상|교육|과정|준비))")
_PAST_BEFORE = re.compile(r"(?:지난|작년|전년도?|지난해|재작년|당시|과거|직전)\s*$")
_COMPARE_AFTER = re.compile(r"\s*(?:말\s*|초\s*)?(?:대비|보다|기준|현재|에\s*비해|비교)")
_HOLIDAY = re.compile(r"대체\s*공휴일|공휴일|광복절|개천절|한글날|삼일절|제헌절|현충일|어린이날|부처님\s*오신\s*날|성탄절|크리스마스|설날|신정|추석")
_HOLIDAY_EVENT = re.compile(r"행사|기념식|추념식|경축식|교육|회의|훈련|점검|근무|당직|비상|제출|보고")  # '현충일 추념식 6월 6일'은 할 일이다
_PERIOD_CUE = re.compile(r"(?:사업|협약|임차|위탁|임기|유효|보존|운영|계약|과업|용역)\s*기간")
_MONTH_NOT_DATE_AFTER = set("분부호급세령간별차")  # 3월분 · 3월호 · 월급 · 월세 · 월령 · 월간 · 월별 · 월차
LONG_PERIOD_DAYS = 120   # 사업·계약 기간처럼 이만큼 긴 기간은 그날 할 일이 아니다
LONG_PERIOD_MONTHS = 5   # '1월부터 12월까지'
MONTH_LIST_MIN = 5       # 한 줄에 달만 이만큼 늘어서면 표 머리다
RECENT_SHORT_YEARS = range(20, 40)  # 작은따옴표 없는 '24. 3. 15.' 로 볼 연도(그 밖은 '14. 1. 2. 개요' 같은 번호)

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
    is_doc_date: bool = False  # 날짜는 맞지만 할 일이 아니다(까닭은 extra["skip"])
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


def _date_word_near(text: str, start: int, end: int) -> bool:
    return bool(_DATE_WORD.search(text, max(0, start - 40), end + 40))


def _measure_near(text: str, start: int, end: int) -> bool:
    """수치를 뜻하는 말이 숫자 바로 곁에 있다('교육 만족도 4.2~4.8'). 멀리 있는 말은 보지 않는다('교육 3.16~3.20, 수료율 90%')."""
    return bool(_MEASURE_WORD.search(text[max(0, start - 12):end + 3]))


def _in_address(text: str, start: int, end: int) -> bool:
    """주소·경로·파일 이름 속 숫자('…/2024/03/15/…', '회의록_2026-03-15.hwp')."""
    return bool(_URL_BEFORE.search(text[max(0, start - 60):start]) or _FILE_AFTER.match(text, end))


def _full_is_date(text: str, m: re.Match) -> bool:
    """'제2024-12-15호', '2024-12-15-001', '2024.3.1.2', 'v2024.3.15', 파일 이름은 날짜가 아니다."""
    before = text[max(0, m.start() - 60):m.start()]
    if _in_address(text, m.start(), m.end()) or re.search(r"[A-Za-z가-힣]_$", before):
        return False
    tail = text[m.end():m.end() + 2]
    if tail[:1].isdigit() or re.match(r"[\-_]\d", tail) or tail[:1] == "호":
        return False
    return not re.search(r"제\s*$", before)


def _dot_is_date(text: str, m: re.Match, after_date: bool) -> bool:
    """'3. 15.' · '3.15.' · '12.31' 꼴. 강한 근거(요일·까지·부터·물결표)를 먼저 보고, 없으면 앞뒤 말로 판단한다.
    소수·버전('EXAONE 3.5.', '평점 4.5.', 'Python 3.12까지')과 개조식 번호('1. 2. 개요')는 날짜가 아니다.
    after_date: 바로 앞에 찾은 날짜와 물결표가 있다('2026.3.2.~3.6.' 의 끝 날짜)."""
    spaced, dot = m.group(2), m.group(4)
    before = text[max(0, m.start() - 16):m.start()]
    end = m.end()
    if _VERSION_BEFORE.search(before):
        return False
    if after_date:
        return True
    has_dow = text[m.end(3) + len(dot):end].strip() != ""
    if not dot:  # 끝에 점이 없으면 소수와 똑같다 — 강한 근거가 있어야 한다('12.31까지', '3.15(월)', '6. 30까지')
        strong = has_dow or bool(_DOT_STRONG_NO_DOT.match(text, end))
        return strong and not _LATIN_WORD_BEFORE.search(before) and not _measure_near(text, m.start(), end)
    if has_dow or _DOT_STRONG.match(text, end):
        return True
    if _REF_BEFORE.search(before):
        return False
    if spaced:
        return bool(_DOT_FOLLOW.match(text, end))
    return bool(not _LATIN_WORD_BEFORE.search(before) and _DOT_FOLLOW.match(text, end)
                and _date_word_near(text, m.start(), end) and not _measure_near(text, m.start(), end))


def _dot_range_is_date(text: str, m: re.Match) -> bool:
    """'3. 16.~27.', '3.16(월)~3.20(금)', '3.16~3.27', '10.1~10.5' 는 기간. 'Kanana (2.1~8B)', '3.5~4.5%', '1.2-3.4', '교육 3.5~4.5 시간' 은 아니다."""
    before = text[max(0, m.start() - 16):m.start()]
    if _VERSION_BEFORE.search(before) or _REF_BEFORE.search(before):
        return False
    mark, sep = m.group("mark"), m.group("sep")
    if m.group("dow") or mark == "일":
        return True
    tight = not m.group("sp") and not m.group("dot1")
    if tight and _LATIN_WORD_BEFORE.search(before):
        return False
    if not mark and _UNIT_AFTER.match(text, m.end()):
        return False
    if not tight:
        return sep not in "-–" or bool(m.group("dot1"))
    if mark:  # '3.16~3.27.' — 끝에 점이 붙은 소수는 드물다
        return True
    # 여기부터 '3.16~3.27': 소수 범위와 모양이 같다
    if _measure_near(text, m.start(), m.end()):
        return False
    m1, d1, d2 = int(m.group("m1")), int(m.group("d1")), int(m.group("d2"))
    m2 = int(m.group("m2")) if m.group("m2") else m1
    word = _date_word_near(text, m.start(), m.end())
    if sep in "-–":
        return m1 == m2 and word
    if m1 != m2:  # 달을 넘는 기간은 월말에서 이어질 때만('3.30~4.3'). '3.5~4.5' 는 소수 범위다
        return d1 >= 20 and d2 <= 10
    return d2 >= 10 or m1 >= 10 or word  # 같은 달: 두 자리면 날짜 쪽('3.16~3.20'), '2.1~2.8' 은 일정을 뜻하는 말이 있어야 한다


def _slash_is_date(text: str, m: re.Match, slashes: int) -> bool:
    """슬래시는 분수·쪽 번호·값 나열과 생김새가 같다. '2/2', '1/2 보조', '쪽 3/15', '7/24 운영', '찬성 10/12' 는 날짜가 아니고
    '3/15까지', '3/15(금)', '일시: 3/15', '5/10 회의', '11/5 인천 출장', '교재 납품 11/6' 은 날짜다. 강한 근거부터 본다."""
    if _in_address(text, m.start(), m.end()):
        return False
    before = text[max(0, m.start() - 16):m.start()]
    if _SLASH_STRONG_AFTER.match(text, m.end()) or _SLASH_LABEL_BEFORE.search(before):
        return True
    if _SLASH_UNIT_ATTACHED.match(text, m.end()) or _SLASH_WORD_AFTER.match(text, m.end()) or _SLASH_NOT_BEFORE.search(before):
        return False
    if _SLASH_NOUN_AFTER.match(text, m.end()):
        return True
    if _LATIN_WORD_BEFORE.search(before):
        return False
    mo, d = int(m.group(1)), int(m.group(2))
    if d <= 10 and mo <= d:  # 1/2 · 2/2 · 3/4 · 5/10 — 분수·쪽 번호로 더 흔하다
        return False
    if (mo, d) == (7, 24) or slashes >= 3:  # 연중무휴 7/24 · '3/5 4/5 2/7' 같은 값 나열
        return False
    if _LINE_START.search(before) and _HANGUL.search(text):
        return True
    if mo > d and _HANGUL.search(text):  # 11/5 처럼 분자가 큰 분수는 드물다
        return True
    return bool(_HANGUL.search(before) and _SLASH_WEAK_AFTER.match(text, m.end()))


def _skip_reason(text: str, dm: DateMention) -> str:
    """날짜이지만 할 일이 아닌 까닭. 할 일이면 빈 글."""
    if dm.year and dm.year < 2000:
        return "이력"
    before = text[max(0, dm.start - 40):dm.start]
    tail = text[dm.end:dm.end + 18]
    # 기한('접수일 3월 15일까지')과 앞으로의 계획('2027. 1. 1. 시행 예정')은 할 일이다
    ahead = tail.lstrip().startswith("까지") or bool(_PLANNED.match(tail))
    if not ahead:
        law = _LAW_BEFORE.search(before)
        if ((law and (dm.year or law.group("open") or law.group("close")))
                or (_LAW_AFTER if dm.year else _LAW_AFTER_END).match(tail)
                or _LAW_NUMBER.search(before) or _LAW_NAME.search(before) or _ADDENDUM.search(before)):
            return "법령"
        field = _DOC_FIELD.search(before)
        if (_DOCDATE_CUE.search(before[-16:]) or (field and not _EVENT_FIELD.search(field.group(1))) or _DOC_REF.search(before)
                or _DOC_AFTER.match(tail) or (dm.year and _DOC_PAREN.search(before))):
            return "문서 날짜"
        if _PERSON_BEFORE.search(before[-12:]) or _PERSON_AFTER.match(tail):
            return "이력"
    if _PAST_BEFORE.search(before[-8:]) or _COMPARE_AFTER.match(tail):
        return "비교 기준"
    if not dm.deadline and _HOLIDAY.search(before[-8:] + " " + tail[:8]) and not _HOLIDAY_EVENT.search(before[-16:] + " " + tail):
        return "공휴일"
    return ""


def _mark_month_lists(text: str, out: list[DateMention]) -> None:
    """'1월 | 2월 | 3월 | 4월 | 5월 | 6월' 처럼 달만 늘어선 표 머리는 일정이 아니다('1월 계획수립, 2월 모집 …'은 남긴다)."""
    bare = sorted((d for d in out if d.month and not d.day and not d.is_doc_date and not d.extra.get("month_list")), key=lambda d: d.start)
    if len(bare) < MONTH_LIST_MIN:
        return
    gaps = [re.sub(r"[\s|,·/:]", "", text[a.end:b.start]) for a, b in zip(bare, bare[1:])]
    if sum(not g for g in gaps) >= len(gaps) * 0.7:
        for d in bare:
            d.is_doc_date, d.extra["skip"] = True, "표 머리"


def _mark_long_periods(text: str, merged: list[DateMention]) -> None:
    """'사업 기간은 2026년 1월부터 12월까지' · '계약기간 2026. 1. 1. ~ 12. 31.' 은 그때 할 일이 아니라 사업의 범위다."""
    for prev, dm in zip(merged, merged[1:]):
        between = text[prev.end:dm.start].strip()
        if (prev.month and dm.month and not prev.day and not dm.day and between in ("부터", "에서", "~", "∼", "〜", "-", "–")
                and dm.month - prev.month >= LONG_PERIOD_MONTHS):
            for d in (prev, dm):
                d.is_doc_date, d.extra["skip"] = True, "사업 기간"
    for dm in merged:
        if dm.day and dm.end_day and _PERIOD_CUE.search(text[max(0, dm.start - 16):dm.start]):
            try:
                days = (dt.date(2024, dm.end_month or dm.month, dm.end_day) - dt.date(2024, dm.month, dm.day)).days
            except ValueError:
                continue
            if days >= LONG_PERIOD_DAYS:
                dm.is_doc_date, dm.extra["skip"] = True, "사업 기간"


def find_dates(text: str) -> list[DateMention]:
    out: list[DateMention] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= s or a >= e for s, e in taken)

    def add(dm: DateMention) -> None:
        tail = text[dm.end: dm.end + 12]
        dm.deadline = dm.deadline or bool(_DEADLINE.match(tail.strip()) or _DEADLINE.search(tail[:8]))
        if why := _skip_reason(text, dm):
            dm.is_doc_date, dm.extra["skip"] = True, why
        out.append(dm)
        taken.append((dm.start, dm.end))

    for m in _FULL.finditer(text):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid(mo, d) and _full_is_date(text, m):
            add(DateMention(month=mo, day=d, year=y, text=m.group(0), start=m.start(), end=m.end()))
    for m in _SHORT_YEAR.finditer(text):
        yy, mo, d = int(m.group(2)), int(m.group(3)), int(m.group(4))
        if not (free(m.start(), m.end()) and 13 <= yy <= 69 and _valid(mo, d)):
            continue
        if _VERSION_BEFORE.search(text[max(0, m.start() - 16):m.start()]):
            continue
        # 작은따옴표가 없으면 최근 연도에, 뒤에 날짜 근거가 있을 때만('14. 1. 2. 개요'는 번호)
        if not m.group(1) and not (yy in RECENT_SHORT_YEARS and (_DOT_STRONG.match(text, m.end()) or _DOT_FOLLOW.match(text, m.end()))):
            continue
        add(DateMention(month=mo, day=d, year=2000 + yy, text=m.group(0), start=m.start(), end=m.end()))
    for m in _MD_RANGE_DOT.finditer(text):
        if not free(m.start(), m.end()) or not _dot_range_is_date(text, m):
            continue
        mo, d = int(m.group("m1")), int(m.group("d1"))
        emo = int(m.group("m2")) if m.group("m2") else mo
        ed = int(m.group("d2"))
        if _valid(mo, d) and _valid(emo, ed) and (emo, ed) >= (mo, d):
            add(DateMention(month=mo, day=d, end_month=emo, end_day=ed, text=m.group(0), start=m.start(), end=m.end()))
    for m in _MD_RANGE_SLASH.finditer(text):
        if not free(m.start(), m.end()) or _in_address(text, m.start(), m.end()):
            continue
        if not m.group(5) and (_UNIT_AFTER.match(text, m.end()) or _SLASH_WORD_AFTER.match(text, m.end())):
            continue
        mo, d = int(m.group(1)), int(m.group(2))
        emo = int(m.group(3)) if m.group(3) else mo
        ed = int(m.group(4))
        # '1/2~2/3' 은 분수 범위일 수 있다 — 일정을 뜻하는 말이 있어야 한다
        if d <= 10 and mo <= d and ed <= 10 and emo <= ed and not m.group(5) and not _date_word_near(text, m.start(), m.end()):
            continue
        if _valid(mo, d) and _valid(emo, ed) and (emo, ed) > (mo, d):
            add(DateMention(month=mo, day=d, end_month=emo, end_day=ed, text=m.group(0), start=m.start(), end=m.end()))
    for m in _MD_KO.finditer(text):
        if free(m.start(), m.end()) and _valid(int(m.group(1)), int(m.group(2))):
            add(DateMention(month=int(m.group(1)), day=int(m.group(2)), text=m.group(0), start=m.start(), end=m.end()))
    for m in _MD_DOT.finditer(text):
        after_date = any(e <= m.start() and text[e:m.start()].strip() in ("~", "∼", "〜") for _, e in taken)
        if free(m.start(), m.end()) and _valid(int(m.group(1)), int(m.group(3))) and _dot_is_date(text, m, after_date):
            add(DateMention(month=int(m.group(1)), day=int(m.group(3)), text=m.group(0), start=m.start(), end=m.end()))
    slashes = len(_SLASH_ANY.findall(text)) if "/" in text else 0
    for m in _MD_SLASH.finditer(text):
        if free(m.start(), m.end()) and _valid(int(m.group(1)), int(m.group(2))) and _slash_is_date(text, m, slashes):
            add(DateMention(month=int(m.group(1)), day=int(m.group(2)), text=m.group(0), start=m.start(), end=m.end()))
    for m in _MONTH_LIST.finditer(text):
        months = [int(x) for x in re.findall(r"\d{1,2}", m.group(0))]
        if not free(m.start(), m.end()) or not all(1 <= x <= 12 for x in months) or months != sorted(set(months)):
            continue
        for mo in months:
            add(DateMention(month=mo, part=PART_LABELS.get(m.group(1) or "", ""), text=m.group(0), start=m.start(), end=m.end(), extra={"month_list": True}))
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
        # 'n개월', '3월분', '3월호', '월급' 같은 표현 제외
        nxt = text[m.end(): m.end() + 1]
        if (nxt in _MONTH_NOT_DATE_AFTER and not text.startswith("부터", m.end())) or text[max(0, m.start() - 1): m.start()] in ("개",):
            continue
        add(DateMention(month=mo, part=PART_LABELS.get(m.group(2) or "", ""), text=m.group(0), start=m.start(), end=m.end()))

    _mark_month_lists(text, out)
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
    _mark_long_periods(text, merged)
    return merged


def _covers(dm: DateMention, month: int, day: int | None) -> bool:
    ends = dm.end_month or dm.month
    if not day:
        return dm.month <= month <= ends
    if not dm.day:
        return dm.month == month
    if dm.end_day:
        return (dm.month, dm.day) <= (month, day) <= (ends, dm.end_day)
    return (dm.month, dm.day) == (month, day)


def supports(evidence: list[str], month: int, day: int | None) -> str:
    """AI 가 준 날짜가 근거 원문에 있는가: 'task'(일정으로 적힘) · 'doc'(법령·작성일처럼 할 일이 아닌 날짜로만 적힘) · ''(없음).
    AI 가 법령 시행일이나 버전 숫자를 일정으로 옮기는 것을 막는 데 쓴다."""
    found = ""
    for text in evidence:
        for dm in find_dates(text):
            if not dm.month or not _covers(dm, month, day):
                continue
            if not dm.is_doc_date:
                return "task"
            found = "doc"
    return found


def year_of(evidence: list[str], month: int, day: int | None) -> int | None:
    """그 날짜가 근거에 연도와 함께 적혀 있으면 그 연도."""
    for text in evidence:
        for dm in find_dates(text):
            if dm.month and dm.year and not dm.is_doc_date and _covers(dm, month, day):
                return dm.year
    return None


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
