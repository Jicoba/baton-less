"""원문 미리보기: 올린 원본을 원래 모양에 가깝게 HTML 로 그린다(문서 화면의 [미리보기] 탭).

형식마다 모듈 하나씩 둔다.
  hwpx.py   한글 HWPX — 문단 정렬·글자 모양, 표(칸 합치기·너비·테두리·바탕), 그림, 쪽 너비·여백
  sheet.py  엑셀 XLSX·XLSM(서식·합치기·열 너비) · XLS(값·합치기) · CSV
  docx.py   워드 DOCX — 문단·글자 모양, 표(합치기), 그림
그 밖의 형식(HWP 5.x 이진·PPTX·EML·TXT 등)은 추출한 문단·표로 문서 모양을 만든다(원본 서식은 재현하지 않음).
PDF 는 브라우저 내장 PDF 보기로 연다(화면에서 원본을 바로 띄움).

올린 파일은 믿을 수 없는 입력이다. 글자는 모두 이스케이프하고, 서식 값은 형식을 검사한 것만 쓰고, 그림은 PNG·JPEG·GIF·BMP 만
data: 로 넣는다. 응답에는 CSP(스크립트·외부 요청 금지)를 붙이고 화면은 sandbox iframe 으로 띄운다.

위치 이동: 추출기와 같은 번호로 요소 id 를 붙인다 — 문단 p-{문단}, 표 행 t-{표}-r-{행}, 시트 행 x{시트 순번}-r-{행},
추출 단위 seg-{순번}. 화면은 주소의 #조각으로 그 위치로 가고(:target 으로 강조), 스크립트는 쓰지 않는다.
"""
from __future__ import annotations

import base64
import html
import logging
import re
from typing import Callable, Iterable

log = logging.getLogger(__name__)

CSP = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'self'")
MAX_IMAGE_BYTES = 20 * 1024 * 1024   # 문서 하나에 넣는 그림 합계
IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp"}
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_FONT = re.compile(r"^[\w\s가-힣.\-]{1,40}$")
# 구조로 그리는 형식(나머지는 추출 결과로 그린다)
STRUCTURED = {"hwpx", "xlsx", "xlsm", "xls", "csv", "docx"}

Runs = list[tuple[str, str]]  # [(글, css)] — css 가 RAW 면 글은 이미 만든 HTML 조각(그림 등)
RAW = "\0raw"


def esc(v) -> str:
    return html.escape(str(v), quote=True)


def color(v) -> str | None:
    """'#RRGGBB' 만 받는다(그 밖의 값은 버린다)."""
    v = (v or "").strip()
    return v if _COLOR.match(v) else None


def font_family(name: str | None) -> str:
    return f"'{name}'," if name and _FONT.match(name) else ""


def num(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def image_uri(data: bytes, ext: str) -> str | None:
    media = IMAGE_TYPES.get(ext.lower().lstrip("."))
    if not media or not data:
        return None
    return f"data:{media};base64,{base64.b64encode(data).decode()}"


class Masker:
    """미리보기 글자의 개인정보를 프로젝트 비식별 방식으로 바꾼다. 문단·칸 단위로 이어 찾고 글자 조각마다 바꾼다
    (값이 굵게·보통 조각에 걸쳐 있어도 찾는다). pii.service.Context 를 받는다(같은 사람은 같은 가명)."""

    def __init__(self, ctx):
        self.ctx = ctx

    def spans(self, text: str) -> list[tuple[int, int, str]]:
        if not text.strip():
            return []
        c = self.ctx
        out, pos = [], 0
        for m in sorted(c.det.detect(text, c.names, c.others, c.exclude), key=lambda x: x.start):
            if m.start < pos:
                continue
            out.append((m.start, m.end, c.deid.replacement(m)))
            pos = m.end
        return out

    def text(self, text: str) -> str:
        """글 하나(칸 값 등)를 바꾼 HTML."""
        return runs_html([(text, "")], self)


def _span(text: str, css: str) -> str:
    if css == RAW:
        return text
    return f'<span style="{css}">{esc(text)}</span>' if css else esc(text)


def runs_html(runs: Runs, masker: Masker | None = None) -> str:
    """글자 조각을 HTML 로. masker 가 있으면 조각을 이어 개인정보를 찾아, 값이 시작하는 조각에 바꾼 글을 넣는다."""
    if masker is None:
        return "".join(_span(t, css) for t, css in runs)
    full = "".join(t for t, css in runs if css != RAW)
    spans = masker.spans(full)
    if not spans:
        return "".join(_span(t, css) for t, css in runs)
    out: list[str] = []
    offset, si = 0, 0
    for text, css in runs:
        if css == RAW:
            out.append(text)
            continue
        start, end = offset, offset + len(text)
        offset = end
        i, piece = start, []
        while i < end:
            while si < len(spans) and spans[si][1] <= i:
                si += 1
            if si < len(spans) and spans[si][0] <= i:
                s, e, repl = spans[si]
                if s == i:
                    piece.append(f'<span class="pii">{esc(repl)}</span>')
                i = min(e, end)
            else:
                nxt = min(spans[si][0] if si < len(spans) else end, end)
                piece.append(esc(full[i:nxt]))
                i = nxt
        body = "".join(piece)
        out.append(f'<span style="{css}">{body}</span>' if css and body else body)
    return "".join(out)


BASE_CSS = """
:root{color-scheme:light}
html,body{margin:0;padding:0}
body{background:#e9ecef;color:#000;font:10pt/1.6 'Malgun Gothic','맑은 고딕','Apple SD Gothic Neo','Noto Sans KR',sans-serif;
  -webkit-text-size-adjust:100%}
.bar{position:sticky;top:0;z-index:2;background:#343a40;color:#fff;font-size:12px;padding:6px 12px;display:flex;gap:10px;
  flex-wrap:wrap;align-items:center}
.bar a{color:#ffe066}
.note{background:#fff3bf;color:#5c3c00;font-size:12px;padding:6px 12px;border-bottom:1px solid #ffe066}
.page{background:#fff;margin:14px auto;box-shadow:0 1px 4px rgba(0,0,0,.25);box-sizing:border-box;max-width:calc(100% - 12px);
  overflow-x:auto}
.page p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
.page table{border-collapse:collapse;max-width:100%}
.page td,.page th{padding:2px 5px;vertical-align:middle;overflow-wrap:anywhere}
.page img{max-width:100%;height:auto;vertical-align:middle}
.pbreak{border-top:2px dashed #adb5bd;margin:14px 0;position:relative}
.pbreak::after{content:'쪽 나눔';position:absolute;right:0;top:-10px;font-size:10px;color:#868e96;background:#fff;padding:0 4px}
.foot-note{font-size:85%;color:#495057}
.pii{background:#212529;color:#fff;border-radius:2px;padding:0 2px}
:target{outline:3px solid #f59f00;outline-offset:1px;background:#fff3bf!important;scroll-margin:80px}
tr:target>td,tr:target>th{background:#fff3bf!important}
.flow{padding:36px 44px}
.flow h3{font-size:12pt;margin:14px 0 6px}
.flow .slide{border:1px solid #ced4da;border-radius:6px;padding:14px 18px;margin:0 0 14px}
.flow .slide-no{font-size:11px;color:#868e96;margin-bottom:6px}
.flow table td,.flow table th{border:1px solid #868e96}
.flow table th{background:#f1f3f5}
.flow .seg{margin:0 0 6px}
.flow .loc-group{font-size:11px;color:#868e96;border-bottom:1px solid #dee2e6;margin:16px 0 8px;padding-bottom:2px}
@media (max-width:600px){.flow{padding:18px 14px}}
"""


def page(title: str, body: str, *, css: str = "", bar: str = "", note: str = "") -> str:
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{esc(title)}</title><style>{BASE_CSS}{css}</style></head><body>"
            + (f'<div class="bar">{bar}</div>' if bar else "")
            + (f'<div class="note">{esc(note)}</div>' if note else "")
            + body + "</body></html>")


def render(ext: str, filename: str, data: bytes, segments: Callable[[], Iterable], meta: dict | None = None,
           masker: Masker | None = None) -> str:
    """원본 미리보기 HTML(문서 하나). segments: 추출 단위(ord·kind·label·loc·text)를 돌려주는 함수 —
    구조로 그리지 못하는 형식이나 구조 그리기가 실패하면 쓴다."""
    meta = meta or {}
    if ext in STRUCTURED:
        try:
            if ext == "hwpx":
                from .hwpx import render_hwpx
                return render_hwpx(filename, data, masker)
            if ext in ("xlsx", "xlsm"):
                from .sheet import render_xlsx
                return render_xlsx(filename, data, masker)
            if ext == "xls":
                from .sheet import render_xls
                return render_xls(filename, data, masker)
            if ext == "csv":
                from .sheet import render_csv
                return render_csv(filename, data, masker)
            if ext == "docx":
                from .docx import render_docx
                return render_docx(filename, data, masker)
        except Exception as e:  # noqa: BLE001 — 손상·특이한 파일: 추출 결과로 보여 준다
            log.warning("미리보기 구조 그리기 실패(%s): %s", filename, e)
            return render_segments(filename, ext, list(segments()), meta, masker,
                                   note=f"원본 서식을 읽지 못해 추출한 글로 보여 줍니다({type(e).__name__}).")
    note = {"hwp": "한글 HWP(5.x 이진) 파일은 추출한 문단·표로 보여 줍니다(글꼴·쪽 모양은 원본과 다를 수 있음). "
                   "원래 모양은 [원본 내려받기]로 한글에서 여세요.",
            "pptx": "슬라이드의 글상자·표를 차례로 보여 줍니다(도형 위치·그림은 원본과 다름).",
            }.get(ext, "")
    return render_segments(filename, ext, list(segments()), meta, masker, note=note)


def _seg_anchor(s, sheets: list[str]) -> str:
    loc = s.loc or {}
    if "table" in loc and "row" in loc and "sheet" not in loc:
        return f"t-{loc['table']}-r-{loc['row']}"
    if "sheet" in loc and "row" in loc:
        si = sheets.index(loc["sheet"]) if loc["sheet"] in sheets else 0
        return f"x{si}-r-{loc['row']}"
    if "para" in loc and "attachment" not in loc:
        return f"p-{loc['para']}"
    return ""


def render_segments(filename: str, ext: str, segs: list, meta: dict, masker: Masker | None, note: str = "") -> str:
    """추출 단위로 문서 모양을 만든다: 문단 → 문단, 같은 표의 행 → 표, 슬라이드·쪽·첨부 → 묶음 제목."""
    sheets = list(meta.get("sheets") or [])
    out: list[str] = []
    table_key, group = None, None
    in_slide = False

    def close_table():
        nonlocal table_key
        if table_key is not None:
            out.append("</table>")
            table_key = None

    for s in segs:
        loc = s.loc or {}
        g = (f"{loc['page']}쪽" if "page" in loc else f"첨부: {loc['attachment']}" if "attachment" in loc
             else f"시트: {loc['sheet']}" if "sheet" in loc else "")
        slide = loc.get("slide")
        if slide is not None and slide != group:
            close_table()
            if in_slide:
                out.append("</div>")
            out.append(f'<div class="slide"><div class="slide-no">슬라이드 {esc(slide)}</div>')
            in_slide, group = True, slide
        elif g and g != group and slide is None:
            close_table()
            out.append(f'<div class="loc-group">{esc(g)}</div>')
            group = g
        anchor = _seg_anchor(s, sheets)
        ids = f' id="{anchor}"' if anchor else ""
        cells = loc.get("cells")
        key = (loc.get("table"), loc.get("sheet"), loc.get("attachment")) if cells is not None else None
        if cells is not None:
            if key != table_key:
                close_table()
                out.append("<table>")
                table_key = key
            tag = "th" if loc.get("header") else "td"
            row = "".join(f"<{tag}>{masker.text(str(c)) if masker else esc(c)}</{tag}>" for c in cells)
            out.append(f'<tr{ids}><td class="seg" style="display:none" id="seg-{s.ord}"></td>{row}</tr>')
            continue
        close_table()
        body = masker.text(s.text) if masker else esc(s.text)
        out.append(f'<a id="seg-{s.ord}"></a>')
        if s.kind == "heading":
            out.append(f"<h3{ids}>{body}</h3>")
        else:
            out.append(f'<p class="seg"{ids}>{body}</p>')
    close_table()
    if in_slide:
        out.append("</div>")
    if not segs:
        out.append('<p style="color:#868e96">추출한 글이 없습니다.</p>')
    bar = f"<b>{esc(filename)}</b><span>추출한 글로 그린 미리보기</span>"
    return page(filename, f'<div class="page flow" style="width:794px">{"".join(out)}</div>', bar=bar, note=note)
