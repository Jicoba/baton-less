"""HWPX(OWPML) 추출: ZIP 안의 Contents/section*.xml 을 문서 순서대로 읽는다.

올린 파일은 믿을 수 없는 입력이므로 XML 은 defusedxml 로 읽는다(외부 개체·엔티티 폭탄 차단).
"""
from __future__ import annotations

import io
import re
import zipfile
from typing import Any

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from .base import ExtractError, ExtractResult, Segment, clean_text, fill_merged, table_to_segments

Element = Any  # xml.etree.ElementTree.Element

_SECTION_RE = re.compile(r"Contents/section(\d+)\.xml$")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _t_text(t: Element) -> str:
    """<hp:t> 안의 글자. 탭·줄바꿈 요소는 공백·줄바꿈으로 바꾼다."""
    out = [t.text or ""]
    for ch in t:
        name = _local(ch.tag)
        if name == "tab":
            out.append("\t")
        elif name == "lineBreak":
            out.append("\n")
        elif name in ("fwSpace", "nbSpace"):
            out.append(" ")
        out.append(ch.tail or "")
    return "".join(out)


class _Walker:
    def __init__(self, section_no: int):
        self.section_no = section_no
        self.segments: list[Segment] = []
        self.para_no = 0
        self.table_no = 0

    def walk(self, el: Element, in_note: bool = False) -> None:
        name = _local(el.tag)
        if name == "tbl":
            self._table(el)
            return
        if name == "p":
            self._paragraph(el, in_note)
            return
        for ch in el:
            self.walk(ch, in_note)

    def _paragraph(self, p: Element, in_note: bool) -> None:
        texts: list[str] = []
        nested: list[Element] = []
        for run in p:
            if _local(run.tag) != "run":
                continue
            for item in run:
                name = _local(item.tag)
                if name == "t":
                    texts.append(_t_text(item))
                elif name == "tbl":
                    nested.append(item)
                elif name in ("ctrl", "footNote", "endNote"):
                    nested.append(item)
                else:
                    # 글상자·도형 안의 글(drawText/subList) 등
                    if any(_local(x.tag) == "subList" for x in item.iter()):
                        nested.append(item)
        text = clean_text("".join(texts))
        if text:
            self.para_no += 1
            self.segments.append(Segment(
                text=text,
                kind="note" if in_note else "paragraph",
                loc={"section": self.section_no, "para": self.para_no},
                label=f"문단 {self.para_no}",
            ))
        for el in nested:
            name = _local(el.tag)
            if name == "tbl":
                self._table(el)
            else:
                is_note = in_note or name in ("footNote", "endNote") or any(_local(x.tag) in ("footNote", "endNote") for x in el.iter())
                # 머리말·꼬리말(header/footer)은 반복 요소라 건너뛴다.
                if any(_local(x.tag) in ("header", "footer") for x in el.iter()):
                    continue
                for sub in el.iter():
                    if _local(sub.tag) == "subList":
                        for sp in sub:
                            self.walk(sp, is_note)
                        break

    def _table(self, tbl: Element) -> None:
        self.table_no += 1
        table_no = self.table_no
        cells: list[tuple[int, int, int, int, str]] = []
        max_r = max_c = 0
        for r_idx, tr in enumerate(x for x in tbl if _local(x.tag) == "tr"):
            for c_idx, tc in enumerate(x for x in tr if _local(x.tag) == "tc"):
                row, col, rs, cs = r_idx, c_idx, 1, 1
                parts: list[str] = []
                for ch in tc:
                    name = _local(ch.tag)
                    if name == "cellAddr":
                        row = int(ch.get("rowAddr", row))
                        col = int(ch.get("colAddr", col))
                    elif name == "cellSpan":
                        rs = int(ch.get("rowSpan", 1))
                        cs = int(ch.get("colSpan", 1))
                    elif name == "subList":
                        # 셀 안 문단은 공백으로 잇고, 같은 문단의 런(run)은 붙여 쓴다.
                        # 셀 안의 표는 셀 글자에 합친다.
                        for p in ch:
                            if _local(p.tag) == "p":
                                parts.append("".join(_t_text(t) for t in p.iter() if _local(t.tag) == "t"))
                cell_text = clean_text(" ".join(x for x in parts if x.strip()))
                cells.append((row, col, rs, cs, cell_text))
                max_r = max(max_r, row + rs)
                max_c = max(max_c, col + cs)
        nrows = int(tbl.get("rowCnt", max_r) or max_r)
        ncols = int(tbl.get("colCnt", max_c) or max_c)
        grid = fill_merged(cells, max(nrows, max_r), max(ncols, max_c))
        self.segments.extend(table_to_segments(grid, {"section": self.section_no, "table": table_no}, f"표 {table_no}"))


def _section_order(zf: zipfile.ZipFile) -> list[str]:
    names = [n for n in zf.namelist() if _SECTION_RE.search(n)]
    return sorted(names, key=lambda n: int(_SECTION_RE.search(n).group(1)))


def _read_meta(zf: zipfile.ZipFile) -> dict:
    meta: dict = {}
    try:
        root = ET.fromstring(zf.read("Contents/content.hpf"))
        for el in root.iter():
            name = _local(el.tag)
            if name == "title" and el.text:
                meta["title"] = el.text.strip()
            elif name == "meta" and el.get("name") in ("creator", "subject", "CreatedDate", "ModifiedDate") and el.text:
                meta[el.get("name").lower()] = el.text.strip()
    except Exception:
        pass
    return meta


def extract_hwpx(data: bytes) -> ExtractResult:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ExtractError("HWPX(ZIP) 형식이 아닙니다. 확장자만 바뀐 HWP 파일인지 확인하세요.") from e
    with zf:
        sections = _section_order(zf)
        if not sections:
            raise ExtractError("HWPX 본문(section*.xml)을 찾을 수 없습니다.")
        segments: list[Segment] = []
        para_offset = 0
        table_offset = 0
        for name in sections:
            sec_no = int(_SECTION_RE.search(name).group(1))
            try:
                root = ET.fromstring(zf.read(name))
            except ET.ParseError as e:
                raise ExtractError(f"{name} 을(를) 해석할 수 없습니다: {e}") from e
            except DefusedXmlException as e:
                raise ExtractError(f"{name} 에 허용하지 않는 XML 구성(외부 개체·엔티티 정의)이 있어 읽지 않았습니다.") from e
            walker = _Walker(sec_no)
            walker.para_no = para_offset
            walker.table_no = table_offset
            walker.walk(root)
            para_offset, table_offset = walker.para_no, walker.table_no
            segments.extend(walker.segments)
        meta = _read_meta(zf)
    if not meta.get("title"):
        meta["title"] = next((s.text[:80] for s in segments if s.kind == "paragraph"), "")
    return ExtractResult(segments=segments, meta=meta)
