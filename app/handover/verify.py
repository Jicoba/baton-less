"""출처 검증: AI 가 쓴 문장의 숫자·날짜가 인용한 원문에 실제로 있는지 결정적으로 대조하고, 인용문을 고른다."""
from __future__ import annotations

import re

from ..search import tokens
from .facts import uncertainty_cues

_NUM = re.compile(r"\d[\d,.]*")
_DATE_KO = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
# 문장 경계: 줄바꿈, '…다.', 글자 뒤 마침표. '2026. 10. 31.' 같은 날짜의 마침표에서는 자르지 않는다.
_SPLIT = re.compile(r"\n|(?<=다\.)\s+|(?<=[가-힣a-zA-Z)][.!?])\s+")


def _numbers(text: str) -> set[str]:
    out = set()
    for m in _NUM.finditer(text):
        v = m.group(0).replace(",", "").rstrip(".")
        if v:
            out.add(v.lstrip("0") or "0")
    return out


def _date_keys(text: str) -> set[tuple[int, int]]:
    keys = {(int(a), int(b)) for a, b in _DATE_KO.findall(text)}
    for _y, mo, d in re.findall(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", text):
        keys.add((int(mo), int(d)))
    for mo, d in re.findall(r"(?<![\d.])(\d{1,2})\.\s?(\d{1,2})\.", text):
        keys.add((int(mo), int(d)))
    for mo, d in re.findall(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", text):
        keys.add((int(mo), int(d)))
    return keys


_AMOUNT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(억|천만|백만|만|천)?\s*원")
_UNITS = {"억": 10**8, "천만": 10**7, "백만": 10**6, "만": 10**4, "천": 10**3, None: 1}


def _amounts(text: str) -> set[int]:
    """'7,200,000원' · '720만원' · '0.72억 원' 을 모두 원 단위 정수로."""
    out = set()
    for m in _AMOUNT.finditer(text):
        try:
            out.add(round(float(m.group(1).replace(",", "")) * _UNITS[m.group(2)]))
        except ValueError:
            continue
    return out


def unsupported_facts(statement: str, evidence_texts: list[str]) -> list[str]:
    """문장에는 있으나 근거에는 없는 날짜·금액·숫자. 빈 목록이면 검증 통과.

    금액은 원 단위로 바꿔 대조한다(근거 '7,200,000원'을 '7200만원'으로 쓰면 걸린다).
    """
    joined = "\n".join(evidence_texts)
    ev_nums, ev_dates = _numbers(joined), _date_keys(joined)
    ev_amounts = _amounts(joined) | {int(v) for v in ev_nums if v.isdigit() and len(v) >= 4}
    missing = [f"{mo}월 {d}일" for mo, d in _date_keys(statement) if (mo, d) not in ev_dates]
    for m in _AMOUNT.finditer(statement):
        if m.group(2) and (won := next(iter(_amounts(m.group(0))), None)) is not None and won not in ev_amounts:
            missing.append(m.group(0).strip())
    statement = _AMOUNT.sub(lambda m: " " if m.group(2) else m.group(0), statement)  # 단위 금액은 위에서 대조했다
    for v in _numbers(_DATE_KO.sub(" ", statement)):
        if len(v) == 1:  # 한 자리 수(1회·2명)는 흔해서 대조하지 않는다
            continue
        if v not in ev_nums and not any(v in n for n in ev_nums):
            missing.append(v)
    return missing


_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9.\-]{2,}")


def unsupported_terms(statement: str, evidence_texts: list[str]) -> list[str]:
    """문장에 나온 사람 이름 · 영문 낱말이 근거에 없으면(작은 모델이 글자를 깨뜨리거나 지어낸 경우) 돌려준다."""
    from ..pii.service import detector

    joined = "\n".join(evidence_texts)
    low = joined.lower()
    out = [m.value for m in detector().detect(statement) if m.type == "PERSON" and m.value not in joined]
    out += [w for w in _LATIN.findall(statement) if w.lower() not in low]
    return list(dict.fromkeys(out))


def overlap(a: str, b: str) -> float:
    """a 의 낱말 가운데 b 에도 있는 비율."""
    ta, tb = set(tokens(a)), set(tokens(b))
    return len(ta & tb) / len(ta) if ta and tb else 0.0


def similar(a: str, b: str) -> float:
    return max(overlap(a, b), overlap(b, a))


def split_sentences(text: str) -> list[str]:
    return [p.strip() for p in _SPLIT.split(text) if p and p.strip()]


def best_quote(statement: str, chunk_text: str, limit: int = 220) -> str:
    """청크에서 문장과 가장 많이 겹치는 문장(또는 줄)을 인용문으로 고른다."""
    parts = split_sentences(chunk_text)
    if not parts:
        return chunk_text[:limit]
    return max(parts, key=lambda p: overlap(statement, p))[:limit]


def certainty_from(statement: str, evidence_texts: list[str], declared: str = "medium") -> tuple[str, list[str]]:
    """문장·근거에 '~것 같음', '미정', '확인 필요' 같은 표현이 있으면 확실성을 낮춘다."""
    cues = uncertainty_cues(statement) + [c for t in evidence_texts for c in uncertainty_cues(t)]
    if cues:
        return "low", sorted(set(cues))[:5]
    return (declared if declared in ("high", "medium", "low") else "medium"), []
