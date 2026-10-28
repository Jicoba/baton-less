"""DOCX 미리보기: 본문 순서대로 문단(정렬·제목·글자 모양)과 표(가로·세로 합치기, 바탕색), 그림을 그린다.

문단·표 번호는 추출기(app/extract/word.py)와 같다 — 본문 바로 아래의 글자가 있는 문단만 번호, 표는 본문 표만 번호.
"""
from __future__ import annotations

import io

from ..extract.base import clean_text
from . import MAX_IMAGE_BYTES, RAW, Masker, Runs, color, esc, image_uri, num, page, runs_html

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_ALIGN = {"center": "center", "right": "right", "end": "right", "both": "justify", "distribute": "justify"}
_HEAD = {"title": "20pt", "heading 1": "16pt", "heading 2": "14pt", "heading 3": "12pt", "제목": "20pt", "제목 1": "16pt",
         "제목 2": "14pt", "제목 3": "12pt"}
_HIGHLIGHT = {"yellow": "#ffff00", "green": "#00ff00", "cyan": "#00ffff", "lightGray": "#d3d3d3", "red": "#ff0000",
              "magenta": "#ff00ff", "blue": "#0000ff", "darkYellow": "#808000"}


class _Renderer:
    def __init__(self, document, masker: Masker | None):
        self.doc = document
        self.masker = masker
        self.image_bytes = 0
        self.para_no = 0
        self.table_no = 0

    def _image(self, el) -> str:
        blip = next(el.iter(f"{A}blip"), None)
        rid = blip.get(f"{R}embed") if blip is not None else None
        part = self.doc.part.related_parts.get(rid) if rid else None
        if part is None:
            return ""
        data = part.blob
        if self.image_bytes + len(data) > MAX_IMAGE_BYTES:
            return ""
        uri = image_uri(data, str(part.partname).rsplit(".", 1)[-1])
        if not uri:
            return ""
        self.image_bytes += len(data)
        ext = next(el.iter("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}extent"), None)
        width = f' style="width:{round(num(ext.get("cx")) / 9525)}px"' if ext is not None and num(ext.get("cx")) else ""
        return f'<img src="{uri}" alt="그림"{width}>'

    @staticmethod
    def _run_css(r) -> str:
        css = []
        rpr = r.find(f"{W}rPr")
        if rpr is None:
            return ""
        def on(tag):
            el = rpr.find(f"{W}{tag}")
            return el is not None and el.get(f"{W}val", "true") not in ("0", "false", "none")
        if on("b"):
            css.append("font-weight:bold")
        if on("i"):
            css.append("font-style:italic")
        deco = [d for d, t in (("underline", "u"), ("line-through", "strike")) if on(t)]
        if deco:
            css.append("text-decoration:" + " ".join(deco))
        if (c := rpr.find(f"{W}color")) is not None and (v := color("#" + (c.get(f"{W}val") or ""))) and v.lower() != "#000000":
            css.append(f"color:{v}")
        if (sz := rpr.find(f"{W}sz")) is not None and 8 <= num(sz.get(f"{W}val")) <= 144:
            css.append(f"font-size:{num(sz.get(f'{W}val')) / 2:g}pt")
        if (h := rpr.find(f"{W}highlight")) is not None and (v := _HIGHLIGHT.get(h.get(f"{W}val", ""))):
            css.append(f"background:{v}")
        if (va := rpr.find(f"{W}vertAlign")) is not None and va.get(f"{W}val") in ("superscript", "subscript"):
            css.append("vertical-align:" + ("super" if va.get(f"{W}val") == "superscript" else "sub") + ";font-size:70%")
        return ";".join(css)

    def paragraph(self, p, count: bool) -> str:
        from docx.text.paragraph import Paragraph

        para = Paragraph(p, self.doc)
        runs: Runs = []
        for el in p.iter():
            tag = el.tag
            if tag == f"{W}r":
                css = self._run_css(el)
                for ch in el:
                    if ch.tag == f"{W}t":
                        runs.append((ch.text or "", css))
                    elif ch.tag == f"{W}tab":
                        runs.append(("\t", css))
                    elif ch.tag in (f"{W}br", f"{W}cr"):
                        runs.append(("\n", css))
                    elif ch.tag == f"{W}drawing" and (img := self._image(ch)):
                        runs.append((img, RAW))
        text = clean_text(para.text)
        pid = ""
        if text and count:
            self.para_no += 1
            pid = f' id="p-{self.para_no}"'
        style = (para.style.name if para.style is not None else "") or ""
        css = []
        jc = p.find(f"{W}pPr/{W}jc")
        if jc is not None and (a := _ALIGN.get(jc.get(f"{W}val", ""))):
            css.append(f"text-align:{a}")
        if (size := _HEAD.get(style.lower())):
            css.append(f"font-size:{size};font-weight:bold;margin:10px 0 6px")
        ind = p.find(f"{W}pPr/{W}ind")
        if ind is not None and num(ind.get(f"{W}left") or ind.get(f"{W}start")):
            css.append(f"padding-left:{round(num(ind.get(f'{W}left') or ind.get(f'{W}start')) / 15)}px")
        if style.lower().startswith("list") or p.find(f"{W}pPr/{W}numPr") is not None:
            runs.insert(0, ("• ", ""))
        body = runs_html(runs, self.masker) if (text or any(c == RAW for _, c in runs)) else "&#8203;"
        s = ";".join(css)
        return f'<p{pid} style="margin:0 0 4px;{s}">{body}</p>'

    def table(self, tbl, count: bool) -> str:
        """가로 합치기(gridSpan) · 세로 합치기(vMerge restart/continue) · 칸 바탕(shd fill)."""
        tid = ""
        if count:
            self.table_no += 1
            tid = f"t-{self.table_no}"
        grid: list[list[dict]] = []
        for tr in tbl.findall(f"{W}tr"):
            row, col = [], 0
            for tc in tr.findall(f"{W}tc"):
                pr = tc.find(f"{W}tcPr")
                span = int(num(pr.find(f"{W}gridSpan").get(f"{W}val"), 1)) if pr is not None and pr.find(f"{W}gridSpan") is not None else 1
                vm = pr.find(f"{W}vMerge") if pr is not None else None
                merge = None if vm is None else ("restart" if vm.get(f"{W}val") == "restart" else "continue")
                shd = pr.find(f"{W}shd") if pr is not None else None
                fill = color("#" + (shd.get(f"{W}fill") or "")) if shd is not None else None
                inner = []
                for ch in tc:
                    if ch.tag == f"{W}p":
                        inner.append(self.paragraph(ch, False))
                    elif ch.tag == f"{W}tbl":
                        inner.append(self.table(ch, False))
                row.append({"col": col, "span": span, "merge": merge, "fill": fill, "html": "".join(inner), "rows": 1})
                col += span
            grid.append(row)
        # 세로 합치기: continue 칸은 위쪽 restart 칸의 rowspan 을 늘리고 그리지 않는다
        for r, row in enumerate(grid):
            for cell in row:
                if cell["merge"] == "continue":
                    for up in range(r - 1, -1, -1):
                        top = next((c for c in grid[up] if c["col"] == cell["col"]), None)
                        if top is None or top["merge"] != "continue":
                            if top is not None:
                                top["rows"] += 1
                            break
        ident = f' id="{tid}"' if tid else ""
        out = [f'<table{ident} style="width:100%;margin:6px 0">']
        for r, row in enumerate(grid):
            rid = f' id="{tid}-r-{r + 1}"' if tid else ""
            tds = []
            for cell in row:
                if cell["merge"] == "continue":
                    continue
                span = (f' colspan="{cell["span"]}"' if cell["span"] > 1 else "") + (f' rowspan="{cell["rows"]}"' if cell["rows"] > 1 else "")
                bg = f"background:{cell['fill']};" if cell["fill"] and cell["fill"].lower() != "#ffffff" else ""
                tds.append(f'<td{span} style="border:1px solid #000;{bg}">{cell["html"]}</td>')
            out.append(f"<tr{rid}>{''.join(tds)}</tr>")
        out.append("</table>")
        return "".join(out)


def render_docx(filename: str, data: bytes, masker: Masker | None = None) -> str:
    import docx

    document = docx.Document(io.BytesIO(data))
    r = _Renderer(document, masker)
    body = []
    for child in document.element.body.iterchildren():
        tag = child.tag
        if tag == f"{W}p":
            body.append(r.paragraph(child, True))
        elif tag == f"{W}tbl":
            body.append(r.table(child, True))
    sec = document.sections[0] if document.sections else None
    width, pad = 794, "76px 94px"
    if sec is not None and sec.page_width:
        width = round(sec.page_width / 9525)
        pad = f"{round((sec.top_margin or 0) / 9525)}px {round((sec.right_margin or 0) / 9525)}px " \
              f"{round((sec.bottom_margin or 0) / 9525)}px {round((sec.left_margin or 0) / 9525)}px"
    bar = f"<b>{esc(filename)}</b><span>워드(DOCX) 미리보기 · 문단 {r.para_no} · 표 {r.table_no}</span>"
    return page(filename, f'<div class="page" style="width:{width}px;padding:{pad}">{"".join(body)}</div>', bar=bar)
