"""버전 비교: 같은 자료로 만든 두 버전이 어떻게 다른지 계산한다(서로 다른 AI 가 썼을 수 있다).

인수인계서와 업무매뉴얼을 같은 모양(섹션 → 항목)으로 맞춰 비교한다. 다른 모델이 쓴 글은 뜻이 같아도 문장이 달라
글자 비교로는 짝을 찾지 못하므로, 글자 조각(2-gram) 겹침과 같은 출처로 짝을 짓는다.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter

from .. import llm

WORD = re.compile(r"\s+|\d+|[A-Za-z]+|[가-힣]+|[^\s\dA-Za-z가-힣]")  # 숫자를 글자와 떼어 '15일까지 → 20일까지' 에서 숫자만 표시한다
PAIR_MIN = 0.32       # 이보다 덜 겹치면 같은 내용으로 보지 않는다
REWRITE_BELOW = 0.5   # 이보다 덜 겹치면 글자 표시가 읽기 어렵다 → 두 문장을 그대로 나란히
SAME_SOURCE_BONUS = 0.15  # 같은 근거에서 나온 문장은 표현이 달라도 같은 내용일 가능성이 높다
SAME_DOC_BONUS = 0.05
RULES = "rules"


def _norm(text: str) -> str:
    return " ".join((text or "").split())


def _grams(text: str) -> set[str]:
    t = "".join((text or "").split())
    return {t[i:i + 2] for i in range(len(t) - 1)} or ({t} if t else set())


def _dice(a: set[str], b: set[str]) -> float:
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def _source_keys(it: dict) -> set[tuple]:
    return {(c.get("document_id"), c.get("chunk_id") or c.get("seg")) for c in it.get("citations") or [] if c.get("document_id")}


def _doc_keys(it: dict) -> set:
    return {c.get("document_id") for c in it.get("citations") or [] if c.get("document_id")}


def _word_ops(a: str, b: str) -> list[list[str]]:
    """낱말 단위 차이: [['equal'|'insert'|'delete', 글자], ...]"""
    left, right = WORD.findall(a), WORD.findall(b)
    ops: list[list[str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if tag == "equal":
            ops.append(["equal", "".join(left[i1:i2])])
            continue
        if i2 > i1:
            ops.append(["delete", "".join(left[i1:i2])])
        if j2 > j1:
            ops.append(["insert", "".join(right[j1:j2])])
    return ops


def _side(it: dict) -> dict:
    return {"text": it.get("text", ""), "title": it.get("title", ""), "when": (it.get("data") or {}).get("display", ""),
            "origin": it.get("origin", ""), "flags": it.get("flags") or [], "review": it.get("review", ""),
            "citations": it.get("citations") or []}


def _pair(left: list[dict], right: list[dict]) -> list[tuple[int | None, int | None, float]]:
    """두 항목 목록의 짝: 점수가 높은 것부터 차례로 묶고, 나머지는 한쪽에만 있는 항목. 오른쪽 순서를 따르되 왼쪽만 있는 항목은 제자리에 끼운다."""
    grams_l, grams_r = [_grams(x.get("text", "")) for x in left], [_grams(x.get("text", "")) for x in right]
    src_l, src_r = [_source_keys(x) for x in left], [_source_keys(x) for x in right]
    doc_l, doc_r = [_doc_keys(x) for x in left], [_doc_keys(x) for x in right]
    scored = []
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            if a.get("id") and a.get("id") == b.get("id"):  # 같은 항목을 고친 경우(사람의 수정)
                scored.append((2.0, i, j))
                continue
            base = _dice(grams_l[i], grams_r[j])
            bonus = SAME_SOURCE_BONUS if src_l[i] & src_r[j] else SAME_DOC_BONUS if doc_l[i] & doc_r[j] else 0.0
            if base + bonus >= PAIR_MIN and base > 0.1:
                scored.append((base + bonus, i, j))
    scored.sort(key=lambda x: (-x[0], x[1], x[2]))
    to_left: dict[int, tuple[int, float]] = {}
    used: set[int] = set()
    for score, i, j in scored:
        if i in used or j in to_left:
            continue
        used.add(i)
        to_left[j] = (i, score)
    out: list[tuple[int | None, int | None, float]] = []
    next_left = 0
    for j in range(len(right)):
        if j in to_left:
            i, score = to_left[j]
            for k in range(next_left, i):  # 짝보다 앞에 있던 왼쪽만의 항목을 먼저 놓는다
                if k not in used:
                    out.append((k, None, 0.0))
            next_left = max(next_left, i + 1)
            out.append((i, j, score))
        else:
            out.append((None, j, 0.0))
    out.extend((k, None, 0.0) for k in range(next_left, len(left)) if k not in used)
    return out


def _rows(left: list[dict], right: list[dict]) -> tuple[list[dict], Counter]:
    rows: list[dict] = []
    counts: Counter = Counter()
    for i, j, _score in _pair(left, right):
        if j is None:
            rows.append({"type": "only_a", "a": _side(left[i])})
            counts["only_a"] += 1
            continue
        if i is None:
            rows.append({"type": "only_b", "b": _side(right[j])})
            counts["only_b"] += 1
            continue
        a, b = left[i], right[j]
        same_sources = _source_keys(a) == _source_keys(b)
        row = {"a": _side(a), "b": _side(b), "same_sources": same_sources}
        if not same_sources:
            counts["sources_changed"] += 1
        if _norm(a.get("text", "")) == _norm(b.get("text", "")):
            rows.append(row | {"type": "same"})
            counts["same"] += 1
            continue
        closeness = _dice(_grams(a.get("text", "")), _grams(b.get("text", "")))
        rows.append(row | {"type": "changed", "closeness": round(closeness, 2),
                           "ops": _word_ops(a.get("text", ""), b.get("text", "")) if closeness >= REWRITE_BELOW else None})
        counts["changed"] += 1
    return rows, counts


def compare(a: dict, b: dict) -> dict:
    """두 버전을 섹션별로 맞대어 항목마다 같음 · 바뀜 · 한쪽에만 있음을 돌려준다."""
    secs_a = {s["key"]: s for s in a.get("sections", [])}
    secs_b = {s["key"]: s for s in b.get("sections", [])}
    order = [s["key"] for s in b.get("sections", [])] + [s["key"] for s in a.get("sections", []) if s["key"] not in secs_b]
    total: Counter = Counter()
    out = []
    for key in order:
        sa, sb = secs_a.get(key), secs_b.get(key)
        rows, counts = _rows((sa or {}).get("items", []), (sb or {}).get("items", []))
        total.update(counts)
        out.append({"key": key, "title": (sb or sa or {}).get("title", key), "in_a": sa is not None, "in_b": sb is not None,
                    "by_a": model_name((sa or {}).get("generated_by")) if sa else "",
                    "by_b": model_name((sb or {}).get("generated_by")) if sb else "",
                    "rows": rows, "counts": {k: counts.get(k, 0) for k in ("same", "changed", "only_a", "only_b", "sources_changed")}})
    summary = {k: total.get(k, 0) for k in ("same", "changed", "only_a", "only_b", "sources_changed")}
    return {"summary": summary, "sections": out}


def model_name(ref: str | None) -> str:
    """기록에 남긴 생성 모델('claude:claude-opus-5-5' · 'rules')을 화면 이름으로."""
    return "규칙" if not ref or ref == RULES else llm.model_label(ref)


def models_of(content: dict) -> list[dict]:
    """이 버전을 어떤 AI 가 썼는지: 모델마다 맡은 섹션·항목 수(많은 순). 섹션마다 모델이 다를 수 있다(일부만 다시 만들 때)."""
    sections: Counter = Counter()
    items: Counter = Counter()
    for sec in content.get("sections", []):
        ref = sec.get("generated_by") or RULES
        sections[ref] += 1
        items[ref] += len(sec.get("items", []))
    return [{"ref": ref, "label": model_name(ref), "sections": n, "items": items[ref], "ai": ref != RULES}
            for ref, n in sorted(sections.items(), key=lambda kv: (-items[kv[0]], kv[0]))]


def main_model(models: list[dict]) -> dict:
    """이 버전을 대표하는 모델: AI 가 쓴 섹션이 있으면 그중 가장 많이 쓴 AI, 없으면 규칙."""
    return next((m for m in models if m["ai"]), models[0] if models else {"ref": RULES, "label": "규칙", "ai": False})


def char_count(content: dict) -> int:
    return sum(len(it.get("text", "")) for sec in content.get("sections", []) for it in sec.get("items", []))


def manual_sections(m: dict) -> dict:
    """업무매뉴얼을 인수인계서와 같은 모양(섹션 → 항목)으로: 버전 비교 · 통계 · 내보내기가 같은 코드를 쓴다."""
    by = m.get("model") or RULES
    origin = "llm" if by != RULES else "rule"

    def item(s: dict, text: str | None = None) -> dict:
        return {"title": s.get("title", ""), "text": text if text is not None else s.get("text", ""),
                "citations": s.get("refs") or [], "origin": origin}

    def section(key: str, title: str, items: list[dict]) -> dict:
        return {"key": key, "title": title, "generated_by": by, "items": items}

    months = [section(f"month-{mo.get('month')}", f"{mo.get('month')}월 할 일", [item(t) for t in mo.get("tasks", [])])
              for mo in m.get("monthly", [])]
    faq = [item(f, f"{f.get('q', '')} — {f.get('a', '')}") for f in m.get("faq", [])]
    return {"sections": [section("first_week", "첫 주에 할 일", [item(s) for s in m.get("first_week", [])]), *months,
                         section("faq", "꼭 챙길 점", faq)]}
