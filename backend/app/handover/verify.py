"""인용 검증: 생성된 문장의 숫자·날짜가 인용한 원문에 실제로 있는지 결정적으로 대조한다."""
from __future__ import annotations

import re

from ..analyze.issues import uncertainty_cues
from ..index.tokenize import tokens

_NUM = re.compile(r"\d[\d,.]*")
_DATE_KO = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_MONTH_KO = re.compile(r"(\d{1,2})\s*월")


def _norm_numbers(text: str) -> set[str]:
    out = set()
    for m in _NUM.finditer(text):
        v = m.group(0).replace(",", "").rstrip(".")
        if v:
            out.add(v.lstrip("0") or "0")
    return out


def _date_keys(text: str) -> set[tuple[int, int]]:
    keys = {(int(a), int(b)) for a, b in _DATE_KO.findall(text)}
    for y, mo, d in re.findall(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", text):
        keys.add((int(mo), int(d)))
    for mo, d in re.findall(r"(?<![\d.])(\d{1,2})\.\s?(\d{1,2})\.", text):
        keys.add((int(mo), int(d)))
    return keys


def unsupported_facts(statement: str, evidence_texts: list[str]) -> list[str]:
    """문장에 있으나 근거에 없는 숫자·날짜 목록. 빈 목록이면 검증 통과."""
    joined = "\n".join(evidence_texts)
    ev_nums = _norm_numbers(joined)
    ev_dates = _date_keys(joined)
    missing = []
    for mo, d in _date_keys(statement):
        if (mo, d) not in ev_dates:
            missing.append(f"{mo}월 {d}일")
    stmt_wo_dates = _DATE_KO.sub(" ", statement)
    for v in _norm_numbers(stmt_wo_dates):
        if len(v) < 2 and not v.isdigit():
            continue
        # 한 자리 수(1~9)는 '1회', '2명' 처럼 흔해서 대조하지 않는다.
        if len(v) == 1:
            continue
        if v not in ev_nums and not any(v in n for n in ev_nums):
            missing.append(v)
    return missing


def overlap_score(a: str, b: str) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta)


# 문장 경계: 줄바꿈, '…다.', 글자 뒤 마침표. '2026. 10. 31.' 같은 날짜의 마침표에서는 자르지 않는다.
_SPLIT = re.compile(r"\n|(?<=다\.)\s+|(?<=[가-힣a-zA-Z)][.!?])\s+")


def split_sentences(text: str) -> list[str]:
    return [p.strip() for p in _SPLIT.split(text) if p and p.strip()]


def best_quote(statement: str, chunk_text: str, limit: int = 220) -> str:
    """청크에서 문장과 가장 많이 겹치는 문장(또는 줄)을 인용문으로 고른다."""
    parts = split_sentences(chunk_text)
    if not parts:
        return chunk_text[:limit]
    best = max(parts, key=lambda p: overlap_score(statement, p))
    return best[:limit]


def certainty_from(statement: str, evidence_texts: list[str], declared: str = "medium") -> tuple[str, list[str]]:
    cues = uncertainty_cues(statement) + [c for t in evidence_texts for c in uncertainty_cues(t)]
    if cues:
        return "low", sorted(set(cues))[:5]
    return declared if declared in ("high", "medium", "low") else "medium", []
