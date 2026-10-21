"""TXT·MD·CSV 추출."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from charset_normalizer import from_bytes

from .base import ExtractError, ExtractResult, Segment, clean_text, table_to_segments

_LIST_ITEM = re.compile(r"^([-*+]\s|[-*]\s?\[[ xX]\]|[□■○●·•※]|\d{1,2}[.)]\s)")


def decode_bytes(data: bytes) -> str:
    """UTF-8 → BOM → 한국어 인코딩 순으로 판별한다."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("cp949", "euc-kr"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    best = from_bytes(data).best()
    if best is None:
        raise ExtractError("문자 인코딩을 판별할 수 없습니다.")
    return str(best)


def extract_text_file(path: Path) -> ExtractResult:
    text = decode_bytes(path.read_bytes())
    is_md = path.suffix.lower() == ".md"
    segments: list[Segment] = []
    buf: list[str] = []
    buf_start = 0

    def flush(end_line: int) -> None:
        nonlocal buf
        body = clean_text("\n".join(buf))
        if body:
            label = f"{buf_start}행" if buf_start == end_line else f"{buf_start}~{end_line}행"
            segments.append(Segment(text=body, kind="paragraph", loc={"line": buf_start, "line_end": end_line}, label=label))
        buf = []

    lines = text.split("\n")
    for i, raw in enumerate(lines, start=1):
        line = raw.rstrip()
        stripped = line.strip()
        is_heading = is_md and stripped.startswith("#")
        # 체크리스트·목록 항목은 한 줄씩 독립 문단으로 둔다(할 일 추출에 유리).
        is_item = bool(_LIST_ITEM.match(stripped))
        if not stripped:
            flush(i - 1)
            continue
        if is_heading:
            flush(i - 1)
            segments.append(Segment(text=stripped.lstrip("#").strip(), kind="heading", loc={"line": i, "line_end": i}, label=f"{i}행"))
            continue
        if is_item:
            flush(i - 1)
            buf_start = i
            buf.append(stripped)
            flush(i)
            continue
        if not buf:
            buf_start = i
        buf.append(stripped)
    flush(len(lines))

    # 공문 형식 텍스트('제목: …' 줄)는 그 줄을 제목으로 쓴다.
    subject = next((m.group(1).strip() for s in segments[:12] for m in [re.search(r"(?:^|\n)제\s*목\s*[:：]\s*(.+)", s.text)] if m), "")
    title = subject or next((s.text for s in segments if s.kind == "heading"), "") or (segments[0].text[:60] if segments else "")
    return ExtractResult(segments=segments, meta={"title": title, "line_count": len(lines)})


def extract_csv(path: Path) -> ExtractResult:
    text = decode_bytes(path.read_bytes())
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return ExtractResult(meta={"rows": 0})
    segments = table_to_segments(rows[:20000], base_loc={"sheet": path.stem}, label_prefix="", row_label="행")
    for seg in segments:
        seg.kind = "sheet_row"
        seg.label = seg.label.strip()
    warnings = ["행이 20,000개를 넘어 앞부분만 읽었습니다."] if len(rows) > 20000 else []
    return ExtractResult(segments=segments, meta={"rows": len(rows)}, warnings=warnings)
