"""PPTX(파워포인트) 추출: 슬라이드 순서대로 글상자·표를 읽는다. 위치는 '슬라이드 n'.

ppt/presentation.xml 의 슬라이드 목록 순서를 따르고, 슬라이드 안에서는 도형이 놓인 순서(spTree)대로 읽는다.
XML 은 defusedxml 로 읽는다(외부 개체·엔티티 폭탄 차단).
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from typing import Any

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from .base import ExtractError, ExtractResult, Segment, clean_text, fill_merged, table_to_segments

Element = Any
MAX_SLIDES = 500
_TITLE_TYPES = {"title", "ctrTitle"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr(el: Element, name: str, default: str = "") -> str:
    for k, v in el.attrib.items():
        if _local(k) == name:
            return v
    return default


def _xml(zf: zipfile.ZipFile, name: str) -> Element:
    try:
        return ET.fromstring(zf.read(name))
    except KeyError as e:
        raise ExtractError(f"PPTX 안에 {name} 이(가) 없습니다.") from e
    except (ET.ParseError, DefusedXmlException) as e:
        raise ExtractError(f"PPTX 를 읽을 수 없습니다({name}): {e}") from e


def _slide_order(zf: zipfile.ZipFile) -> list[str]:
    """presentation.xml 의 슬라이드 목록 순서. 읽을 수 없으면 파일 이름의 번호 순서."""
    names = [n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    try:
        pres = _xml(zf, "ppt/presentation.xml")
        rels = _xml(zf, "ppt/_rels/presentation.xml.rels")
    except ExtractError:
        return sorted(names, key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    target = {r.get("Id"): posixpath.normpath(posixpath.join("ppt", r.get("Target", ""))) for r in rels}
    # <p:sldId id="256" r:id="rId2"> — 관계 이름은 네임스페이스가 붙은 r:id 다.
    rid = lambda el: next((v for k, v in el.attrib.items() if k.startswith("{") and _local(k) == "id"), "")  # noqa: E731
    ordered = [target.get(rid(s)) for s in pres.iter() if _local(s.tag) == "sldId"]
    ordered = [n for n in ordered if n in names]
    return ordered or sorted(names, key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))


def _para_text(p: Element) -> str:
    out = []
    for el in p.iter():
        name = _local(el.tag)
        if name == "t" and el.text:
            out.append(el.text)
        elif name == "br":
            out.append("\n")
    return "".join(out)


def _body_text(tx: Element) -> str:
    return "\n".join(_para_text(p) for p in tx if _local(p.tag) == "p")


class _Walker:
    def __init__(self, slide_no: int):
        self.slide_no = slide_no
        self.segments: list[Segment] = []
        self.table_no = 0

    @property
    def loc(self) -> dict:
        return {"slide": self.slide_no}

    def walk(self, el: Element) -> None:
        for ch in el:
            name = _local(ch.tag)
            if name == "sp":
                self._shape(ch)
            elif name == "grpSp":
                self.walk(ch)
            elif name == "graphicFrame":
                for tbl in (x for x in ch.iter() if _local(x.tag) == "tbl"):
                    self._table(tbl)

    def _shape(self, sp: Element) -> None:
        tx = next((x for x in sp if _local(x.tag) == "txBody"), None)
        if tx is None:
            return
        text = clean_text(_body_text(tx))
        if not text:
            return
        ph = next((x for x in sp.iter() if _local(x.tag) == "ph"), None)
        kind = "heading" if ph is not None and ph.get("type") in _TITLE_TYPES else "paragraph"
        self.segments.append(Segment(text=text, kind=kind, loc=self.loc, label=f"슬라이드 {self.slide_no}"))

    def _table(self, tbl: Element) -> None:
        self.table_no += 1
        cells, max_c, r_idx = [], 0, 0
        for tr in (x for x in tbl if _local(x.tag) == "tr"):
            c_idx = 0
            for tc in (x for x in tr if _local(x.tag) == "tc"):
                if tc.get("hMerge") != "1" and tc.get("vMerge") != "1":
                    tx = next((x for x in tc if _local(x.tag) == "txBody"), None)
                    text = clean_text(_body_text(tx)).replace("\n", " ") if tx is not None else ""
                    cells.append((r_idx, c_idx, int(tc.get("rowSpan", 1)), int(tc.get("gridSpan", 1)), text))
                c_idx += 1
            max_c, r_idx = max(max_c, c_idx), r_idx + 1
        grid = fill_merged(cells, r_idx, max_c)
        label = f"슬라이드 {self.slide_no} 표{self.table_no}"
        self.segments.extend(table_to_segments(grid, {**self.loc, "table": self.table_no}, label))


def extract_pptx(data: bytes) -> ExtractResult:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ExtractError("PPTX 파일을 열 수 없습니다(손상되었거나 PPTX 형식이 아님).") from e
    segments: list[Segment] = []
    warnings: list[str] = []
    with zf:
        slides = _slide_order(zf)
        if len(slides) > MAX_SLIDES:
            warnings.append(f"{MAX_SLIDES}장까지만 읽었습니다(전체 {len(slides)}장).")
        for no, name in enumerate(slides[:MAX_SLIDES], start=1):
            tree = next((x for x in _xml(zf, name).iter() if _local(x.tag) == "spTree"), None)
            if tree is None:
                continue
            walker = _Walker(no)
            walker.walk(tree)
            segments.extend(walker.segments)
    return ExtractResult(segments=segments, meta={"slide_count": len(slides)}, warnings=warnings)
