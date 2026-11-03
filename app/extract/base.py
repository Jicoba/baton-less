"""추출기 공통 자료구조와 도우미.

모든 추출기는 파일 바이트를 Segment(텍스트 + 원문 위치) 목록으로 바꾼다.
위치(loc·label)는 출처 표시에 쓰이므로 사람이 원문에서 바로 찾을 수 있는 단위(쪽·표 행·시트 셀·문단)로 남긴다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

_WS = re.compile(r"[ \t  -​　]+")
_MANY_NL = re.compile(r"\n{3,}")
# 문단 시작으로 보는 머리 기호 (공문서 개조식 포함)
_BULLET = re.compile(r"^\s*([○●◦•·∙\-–□■◇◆▶▷※☞]|[0-9]{1,2}[.)]|[가-하][.)]|\([0-9가-하]{1,2}\)|[①-⑳])\s*")


class ExtractError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 추출 실패 사유."""


class NeedsOcr(ExtractError):
    """글자 층이 없는 스캔 PDF·그림인데 OCR 이 꺼져 있음 — 실패가 아니라 '제외(OCR 꺼짐)'로 둔다."""


@dataclass
class Segment:
    text: str
    kind: str = "paragraph"  # paragraph | heading | table_row | sheet_row | email_header | note
    loc: dict = field(default_factory=dict)
    label: str = ""

    def to_dict(self) -> dict:
        return {"text": self.text, "kind": self.kind, "loc": self.loc, "label": self.label}


@dataclass
class ExtractResult:
    segments: list[Segment] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return sum(len(s.text) for s in self.segments)


def clean_text(text: str) -> str:
    """공백·제어문자 정리. 줄바꿈은 유지한다."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)
    lines = [_WS.sub(" ", ln).strip() for ln in text.split("\n")]
    return _MANY_NL.sub("\n\n", "\n".join(lines)).strip()


def is_bullet_start(line: str) -> bool:
    return bool(_BULLET.match(line))


def lines_to_paragraphs(lines: Iterable[str]) -> list[str]:
    """줄 단위 텍스트(PDF 등)를 문단으로 묶는다.

    빈 줄, 머리 기호로 시작하는 줄, 짧은 제목 줄에서 문단을 나눈다.
    """
    paras: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            paras.append(" ".join(buf).strip())
            buf.clear()

    for raw in lines:
        line = _WS.sub(" ", raw).strip()
        if not line:
            flush()
            continue
        if is_bullet_start(line) and buf:
            flush()
        buf.append(line)
        # 문장 끝(마침표·종결어미) 또는 짧은 제목 줄이면 문단을 닫는다.
        if len(line) <= 25 and not line.endswith((",", "·")) and len(buf) == 1 and not is_bullet_start(line):
            flush()
        elif line.endswith(("다.", "음.", "함.", "임.", "요.", "니다.", ".", "?", "!")) and len(" ".join(buf)) > 60:
            flush()
    flush()
    return [p for p in paras if p]


def _short(cell: str, limit: int = 30) -> bool:
    return 0 < len(cell) <= limit and "\n" not in cell


def table_to_segments(
    grid: list[list[str]],
    base_loc: dict,
    label_prefix: str,
    row_label: str = "행",
) -> list[Segment]:
    """2차원 표를 행 단위 Segment 로 펼친다.

    - 머리행이 있으면 각 행을 "머리: 값 | 머리: 값" 형태로 만든다(검색·LLM 이해에 유리).
    - 2열 표에서 왼쪽 열이 짧은 항목명이면 "항목: 값" 형태로 만든다.
    - 위치(loc)의 cells 에 칸 값을 그대로 남겨, 마크다운·HWPX 로 바꾸거나 칸 단위로 비교할 때 표를 다시 짠다.
    """
    rows = [[clean_text(c or "").replace("\n", " ") for c in row] for row in grid]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return []
    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]

    segments: list[Segment] = []
    caption = ""
    start = 0
    # 첫 행이 표 전체에 걸친 제목 셀(병합)이면 표 제목으로 쓰고 다음 행부터 본다.
    if ncols >= 2 and len(rows) >= 3 and sum(1 for c in rows[0] if c) == 1 and rows[0][0]:
        caption = rows[0][0]
        segments.append(Segment(text=caption, kind="table_row", loc={**base_loc, "row": 1, "caption": True, "cells": [caption]},
                                label=f"{label_prefix} 1{row_label}"))
        start = 1
    body = rows[start:]
    kv_mode = ncols == 2 and all(_short(r[0], 20) for r in body) and len(body) >= 2
    header: list[str] | None = None
    if not kv_mode and len(body) >= 2:
        first = body[0]
        filled = [c for c in first if c]
        if len(filled) >= max(2, int(ncols * 0.6)) and all(_short(c) for c in filled):
            header = first
            segments.append(Segment(
                text=" | ".join(c for c in first if c),
                kind="table_row",
                loc={**base_loc, "row": start + 1, "header": True, "cells": first},
                label=f"{label_prefix} 머리행",
            ))
            start += 1

    for idx in range(start, len(rows)):
        row = rows[idx]
        if kv_mode:
            text = f"{row[0]}: {row[1]}" if row[1] else row[0]
        elif header:
            parts = []
            for h, v in zip(header, row):
                if not v:
                    continue
                parts.append(f"{h}: {v}" if h and h != v else v)
            text = " | ".join(parts)
        else:
            text = " | ".join(c for c in row if c)
        if not text.strip():
            continue
        if caption:
            text = f"[{caption}] {text}"
        segments.append(Segment(
            text=text,
            kind="table_row",
            loc={**base_loc, "row": idx + 1, "cells": row},
            label=f"{label_prefix} {idx + 1}{row_label}",
        ))
    return segments


def fill_merged(grid_cells: list[tuple[int, int, int, int, str]], nrows: int, ncols: int) -> list[list[str]]:
    """(행, 열, 행병합, 열병합, 텍스트) 목록을 격자로 만든다. 세로 병합은 아래 행에도 값을 채운다."""
    grid = [["" for _ in range(ncols)] for _ in range(nrows)]
    for r, c, rs, cs, text in grid_cells:
        if r >= nrows or c >= ncols:
            continue
        for dr in range(max(rs, 1)):
            if r + dr < nrows:
                grid[r + dr][c] = text
    return grid
