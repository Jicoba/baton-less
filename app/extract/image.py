"""그림 파일(PNG·JPG·TIFF·BMP·WEBP) — OCR 로 글자를 읽는다(app/ocr). 여러 쪽 TIFF 는 쪽마다."""
from __future__ import annotations

import io
from itertools import islice
from typing import Callable

from .base import ExtractError, ExtractResult, NeedsOcr, Segment, lines_to_paragraphs

IMAGE_EXTS = ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp")
MAX_FRAMES = 50

OcrReader = Callable[..., list[str]]


def extract_image(data: bytes, ocr: OcrReader | None) -> ExtractResult:
    from PIL import Image, ImageSequence

    if ocr is None:
        raise NeedsOcr("그림 파일입니다. OCR 을 켜면 글자를 읽습니다(AI 설정 → 이 PC 진단).")
    try:
        img = Image.open(io.BytesIO(data))
        frames = [f.copy() for f in islice(ImageSequence.Iterator(img), MAX_FRAMES)]
    except Exception as e:  # noqa: BLE001 — 손상·너무 큰 그림(DecompressionBomb)
        raise ExtractError(f"그림을 열 수 없습니다: {e}") from e
    segments: list[Segment] = []
    for no, frame in enumerate(frames, start=1):
        loc = {"page": no, "ocr": True} if len(frames) > 1 else {"ocr": True}
        label = f"{no}쪽(OCR)" if len(frames) > 1 else "그림(OCR)"
        for para in lines_to_paragraphs(ocr(frame)):
            segments.append(Segment(text=para, kind="paragraph", loc=loc, label=label))
    if not segments:
        raise ExtractError("그림에서 글자를 찾지 못했습니다.")
    warnings = ["그림의 글자를 OCR 로 읽었습니다 — 숫자·이름은 원본과 대조해 확인하세요."]
    return ExtractResult(segments=segments, meta={"page_count": len(frames), "ocr": True}, warnings=warnings)
