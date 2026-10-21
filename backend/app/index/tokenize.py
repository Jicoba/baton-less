"""한국어 bi-gram 토큰화 (PostgreSQL 'simple' 전문 검색용).

'회신대기', '회신 대기 중', '회신을' 이 모두 '회신' bi-gram 으로 만나도록 한글 낱말은 2글자 단위로 쪼갠다.
"""
from __future__ import annotations

import re

_TOKEN = re.compile(r"[가-힣]+|[a-zA-Z]+|\d+")
_STOP = {"및", "등", "의", "를", "을", "은", "는", "이", "가", "에", "와", "과", "로", "으로", "도", "만"}


def tokens(text: str) -> list[str]:
    out: list[str] = []
    for tok in _TOKEN.findall(text.lower()):
        if tok in _STOP:
            continue
        if "가" <= tok[0] <= "힣":
            if len(tok) == 1:
                continue
            out.append(tok)
            if len(tok) > 2:
                out.extend(tok[i:i + 2] for i in range(len(tok) - 1))
        elif len(tok) >= 2 or tok.isdigit():
            out.append(tok)
    return out


def build_search_text(*parts: str) -> str:
    return " ".join(tokens(" ".join(p for p in parts if p)))


def build_tsquery(query: str) -> str | None:
    """OR 질의. 원 낱말과 bi-gram 을 모두 넣고 순위는 ts_rank_cd 로 매긴다."""
    terms = list(dict.fromkeys(tokens(query)))
    if not terms:
        return None
    return " | ".join(terms[:64])
