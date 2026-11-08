"""AI 에 주는 JSON 형식(스키마)은 Claude·OpenAI 의 structured outputs 가 받는 모양이어야 한다.

객체마다 additionalProperties: false 가 없으면 Claude 는 400 으로 거절한다(문서 요약·자료 분류가 그렇게 늘 실패했었다).
"""
import pytest

from app.handover import draft, factsheet, qa, review, summarize
from app.settings import get_settings


def _objects(node, path="$"):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield path, node
        for k, v in node.items():
            yield from _objects(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _objects(v, f"{path}[{i}]")


SCHEMAS = {"facts": factsheet.FACTS_SCHEMA, "qa": qa.QA_SCHEMA, "manual": qa.MANUAL_SCHEMA, "manual_local": qa.MANUAL_LOCAL_SCHEMA,
           "review": review.REVIEW_SCHEMA, "summary": summarize.SUMMARY_SCHEMA, "classify": summarize.CLASSIFY_SCHEMA}


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_fixed_schemas_close_every_object(name):
    for path, obj in _objects(SCHEMAS[name]):
        assert obj.get("additionalProperties") is False, f"{name} {path}"
        assert set(obj.get("required", [])) <= set(obj.get("properties", {})), f"{name} {path}"


def test_draft_schemas_close_every_object():
    for sec in get_settings().handover.sections + get_settings().handover.optional_sections:
        for path, obj in _objects(draft.draft_schema(sec)):
            assert obj.get("additionalProperties") is False, f"{sec.key} {path}"


def test_review_prompt_sends_each_evidence_once_and_checks_risky_items_first():
    """초안 검토: 여러 항목이 같은 원문을 출처로 삼아도 근거는 한 번만 싣고, 일부만 AI 로 볼 때는 확인이 필요한 항목부터."""
    ev = "가온시 AI 교육은 11월 6일까지 교재를 납품한다. " * 5
    rows = [{"id": f"I{i}", "section_title": "현안", "text": f"항목 {i}", "_ev": [ev, f"근거 {i}"]} for i in range(1, 4)]
    shared = review._prompt(rows)
    assert shared.count(ev) == 1 and shared.count("[R1]") == 1 and "근거: R1, R2" in shared
    inline = review._prompt(rows, shared=False)
    assert inline.count(ev) == 3  # 작은 이 PC 모델은 항목 바로 밑에(형식을 잘 따르게)
    assert len(shared) < len(inline) * 0.6

    def row(verdict, flags=(), origin="rule"):
        return {"rule": {"verdict": verdict}, "flags": set(flags), "origin": origin}
    order = sorted([row("ok"), row("ok", origin="llm"), row("partial"), row("ok", ["unverified"], "llm")], key=review._priority)
    assert [review._priority(r) for r in order] == [0, 0, 1, 2]
