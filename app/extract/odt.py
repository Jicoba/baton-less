"""ODT(오픈문서 텍스트) 추출: ZIP 안의 content.xml 을 문서 순서대로 읽는다(문단·제목·표·글상자).

업무관리시스템에서 공문 본문을 내려받으면 ODT 로 저장되는 경우가 많다.
올린 파일은 믿을 수 없는 입력이므로 XML 은 defusedxml 로 읽는다(외부 개체·엔티티 폭탄 차단).
"""
from __future__ import annotations

import io
import zipfile
from typing import Any

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from .base import ExtractError, ExtractResult, Segment, clean_text, fill_merged, table_to_segments

Element = Any
MAX_REPEAT = 50  # 'number-columns-repeated' 로 늘어나는 빈 칸·빈 줄 상한


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr(el: Element, name: str, default: str = "") -> str:
    for k, v in el.attrib.items():
        if _local(k) == name:
            return v
    return default


def _text(el: Element) -> str:
    """문단 안의 글자. 띄어쓰기(text:s)·탭·줄바꿈을 살리고, 글상자 같은 그림 요소는 건너뛴다."""
    out = [el.text or ""]
    for ch in el:
        name = _local(ch.tag)
        if name == "s":
            out.append(" " * int(_attr(ch, "c", "1") or 1))
        elif name == "tab":
            out.append("\t")
        elif name == "line-break":
            out.append("\n")
        elif name in ("frame", "note", "annotation") or ch.tag.startswith("{urn:oasis:names:tc:opendocument:xmlns:drawing"):
            pass
        else:
            out.append(_text(ch))
        out.append(ch.tail or "")
    return "".join(out)


def _rows(el: Element):
    """표의 줄(머리줄·줄 묶음 안 포함). 칸 안에 든 표의 줄은 넣지 않는다."""
    for ch in el:
        name = _local(ch.tag)
        if name == "table-row":
            yield ch
        elif name in ("table-header-rows", "table-rows", "table-row-group"):
            yield from _rows(ch)


class _Walker:
    def __init__(self):
        self.segments: list[Segment] = []
        self.para_no = 0
        self.table_no = 0

    def walk(self, el: Element) -> None:
        name = _local(el.tag)
        if name in ("p", "h"):
            self._paragraph(el, heading=name == "h")
        elif name == "table":
            self._table(el)
        elif name in ("tracked-changes", "sequence-decls", "variable-decls", "forms"):
            return
        else:
            for ch in el:
                self.walk(ch)

    def _paragraph(self, p: Element, heading: bool) -> None:
        text = clean_text(_text(p))
        if text:
            self.para_no += 1
            self.segments.append(Segment(text=text, kind="heading" if heading else "paragraph",
                                         loc={"para": self.para_no}, label=f"문단 {self.para_no}"))
        # 문단에 붙은 글상자(draw:frame/draw:text-box) 안의 문단·표
        for fr in p.iter():
            if _local(fr.tag) == "text-box":
                for ch in fr:
                    self.walk(ch)

    def _table(self, tbl: Element) -> None:
        self.table_no += 1
        rows = list(_rows(tbl))
        cells: list[tuple[int, int, int, int, str]] = []
        max_c = 0
        r_idx = 0
        for tr in rows:
            repeat_r = min(int(_attr(tr, "number-rows-repeated", "1") or 1), MAX_REPEAT)
            for _ in range(repeat_r):
                c_idx = 0
                for tc in tr:
                    name = _local(tc.tag)
                    if name not in ("table-cell", "covered-table-cell"):
                        continue
                    repeat_c = min(int(_attr(tc, "number-columns-repeated", "1") or 1), MAX_REPEAT)
                    if name == "table-cell":
                        parts = [_text(x) for x in tc if _local(x.tag) in ("p", "h")]
                        text = clean_text(" ".join(x for x in parts if x.strip()))
                        rs = int(_attr(tc, "number-rows-spanned", "1") or 1)
                        cs = int(_attr(tc, "number-columns-spanned", "1") or 1)
                        for k in range(repeat_c):
                            cells.append((r_idx, c_idx + k, rs, cs, text))
                    c_idx += repeat_c
                max_c = max(max_c, c_idx)
                r_idx += 1
        grid = fill_merged(cells, r_idx, max_c)
        # 반복으로 생긴 완전히 빈 줄·칸은 덜어 낸다.
        grid = [row for row in grid if any(c.strip() for c in row)]
        keep = [j for j in range(max_c) if any(row[j].strip() for row in grid)]
        grid = [[row[j] for j in keep] for row in grid]
        if grid:
            self.segments.extend(table_to_segments(grid, {"table": self.table_no}, f"표 {self.table_no}"))


def _meta(zf: zipfile.ZipFile) -> dict:
    try:
        root = ET.fromstring(zf.read("meta.xml"))
    except (KeyError, ET.ParseError, DefusedXmlException):
        return {}
    meta = {}
    for el in root.iter():
        name = _local(el.tag)
        if name == "title" and el.text:
            meta["title"] = el.text.strip()
        elif name in ("initial-creator", "creator") and el.text and "creator" not in meta:
            meta["creator"] = el.text.strip()
        elif name == "creation-date" and el.text:
            meta["created"] = el.text.strip()
    return meta


def extract_odt(data: bytes) -> ExtractResult:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ExtractError("ODT 파일을 열 수 없습니다(손상되었거나 ODT 형식이 아님).") from e
    with zf:
        try:
            manifest = zf.read("META-INF/manifest.xml")
        except KeyError:
            manifest = b""
        if b"encryption-data" in manifest:
            raise ExtractError("암호가 걸린 문서입니다. 암호를 풀어 저장한 뒤 다시 올리세요.")
        try:
            root = ET.fromstring(zf.read("content.xml"))
        except KeyError as e:
            raise ExtractError("ODT 본문(content.xml)이 없습니다.") from e
        except (ET.ParseError, DefusedXmlException) as e:
            raise ExtractError(f"ODT 본문을 읽을 수 없습니다: {e}") from e
        meta = _meta(zf)
    body = next((el for el in root.iter() if _local(el.tag) == "body"), None)
    if body is None:
        raise ExtractError("ODT 본문(office:body)이 없습니다.")
    walker = _Walker()
    walker.walk(body)
    return ExtractResult(segments=walker.segments, meta=meta)
