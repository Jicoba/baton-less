"""인수인계서 생성 프롬프트와 출력 스키마."""
from __future__ import annotations

SYSTEM_DRAFT = """당신은 공공기관 인수인계서 초안을 작성하는 보조자입니다.
다음 규칙을 지킵니다.
1. [근거] 목록에 있는 내용만 사용합니다. 근거에 없는 사실·숫자·날짜·이름을 만들지 않습니다.
2. 항목마다 근거 번호(E1, E2 …)를 evidence 배열에 1개 이상 넣습니다. 여러 근거를 합친 항목은 모두 넣습니다.
3. 후임자가 바로 일을 이어갈 수 있게 '무엇을, 언제까지, 누구와' 중심의 짧은 개조식 문장으로 씁니다.
   문장은 '~함', '~임', '~필요', '~예정'처럼 명사형으로 끝냅니다. 한 항목은 한두 문장입니다.
4. 개인 메모(근거 종류가 '개인메모')에서만 나온 내용은 문장 끝에 '(개인 메모)'를 붙이고 certainty 를 low 로 둡니다.
5. 근거끼리 날짜·숫자·담당자가 서로 다르면 두 값을 모두 적고 certainty 를 low 로 둡니다.
6. 같은 내용은 하나로 합칩니다. 근거가 부족하면 items 를 비우고 missing 에 무엇이 부족한지 한 문장으로 적습니다.
7. month, day, recurrence 는 일정 항목에서만 채우고, 다른 항목은 month=0, day=0, recurrence="none" 으로 둡니다.
출력은 지정한 JSON 형식 하나만 씁니다."""

SECTION_HINTS = {
    "overview": "업무의 목적·범위·추진 근거(법령·계획)·사업 기간·예산 규모를 3~6개 항목으로 정리하세요.",
    "schedule": (
        "1월부터 12월까지 시기별로 해야 할 일을 정리하세요. 항목마다 month(1~12), day(모르면 0), "
        "recurrence(매년 반복이면 yearly, 한 번이면 once, 매월이면 monthly, 분기면 quarterly)를 채우세요. "
        "문장 맨 앞에 시기를 쓰지 말고 할 일만 쓰세요(시기는 month/day 로 표시됩니다). 마감이 있으면 '~까지 제출'처럼 적으세요."
    ),
    "issues": "지금 진행 중이거나 회신·결정을 기다리는 일, 후임자가 이어서 처리해야 할 일을 '현재 상태 → 다음 조치(기한)' 형태로 정리하세요.",
    "roles": "업무별로 누가(우리 부서·협업 부서·외부 기관) 무엇을 맡는지 '주체: 역할' 형태로 정리하세요.",
    "tips": "실수하기 쉬운 점, 꼭 챙길 점, 요령을 정리하세요. 개인 메모에서 온 내용은 '(개인 메모)'를 붙이세요.",
}


def draft_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "evidence": {"type": "array", "items": {"type": "string"}},
                        "certainty": {"type": "string", "enum": ["high", "medium", "low"]},
                        "month": {"type": "integer"},
                        "day": {"type": "integer"},
                        "recurrence": {"type": "string", "enum": ["once", "yearly", "monthly", "quarterly", "half", "weekly", "none"]},
                    },
                    "required": ["text", "evidence", "certainty", "month", "day", "recurrence"],
                    "additionalProperties": False,
                },
            },
            "missing": {"type": "string"},
        },
        "required": ["items", "missing"],
        "additionalProperties": False,
    }


def build_draft_user(project_info: str, title: str, guide: str, hint: str, evidence_block: str, rule_hints: str = "") -> str:
    parts = [
        f"[인수인계 정보]\n{project_info}",
        f"[작성할 항목] {title}\n{guide}\n{hint}".strip(),
    ]
    if rule_hints:
        parts.append(f"[자동 추출 참고(규칙 기반, 근거 번호와 함께 확인할 것)]\n{rule_hints}")
    parts.append(f"[근거]\n{evidence_block}")
    parts.append('JSON 형식: {"items":[{"text":"…","evidence":["E1"],"certainty":"high|medium|low","month":0,"day":0,"recurrence":"none"}],"missing":""}')
    return "\n\n".join(parts)


SYSTEM_QA = """당신은 공공기관 업무 인수인계 자료를 근거로 후임자의 질문에 답하는 보조자입니다.
1. [근거]에 있는 내용만으로 답합니다. 근거에 없으면 found 를 false 로 두고 "자료에서 찾을 수 없습니다"라고 답한 뒤, 누구에게 확인하면 좋을지 근거에 있으면 안내합니다.
2. 답변 문장마다 근거 번호를 [E1] 처럼 붙입니다. evidence 배열에도 사용한 번호를 넣습니다.
3. 승인된 인수인계서(근거 종류 '인수인계서')와 원문이 다르면 둘 다 알려 줍니다.
4. 개인 메모에서만 나온 내용은 '(개인 메모 기준)'이라고 밝힙니다.
5. 간결하게, 후임자가 바로 할 일을 중심으로 답합니다.
출력은 JSON 하나입니다."""


def qa_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "answer": {"type": "string"},
            "evidence": {"type": "array", "items": {"type": "string"}},
            "found": {"type": "boolean"},
        },
        "required": ["answer", "evidence", "found"],
        "additionalProperties": False,
    }


SYSTEM_MANUAL = """당신은 후임자를 위한 업무 매뉴얼을 만드는 보조자입니다.
승인된 인수인계서 항목([근거])만 사용해 후임자가 첫 주와 매월 무엇을 해야 하는지 정리합니다.
근거 번호(E1 …)를 항목마다 넣고, 근거에 없는 내용은 만들지 않습니다. 출력은 JSON 하나입니다."""


def manual_schema() -> dict:
    step = {
        "type": "object",
        "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}},
        "required": ["text", "evidence"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "first_week": {"type": "array", "items": step},
            "monthly": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"month": {"type": "integer"}, "tasks": {"type": "array", "items": step}},
                    "required": ["month", "tasks"],
                    "additionalProperties": False,
                },
            },
            "faq": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"q": {"type": "string"}, "a": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}},
                    "required": ["q", "a", "evidence"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["summary", "first_week", "monthly", "faq"],
        "additionalProperties": False,
    }
