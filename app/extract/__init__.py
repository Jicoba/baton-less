"""[1단계] 문서 추출기: 파일 바이트 → Segment(텍스트 + 원문 위치) 목록.

형식마다 모듈 하나씩 둔다.
  hwp.py   한글 HWP 5.0 (직접 구현한 바이너리 해석기)
  hwpx.py  한글 HWPX (OWPML XML)
  pdf.py   PDF (쪽·표)
  excel.py 엑셀 XLSX·XLS, CSV (시트·셀 범위)
  word.py  워드 DOCX
  text.py  TXT·MD
  eml.py   메일 EML (첨부파일 포함)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import PurePath
from typing import Callable

from .base import ExtractError, ExtractResult, Segment
from .eml import extract_eml
from .excel import extract_csv, extract_xls, extract_xlsx
from .hwp import extract_hwp
from .hwpx import extract_hwpx
from .pdf import extract_pdf
from .text import extract_text
from .word import extract_docx

log = logging.getLogger(__name__)

EXTRACTORS: dict[str, Callable[[bytes, str], ExtractResult]] = {
    "hwp": lambda data, name: extract_hwp(data),
    "hwpx": lambda data, name: extract_hwpx(data),
    "pdf": lambda data, name: extract_pdf(data),
    "xlsx": lambda data, name: extract_xlsx(data),
    "xlsm": lambda data, name: extract_xlsx(data),
    "xls": lambda data, name: extract_xls(data),
    "csv": lambda data, name: extract_csv(data, PurePath(name).stem[:31] or "CSV"),
    "docx": lambda data, name: extract_docx(data),
    "txt": lambda data, name: extract_text(data),
    "md": lambda data, name: extract_text(data, is_md=True),
    "eml": lambda data, name: extract_eml(data),
}
SUPPORTED = set(EXTRACTORS)

FORMAT_LABELS = {
    "hwp": "한글(HWP)", "hwpx": "한글(HWPX)", "pdf": "PDF", "xlsx": "엑셀", "xlsm": "엑셀", "xls": "엑셀(구형)",
    "csv": "CSV", "docx": "워드", "txt": "텍스트", "md": "마크다운", "eml": "메일",
}

__all__ = ["EXTRACTORS", "FORMAT_LABELS", "SUPPORTED", "ExtractError", "ExtractResult", "Extraction", "Segment",
           "extract", "file_ext"]


@dataclass
class Extraction:
    result: ExtractResult
    format: str = ""
    error: str = ""


def file_ext(name: str) -> str:
    return PurePath(name).suffix.lower().lstrip(".")


def _sniff(data: bytes, ext: str) -> str:
    """확장자와 실제 형식이 다를 때 바로잡는다(예: HWPX 를 .hwp 로 저장한 파일)."""
    head = data[:8]
    if ext == "hwp" and head.startswith(b"PK"):
        return "hwpx"
    if ext == "hwpx" and head.startswith(b"\xd0\xcf\x11\xe0"):
        return "hwp"
    if ext in ("xlsx", "xlsm") and head.startswith(b"\xd0\xcf\x11\xe0"):
        return "xls"
    return ext


def extract(data: bytes, filename: str, max_chars: int = 300_000) -> Extraction:
    """파일 하나를 추출한다. 실패해도 예외를 던지지 않고 사유를 돌려준다(다른 파일 처리는 계속)."""
    ext = file_ext(filename)
    if ext not in EXTRACTORS:
        return Extraction(ExtractResult(), ext, f"지원하지 않는 형식입니다(.{ext}).")
    fmt = _sniff(data, ext)
    try:
        result = EXTRACTORS[fmt](data, filename)
    except ExtractError as e:
        return Extraction(ExtractResult(), fmt, str(e))
    except Exception as e:  # 손상된 파일 등
        log.exception("추출 실패: %s", filename)
        return Extraction(ExtractResult(), fmt, f"추출 중 오류가 발생했습니다({type(e).__name__}: {e}).")

    total, kept = 0, []
    for seg in result.segments:
        # PostgreSQL 텍스트에 넣을 수 없는 NUL 문자를 마지막으로 걸러낸다.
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
        return Extraction(result, fmt, "추출된 글자가 없습니다.")
    return Extraction(result, fmt)
