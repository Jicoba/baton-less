"""PDF 비식별본: 개인정보 자리를 검게 칠하고 글자 층을 없앤 PDF 를 만든다(사례6 Nothing 참고, 코드는 직접 구현).

쪽마다 그림으로 그린 뒤(pypdfium2) 가릴 값의 글자 위치(pdfplumber)에 검은 상자를 칠하고, 그림만으로 PDF 를 다시 만든다.
글자 층이 없으므로 복사·검색으로 원래 값이 새지 않는다. 대신 결과 PDF 에서는 글자를 고를 수 없다.
가릴 값을 쪽에서 찾지 못하면(줄바꿈으로 갈라진 값 등) 결과와 함께 알려 사람이 확인하게 한다.
"""
from __future__ import annotations

import io
import re

DPI = 150
PAD = 1.5  # 상자를 글자보다 조금 넉넉하게(포인트)


def _boxes(page, value: str) -> list[tuple[float, float, float, float]]:
    """쪽에서 값이 있는 자리(포인트 단위 x0, top, x1, bottom). 글자 사이 띄어쓰기가 달라도 찾는다."""
    try:
        hits = page.search(value, regex=False, case=True)
        if not hits:
            pattern = r"\s*".join(re.escape(ch) for ch in value if not ch.isspace())
            hits = page.search(pattern, regex=True, case=True) if pattern else []
    except Exception:  # noqa: BLE001 — 글자 정보를 읽지 못하는 쪽
        return []
    return [(h["x0"], h["top"], h["x1"], h["bottom"]) for h in hits]


def redact_pdf(data: bytes, targets: dict[int, set[str]], dpi: int = DPI) -> tuple[bytes, dict]:
    """targets: 쪽 번호(1부터) → 가릴 값들. 반환: (PDF 바이트, {'boxes': 칠한 상자 수, 'missing': [(쪽, 값)]})."""
    import pdfplumber
    import pypdfium2 as pdfium
    from PIL import ImageDraw

    images = []
    boxes = 0
    missing: list[tuple[int, str]] = []
    scale = dpi / 72
    pdf = pdfium.PdfDocument(data)
    try:
        with pdfplumber.open(io.BytesIO(data)) as plumber:
            for i in range(len(pdf)):
                img = pdf[i].render(scale=scale).to_pil().convert("RGB")
                draw = ImageDraw.Draw(img)
                page = plumber.pages[i]
                # pdfplumber 좌표는 쪽 상자(mediabox) 기준이고, 그림은 잘린 상자(cropbox) 기준이라 차이만큼 옮긴다.
                ox, oy = float(page.bbox[0]), float(page.bbox[1])
                for value in sorted(targets.get(i + 1, ()), key=len, reverse=True):
                    found = _boxes(page, value)
                    if not found:
                        missing.append((i + 1, value))
                    for x0, top, x1, bottom in found:
                        draw.rectangle([(x0 - ox - PAD) * scale, (top - oy - PAD) * scale,
                                        (x1 - ox + PAD) * scale, (bottom - oy + PAD) * scale], fill="black")
                        boxes += 1
                images.append(img)
    finally:
        pdf.close()
    if not images:
        raise ValueError("쪽이 없는 PDF 입니다.")
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=dpi, quality=85)
    return out.getvalue(), {"boxes": boxes, "missing": missing}
