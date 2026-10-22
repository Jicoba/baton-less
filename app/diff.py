"""문서 비교(신구대조): 두 문서를 문단·표 행 단위로 맞대고, 바뀐 곳은 글자·표 칸 단위로 보여 준다(사례4 Kordoc 참고).

같은 업무 폴더에 '계획(안)'과 '계획(최종)'처럼 판이 여러 개 있으면 후임자는 무엇이 바뀌었는지 알아야 한다.
5단계(인수인계서 버전 비교)에서도 같은 함수를 쓴다.

blocks: [(라벨, 글, 칸 목록 또는 None)]
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Document, Segment

_SPACE = re.compile(r"\s+")
# 판 표시(초안·최종·수정·v2·날짜 등)를 빼고 이름을 비교한다.
_VERSION = re.compile(r"[\(\[](초안|최종안?|수정안?|수정본|변경안?|안|사본|복사본|final|draft|copy|v?\d+(\.\d+)?|\d+차)[\)\]]"
                      r"|(?<=[_\-\s])(초안|최종|수정본|사본|final|draft|copy|v\d+(\.\d+)?)$", re.I)
_SEP = re.compile(r"[_\-\s]+")

Block = tuple[str, str, list[str] | None]


def _norm(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def char_spans(old: str, new: str) -> tuple[list[list], list[list]]:
    """글자 단위 차이: 왼쪽·오른쪽 각각 [[같음(eq)|빠짐(del)|더함(ins), 글]] 목록."""
    left: list[list] = []
    right: list[list] = []
    sm = SequenceMatcher(None, old, new, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            left.append(["eq", old[i1:i2]])
            right.append(["eq", new[j1:j2]])
        else:
            if i2 > i1:
                left.append(["del", old[i1:i2]])
            if j2 > j1:
                right.append(["ins", new[j1:j2]])
    return left, right


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _cell_changes(old: list[str] | None, new: list[str] | None, header: list[str] | None) -> list[dict]:
    if not old or not new or len(old) != len(new):
        return []
    out = []
    for i, (a, b) in enumerate(zip(old, new)):
        if _norm(a) != _norm(b):
            if header and i < len(header) and header[i]:
                name = header[i]
            elif i > 0 and _norm(old[0]) == _norm(new[0]) and 0 < len(old[0]) <= 20:
                name = old[0]  # 머리행 없는 '항목 | 내용' 표: 행의 항목명으로 부른다
            else:
                name = f"{i + 1}번째 칸"
            out.append({"column": name, "old": a, "new": b})
    return out


def _pair_replace(left: list[Block], right: list[Block]) -> list[tuple[int | None, int | None]]:
    """바뀐 구간 안에서 비슷한 블록끼리 순서대로 짝짓는다(못 짝지은 것은 빠짐·더함)."""
    pairs: list[tuple[int | None, int | None]] = []
    j = 0
    for i, (_, text, _) in enumerate(left):
        best, best_r = None, 0.45
        for k in range(j, min(j + 4, len(right))):
            r = _ratio(_norm(text), _norm(right[k][1]))
            if r > best_r:
                best, best_r = k, r
        if best is None:
            pairs.append((i, None))
            continue
        pairs.extend((None, k) for k in range(j, best))
        pairs.append((i, best))
        j = best + 1
    pairs.extend((None, k) for k in range(j, len(right)))
    return pairs


def compare(left: list[Block], right: list[Block], header_left: dict | None = None,
            header_right: dict | None = None) -> dict:
    """header_*: 블록 번호 → 그 표의 머리행 칸(칸 이름 표시용)."""
    header_left, header_right = header_left or {}, header_right or {}
    a = [_norm(t) for _, t, _ in left]
    b = [_norm(t) for _, t, _ in right]
    rows: list[dict] = []
    counts = {"equal": 0, "change": 0, "delete": 0, "insert": 0}

    def add(op: str, i: int | None, j: int | None) -> None:
        counts[op] += 1
        row: dict = {"op": op}
        if i is not None:
            row["left"] = {"label": left[i][0], "text": left[i][1]}
        if j is not None:
            row["right"] = {"label": right[j][0], "text": right[j][1]}
        if op == "change":
            row["left"]["spans"], row["right"]["spans"] = char_spans(left[i][1], right[j][1])
            row["cells"] = _cell_changes(left[i][2], right[j][2], header_right.get(j) or header_left.get(i))
        rows.append(row)

    sm = SequenceMatcher(None, a, b, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                add("equal", i1 + k, j1 + k)
        elif op == "delete":
            for i in range(i1, i2):
                add("delete", i, None)
        elif op == "insert":
            for j in range(j1, j2):
                add("insert", None, j)
        else:
            for i, j in _pair_replace(left[i1:i2], right[j1:j2]):
                if i is not None and j is not None:
                    add("change", i1 + i, j1 + j)
                elif i is not None:
                    add("delete", i1 + i, None)
                else:
                    add("insert", None, j1 + j)
    return {"rows": rows, "counts": counts, "similarity": round(sm.ratio(), 3)}


def segment_blocks(db: Session, doc: Document, ctx=None) -> tuple[list[Block], dict[int, list[str]]]:
    """문서의 Segment → 비교용 블록과 표마다의 머리행(칸 이름 표시용). ctx 가 있으면 비식별 글로 비교한다."""
    from .pii.service import segment_matches

    matches = segment_matches(db, doc.id) if ctx else {}
    blocks: list[Block] = []
    headers: dict[int, list[str]] = {}
    header_of: dict[tuple, list[str]] = {}
    for s in db.scalars(select(Segment).where(Segment.document_id == doc.id).order_by(Segment.ord)):
        loc = s.loc or {}
        text = ctx.deid.apply(s.text, matches.get(s.id, [])) if ctx else s.text
        cells = loc.get("cells") if isinstance(loc.get("cells"), list) else None
        if cells and ctx:
            cells = [ctx.free_text(c) for c in cells]
        key = (loc.get("page"), loc.get("sheet"), loc.get("attachment"), loc.get("section"), loc.get("table"))
        if loc.get("header") and cells:
            header_of[key] = cells
        elif cells and key in header_of:
            headers[len(blocks)] = header_of[key]
        blocks.append((s.label, text, cells))
    return blocks, headers


def version_stem(path: str) -> str:
    """'계획(초안)_v2.hwpx' → '계획' (판 표시·확장자·구분 기호를 뺀 이름)."""
    stem = PurePosixPath(path).stem
    for _ in range(2):  # '계획_v2(수정)'처럼 판 표시가 겹친 경우
        stem = _VERSION.sub("", stem)
    return _SEP.sub("", stem).lower()


def similar_names(target: str, others: list[tuple[int, str]], limit: int = 5) -> list[tuple[int, float]]:
    """이름이 비슷한 문서(판이 다른 같은 문서일 가능성). others: [(문서 id, 경로)]."""
    base = version_stem(target)
    scored = []
    for did, path in others:
        r = _ratio(base, version_stem(path)) if base else 0.0
        if r >= 0.6:
            scored.append((did, round(r, 3)))
    return sorted(scored, key=lambda x: -x[1])[:limit]
