"""개인정보 탐지기 (규칙 + 검증 알고리즘).

- 정형 정보(주민·외국인등록번호, 전화, 이메일, 카드, 계좌, 여권, 운전면허, 사업자번호, 차량번호, IP)는
  정규식으로 찾고 검증번호가 있는 유형은 검증해서 신뢰도를 매긴다.
- 사람 이름은 '성명:' 같은 문맥이나 '김민수 주무관'처럼 직위가 붙은 형태로만 찾는다(오탐 방지).
- broad=True(다른 PC 의 LLM 서버로 보낼 때): 틀려도 뜻만 조금 흐려지므로 넓게 찾는다 — 표 칸 전체가 이름꼴 · 띄어 쓴 이름꼴 · 문맥 없는 주소.
- 계좌번호·주소는 숫자·지명 형태가 흔하므로 '계좌', '주소' 같은 문맥 단어가 있을 때만 잡는다.
사람이 검토한 결과(PIIRule)는 detect(include=…, exclude=…)로 반영한다.
모델 기반 탐지기(예: 한국어 PII 모델)는 detect() 결과에 후보를 '추가'하는 방식으로 붙일 수 있다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

TYPE_LABELS = {
    "RRN": "주민등록번호", "FRN": "외국인등록번호", "MOBILE": "휴대전화", "PHONE": "전화번호", "EMAIL": "이메일",
    "CARD": "카드번호", "ACCOUNT": "계좌번호", "PASSPORT": "여권번호", "DRIVER": "운전면허번호",
    "BIZNO": "사업자등록번호", "CAR": "차량번호", "IP": "IP주소", "PERSON": "이름", "ADDRESS": "주소", "BIRTH": "생년월일",
}
TOKEN_NAMES = {
    "RRN": "주민번호", "FRN": "외국인번호", "MOBILE": "휴대전화", "PHONE": "전화", "EMAIL": "이메일", "CARD": "카드",
    "ACCOUNT": "계좌", "PASSPORT": "여권", "DRIVER": "면허", "BIZNO": "사업자번호", "CAR": "차량", "IP": "IP",
    "PERSON": "인물", "ADDRESS": "주소", "BIRTH": "생년월일",
}
# 겹칠 때 우선하는 순서(앞일수록 우선)
PRIORITY = ["RRN", "FRN", "BIRTH", "CARD", "DRIVER", "PASSPORT", "ACCOUNT", "BIZNO", "EMAIL", "MOBILE", "PHONE", "IP", "CAR", "ADDRESS", "PERSON"]

SURNAMES = set(
    "김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민나진지엄채원천방공현함변염여추도소석선설마길연위표명반왕금옥육인맹제모탁국어은편용예봉경부"
)
TWO_CHAR_SURNAMES = {"남궁", "황보", "제갈", "선우", "독고", "사공", "서문"}
TITLES = (
    "주무관|사무관|서기관|부이사관|이사관|주사보|주사|서기보|서기|연구관|연구사|지도관|지도사|"
    "팀장|과장|국장|실장|부장|차장|대리|주임|사원|선임|책임|수석|위원장|위원|교수|박사|선생님|"
    "원장|센터장|소장|대표|이사|본부장|단장|계장|반장|담당관|담당자|담당|매니저|님|씨|드림|올림"
)
# 직위 앞에 와도 이름이 아닌 흔한 낱말
NAME_STOPWORDS = {
    "정책", "기획", "총무", "예산", "인사", "교육", "시설", "운영", "홍보", "전산", "정보", "감사", "민원", "행정",
    "사업", "지원", "문화", "복지", "안전", "재난", "환경", "도시", "경제", "산업", "세무", "회계", "계약", "조달",
    "법무", "대외", "협력", "국제", "연구", "개발", "기술", "디지털", "데이터", "혁신", "전략", "평가", "성과",
    "주무", "해당", "우리", "전임", "후임", "신임", "부서", "업무", "관리", "기관", "본부", "센터", "사무", "공보",
    "보안", "자산", "물품", "급여", "복무", "노무", "공공", "지역", "주민", "시민", "고객", "대표", "부서장",
    "담당", "실무", "총괄", "주관", "협조", "관계", "외부", "내부", "각", "모든", "전체", "현재", "이전", "다음",
    "시청", "구청", "도청", "교육원", "연수원", "강사", "학생", "직원", "공무원", "위원회", "선생", "고객님",
    "원장님", "회장", "부회장", "장관", "차관", "시장", "구청장", "군수", "도지사", "의원", "기자", "문의",
    "연락", "전화", "이메일", "성명", "이름", "직위", "직급", "소속", "부서명", "기관명", "참석", "작성", "검토",
    "결재", "보고", "신청", "접수", "확인", "협의", "회신", "요청", "안내", "공지", "알림", "참고", "비고",
    "지정", "변경", "배정", "미정", "선정", "확정", "교체", "부재", "없음", "미지정", "공석", "본인", "대상",
    "추가", "명단", "현황", "변동", "유지", "계속", "전원", "일동", "모두", "다수", "소수", "각자",
}
CAR_HANGUL = "가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주바사아자배허하호육해공국합"
REGIONS = "서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주|충청북도|충청남도|전라북도|전라남도|경상북도|경상남도|강원특별자치도|전북특별자치도|제주특별자치도"


@dataclass
class PIIMatch:
    type: str
    start: int
    end: int
    value: str
    confidence: float = 0.9
    method: str = "rule"

    @property
    def label(self) -> str:
        return TYPE_LABELS.get(self.type, self.type)


def _rrn_valid(digits: str) -> bool:
    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    s = sum(int(d) * w for d, w in zip(digits[:12], weights))
    return (11 - s % 11) % 10 == int(digits[12])


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def _bizno_valid(digits: str) -> bool:
    weights = [1, 3, 7, 1, 3, 7, 1, 3, 5]
    s = sum(int(d) * w for d, w in zip(digits[:9], weights))
    s += int(digits[8]) * 5 // 10
    return (10 - s % 10) % 10 == int(digits[9])


_RE = {
    "RRN": re.compile(r"(?<!\d)(\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))\s?[-–]\s?([1-8]\d{6})(?!\d)"),
    "MOBILE": re.compile(r"(?<!\d)01[016789][-.\s)]?\d{3,4}[-.\s]?\d{4}(?!\d)"),
    "PHONE": re.compile(r"(?:\(0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50\d)\)\s?|(?<!\d)0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50\d)[-.\s]?)\d{3,4}[-.\s]?\d{4}(?!\d)"),
    "EMAIL": re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    # 네 자리씩 같은 구분자로 나뉘었거나 16자리가 붙어 있을 때만(전자세금계산서 승인번호 8-8-8 같은 번호 오탐 방지)
    "CARD": re.compile(r"(?<![\d-])(?:\d{4}([-\s])\d{4}\1\d{4}\1\d{4}|\d{16})(?![\d-])"),
    "ACCOUNT": re.compile(r"(?<![\d-])\d{2,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?(?![\d-])"),
    "PASSPORT": re.compile(r"(?<![A-Za-z0-9])[MSRODG]\d{3}[A-Z]?\d{4,5}(?![A-Za-z0-9])"),
    "DRIVER": re.compile(r"(?<!\d)\d{2}-\d{2}-\d{6}-\d{2}(?!\d)"),
    "BIZNO": re.compile(r"(?<!\d)\d{3}-\d{2}-\d{5}(?!\d)"),
    "CAR": re.compile(rf"(?<![\d가-힣])\d{{2,3}}\s?[{CAR_HANGUL}]\s?\d{{4}}(?!\d)"),
    "IP": re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"),
    "ADDRESS": re.compile(
        rf"(?:{REGIONS})[가-힣]*\s+[가-힣]+(?:시|군|구)(?:\s+[가-힣]+(?:구|읍|면|동))?\s+[가-힣0-9]+(?:로|길)\s*\d+(?:-\d+)?(?:\s*,?\s*\d+동)?(?:\s*\d+호)?"
    ),
}
_ACCOUNT_CTX = re.compile(r"(계좌|은행|입금|송금|이체|예금주|농협|국민|신한|우리|하나|기업|우체국|새마을|카카오뱅크|토스)")
_PASSPORT_CTX = re.compile(r"여권")
_VERSION_CTX = re.compile(r"(?:\b[vV]|[vV]er\.?|[vV]ersion|버전|판)\s?\.?\s?$")
_ADDRESS_CTX = re.compile(r"(주소|거주|자택|주거지|현주소|소재지\(개인\))")
# 이름·직위 뒤에 붙는 조사까지는 낱말 경계로 본다(예: '주무관과', '최유진에게').
PARTICLE_END = (r"(?=$|[^가-힣]|(?:은|는|이|가|을|를|에게서|에게|께서는|께서|께|의|와|과|님|씨|도|만|에서|에|한테서|한테|이랑|랑|"
                r"으로|로|부터|까지|처럼|보다|입니다|입니까|이며|이고|이다|이라고|라고|이에요|예요|"
                # 개조식 끝맺음: '대체 근무자는 홍길동임'(인수인계서 문체 — AI 가 쓴 항목이 질의응답·매뉴얼 근거로 다시 나간다)
                r"임|이었음|였음)(?![가-힣]))")
_CTX_WORDS = ("성명|이름|성함|담당자명|담당자|작성자|보고자|신청인|신청자|대표자명|대표자|수신자|발신자|민원인|예금주|보호자|참석자|강사명|강사|교육생"
              "|전임자|후임자|인계자|인수자|입회자|기안자|검토자|대리인|주무관|사무관")
_LABEL_NOTE = r"(?:\([^()\n]{0,40}\))?"  # 서식의 머리 칸에 붙는 괄호 설명: '성명(법인명 및 대표자 성명): …'
_NAME_CTX_COLON = re.compile(rf"(?:{_CTX_WORDS}){_LABEL_NOTE}\s*[:：]\s*([가-힣]{{2,4}}){PARTICLE_END}")
_NAME_CTX_SPACE = re.compile(rf"(?:{_CTX_WORDS})\s+([가-힣]{{3}}){PARTICLE_END}")
_NAME_TITLE_SPACED = re.compile(rf"(?<![가-힣])([가-힣]{{2,4}})\s+(?:{TITLES}){PARTICLE_END}")
_NAME_TITLE_ATTACHED = re.compile(rf"(?<![가-힣])([가-힣]{{3}})(?:{TITLES}){PARTICLE_END}")
_NAME_EMAIL = re.compile(r"(?<![가-힣])([가-힣]{2,4})\s*<[^<>@\s]+@")
# 표에서 머리 칸 다음 칸에 값이 오는 줄: '성명 | 홍길동 | 소속 | …'
_NAME_CTX_CELL = re.compile(rf"(?:{_CTX_WORDS}){_LABEL_NOTE}\s*\|\s*([가-힣]{{2,4}})\s*(?=\||$)", re.M)
# 직위가 앞에 오는 표기: '주무관 홍길동', '팀장: 홍길동'
_NAME_AFTER_TITLE = re.compile(r"(?<![가-힣])(?:주무관|사무관|서기관|주사보|주사|연구사|연구관|팀장|과장|국장|실장|부장|차장|대리|주임)\s*[:：]?\s+([가-힣]{3})" + PARTICLE_END)
_NAME_PAREN_TITLE = re.compile(rf"(?<![가-힣])([가-힣]{{3}})\s*\((?:{TITLES})\)")
# 연락처가 바로 뒤에 붙은 이름: '홍길동 010-…', '홍길동(02-…)', '홍길동 / abc@…'
_NAME_BEFORE_CONTACT = re.compile(r"(?<![가-힣])([가-힣]{3})\s*[(/,·:]?\s*(?:0\d{1,2}[-.)\s]\s?\d{3,4}[-.\s]\d{4}|[A-Za-z0-9._%+-]+@)")
# 글자를 띄어 쓴 머리 낱말과 이름: '성 명 : 홍 길 동'
_NAME_SPACED_CTX = re.compile(r"(?:성\s*명|이\s*름|담\s*당\s*자|작\s*성\s*자|대\s*표\s*자|신\s*청\s*인|민\s*원\s*인|대\s*리\s*인)\s*[:：|]?\s*([가-힣](?: [가-힣]){1,3})(?![가-힣])")
_NAME_SPACED = re.compile(r"(?<![가-힣])[가-힣] [가-힣] [가-힣](?![가-힣 ])")  # 넓게 찾을 때만
_LABEL_VALUE = re.compile(r"[가-힣)]\s*[:：]\s*([가-힣]{3})\s*(?=\||$)", re.M)  # 넓게 찾을 때만: '구분: ○○○' 처럼 칸 끝까지 이름꼴
_BIRTH = re.compile(r"(?:생\s*년\s*월\s*일|출\s*생\s*일|출생)(?:\([^()\n]{0,40}\))?\s*[:：|]?\s*((?:19|20)?\d{2}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*일?\.?|(?:19|20)?\d{6})(?!\d)")
_BIRTH_SUFFIX = re.compile(r"(?<!\d)((?:19|20)\d{2}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*일?\.?)\s*\(?생\)?(?![가-힣])")
# 지역 이름으로 시작하는 도로명·지번 주소(문맥 없이 찾을 때 — 일반 탐지의 ADDRESS 보다 넓다)
_ADDRESS_BROAD = re.compile(
    rf"(?:{REGIONS})[가-힣]*(?:\s+[가-힣]+(?:시|군|구))*(?:\s+[가-힣]+(?:읍|면|동|가|리))*\s+[가-힣0-9]+"
    r"(?:(?:대로|로|길)\s*\d+(?:번?길\s*\d+)?(?:-\d+)?|(?:동|읍|면|리|가)\s+\d+(?:-\d+)?(?:번지)?)(?:\s*,?\s*\d+동)?(?:\s*\d+호)?")
_ROAD_ONLY = re.compile(r"(?<![가-힣])[가-힣]{2,}(?:대로|로|길)\s*\d{1,4}(?:-\d{1,4})?(?![\d가-힣.])")
# '서민재 디지털역량팀장'처럼 부서명이 붙은 직위
_NAME_ORG_TITLE = re.compile(r"(?<![가-힣])([가-힣]{3})\s+[가-힣A-Za-z0-9]{1,12}(?:팀장|과장|국장|실장|센터장|소장|원장|본부장|단장)" + PARTICLE_END)
# 넓게 찾을 때만 ─ 엑셀 칸처럼 붙임표 없이 적은 주민번호(날짜 꼴 + '주민·등록번호' 문맥)
_RRN_PLAIN = re.compile(r"(?<!\d)(\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))([1-8]\d{6})(?!\d)")
_RRN_CTX = re.compile(r"(주민|등록번호|외국인)")
_CARD_CTX = re.compile(r"카드")
# 이름으로 확인한 값과 쉼표·가운뎃점으로 나란히 적은 이름꼴: '김민수, 이지은, 박지성 참석'
_LIST_SEP = r"\s*[,·ㆍ/、]\s*"
_LIST_NEXT = re.compile(_LIST_SEP + r"([가-힣]{3})" + PARTICLE_END)
_LIST_PREV = re.compile(r"(?<![가-힣])([가-힣]{3})" + _LIST_SEP + "$")
_NAME_WROTE = re.compile(r"\(\s*([가-힣]{3})\s*(?:작성|씀|정리|기록)\s*\)")  # '회의록(정민아 작성)'


def plausible_name(name: str) -> bool:
    return _plausible_name(name)


def _plausible_name(name: str) -> bool:
    if name in NAME_STOPWORDS or len(name) < 2 or len(name) > 4:
        return False
    if name[:2] in TWO_CHAR_SURNAMES:
        return len(name) >= 3
    # 네 글자는 두 글자 성(남궁·황보 등)일 때만 이름으로 본다('현금결제 담당자', '전적으로 책임' 같은 오탐 방지).
    if name[0] not in SURNAMES or len(name) == 4:
        return False
    # 끝 글자가 조직 단위면 이름이 아니다(예: 정보과, 시설팀)
    if name[-1] in "과팀국실부청원처소단반계":
        return False
    return not any(name.startswith(w) for w in NAME_STOPWORDS if len(w) >= 2)


class PIIDetector:
    def __init__(self, enabled_types: Iterable[str] | None = None, broad: bool = False):
        self.enabled = set(enabled_types or PRIORITY)
        self.broad = broad  # 이 PC 밖(다른 PC 의 서버)으로 보내는 글: 틀리게 가려도 뜻만 조금 흐려지지만, 놓치면 개인정보가 나간다

    def detect(self, text: str, known_names: Iterable[str] = (),
               include: Iterable[tuple[str, str]] = (), exclude: Iterable[tuple[str, str]] = ()) -> list[PIIMatch]:
        """text 에서 개인정보를 찾는다.

        known_names: 다른 문장에서 이미 이름으로 확인된 값(문맥 없이 다시 나와도 찾는다)
        include:     사람이 개인정보로 지정한 (유형, 값)
        exclude:     사람이 개인정보가 아니라고 판단한 (유형, 값)
        """
        if not text:
            return []
        found: list[PIIMatch] = []
        add = found.append
        on = self.enabled.__contains__

        if on("RRN") or on("FRN"):
            for m in _RE["RRN"].finditer(text):
                digits = m.group(1) + m.group(2)
                kind = "RRN" if m.group(2)[0] in "1234" else "FRN"
                if on(kind):
                    # 2020.10 이후 발급 번호는 검증번호가 없으므로 형식만 맞아도 탐지한다.
                    add(PIIMatch(kind, m.start(), m.end(), m.group(0), 0.99 if _rrn_valid(digits) else 0.85))
            if self.broad:
                for m in _RRN_PLAIN.finditer(text):
                    digits = m.group(1) + m.group(2)
                    kind = "RRN" if m.group(2)[0] in "1234" else "FRN"
                    # 검증번호만으로는 정하지 않는다 — 상품 바코드(880…, 13자리)도 열 개 중 하나는 맞는다
                    if on(kind) and _RRN_CTX.search(text[max(0, m.start() - 20): m.start()]):
                        add(PIIMatch(kind, m.start(), m.end(), m.group(0), 0.7))
        for t in ("MOBILE", "PHONE", "EMAIL", "DRIVER", "IP"):
            if on(t):
                for m in _RE[t].finditer(text):
                    if t == "IP" and (_VERSION_CTX.search(text[max(0, m.start() - 12): m.start()])
                                      or text[m.end():m.end() + 1] == "-"):
                        continue  # 'ImageMagick 7.1.1.47-1', 'v1.0.10.80' 같은 판 번호
                    add(PIIMatch(t, m.start(), m.end(), m.group(0), 0.95))
        if on("CARD"):
            for m in _RE["CARD"].finditer(text):
                digits = re.sub(r"\D", "", m.group(0))
                if _luhn(digits):
                    add(PIIMatch("CARD", m.start(), m.end(), m.group(0), 0.95))
                elif self.broad and _CARD_CTX.search(text[max(0, m.start() - 12): m.start()]):
                    add(PIIMatch("CARD", m.start(), m.end(), m.group(0), 0.7))  # 외부 전송: '카드' 문맥이면 검증번호가 틀려도
        if on("BIZNO"):
            for m in _RE["BIZNO"].finditer(text):
                if _bizno_valid(re.sub(r"\D", "", m.group(0))):
                    add(PIIMatch("BIZNO", m.start(), m.end(), m.group(0), 0.9))
        if on("ACCOUNT"):
            for m in _RE["ACCOUNT"].finditer(text):
                window = text[max(0, m.start() - 20): m.start()]
                if _ACCOUNT_CTX.search(window):
                    add(PIIMatch("ACCOUNT", m.start(), m.end(), m.group(0), 0.85))
        if on("PASSPORT"):
            for m in _RE["PASSPORT"].finditer(text):
                if _PASSPORT_CTX.search(text[max(0, m.start() - 15): m.start()]):
                    add(PIIMatch("PASSPORT", m.start(), m.end(), m.group(0), 0.9))
        if on("CAR"):
            for m in _RE["CAR"].finditer(text):
                add(PIIMatch("CAR", m.start(), m.end(), m.group(0), 0.7))
        if on("ADDRESS"):
            for m in _RE["ADDRESS"].finditer(text):
                if _ADDRESS_CTX.search(text[max(0, m.start() - 12): m.start()]):
                    add(PIIMatch("ADDRESS", m.start(), m.end(), m.group(0), 0.8))
            if self.broad:
                for pattern in (_ADDRESS_BROAD, _ROAD_ONLY):
                    for m in pattern.finditer(text):
                        add(PIIMatch("ADDRESS", m.start(), m.end(), m.group(0), 0.6))
        if on("BIRTH"):
            for pattern in (_BIRTH, _BIRTH_SUFFIX):
                for m in pattern.finditer(text):
                    add(PIIMatch("BIRTH", m.start(1), m.end(1), m.group(1).rstrip(), 0.9))
        if on("PERSON"):
            self._names(text, known_names, add)
            if self.broad:
                _name_lists(text, found, add)
        for pii_type, value in include:
            if not value:
                continue
            for m in re.finditer(re.escape(value), text):
                add(PIIMatch(pii_type, m.start(), m.end(), value, 1.0, "manual"))
        excluded = set(exclude)
        if excluded:
            found = [m for m in found if (m.type, m.value) not in excluded]
        return _resolve(found)

    def _names(self, text: str, known_names: Iterable[str], add) -> None:
        # 외자 이름(두 글자)은 '성명:'·메일 주소처럼 이름이 분명한 문맥에서만 찾는다
        # (직위 앞 두 글자는 '정규 교수', '주식회사 ○○ 대표'처럼 낱말·회사 이름인 경우가 많다).
        for pattern, conf, min_len in ((_NAME_CTX_COLON, 0.9, 2), (_NAME_EMAIL, 0.9, 2), (_NAME_CTX_CELL, 0.85, 2), (_NAME_CTX_SPACE, 0.8, 3),
                                       (_NAME_TITLE_SPACED, 0.8, 3), (_NAME_TITLE_ATTACHED, 0.75, 3),
                                       (_NAME_ORG_TITLE, 0.75, 3), (_NAME_AFTER_TITLE, 0.75, 3), (_NAME_PAREN_TITLE, 0.8, 3),
                                       (_NAME_BEFORE_CONTACT, 0.8, 3)):
            for m in pattern.finditer(text):
                name = m.group(1)
                if len(name) >= min_len and _plausible_name(name):
                    add(PIIMatch("PERSON", m.start(1), m.end(1), name, conf))
        for m in _NAME_SPACED_CTX.finditer(text):
            if _plausible_name(m.group(1).replace(" ", "")):
                add(PIIMatch("PERSON", m.start(1), m.end(1), m.group(1), 0.85))
        if self.broad:
            self._broad_names(text, add)
        names = sorted({n for n in known_names if len(n) >= 2}, key=len, reverse=True)
        if names:  # 한 번에 찾는다 — 프로젝트의 이름이 수백 개여도 빠르다. 직위가 바로 붙어도('홍길동주무관') 이름이다
            for m in re.finditer(rf"(?<![가-힣])(?:{'|'.join(map(re.escape, names))})(?:{PARTICLE_END}|(?=(?:{TITLES})))", text):
                add(PIIMatch("PERSON", m.start(), m.end(), m.group(0), 0.7, "name_pass"))

    @staticmethod
    def _broad_names(text: str, add) -> None:
        """외부로 보낼 때만: 표 칸 전체가 이름꼴 · 띄어 쓴 이름꼴 · '머리: 이름꼴'."""
        for line in re.finditer(r"^.*\|.*$", text, re.M):
            for cell in re.finditer(r"[^|]+", line.group(0)):
                value = cell.group(0).strip()
                if re.fullmatch(r"[가-힣]{3}", value) and _plausible_name(value):
                    start = line.start() + cell.start() + cell.group(0).index(value)
                    add(PIIMatch("PERSON", start, start + 3, value, 0.6))
        for m in _NAME_SPACED.finditer(text):
            if _plausible_name(m.group(0).replace(" ", "")):
                add(PIIMatch("PERSON", m.start(), m.end(), m.group(0), 0.6))
        for m in _LABEL_VALUE.finditer(text):
            if _plausible_name(m.group(1)):
                add(PIIMatch("PERSON", m.start(1), m.end(1), m.group(1), 0.6))
        for m in _NAME_WROTE.finditer(text):
            if _plausible_name(m.group(1)):
                add(PIIMatch("PERSON", m.start(1), m.end(1), m.group(1), 0.6))


def _name_lists(text: str, found: list[PIIMatch], add) -> None:
    """외부로 보낼 때만: 이름으로 찾은 값의 앞뒤에 쉼표·가운뎃점으로 이어 적은 이름꼴도 이름이다(참석자 명단)."""
    queue = [m for m in found if m.type == "PERSON" and len(m.value.replace(" ", "")) == 3]
    seen = {(m.start, m.end) for m in queue}
    while queue:
        m = queue.pop()
        cands = []
        if nxt := _LIST_NEXT.match(text, m.end):
            cands.append((nxt.start(1), nxt.end(1), nxt.group(1)))
        if prev := _LIST_PREV.search(text, max(0, m.start - 12), m.start):
            cands.append((prev.start(1), prev.end(1), prev.group(1)))
        for start, end, name in cands:
            if (start, end) not in seen and _plausible_name(name):
                seen.add((start, end))
                hit = PIIMatch("PERSON", start, end, name, 0.6)
                add(hit)
                queue.append(hit)


def _resolve(matches: list[PIIMatch]) -> list[PIIMatch]:
    """겹치는 후보 중 우선순위가 높고 긴 것을 남긴다."""
    rank = {t: i for i, t in enumerate(PRIORITY)}
    ordered = sorted(matches, key=lambda m: (m.method != "manual", rank.get(m.type, 99), -(m.end - m.start), -m.confidence))
    taken: list[PIIMatch] = []
    for m in ordered:
        if any(m.start < t.end and t.start < m.end for t in taken):
            continue
        taken.append(m)
    return sorted(taken, key=lambda m: m.start)
