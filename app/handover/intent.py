"""질문 살피기(AI 없이): 무엇을 묻는지(의도) · 주제 낱말 · 자료의 표현으로 넓힌 검색어.

'앞으로 해야 할 일 정리해줘'처럼 주제 없이 업무 전체를 묻는 질문은 그 낱말이 자료에 그대로 나오지 않는다
(자료는 '추진 예정' · '회신 대기' · '제출 기한'처럼 쓴다). 의도를 가리면
  ① 그런 표현으로 넓힌 검색어로 여러 번 찾고(질의응답 qa.py 가 결과를 합친다)
  ② 인수인계서에서 정리해 둔 현안·일정·업무 항목을 근거에 먼저 넣고
  ③ AI 에게 그 의도에 맞는 정리 방식(기한 미확인 · 상태 확인 필요 표시)을 알려 준다.
규칙만 쓰므로 느린 PC 에서도 질문마다 AI 를 한 번 더 부르지 않는다. 넓힌 검색어는 근거를 찾는 데만 쓰고 답의 근거로 쓰지 않는다.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

LABELS = {"future_tasks": "앞으로 할 일", "progress": "진행 중·끝나지 않은 일", "schedule": "일정·기한",
          "person": "담당자·연락처", "summary": "업무 요약", "general": "일반 질문"}
MAX_QUERIES = 5  # 원 질문 + 넓힌 검색어(검색 한 번이 수십 ms — 질문마다 이 이상 늘리지 않는다)

# 의도를 알려 주는 말. 여러 개가 맞으면 앞의 것이 주 의도, 나머지는 보조 의도
_CUES = [
    ("future_tasks", r"앞으로|향후|이후에|해야\s*(?:할|하는|될)\s*(?:일|것|업무)|(?<![가-힣])할\s*(?:일|것)|챙겨야|챙길|후속|"
                     r"다음\s*(?:조치|단계|할)|남은\s*(?:일|업무)|예정된|투\s*두|to-?do"),
    ("progress", r"진행\s*(?:중|상황|상태|현황)|진척|미결|미완료|끝나지\s*않|안\s*끝|마무리\s*(?:안|못)|하다\s*(?:만|말)|밀린|현안|"
                 r"회신|답(?:변)?을?\s*(?:못|안)\s*받|기다리|대기\s*중"),
    ("schedule", r"일정|언제|기한|마감|까지|제출일|예정일|날짜|이번\s*(?:달|주)|다음\s*(?:달|주)|이달|\d{1,2}\s*월"),
    ("person", r"누구|누가|담당자|담당\s*부서|연락처|전화|협조\s*부서"),
    ("summary", r"요약|개요|한눈에|전체\s*(?:업무|내용)|(?:어떤|무슨|주요)\s*업무|업무\s*(?:전반|현황)|(?:업무|전체|전반)\S*\s*정리"),
]
_CUE_RE = [(k, re.compile(p, re.I)) for k, p in _CUES]

# 낱말 다듬기: 조사·어미를 떼고, 의문사·답의 종류를 묻는 말·부탁하는 말은 주제가 아니다
QUESTION_WORDS = {"무엇", "무슨", "어떤", "어떻게", "언제", "누구", "누가", "어디", "어디서", "얼마", "얼마나", "며칠", "몇", "왜",
                  "알려", "주세요", "관련", "대해", "대한", "방법", "있나요", "되나요", "하나요", "인가요",
                  # 답의 종류를 묻는 말(주제가 아니다 — 자료에는 '031-…' 처럼 값으로만 나온다)
                  "전화", "전화번호", "번호", "연락처", "이메일", "메일", "주소", "담당자", "담당", "기한", "날짜", "일정", "금액", "규모",
                  # 부탁하는 말 · 뜻이 넓어 어느 자료에나 있는 말
                  "정리", "요약", "설명", "보여", "목록", "리스트", "내용", "사항", "부분", "뭐", "뭐야", "뭔가요", "뭔지", "뭐가",
                  "무엇인가요", "있어", "있는지", "전부", "모두", "지금", "현재", "혹시",
                  "일은", "일이", "일을", "일도", "것은", "것이", "것을", "해줘", "해봐"}
_PARTICLE_END = re.compile(r"(에서|으로|까지|부터|에게|한테|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
_VERB_END = re.compile(r"(해야|하면|하는|하나요|되나요|인가요|있나요|나요|까요|면|는지|할지)$")
_REQUEST_END = re.compile(r"(?:해\s*)?(?:줘|줘요|주세요|줄래|줄래요|주실래요|주시겠어요|봐|볼래)$")
# 의도를 나타낼 뿐 주제가 아닌 낱말의 앞부분('회신받지' · '진행중인' · '제출해야')
_CUE_STEMS = ("앞으로", "향후", "이후", "해야", "할일", "후속", "조치", "다음", "남은", "예정", "챙겨", "챙길", "진행", "진척",
              "미결", "미완료", "아직", "끝나", "끝난", "마무리", "못한", "밀린", "현안", "회신", "답변", "대기", "기다",
              "언제", "마감", "까지", "제출", "이번", "이달", "다음달", "누구", "누가", "협조", "개요", "한눈", "전반",
              "현황", "상황", "상태", "처리", "업무", "자료", "문서", "전임자", "후임자")

# 의도별로 자료가 흔히 쓰는 표현(검색 후보를 늘린다)
EXPANSIONS = {
    "future_tasks": ("향후 추진 예정 계획", "후속 조치 필요", "제출 기한 마감", "회신 대기 요청 확인", "검토 필요 준비"),
    "progress": ("진행 중 현안", "회신 대기 미결", "검토 중 협의 중", "완료 여부 확인 필요"),
    "schedule": ("일정 기한 마감", "제출 예정 까지", "연간 일정 월별"),
    "person": ("담당자 연락처 전화", "담당 부서 협조 요청"),
    "summary": ("업무 개요 담당 사무", "주요 업무 현황", "주요 현안 사항"),
}
# 사용자가 쓰는 말 → 업무자료·공문서에서 흔히 쓰는 말(주제 낱말이 자료에 없을 때 한 번 더 찾는다)
SYNONYMS = {
    "할일": ("추진 예정", "후속 조치"), "돈": ("예산", "금액"), "비용": ("예산", "금액", "단가"), "가격": ("단가", "금액"),
    "회의": ("위원회", "협의회", "회의록"), "마감": ("기한", "까지"), "보고": ("보고서", "결과 보고"), "계약": ("협약", "위탁"),
    "규정": ("지침", "기준", "규칙"), "절차": ("방법", "순서"), "방법": ("절차", "요령"), "문의": ("연락", "담당"),
    "명단": ("명부", "목록"), "교육": ("연수", "과정"), "강의": ("강사", "교육"), "결재": ("승인", "품의"),
    "공문": ("시행 문서", "협조 요청"), "사업": ("과업", "추진"), "지급": ("집행", "지출"), "정산": ("집행", "지출"),
    "출장": ("여비", "출장비"), "휴가": ("연가", "복무"), "장소": ("회의실", "강당"), "물품": ("구매", "납품"),
}

# 인수인계서 섹션 중 의도에 맞는 곳(근거에 먼저 넣는 정도)
SECTION_WEIGHT = {
    "future_tasks": {"issues": 0.5, "schedule": 0.45, "tasks": 0.3, "directives": 0.3, "tips": 0.1},
    "progress": {"issues": 0.55, "tasks": 0.4, "schedule": 0.2, "directives": 0.2},
    "schedule": {"schedule": 0.5, "issues": 0.2},
    "person": {"contacts": 0.5, "roles": 0.45},
    "summary": {"overview": 0.5, "tasks": 0.45, "issues": 0.35},
}
TODO_CUE = re.compile(r"예정|계획|추진|필요|요청|회신|대기|검토|제출|마감|까지|확인|준비|협의|진행|미정|보완")
DONE_CUE = re.compile(r"완료(?:함|했|됨|하였|되었)|마쳤|마침|끝냄|종료됨|처리 완료")

# AI 에게 알려 줄 정리 방식(질문 유형별). 시스템 지시는 그대로 두고 질문 앞에 붙인다(프롬프트 캐시를 지킨다)
GUIDES = {
    "future_tasks": "질문 유형: 앞으로 할 일. 근거에서 '예정·계획·추진·필요·요청·검토·회신 대기·제출·마감·까지' 같은 표현을 폭넓게 찾아 할 일을 모읍니다.\n"
                    "- 할 일마다 한 줄로: 무엇을 할지 · 기한(근거에 없으면 '기한 미확인') · 담당(근거에 없으면 '담당 확인 필요') [E번호].\n"
                    "- 기한이 가까운 일부터 적습니다. 끝났다고 적힌 일은 빼고, 끝났는지 알 수 없으면 '상태 확인 필요'를 붙입니다.\n"
                    "- 근거에 없는 날짜·담당자·완료 여부를 만들지 않습니다. 자료로 확인되지 않아 전임자에게 물을 점이 있으면 마지막에 한 줄로 적습니다.",
    "progress": "질문 유형: 진행 중이거나 끝나지 않은 일. 근거에 '진행 중·회신 대기·검토 중·협의 중·예정'으로 적힌 일을 모읍니다.\n"
                "- 완료 여부가 근거에 없으면 미완료로 단정하지 말고 '상태 확인 필요'라고 적습니다. 자료의 기준 시점이 지났을 수 있음을 밝힙니다.",
    "schedule": "질문 유형: 일정·기한. 날짜는 근거에 적힌 표현 그대로 쓰고, 빠진 연도·일자를 채워 넣지 않습니다. 가까운 날짜부터 적습니다.",
    "person": "질문 유형: 담당자·연락처. 근거에 적힌 이름·부서·연락처만 씁니다. 없으면 '담당 확인 필요'라고 적습니다.",
    "summary": "질문 유형: 업무 요약. 담당 업무 · 진행 중인 현안 · 다가오는 일정 순으로 짧게 묶습니다.",
}
LOW_MATCH = ("질문의 낱말이 [근거]에 그대로 나오지 않습니다. 근거가 질문과 같은 뜻의 내용을 다루면 그 내용으로 답하고, "
             "같은 뜻이 아니면 found 를 false 로 두고 \"자료에서 찾을 수 없습니다\"라고 답합니다.")
LOW_MATCH_PLAIN = ("질문의 낱말이 [근거]에 그대로 나오지 않습니다. 근거가 질문과 같은 뜻을 다룰 때만 답하고, "
                   "아니면 \"자료에서 찾을 수 없습니다\"라고만 답합니다.")
BROAD_INTENTS = ("future_tasks", "progress", "summary", "schedule")


@dataclass
class Intent:
    key: str = "general"                                   # 주 의도(LABELS)
    secondary: list[str] = field(default_factory=list)     # 보조 의도
    topic: list[str] = field(default_factory=list)         # 주제 낱말(의도를 나타내는 말·의문사·부탁하는 말을 뺀 것)
    broad: bool = False                                    # 주제 없이 업무 전체를 묻는다(낱말 대조로 거르지 않는다)
    months: set[int] = field(default_factory=set)          # 묻는 달('11월' · '이번 달' · '다음 달')

    @property
    def label(self) -> str:
        return LABELS.get(self.key, self.key)


def words(question: str) -> list[str]:
    """질문의 핵심 낱말: 조사·어미·의문사·부탁하는 말을 뺀 것(질의응답의 낱말 대조가 쓴다)."""
    out = []
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", question):
        w = _REQUEST_END.sub("", w) if len(w) > 2 else w
        w = _PARTICLE_END.sub("", w) if len(w) > 2 else w
        if len(w) < 2 or w in QUESTION_WORDS:
            continue
        w = _VERB_END.sub("", w)
        if len(w) >= 2 and w not in QUESTION_WORDS:
            out.append(w)
    return out


def _is_cue(w: str) -> bool:
    return w.startswith(_CUE_STEMS) or bool(re.fullmatch(r"\d{1,2}월|달[에은도]?|주[에는]?", w))


def asked_months(question: str, today: dt.date | None = None) -> set[int]:
    """묻는 달: '11월' 은 그대로, '이번 달' · '다음 달' 은 오늘을 기준으로(답의 날짜가 아니라 근거를 고르는 데만 쓴다)."""
    today = today or dt.date.today()
    months = {int(m) for m in re.findall(r"(\d{1,2})\s*월", question) if 1 <= int(m) <= 12}
    if re.search(r"이번\s*달|이달", question):
        months.add(today.month)
    if re.search(r"다음\s*달", question):
        months.add(today.month % 12 + 1)
    return months


def analyze(question: str, today: dt.date | None = None) -> Intent:
    keys = [k for k, rx in _CUE_RE if rx.search(question)]
    topic = [w for w in words(question) if not _is_cue(w)]
    key = keys[0] if keys else "general"
    return Intent(key=key, secondary=keys[1:], topic=topic, months=asked_months(question, today),
                  broad=key in BROAD_INTENTS and not topic)


def expand(question: str, it: Intent, missing: list[str] | tuple = ()) -> list[str]:
    """원 질문 + 넓힌 검색어. 업무 전체를 묻는 질문은 의도의 표현을, 주제 낱말이 자료에 없으면 비슷한 말을 더한다."""
    out = [question]
    base = " ".join(it.topic)
    if it.broad or (it.key != "general" and missing):
        for key in [it.key, *it.secondary]:
            out += [f"{base} {e}".strip() for e in EXPANSIONS.get(key, ())]
    syn = [s for w in missing for k, v in SYNONYMS.items() if w.startswith(k) for s in v]
    if syn:
        out.insert(1, " ".join(dict.fromkeys([*it.topic, *syn])))
    return list(dict.fromkeys(q for q in out if q.strip()))[:MAX_QUERIES]
