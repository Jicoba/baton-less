"""PDF 추출 (pdfplumber, MIT). 쪽 번호를 출처로 남기고, 표는 행 단위로 펼친다."""
from __future__ import annotations

from pathlib import Path

from .base import ExtractError, ExtractResult, Segment, clean_text, lines_to_paragraphs, table_to_segments

MAX_PAGES = 500


def extract_pdf(path: Path) -> ExtractResult:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    segments: list[Segment] = []
    warnings: list[str] = []
    empty_pages: list[int] = []
    try:
        pdf = pdfplumber.open(str(path))
    except PDFPasswordIncorrect as e:
        raise ExtractError("암호가 걸린 PDF는 읽을 수 없습니다.") from e
    except Exception as e:
        raise ExtractError(f"PDF 파일을 열 수 없습니다: {e}") from e

    with pdf:
        meta = {k.lower(): str(v) for k, v in (pdf.metadata or {}).items() if isinstance(v, (str, int, float))}
        page_count = len(pdf.pages)
        if page_count > MAX_PAGES:
            warnings.append(f"{MAX_PAGES}쪽까지만 읽었습니다(전체 {page_count}쪽).")
        for pno, page in enumerate(pdf.pages[:MAX_PAGES], start=1):
            loc = {"page": pno}
            try:
                tables = page.find_tables()
            except Exception:
                tables = []
            text_page = page
            for t_idx, table in enumerate(tables, start=1):
                try:
                    grid = table.extract()
                except Exception:
                    continue
                segments.extend(table_to_segments(grid, {**loc, "table": t_idx}, f"{pno}쪽 표{t_idx}"))
                try:
                    text_page = text_page.outside_bbox(table.bbox)
                except Exception:
                    pass
            text = clean_text(text_page.extract_text() or "")
            if not text.strip() and not tables:
                empty_pages.append(pno)
                continue
            for para in lines_to_paragraphs(text.split("\n")):
                segments.append(Segment(text=para, kind="paragraph", loc=loc, label=f"{pno}쪽"))

    # 표 Segment 는 같은 쪽 본문보다 앞에 모였으므로 쪽 순서를 유지하도록 정렬한다.
    segments.sort(key=lambda s: s.loc.get("page", 0))
    if empty_pages:
        shown = ", ".join(map(str, empty_pages[:10])) + (" 등" if len(empty_pages) > 10 else "")
        warnings.append(f"글자를 추출하지 못한 쪽이 있습니다(스캔 이미지로 추정, OCR 미지원): {shown}쪽")
    if not segments and empty_pages:
        raise ExtractError("텍스트가 없는 PDF입니다(스캔 이미지로 추정). OCR은 지원하지 않습니다.")
    meta["page_count"] = page_count
    return ExtractResult(segments=segments, meta=meta, warnings=warnings)
