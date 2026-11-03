"""PDF 추출 (pdfplumber, MIT). 쪽 번호를 출처로 남기고, 표는 행 단위로 펼친다.
글자 층이 없는 쪽(스캔)은 OCR 읽기 함수를 받으면 pypdfium2 로 쪽을 그려 읽는다(app/ocr, 216dpi).
"""
from __future__ import annotations

import io
import math
from typing import Callable

from .base import ExtractError, ExtractResult, NeedsOcr, Segment, clean_text, lines_to_paragraphs, table_to_segments

MAX_PAGES = 500
SCAN_MIN_CHARS = 20  # 그림이 있고 글자가 이보다 적은 쪽은 스캔 쪽으로 본다(도장·쪽 번호 정도만 글자로 남은 경우)
OCR_SCALE = 3  # 72dpi × 3 = 216dpi
OCR_MAX_PIXELS = 24_000_000
OCR_MAX_PAGES = 200


def _ocr_pages(data: bytes, pages: list[int], ocr: Callable, warnings: list[str]) -> list[Segment]:
    """스캔 쪽을 그림으로 그려 OCR 로 읽는다. 실패하면 경고만 남긴다(다른 쪽 글자는 그대로 쓴다)."""
    import pypdfium2 as pdfium

    out: list[Segment] = []
    if len(pages) > OCR_MAX_PAGES:
        warnings.append(f"스캔 쪽이 많아 앞 {OCR_MAX_PAGES}쪽만 OCR 로 읽었습니다(전체 {len(pages)}쪽).")
    try:
        doc = pdfium.PdfDocument(data)
        for pno in pages[:OCR_MAX_PAGES]:
            page = doc[pno - 1]
            w, h = page.get_size()
            scale = min(OCR_SCALE, math.sqrt(OCR_MAX_PIXELS / max(w * h, 1)))
            img = page.render(scale=scale).to_pil()
            loc = {"page": pno, "ocr": True}
            for para in lines_to_paragraphs(ocr(img)):
                out.append(Segment(text=para, kind="paragraph", loc=loc, label=f"{pno}쪽(OCR)"))
        doc.close()
    except Exception as e:  # noqa: BLE001 — 모델을 받지 못했거나(오프라인) 그리기 실패
        warnings.append(f"스캔 쪽을 OCR 로 읽지 못했습니다: {e}")
    return out


def extract_pdf(data: bytes, ocr: Callable | None = None) -> ExtractResult:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    segments: list[Segment] = []
    warnings: list[str] = []
    empty_pages: list[int] = []
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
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
            page_segs: list[Segment] = []
            for t_idx, table in enumerate(tables, start=1):
                try:
                    grid = table.extract()
                except Exception:
                    continue
                page_segs.extend(table_to_segments(grid, {**loc, "table": t_idx}, f"{pno}쪽 표{t_idx}"))
                try:
                    text_page = text_page.outside_bbox(table.bbox)
                except Exception:
                    pass
            text = clean_text(text_page.extract_text() or "")
            for para in lines_to_paragraphs(text.split("\n")):
                page_segs.append(Segment(text=para, kind="paragraph", loc=loc, label=f"{pno}쪽"))
            chars = sum(len(seg.text.strip()) for seg in page_segs)
            if chars == 0 or (chars < SCAN_MIN_CHARS and page.images):
                empty_pages.append(pno)
            segments.extend(page_segs)

    shown = ", ".join(map(str, empty_pages[:10])) + (" 등" if len(empty_pages) > 10 else "")
    if empty_pages and ocr is not None:
        read = _ocr_pages(data, empty_pages, ocr, warnings)
        if read:
            segments.extend(read)
            meta["ocr_pages"] = sorted({s.loc["page"] for s in read})
            warnings.append(f"글자 층이 없는 쪽({shown}쪽)을 OCR 로 읽었습니다 — 숫자·이름은 원문과 대조해 확인하세요.")
    elif empty_pages:
        warnings.append(f"글자를 거의 추출하지 못한 쪽이 있습니다(스캔 이미지로 추정, OCR 꺼짐): {shown}쪽")
    # 표 Segment 는 같은 쪽 본문보다 앞에 모였으므로 쪽 순서를 유지하도록 정렬한다.
    segments.sort(key=lambda s: s.loc.get("page", 0))
    if empty_pages and sum(len(s.text.strip()) for s in segments) < SCAN_MIN_CHARS:
        if ocr is None:
            raise NeedsOcr("텍스트가 없는 PDF입니다(스캔 이미지로 추정). OCR 을 켜면 읽을 수 있습니다(AI 설정 → 이 PC 진단).")
        raise ExtractError("스캔 PDF 에서 글자를 읽지 못했습니다.")
    meta["page_count"] = page_count
    return ExtractResult(segments=segments, meta=meta, warnings=warnings)
