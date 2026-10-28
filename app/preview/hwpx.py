"""HWPX(OWPML) 미리보기: header.xml 의 글자·문단 모양과 테두리/배경, section*.xml 의 문단·표·그림을 HTML 로 그린다.

길이 단위는 HWPUNIT(1/7200인치) — 화면 px 은 /75. 문단·표 번호는 추출기(app/extract/hwpx.py)와 같은 규칙으로 센다
(글자가 있는 문단만 번호, 표 칸 안의 문단·표는 번호 없음, 문서 전체에서 이어 셈).
"""
from __future__ import annotations

import io
import posixpath
import zipfile
from typing import Any

from defusedxml import ElementTree as ET

from ..extract.base import clean_text
from ..extract.hwpx import _section_order, _t_text
from . import MAX_IMAGE_BYTES, RAW, Masker, Runs, color, esc, font_family, image_uri, num, page, runs_html

Element = Any


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _px(v, default: float = 0.0) -> float:
    return round(num(v, default) / 75, 1)


_ALIGN = {"LEFT": "left", "RIGHT": "right", "CENTER": "center", "JUSTIFY": "justify", "DISTRIBUTE": "justify",
          "DISTRIBUTE_SPACE": "justify"}
_VALIGN = {"TOP": "top", "CENTER": "middle", "BOTTOM": "bottom"}
_LINE = {"SOLID": "solid", "DASH": "dashed", "DOT": "dotted", "DASH_DOT": "dashed", "DASH_DOT_DOT": "dashed",
         "LONG_DASH": "dashed", "CIRCLE": "dotted", "DOUBLE_SLIM": "double", "SLIM_THICK": "double", "THICK_SLIM": "double",
         "SLIM_THICK_SLIM": "double"}


class _Styles:
    """header.xml: 글자 모양(charPr) · 문단 모양(paraPr) · 테두리/배경(borderFill) · 글꼴 → CSS."""

    def __init__(self, root: Element | None):
        self.chars: dict[str, str] = {}
        self.paras: dict[str, str] = {}
        self.borders: dict[str, str] = {}
        if root is None:
            return
        fonts: list[str] = []
        for ff in root.iter():
            if _local(ff.tag) == "fontface" and ff.get("lang") == "HANGUL":
                fonts = [f.get("face", "") for f in ff if _local(f.tag) == "font"]
                break
        for el in root.iter():
            name = _local(el.tag)
            if name == "charPr":
                self.chars[el.get("id", "")] = self._char(el, fonts)
            elif name == "paraPr":
                self.paras[el.get("id", "")] = self._para(el)
            elif name == "borderFill":
                self.borders[el.get("id", "")] = self._border(el)

    @staticmethod
    def _char(el: Element, fonts: list[str]) -> str:
        css = []
        size = num(el.get("height"), 1000) / 100
        if size and abs(size - 10) > 0.01:
            css.append(f"font-size:{size:g}pt")
        if (c := color(el.get("textColor"))) and c.lower() != "#000000":
            css.append(f"color:{c}")
        if (c := color(el.get("shadeColor"))) and c.lower() != "#ffffff":
            css.append(f"background:{c}")
        deco = []
        for ch in el:
            n = _local(ch.tag)
            if n == "fontRef":
                i = int(num(ch.get("hangul"), -1))
                if 0 <= i < len(fonts) and (ff := font_family(fonts[i])):
                    css.append(f"font-family:{ff}inherit")
            elif n == "bold":
                css.append("font-weight:bold")
            elif n == "italic":
                css.append("font-style:italic")
            elif n == "underline" and ch.get("type", "NONE") not in ("NONE", ""):
                deco.append("underline")
            elif n == "strikeout" and ch.get("shape", "NONE") not in ("NONE", "3D", ""):
                deco.append("line-through")
            elif n == "supscript":
                css.append("vertical-align:super;font-size:70%")
            elif n == "subscript":
                css.append("vertical-align:sub;font-size:70%")
        if deco:
            css.append("text-decoration:" + " ".join(deco))
        return ";".join(css)

    @staticmethod
    def _para(el: Element) -> str:
        css = []
        margin = line = None
        scale = 1.0
        for ch in el.iter():
            n = _local(ch.tag)
            if n == "align" and (a := _ALIGN.get(ch.get("horizontal", ""))) and a != "justify":
                css.append(f"text-align:{a}")
            elif n == "align" and ch.get("horizontal") in ("JUSTIFY", "DISTRIBUTE", "DISTRIBUTE_SPACE"):
                css.append("text-align:justify")
        # 문단 여백은 hp:switch 의 case(HwpUnitChar, 실제 HWPUNIT)를 먼저, 없으면 default(옛 형식: 2배 값)를 쓴다
        for ch in el.iter():
            if _local(ch.tag) == "case":
                margin = next((x for x in ch.iter() if _local(x.tag) == "margin"), None)
                line = next((x for x in ch.iter() if _local(x.tag) == "lineSpacing"), None)
                break
        if margin is None:
            for ch in el.iter():
                if _local(ch.tag) == "default":
                    margin = next((x for x in ch.iter() if _local(x.tag) == "margin"), None)
                    line = next((x for x in ch.iter() if _local(x.tag) == "lineSpacing"), None)
                    scale = 0.5
                    break
        if margin is None:
            margin = next((x for x in el if _local(x.tag) == "margin"), None)
            line = next((x for x in el if _local(x.tag) == "lineSpacing"), None)
        if margin is not None:
            vals = {_local(x.tag): num(x.get("value")) * scale for x in margin}
            for key, prop in (("left", "padding-left"), ("right", "padding-right"), ("prev", "margin-top"),
                              ("next", "margin-bottom"), ("intent", "text-indent")):
                if vals.get(key):
                    css.append(f"{prop}:{_px(vals[key])}px")
        if line is not None and line.get("type", "PERCENT") == "PERCENT" and 50 <= num(line.get("value")) <= 400:
            css.append(f"line-height:{num(line.get('value')) / 100 * 1.0:g}")
        return ";".join(css)

    @staticmethod
    def _border(el: Element) -> str:
        css = []
        for ch in el.iter():
            n = _local(ch.tag)
            side = {"leftBorder": "left", "rightBorder": "right", "topBorder": "top", "bottomBorder": "bottom"}.get(n)
            if side:
                kind = ch.get("type", "NONE")
                if kind == "NONE":
                    css.append(f"border-{side}:none")
                else:
                    w = max(num((ch.get("width") or "0.12").split()[0], 0.12), 0.1)
                    style = _LINE.get(kind, "solid")
                    if style == "double":
                        w = max(w, 0.5)
                    css.append(f"border-{side}:{w:g}mm {style} {color(ch.get('color')) or '#000000'}")
            elif n == "winBrush" and (c := color(ch.get("faceColor"))):
                css.append(f"background:{c}")
        return ";".join(css)


class _Renderer:
    def __init__(self, zf: zipfile.ZipFile, styles: _Styles, masker: Masker | None):
        self.zf = zf
        self.styles = styles
        self.masker = masker
        self.para_no = 0
        self.table_no = 0
        self.image_bytes = 0
        self.images = self._manifest()
        self.notes: list[str] = []

    def _manifest(self) -> dict[str, str]:
        """그림 id → ZIP 안 경로(content.hpf 의 opf:item)."""
        out: dict[str, str] = {}
        try:
            root = ET.fromstring(self.zf.read("Contents/content.hpf"))
        except Exception:  # noqa: BLE001
            return out
        for el in root.iter():
            if _local(el.tag) == "item" and el.get("id") and el.get("href"):
                out[el.get("id")] = el.get("href")
        return out

    # ── 그림 ──
    def _image(self, pic: Element) -> str:
        ref = next((x.get("binaryItemIDRef") for x in pic.iter() if _local(x.tag) == "img"), None)
        href = self.images.get(ref or "")
        if not href:
            return ""
        path = href if href in self.zf.namelist() else posixpath.normpath(posixpath.join("Contents", href))
        try:
            data = self.zf.read(path)
        except KeyError:
            return ""
        if self.image_bytes + len(data) > MAX_IMAGE_BYTES:
            self.notes.append("그림이 많아 일부는 넣지 않았습니다.")
            return ""
        uri = image_uri(data, posixpath.splitext(path)[1])
        if not uri:
            return '<span style="color:#868e96">[그림]</span>'
        self.image_bytes += len(data)
        size = next((x for x in pic if _local(x.tag) in ("curSz", "sz") and num(x.get("width"))), None)
        style = f' style="width:{_px(size.get("width"))}px"' if size is not None else ""
        return f'<img src="{uri}" alt="그림"{style}>'

    # ── 본문 ──
    def walk(self, el: Element, out: list[str], in_note: bool = False) -> None:
        name = _local(el.tag)
        if name == "tbl":
            out.append(self.table(el, True))
            return
        if name == "p":
            self.paragraph(el, out, in_note, True)
            return
        for ch in el:
            self.walk(ch, out, in_note)

    def paragraph(self, p: Element, out: list[str], in_note: bool, count: bool) -> None:
        runs: Runs = []
        texts: list[str] = []
        nested: list[Element] = []
        for run in p:
            if _local(run.tag) != "run":
                continue
            css = self.styles.chars.get(run.get("charPrIDRef", ""), "")
            for item in run:
                n = _local(item.tag)
                if n == "t":
                    t = _t_text(item)
                    texts.append(t)
                    runs.append((t, css))
                elif n == "tbl":
                    nested.append(item)
                elif n in ("ctrl", "footNote", "endNote"):
                    nested.append(item)
                elif n == "pic":
                    if img := self._image(item):
                        runs.append((img, RAW))
                    if any(_local(x.tag) == "subList" for x in item.iter()):
                        nested.append(item)
                elif any(_local(x.tag) == "subList" for x in item.iter()):
                    nested.append(item)
        if p.get("pageBreak") == "1" and count:
            out.append('<div class="pbreak"></div>')
        text = clean_text("".join(texts))
        pid = ""
        if text and count:
            self.para_no += 1
            pid = f' id="p-{self.para_no}"'
        css = self.styles.paras.get(p.get("paraPrIDRef", ""), "")
        body = runs_html(runs, self.masker) if (text or any(c == RAW for _, c in runs)) else "&#8203;"
        cls = ' class="foot-note"' if in_note else ""
        out.append(f'<p{pid}{cls} style="{css}">{body}</p>' if css else f"<p{pid}{cls}>{body}</p>")
        for el in nested:
            n = _local(el.tag)
            if n == "tbl":
                out.append(self.table(el, count))
                continue
            note = in_note or n in ("footNote", "endNote") or any(_local(x.tag) in ("footNote", "endNote") for x in el.iter())
            if any(_local(x.tag) in ("header", "footer") for x in el.iter()):
                continue  # 머리말·꼬리말은 추출기처럼 건너뛴다
            for sub in el.iter():
                if _local(sub.tag) == "subList":
                    for sp in sub:
                        if _local(sp.tag) == "p":
                            self.paragraph(sp, out, note, count)
                        elif count:
                            self.walk(sp, out, note)
                    break

    def table(self, tbl: Element, count: bool) -> str:
        """표: 칸 주소(cellAddr)·합치기(cellSpan)·크기(cellSz)·테두리/배경(borderFillIDRef)."""
        tid = ""
        if count:
            self.table_no += 1
            tid = f"t-{self.table_no}"
        cells: dict[tuple[int, int], tuple[int, int, str, str]] = {}
        col_w: dict[int, float] = {}
        rows = 0
        in_margin = next((x for x in tbl if _local(x.tag) == "inMargin"), None)
        for r_idx, tr in enumerate(x for x in tbl if _local(x.tag) == "tr"):
            for c_idx, tc in enumerate(x for x in tr if _local(x.tag) == "tc"):
                row, col, rs, cs, width, valign = r_idx, c_idx, 1, 1, 0.0, "middle"
                margin = None
                inner: list[str] = []
                for ch in tc:
                    n = _local(ch.tag)
                    if n == "cellAddr":
                        row, col = int(num(ch.get("rowAddr"), row)), int(num(ch.get("colAddr"), col))
                    elif n == "cellSpan":
                        rs, cs = max(1, int(num(ch.get("rowSpan"), 1))), max(1, int(num(ch.get("colSpan"), 1)))
                    elif n == "cellSz":
                        width = num(ch.get("width"))
                    elif n == "cellMargin":
                        margin = ch
                    elif n == "subList":
                        valign = _VALIGN.get(ch.get("vertAlign", "CENTER"), "middle")
                        for p in ch:
                            if _local(p.tag) == "p":
                                self.paragraph(p, inner, False, False)  # 칸 안 문단·표는 번호를 세지 않는다(추출기와 같음)
                            elif _local(p.tag) == "tbl":
                                inner.append(self.table(p, False))
                if cs == 1 and width:
                    col_w.setdefault(col, width)
                m = margin if tc.get("hasMargin") == "1" and margin is not None else in_margin
                pad = ""
                if m is not None:
                    pad = (f"padding:{_px(m.get('top'))}px {_px(m.get('right'))}px "
                           f"{_px(m.get('bottom'))}px {_px(m.get('left'))}px;")
                css = pad + f"vertical-align:{valign};" + self.styles.borders.get(tc.get("borderFillIDRef", ""), "")
                cells[(row, col)] = (rs, cs, css, "".join(inner))
                rows = max(rows, row + rs)
        ncols = max([c + v[1] for (r, c), v in cells.items()] + [0])
        total = num(next((x.get("width") for x in tbl if _local(x.tag) == "sz"), 0))
        cols = "".join(f'<col style="width:{_px(col_w[c])}px">' if c in col_w else "<col>" for c in range(ncols))
        width = f"width:{_px(total)}px;" if total else ""
        ident = f' id="{tid}"' if tid else ""
        out = [f'<table{ident} style="{width}table-layout:fixed">', f"<colgroup>{cols}</colgroup>"]
        for r in range(rows):
            rid = f' id="{tid}-r-{r + 1}"' if tid else ""
            tds = []
            for c in range(ncols):
                if (r, c) not in cells:
                    continue
                rs, cs, css, inner = cells[(r, c)]
                span = (f' rowspan="{rs}"' if rs > 1 else "") + (f' colspan="{cs}"' if cs > 1 else "")
                tds.append(f'<td{span} style="{css}">{inner}</td>')
            out.append(f"<tr{rid}>{''.join(tds)}</tr>")
        out.append("</table>")
        return "".join(out)


def _page_box(root: Element) -> str:
    """구역의 쪽 크기·여백(secPr/pagePr) → .page 의 너비·안쪽 여백."""
    pp = next((x for x in root.iter() if _local(x.tag) == "pagePr"), None)
    if pp is None:
        return "width:794px;padding:76px 113px 57px"
    w, h = num(pp.get("width"), 59528), num(pp.get("height"), 84186)
    if pp.get("landscape") == "NARROWLY" and w < h:
        w, h = h, w
    m = next((x for x in pp if _local(x.tag) == "margin"), None)
    pad = "76px 113px 57px"
    if m is not None:
        top = _px(num(m.get("top")) + num(m.get("header")))
        bottom = _px(num(m.get("bottom")) + num(m.get("footer")))
        pad = f"{top}px {_px(m.get('right'))}px {bottom}px {_px(num(m.get('left')) + num(m.get('gutter')))}px"
    return f"width:{_px(w)}px;min-height:{_px(h) // 2}px;padding:{pad}"


def render_hwpx(filename: str, data: bytes, masker: Masker | None = None) -> str:
    zf = zipfile.ZipFile(io.BytesIO(data))
    with zf:
        try:
            header = ET.fromstring(zf.read("Contents/header.xml"))
        except KeyError:
            header = None
        r = _Renderer(zf, _Styles(header), masker)
        pages = []
        for name in _section_order(zf):
            root = ET.fromstring(zf.read(name))
            body: list[str] = []
            r.walk(root, body)
            pages.append(f'<div class="page" style="{_page_box(root)};box-sizing:border-box">{"".join(body)}</div>')
    bar = f"<b>{esc(filename)}</b><span>한글(HWPX) 미리보기 · 문단 {r.para_no} · 표 {r.table_no}</span>"
    note = " ".join(dict.fromkeys(r.notes)) or ""
    css = ".page table{margin:2px 0}.page td{border:0}"
    return page(filename, "".join(pages), css=css, bar=bar, note=note)
