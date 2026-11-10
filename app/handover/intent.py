"""질문 살피기(AI 없이): 무엇을 묻는지(의도) · 주제 낱말 · 자료의 표현으로 넓힌 검색어.

'앞으로 해야 할 일 정리해줘'처럼 주제 없이 업무 전체를 묻는 질문은 그 낱말이 자료에 그대로 나오지 않는다
(자료는 '추진 예정' · '회신 대기' · '제출 기한'처럼 쓴다). 의도를 가리면
  ① 그런 표현으로 넓힌 검색어로 여러 번 찾고(질의응답 qa.py 가 결과를 합친다)
  ② 인수인계서에서 정리해 둔 현안·일정·업무 항목을 근거에 먼저 넣고
  ③ AI 에게 그 의도에 맞는 정리 방식(기한 미확인 · 상태 확인 필요 표시)을 알려 준다.
규칙만 쓰므로 느린 PC 에서도 질문마다 AI 를 한 번 더 부르지 않는다. 넓힌 검색어는 근거를 찾는 데만 쓰고 답의 근거로 쓰지 않는다.
의도·표현·비슷한 말은 업무 의미 사전(lexicon.py · lexicon.json, 관리자 화면에서 고침)에서 읽는다.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from . import lexicon

MAX_QUERIES = 5  # 원 질문 + 넓힌 검색어(검색 한 번이 수십 ms — 질문마다 이 이상 늘리지 않는다)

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
# 의도를 나타낼 뿐 주제가 아닌 낱말의 앞부분('회신받지' · '진행중인' · '제출해야'). 사전의 질문 표현에서 뽑은 앞부분을 더한다
_CUE_STEMS = ("앞으로", "향후", "이후", "해야", "할일", "후속", "조치", "다음", "남은", "예정", "챙겨", "챙길", "진행", "진척",
              "미결", "미완료", "아직", "끝나", "끝난", "마무리", "못한", "밀린", "현안", "회신", "답변", "대기", "기다",
              "언제", "마감", "까지", "제출", "이번", "이달", "다음달", "누구", "누가", "협조", "개요", "한눈", "전반",
              "현황", "상황", "상태", "처리", "업무", "자료", "문서", "전임자", "후임자")

LOW_MATCH = ("질문의 낱말이 [근거]에 그대로 나오지 않습니다. 근거가 질문과 같은 뜻의 내용을 다루면 그 내용으로 답하고, "
             "같은 뜻이 아니면 found 를 false 로 두고 \"자료에서 찾을 수 없습니다\"라고 답합니다.")
LOW_MATCH_PLAIN = ("질문의 낱말이 [근거]에 그대로 나오지 않습니다. 근거가 질문과 같은 뜻을 다룰 때만 답하고, "
                   "아니면 \"자료에서 찾을 수 없습니다\"라고만 답합니다.")


@dataclass
class Intent:
    key: str = "general"                                   # 주 의도(사전의 카테고리 ID)
    secondary: list[str] = field(default_factory=list)     # 보조 의도(함께 맞은 카테고리 + 연관 카테고리)
    topic: list[str] = field(default_factory=list)         # 주제 낱말(의도를 나타내는 말·의문사·부탁하는 말을 뺀 것)
    broad: bool = False                                    # 주제 없이 업무 전체를 묻는다(낱말 대조로 거르지 않는다)
    months: set[int] = field(default_factory=set)          # 묻는 달('11월' · '이번 달' · '다음 달')

    @property
    def label(self) -> str:
        return lexicon.get().label(self.key)


def words(question: str) -> list[str]:
    """질문의 핵심 낱말: 조사·어미·의문사·부탁하는 말(+ 사전의 '주제가 아닌 말')을 뺀 것(질의응답의 낱말 대조가 쓴다)."""
    skip = QUESTION_WORDS | lexicon.get().ignore_words
    out = []
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", question):
        w = _REQUEST_END.sub("", w) if len(w) > 2 else w
        w = _PARTICLE_END.sub("", w) if len(w) > 2 else w
        if len(w) < 2 or w in skip:
            continue
        w = _VERB_END.sub("", w)
        if len(w) >= 2 and w not in skip:
            out.append(w)
    return out


_stems: dict[str, tuple[str, ...]] = {}


def cue_stems(lex: lexicon.Lexicon) -> tuple[str, ...]:
    """의도를 나타내는 낱말의 앞부분: 기본 목록 + 사전의 질문 표현(정규식이 아닌 것)을 낱말로 나눠 조사·어미를 뗀 것.
    관리자가 '추후 확인' 을 더하면 '추후'·'확인' 은 주제로 세지 않는다(그래야 업무 전체를 묻는 질문으로 본다)."""
    got = _stems.get(lex.version)
    if got is None:
        derived = set()
        for c in lex.categories:
            for expr in lexicon.plain(c.user_expressions):
                for w in expr.split():
                    w = _PARTICLE_END.sub("", w) if len(w) > 2 else w
                    w = _VERB_END.sub("", w) if len(w) > 2 else w
                    if len(w) >= 2:
                        derived.add(w)
        got = tuple(sorted(set(_CUE_STEMS) | derived))
        _stems.clear()
        _stems[lex.version] = got
    return got


def _is_cue(w: str, stems: tuple[str, ...]) -> bool:
    return w.startswith(stems) or bool(re.fullmatch(r"\d{1,2}월|달[에은도]?|주[에는]?", w))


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
    """사전의 카테고리를 순서대로 맞춰 본다: 처음 맞은 것이 주 의도, 함께 맞은 것과 주 의도의 연관 카테고리가 보조 의도(3개까지)."""
    lex = lexicon.get()
    keys = [c.id for c in lex.categories if c.cue.search(question)]
    key = keys[0] if keys else "general"
    cat = lex.category(key)
    secondary = [k for k in dict.fromkeys([*keys[1:], *(cat.related if cat else [])]) if k != key and lex.category(k)][:3]
    stems = cue_stems(lex)
    topic = [w for w in words(question) if not _is_cue(w, stems)]
    return Intent(key=key, secondary=secondary, topic=topic, months=asked_months(question, today),
                  broad=bool(cat and cat.broad) and not topic)


def expand(question: str, it: Intent, missing: list[str] | tuple = ()) -> list[str]:
    """원 질문 + 넓힌 검색어. 업무 전체를 묻는 질문은 의도의 표현을(주 의도 3개 + 보조 의도 1개),
    주제 낱말이 자료에 없으면 비슷한 말을 더한다."""
    lex = lexicon.get()
    out = [question]
    base = " ".join(it.topic)
    if it.broad or (it.key != "general" and missing):
        cat = lex.category(it.key)
        primary = cat.queries() if cat else []
        room = MAX_QUERIES - 2  # 원 질문과 보조 의도 몫 하나를 남긴다
        out += [f"{base} {q}".strip() for q in primary[:room]]
        side = next((c.queries()[0] for k in it.secondary if (c := lex.category(k)) and c.queries()), None)
        if side:
            out.append(f"{base} {side}".strip())
        out += [f"{base} {q}".strip() for q in primary[room:]]
    syn = [s for w in missing for k, v in lex.synonyms.items() if w.startswith(k) for s in v]
    if syn:
        out.insert(1, " ".join(dict.fromkeys([*it.topic, *syn])))
    return list(dict.fromkeys(q for q in out if q.strip()))[:MAX_QUERIES]
