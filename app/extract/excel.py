"""표 형식 파일(XLSX·XLSM·XLS·CSV) 추출. 출처 위치는 '시트명!A5:F5' 형태로 남긴다."""
from __future__ import annotations

import csv
import datetime as dt
import io

from .base import ExtractError, ExtractResult, Segment, clean_text
from .text import decode_bytes

MAX_ROWS_PER_SHEET = 10_000


def _col_letter(idx: int) -> str:
    """0부터 시작하는 열 번호를 엑셀 열 문자로 바꾼다."""
    s = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


def _fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        return value.strftime("%Y-%m-%d") if value.time() == dt.time(0) else value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, dt.date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return str(value)
    return clean_text(str(value)).replace("\n", " ")


def _looks_header(cells: list[str]) -> bool:
    filled = [c for c in cells if c]
    if len(filled) < 2:
        return False
    return all(len(c) <= 30 and not c.replace(",", "").replace(".", "").replace("-", "").isdigit() for c in filled)


def _sheet_to_segments(name: str, rows: list[list[str]], row_offset: int = 1) -> list[Segment]:
    """시트의 행 목록을 Segment 로 만든다. 머리행을 만나면 이후 행을 '머리: 값'으로 표현한다.

    한 시트 안에 표가 여러 개 있을 수 있으므로, 빈 행 다음의 머리행 모양 행은 새 머리행으로 본다.
    """
    segments: list[Segment] = []
    header: list[str] | None = None
    prev_blank = True
    for i, row in enumerate(rows):
        excel_row = i + row_offset
        filled_idx = [j for j, c in enumerate(row) if c]
        if not filled_idx:
            prev_blank = True
            continue
        first, last = filled_idx[0], filled_idx[-1]
        rng = f"{_col_letter(first)}{excel_row}:{_col_letter(last)}{excel_row}" if first != last else f"{_col_letter(first)}{excel_row}"
        loc = {"sheet": name, "row": excel_row, "range": rng, "cells": row[:last + 1]}
        label = f"{name}!{rng}"
        if (header is None or prev_blank) and _looks_header(row) and len(filled_idx) >= 2:
            header = row
            segments.append(Segment(text=" | ".join(c for c in row if c), kind="sheet_row", loc={**loc, "header": True}, label=label))
            prev_blank = False
            continue
        if len(filled_idx) == 1 and header is None:
            # 제목 행 (예: "2026년 교육 일정표")
            segments.append(Segment(text=row[first], kind="heading", loc={k: v for k, v in loc.items() if k != "cells"},
                                    label=label))
        elif header:
            parts = []
            for j in filled_idx:
                h = header[j] if j < len(header) else ""
                parts.append(f"{h}: {row[j]}" if h and h != row[j] else row[j])
            segments.append(Segment(text=" | ".join(parts), kind="sheet_row", loc=loc, label=label))
        else:
            segments.append(Segment(text=" | ".join(row[j] for j in filled_idx), kind="sheet_row", loc=loc, label=label))
        prev_blank = False
    return segments


def extract_xlsx(data: bytes) -> ExtractResult:
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # 손상·암호 파일
        raise ExtractError(f"엑셀 파일을 열 수 없습니다: {e}") from e
    segments: list[Segment] = []
    warnings: list[str] = []
    sheet_names = []
    try:
        for ws in wb.worksheets:
            sheet_names.append(ws.title)
            if getattr(ws, "sheet_state", "visible") != "visible":
                warnings.append(f"숨김 시트 '{ws.title}'도 읽었습니다.")
            rows: list[list[str]] = []
            for k, row in enumerate(ws.iter_rows(values_only=True)):
                if k >= MAX_ROWS_PER_SHEET:
                    warnings.append(f"'{ws.title}' 시트는 {MAX_ROWS_PER_SHEET:,}행까지만 읽었습니다.")
                    break
                rows.append([_fmt(v) for v in row])
            segments.extend(_sheet_to_segments(ws.title, rows))
    finally:
        wb.close()
    props = {}
    try:
        wb2 = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
        props = {"title": wb2.properties.title or "", "creator": wb2.properties.creator or ""}
        wb2.close()
    except Exception:
        pass
    return ExtractResult(segments=segments, meta={"sheets": sheet_names, **props}, warnings=warnings)


def extract_xls(data: bytes) -> ExtractResult:
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=data)
    except Exception as e:
        if "encrypt" in str(e).lower():
            raise ExtractError("암호가 걸린 문서입니다. 문서 프로그램에서 암호를 풀어 저장한 뒤 다시 올리세요.") from e
        raise ExtractError(f"XLS 파일을 열 수 없습니다: {e}") from e
    segments: list[Segment] = []
    for sheet in book.sheets():
        rows: list[list[str]] = []
        for r in range(min(sheet.nrows, MAX_ROWS_PER_SHEET)):
            out = []
            for c in range(sheet.ncols):
                cell = sheet.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        out.append(_fmt(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)))
                        continue
                    except Exception:
                        pass
                out.append(_fmt(cell.value) if cell.value != "" else "")
            rows.append(out)
        segments.extend(_sheet_to_segments(sheet.name, rows))
    return ExtractResult(segments=segments, meta={"sheets": book.sheet_names()})


def extract_csv(data: bytes, sheet_name: str = "CSV") -> ExtractResult:
    text = decode_bytes(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
    rows = [[clean_text(c).replace("\n", " ") for c in row] for row in csv.reader(io.StringIO(text), dialect)]
    warnings = []
    if len(rows) > MAX_ROWS_PER_SHEET:
        warnings.append(f"{MAX_ROWS_PER_SHEET:,}행까지만 읽었습니다.")
        rows = rows[:MAX_ROWS_PER_SHEET]
    segments = _sheet_to_segments(sheet_name, rows)
    return ExtractResult(segments=segments, meta={"rows": len(rows)}, warnings=warnings)
