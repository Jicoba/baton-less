"""Segment → 검색 청크.

같은 문서의 연속 Segment 를 chunk_chars 이내로 묶는다. 제목(heading)이 나오면 새 청크를 시작하고,
가장 가까운 제목을 청크 문맥으로 남긴다(검색 텍스트와 임베딩 입력에만 쓰고 화면 원문에는 넣지 않는다).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ChunkDraft:
    ord: int
    seg_start: int  # Segment.ord 범위
    seg_end: int
    text: str
    text_masked: str
    label: str
    heading: str


def _label_range(first: str, last: str) -> str:
    if not last or first == last:
        return first
    # 같은 접두어(예: '3쪽')면 하나만, 표 행이면 범위로
    if first.split(" ")[0] == last.split(" ")[0] and first.endswith("쪽") and last.endswith("쪽"):
        return first
    return f"{first} ~ {last}"


def make_chunks(segments: list[dict], chunk_chars: int = 700) -> list[ChunkDraft]:
    """segments: [{ord, kind, text, text_masked, label}] (문서 순서)."""
    chunks: list[ChunkDraft] = []
    buf: list[dict] = []
    heading = ""

    def flush() -> None:
        if not buf:
            return
        chunks.append(ChunkDraft(
            ord=len(chunks),
            seg_start=buf[0]["ord"],
            seg_end=buf[-1]["ord"],
            text="\n".join(s["text"] for s in buf),
            text_masked="\n".join(s.get("text_masked") or s["text"] for s in buf),
            label=_label_range(buf[0]["label"], buf[-1]["label"]),
            heading=heading,
        ))
        buf.clear()

    size = 0
    for seg in segments:
        text = seg["text"]
        if seg["kind"] == "heading":
            flush()
            size = 0
            heading = text[:200]
        # 쪽·시트가 바뀌면 출처 위치가 섞이지 않도록 새 청크로 나눈다.
        if buf and _page_key(buf[-1]) != _page_key(seg):
            flush()
            size = 0
        if buf and size + len(text) > chunk_chars:
            flush()
            size = 0
        buf.append(seg)
        size += len(text) + 1
    flush()
    return chunks


def _page_key(seg: dict):
    loc = seg.get("loc") or {}
    return (loc.get("page"), loc.get("sheet"), loc.get("attachment"), loc.get("table"))
