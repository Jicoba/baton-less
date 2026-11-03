"""[1단계] 문서 추출기: 파일 바이트 → Segment(텍스트 + 원문 위치) 목록.

형식마다 모듈 하나씩 둔다.
  hwp.py   한글 HWP 5.0 (직접 구현한 바이너리 해석기)
  hwpx.py  한글 HWPX (OWPML XML)
  pdf.py   PDF (쪽·표)
  excel.py 엑셀 XLSX·XLS, CSV (시트·셀 범위)
  word.py  워드 DOCX
  odt.py   오픈문서 ODT (업무관리시스템에서 내려받은 공문 본문 등)
  pptx.py  파워포인트 PPTX (슬라이드별)
  text.py  TXT·MD
  eml.py   메일 EML (첨부파일 포함)
  image.py 그림 PNG·JPG·TIFF 등 (OCR — app/ocr 가 읽기 함수를 넘겨줄 때만)
암호가 걸린 오피스 문서(OOXML 암호화)는 여기서 먼저 알아보고 알기 쉬운 사유를 돌려준다.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import PurePath
from typing import Callable

from .base import ExtractError, ExtractResult, NeedsOcr, Segment
from .eml import extract_eml
from .excel import extract_csv, extract_xls, extract_xlsx
from .hwp import extract_hwp
from .hwpx import extract_hwpx
from .image import IMAGE_EXTS, extract_image
from .odt import extract_odt
from .pdf import extract_pdf
from .pptx import extract_pptx
from .text import extract_text
from .word import extract_docx

log = logging.getLogger(__name__)

EXTRACTORS: dict[str, Callable[[bytes, str], ExtractResult]] = {
    "hwp": lambda data, name: extract_hwp(data),
    "hwpx": lambda data, name: extract_hwpx(data),
    "pdf": lambda data, name, ocr=None: extract_pdf(data, ocr),
    "xlsx": lambda data, name: extract_xlsx(data),
    "xlsm": lambda data, name: extract_xlsx(data),
    "xls": lambda data, name: extract_xls(data),
    "csv": lambda data, name: extract_csv(data, PurePath(name).stem[:31] or "CSV"),
    "docx": lambda data, name: extract_docx(data),
    "odt": lambda data, name: extract_odt(data),
    "pptx": lambda data, name: extract_pptx(data),
    "txt": lambda data, name: extract_text(data),
    "md": lambda data, name: extract_text(data, is_md=True),
    "eml": lambda data, name: extract_eml(data),
    **{ext: (lambda data, name, ocr=None: extract_image(data, ocr)) for ext in IMAGE_EXTS},
}
OCR_FORMATS = {"pdf", *IMAGE_EXTS}  # OCR 읽기 함수를 받는 형식
SUPPORTED = set(EXTRACTORS)

FORMAT_LABELS = {
    "hwp": "한글(HWP)", "hwpx": "한글(HWPX)", "pdf": "PDF", "xlsx": "엑셀", "xlsm": "엑셀", "xls": "엑셀(구형)",
    "csv": "CSV", "docx": "워드", "odt": "오픈문서(ODT)", "pptx": "파워포인트", "txt": "텍스트", "md": "마크다운",
    "eml": "메일", **{ext: "그림" for ext in IMAGE_EXTS},
}
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ENCRYPTED_MSG = "암호가 걸린 문서입니다. 문서 프로그램에서 암호를 풀어 저장한 뒤 다시 올리세요."

__all__ = ["EXTRACTORS", "FORMAT_LABELS", "IMAGE_EXTS", "OCR_FORMATS", "SUPPORTED", "ExtractError", "NeedsOcr", "ExtractResult", "Extraction", "Segment",
           "extract", "file_ext"]


@dataclass
class Extraction:
    result: ExtractResult
    format: str = ""
    error: str = ""
    needs_ocr: bool = False  # 스캔·그림인데 OCR 이 꺼져 있음(실패 대신 '제외')


def file_ext(name: str) -> str:
    return PurePath(name).suffix.lower().lstrip(".")


def _encrypted_ooxml(data: bytes) -> bool:
    """암호를 건 XLSX·DOCX·PPTX 는 ZIP 이 아니라 OLE 파일 안의 EncryptedPackage 로 저장된다."""
    if not data.startswith(OLE_MAGIC):
        return False
    try:
        import olefile

        with olefile.OleFileIO(data) as ole:
            return ole.exists("EncryptedPackage")
    except Exception:  # noqa: BLE001 — 손상된 파일은 추출기가 사유를 낸다
        return False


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


def extract(data: bytes, filename: str, max_chars: int = 300_000, ocr: Callable | None = None) -> Extraction:
    """파일 하나를 추출한다. 실패해도 예외를 던지지 않고 사유를 돌려준다(다른 파일 처리는 계속).
    ocr: 그림 한 장 → 글 줄 목록(app.ocr.reader()). 주면 스캔 PDF 쪽·그림 파일을 읽는다."""
    ext = file_ext(filename)
    if ext not in EXTRACTORS:
        return Extraction(ExtractResult(), ext, f"지원하지 않는 형식입니다(.{ext}).")
    if ext in ("xlsx", "xlsm", "docx", "pptx") and _encrypted_ooxml(data):
        return Extraction(ExtractResult(), ext, ENCRYPTED_MSG)
    fmt = _sniff(data, ext)
    try:
        result = EXTRACTORS[fmt](data, filename, ocr=ocr) if fmt in OCR_FORMATS else EXTRACTORS[fmt](data, filename)
    except NeedsOcr as e:
        return Extraction(ExtractResult(), fmt, str(e), needs_ocr=True)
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
