"""표 형식 미리보기: 엑셀처럼 열 머리(A·B·C…)와 행 번호가 있는 격자로 그린다.

  XLSX·XLSM  openpyxl — 칸 합치기 · 열 너비 · 행 높이 · 글꼴(굵게·기울임·밑줄·색·크기) · 바탕색 · 정렬 · 테두리 · 표시 형식
  XLS        xlrd — 값 · 칸 합치기
  CSV        값
행 id 는 x{시트 순번}-r-{엑셀 행 번호}(추출기의 loc.sheet · loc.row 와 같음). 시트마다 2,000행 · 100열까지 그린다.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re

from ..extract.excel import _col_letter, _fmt
from ..extract.text import decode_bytes
from . import Masker, color, esc, num, page

MAX_ROWS = 2000
MAX_COLS = 100

CSS = """
.sheets{padding:0 0 10px}
.tabs{display:flex;gap:4px;flex-wrap:wrap;padding:8px 10px 0}
.tabs a{font-size:12px;padding:3px 10px;border:1px solid #ced4da;border-bottom:0;border-radius:4px 4px 0 0;background:#f1f3f5;
  color:#212529;text-decoration:none}
.sheet{margin:10px;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.2);overflow:auto;max-height:none}
.sheet h2{font-size:13px;margin:0;padding:6px 10px;background:#f1f3f5;border-bottom:1px solid #dee2e6;position:sticky;left:0}
.grid{border-collapse:collapse;table-layout:fixed;font:10pt/1.35 'Malgun Gothic','맑은 고딕',Calibri,sans-serif}
.grid td{border:1px solid #e3e6ea;padding:1px 4px;height:20px;white-space:nowrap;overflow:hidden;text-overflow:clip;
  vertical-align:bottom}
.grid td.wrap{white-space:pre-wrap;overflow-wrap:anywhere}
.grid td.spill{overflow:visible;position:relative;z-index:1}
.grid th{background:#f1f3f5;color:#495057;font-weight:normal;font-size:11px;border:1px solid #ced4da;padding:0 3px;text-align:center}
.grid thead th{position:sticky;top:0;z-index:1}
.grid th.rn{position:sticky;left:0;z-index:1;min-width:34px}
.grid tr.hid td{opacity:.45}
.more{font-size:12px;color:#868e96;padding:6px 10px}
"""

_BORDER = {"thin": "1px solid", "hair": "1px solid", "medium": "2px solid", "thick": "3px solid", "dashed": "1px dashed",
           "mediumDashed": "2px dashed", "dotted": "1px dotted", "double": "3px double", "dashDot": "1px dashed",
           "mediumDashDot": "2px dashed", "dashDotDot": "1px dashed", "slantDashDot": "2px dashed"}
_H_ALIGN = {"left": "left", "center": "center", "right": "right", "justify": "justify", "centerContinuous": "center",
            "distributed": "justify", "fill": "left"}
_V_ALIGN = {"top": "top", "center": "middle", "bottom": "bottom", "justify": "middle", "distributed": "middle"}


def _rgb(c) -> str | None:
    """openpyxl 색(ARGB 문자열)만 쓴다. 테마 색·색인 색은 버린다."""
    v = getattr(c, "rgb", None) if c is not None else None
    if getattr(c, "type", "rgb") != "rgb" or not isinstance(v, str) or len(v) not in (6, 8):
        return None
    return color("#" + v[-6:])


def _decimals(fmt: str) -> int:
    m = re.search(r"0\.(0+)", fmt)
    return len(m.group(1)) if m else 0


def _display(value, fmt: str) -> str:
    """표시 형식(number_format)을 흉내 낸다: 쉼표 · 소수 자리 · 백분율 · 날짜."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        if isinstance(value, dt.time):
            return value.strftime("%H:%M")
        if isinstance(value, dt.datetime) and "h" in fmt.lower() and ":" in fmt:
            return value.strftime("%Y-%m-%d %H:%M")
        return value.strftime("%Y-%m-%d")
    if isinstance(value, (int, float)):
        f = fmt or "General"
        if "%" in f:
            return f"{value * 100:,.{_decimals(f)}f}%"
        if "#,##0" in f or "#,###" in f:
            return f"{value:,.{_decimals(f)}f}"
        if re.search(r"0\.0+", f):
            return f"{value:.{_decimals(f)}f}"
        return _fmt(value).replace(",", "") if isinstance(value, float) else str(value)
    return str(value)


def _cell_css(cell) -> tuple[str, bool]:
    css = []
    wrap = False
    font = cell.font
    if font is not None:
        if font.b:
            css.append("font-weight:bold")
        if font.i:
            css.append("font-style:italic")
        if font.u and font.u != "none":
            css.append("text-decoration:underline")
        if font.strike:
            css.append("text-decoration:line-through")
        if (c := _rgb(font.color)) and c.lower() != "#000000":
            css.append(f"color:{c}")
        if font.sz and abs(num(font.sz, 11) - 11) > 0.01 and 4 <= num(font.sz) <= 72:
            css.append(f"font-size:{num(font.sz):g}pt")
    fill = cell.fill
    if fill is not None and getattr(fill, "fill_type", None) == "solid" and (c := _rgb(fill.fgColor)):
        css.append(f"background:{c}")
    al = cell.alignment
    if al is not None:
        if (h := _H_ALIGN.get(al.horizontal or "")):
            css.append(f"text-align:{h}")
        elif isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
            css.append("text-align:right")
        if (v := _V_ALIGN.get(al.vertical or "")):
            css.append(f"vertical-align:{v}")
        wrap = bool(al.wrap_text)
        if al.indent:
            css.append(f"padding-left:{4 + int(al.indent) * 9}px")
    b = cell.border
    if b is not None:
        for side in ("left", "right", "top", "bottom"):
            s = getattr(b, side, None)
            if s is not None and s.style in _BORDER:
                css.append(f"border-{side}:{_BORDER[s.style]} {_rgb(s.color) or '#000000'}")
    return ";".join(css), wrap


def _grid(si: int, title: str, rows: list[tuple[int, list[tuple[str, str, int, int, bool]], float | None, bool]],
          widths: list[float], more: str = "") -> str:
    """rows: [(엑셀 행 번호, [(HTML, css, rowspan, colspan, wrap) 또는 None(합친 칸에 덮임)], 행 높이 px, 숨김)]"""
    ncols = len(widths)
    head = "".join(f"<th>{_col_letter(c)}</th>" for c in range(ncols))
    cols = '<col style="width:38px">' + "".join(f'<col style="width:{w:g}px">' for w in widths)
    body = []
    for r, cells, height, hidden in rows:
        tds = []
        for cell in cells:
            if cell is None:
                continue
            content, css, rs, cs, wrap = cell
            span = (f' rowspan="{rs}"' if rs > 1 else "") + (f' colspan="{cs}"' if cs > 1 else "")
            cls = ' class="spill"' if wrap == "spill" else ' class="wrap"' if wrap else ""
            attrs = span + cls + (f' style="{css}"' if css else "")
            tds.append(f"<td{attrs}>{content}</td>")
        attrs = (' class="hid"' if hidden else "") + (f' style="height:{height:g}px"' if height else "")
        body.append(f'<tr id="x{si}-r-{r}"{attrs}><th class="rn">{r}</th>{"".join(tds)}</tr>')
    total = 38 + sum(widths)
    tail = f'<div class="more">{esc(more)}</div>' if more else ""
    return (f'<section class="sheet" id="x{si}"><h2>{esc(title)}</h2>'
            f'<table class="grid" style="width:{total:g}px"><colgroup>{cols}</colgroup><thead><tr><th class="rn"></th>{head}'
            f'</tr></thead><tbody>{"".join(body)}</tbody></table>{tail}</section>')


def _tabs(names: list[str]) -> str:
    if len(names) < 2:
        return ""
    return '<nav class="tabs">' + "".join(f'<a href="#x{i}">{esc(n)}</a>' for i, n in enumerate(names)) + "</nav>"


def _value_html(text: str, masker: Masker | None) -> str:
    return masker.text(text) if masker else esc(text)


def render_xlsx(filename: str, data: bytes, masker: Masker | None = None) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)  # 서식·합치기를 읽으려면 read_only 가 아니어야 한다
    names, parts, notes = [], [], []
    try:
        for si, ws in enumerate(wb.worksheets):
            names.append(ws.title)
            max_r, max_c = min(ws.max_row or 0, MAX_ROWS), min(ws.max_column or 0, MAX_COLS)
            merged: dict[tuple[int, int], tuple[int, int]] = {}
            covered: set[tuple[int, int]] = set()
            for rng in ws.merged_cells.ranges:
                merged[(rng.min_row, rng.min_col)] = (rng.max_row - rng.min_row + 1, rng.max_col - rng.min_col + 1)
                for r in range(rng.min_row, rng.max_row + 1):
                    for c in range(rng.min_col, rng.max_col + 1):
                        if (r, c) != (rng.min_row, rng.min_col):
                            covered.add((r, c))
            default_w = num(getattr(ws.sheet_format, "defaultColWidth", None), 8.43) or 8.43
            widths = []
            for c in range(1, max_c + 1):
                d = ws.column_dimensions.get(_col_letter(c - 1))
                w = num(d.width, 0) if d is not None and d.width else default_w
                widths.append(0 if d is not None and d.hidden else round(w * 7 + 5))
            rows = []
            for r in range(1, max_r + 1):
                dim = ws.row_dimensions.get(r)
                height = round(num(dim.height) * 4 / 3) if dim is not None and dim.height else None
                cells = []
                for c in range(1, max_c + 1):
                    if (r, c) in covered:
                        cells.append(None)
                        continue
                    cell = ws.cell(r, c)
                    rs, cs = merged.get((r, c), (1, 1))
                    rs, cs = min(rs, max_r - r + 1), min(cs, max_c - c + 1)
                    css, wrap = _cell_css(cell)
                    if (not wrap and isinstance(cell.value, str) and cs == 1 and c < max_c and (r, c + 1) not in covered
                            and ws.cell(r, c + 1).value in (None, "")):
                        wrap = "spill"  # 엑셀처럼 빈 옆 칸으로 글자를 넘겨 보인다
                    cells.append((_value_html(_display(cell.value, cell.number_format or ""), masker), css, rs, cs, wrap))
                rows.append((r, cells, height, bool(dim is not None and dim.hidden)))
            more = []
            if (ws.max_row or 0) > MAX_ROWS:
                more.append(f"{ws.max_row:,}행 가운데 {MAX_ROWS:,}행까지 보여 줍니다.")
            if (ws.max_column or 0) > MAX_COLS:
                more.append(f"{ws.max_column}열 가운데 {MAX_COLS}열까지 보여 줍니다.")
            title = ws.title + (" (숨김 시트)" if ws.sheet_state != "visible" else "")
            parts.append(_grid(si, title, rows, [w if w else 0.0 for w in widths], " ".join(more)))
            if more:
                notes.append(f"'{ws.title}' 시트가 커서 일부만 보여 줍니다.")
    finally:
        wb.close()
    bar = f"<b>{esc(filename)}</b><span>엑셀 미리보기 · 시트 {len(names)}개</span>"
    return page(filename, f'<div class="sheets">{_tabs(names)}{"".join(parts)}</div>', css=CSS, bar=bar, note=" ".join(notes))


def render_xls(filename: str, data: bytes, masker: Masker | None = None) -> str:
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=data, formatting_info=True)
    except Exception:  # noqa: BLE001 — 서식 정보를 못 읽는 파일은 값만
        book = xlrd.open_workbook(file_contents=data)
    names, parts = [], []
    for si, sh in enumerate(book.sheets()):
        names.append(sh.name)
        max_r, max_c = min(sh.nrows, MAX_ROWS), min(sh.ncols, MAX_COLS)
        merged, covered = {}, set()
        for r0, r1, c0, c1 in getattr(sh, "merged_cells", []) or []:
            merged[(r0, c0)] = (r1 - r0, c1 - c0)
            covered |= {(r, c) for r in range(r0, r1) for c in range(c0, c1) if (r, c) != (r0, c0)}
        widths = []
        for c in range(max_c):
            info = getattr(sh, "colinfo_map", {}).get(c)
            widths.append(round(info.width / 256 * 7 + 5) if info is not None and info.width else 64)
        rows = []
        for r in range(max_r):
            cells = []
            for c in range(max_c):
                if (r, c) in covered:
                    cells.append(None)
                    continue
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        text = _fmt(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
                    except Exception:  # noqa: BLE001
                        text = _fmt(cell.value)
                else:
                    text = _fmt(cell.value) if cell.value != "" else ""
                rs, cs = merged.get((r, c), (1, 1))
                css = "text-align:right" if cell.ctype == xlrd.XL_CELL_NUMBER else ""
                cells.append((_value_html(text, masker), css, min(rs, max_r - r), min(cs, max_c - c), False))
            rows.append((r + 1, cells, None, False))
        more = f"{sh.nrows:,}행 가운데 {MAX_ROWS:,}행까지 보여 줍니다." if sh.nrows > MAX_ROWS else ""
        parts.append(_grid(si, sh.name, rows, widths, more))
    bar = f"<b>{esc(filename)}</b><span>엑셀(XLS) 미리보기 · 값과 칸 합치기만(글꼴·색은 원본과 다를 수 있음)</span>"
    return page(filename, f'<div class="sheets">{_tabs(names)}{"".join(parts)}</div>', css=CSS, bar=bar)


def render_csv(filename: str, data: bytes, masker: Masker | None = None) -> str:
    text = decode_bytes(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
    all_rows = list(csv.reader(io.StringIO(text), dialect))
    shown = all_rows[:MAX_ROWS]
    ncols = min(max((len(r) for r in shown), default=0), MAX_COLS)
    widths = []
    for c in range(ncols):
        longest = max((len(r[c]) for r in shown[:200] if c < len(r)), default=4)
        widths.append(min(max(longest * 9 + 12, 50), 360))
    rows = []
    for i, row in enumerate(shown):
        cells = []
        for c in range(ncols):
            v = row[c] if c < len(row) else ""
            numeric = bool(re.fullmatch(r"-?[\d,]+(\.\d+)?%?", v.strip()))
            cells.append((_value_html(v, masker), "text-align:right" if numeric else "", 1, 1, False))
        rows.append((i + 1, cells, None, False))
    more = f"{len(all_rows):,}행 가운데 {MAX_ROWS:,}행까지 보여 줍니다." if len(all_rows) > MAX_ROWS else ""
    bar = f"<b>{esc(filename)}</b><span>CSV 미리보기 · {len(all_rows):,}행</span>"
    return page(filename, f'<div class="sheets">{_grid(0, filename, rows, widths, more)}</div>', css=CSS, bar=bar)
