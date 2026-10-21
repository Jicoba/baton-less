"""확장자별 추출기 선택과 실패 처리."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .base import ExtractError, ExtractResult
from .docx_ext import extract_docx
from .eml_ext import extract_eml
from .hwp_ext import extract_hwp
from .hwpx_ext import extract_hwpx
from .pdf_ext import extract_pdf
from .spreadsheet import extract_xls, extract_xlsx
from .text import extract_csv, extract_text_file

log = logging.getLogger(__name__)

EXTRACTORS: dict[str, Callable[[Path], ExtractResult]] = {
    "hwp": extract_hwp,
    "hwpx": extract_hwpx,
    "pdf": extract_pdf,
    "xlsx": extract_xlsx,
    "xlsm": extract_xlsx,
    "xls": extract_xls,
    "csv": extract_csv,
    "docx": extract_docx,
    "txt": extract_text_file,
    "md": extract_text_file,
    "eml": extract_eml,
}
SUPPORTED = set(EXTRACTORS)

FORMAT_LABELS = {
    "hwp": "한글(HWP)", "hwpx": "한글(HWPX)", "pdf": "PDF", "xlsx": "엑셀", "xlsm": "엑셀", "xls": "엑셀(구형)",
    "csv": "CSV", "docx": "워드", "txt": "텍스트", "md": "마크다운", "eml": "메일",
}


@dataclass
class Extraction:
    result: ExtractResult
    error: str = ""


def _sniff_ext(path: Path, ext: str) -> str:
    """확장자와 실제 형식이 다를 때 바로잡는다(예: HWPX 를 .hwp 로 저장)."""
    head = path.read_bytes()[:8]
    if ext == "hwp" and head.startswith(b"PK"):
        return "hwpx"
    if ext == "hwpx" and head.startswith(b"\xd0\xcf\x11\xe0"):
        return "hwp"
    if ext in ("xlsx", "xlsm") and head.startswith(b"\xd0\xcf\x11\xe0"):
        return "xls"
    return ext


def extract_path(path: Path, max_chars: int = 300_000) -> Extraction:
    ext = path.suffix.lower().lstrip(".")
    if ext not in EXTRACTORS:
        return Extraction(ExtractResult(), error=f"지원하지 않는 형식입니다(.{ext}).")
    try:
        ext = _sniff_ext(path, ext)
        result = EXTRACTORS[ext](path)
    except ExtractError as e:
        return Extraction(ExtractResult(), error=str(e))
    except Exception as e:  # 예상하지 못한 파일 손상 등: 다른 파일 처리는 계속한다.
        log.exception("추출 실패: %s", path)
        return Extraction(ExtractResult(), error=f"추출 중 오류가 발생했습니다({type(e).__name__}: {e}).")

    # 파일당 글자 수 상한
    total, kept = 0, []
    for seg in result.segments:
        # PostgreSQL 텍스트에 넣을 수 없는 NUL 등 제어문자를 마지막으로 한 번 더 걸러낸다.
        seg.text = seg.text.replace("\x00", "")
        seg.label = seg.label.replace("\x00", "")
        if not seg.text.strip():
            continue
        total += len(seg.text)
        if total > max_chars:
            result.warnings.append(f"본문이 길어 앞부분 {max_chars:,}자까지만 사용합니다.")
            break
        kept.append(seg)
    result.segments = kept
    if not kept:
        return Extraction(result, error="추출된 글자가 없습니다.")
    return Extraction(result)
