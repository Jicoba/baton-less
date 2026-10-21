"""DOCX 추출: 본문 순서대로 문단과 표를 읽는다."""
from __future__ import annotations

from pathlib import Path

from .base import ExtractError, ExtractResult, Segment, clean_text, table_to_segments


def extract_docx(path: Path) -> ExtractResult:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(str(path))
    except Exception as e:
        raise ExtractError(f"DOCX 파일을 열 수 없습니다: {e}") from e

    segments: list[Segment] = []
    para_no = 0
    table_no = 0
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            para = Paragraph(child, document)
            text = clean_text(para.text)
            if not text:
                continue
            para_no += 1
            style = (para.style.name or "").lower() if para.style is not None else ""
            kind = "heading" if style.startswith(("heading", "title", "제목")) else "paragraph"
            segments.append(Segment(text=text, kind=kind, loc={"para": para_no}, label=f"문단 {para_no}"))
        elif tag == "tbl":
            table_no += 1
            table = Table(child, document)
            grid: list[list[str]] = []
            for row in table.rows:
                cells, prev = [], None
                for cell in row.cells:
                    # 가로 병합 셀은 python-docx 가 같은 객체를 반복해 돌려준다.
                    cells.append("" if cell._tc is prev else cell.text)
                    prev = cell._tc
                grid.append(cells)
            segments.extend(table_to_segments(grid, {"table": table_no}, f"표 {table_no}"))

    core = document.core_properties
    meta = {"title": core.title or "", "creator": core.author or "", "created": core.created.isoformat() if core.created else ""}
    return ExtractResult(segments=segments, meta=meta)
