"""HWP 5.0 바이너리 추출.

본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
공개 문서의 'HWP 5.0 문서 파일 형식'을 참고해 직접 구현했다(olefile, BSD).
- OLE 컨테이너의 BodyText/SectionN 스트림을 읽고(압축 시 raw deflate 해제)
- 레코드 트리를 만든 뒤 문단(PARA_TEXT)과 표(CTRL_HEADER 'tbl ')를 문서 순서대로 펼친다.
배포용(ViewText)·암호 문서와 HWP 3.0 이하는 지원하지 않는다.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

from .base import ExtractError, ExtractResult, Segment, clean_text, fill_merged, table_to_segments

HWPTAG_BEGIN = 0x10
TAG_PARA_HEADER = HWPTAG_BEGIN + 50
TAG_PARA_TEXT = HWPTAG_BEGIN + 51
TAG_CTRL_HEADER = HWPTAG_BEGIN + 55
TAG_LIST_HEADER = HWPTAG_BEGIN + 56
TAG_TABLE = HWPTAG_BEGIN + 61


def _chid(s: str) -> int:
    return (ord(s[0]) << 24) | (ord(s[1]) << 16) | (ord(s[2]) << 8) | ord(s[3])


CTRL_TABLE = _chid("tbl ")
CTRL_SKIP = {_chid("head"), _chid("foot")}  # 머리말·꼬리말
CTRL_NOTES = {_chid("fn  "), _chid("en  ")}  # 각주·미주

# 한 글자(WCHAR 1개) 크기의 제어 문자. 그 밖의 0~31 제어 문자는 8 WCHAR 를 차지한다.
_CHAR_CONTROLS = {0, 10, 13} | set(range(24, 32))


@dataclass
class _Rec:
    tag: int
    level: int
    payload: bytes
    children: list["_Rec"] = field(default_factory=list)


def _iter_records(data: bytes):
    pos, n = 0, len(data)
    while pos + 4 <= n:
        (h,) = struct.unpack_from("<I", data, pos)
        pos += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, (h >> 20) & 0xFFF
        if size == 0xFFF:
            if pos + 4 > n:
                break
            (size,) = struct.unpack_from("<I", data, pos)
            pos += 4
        yield tag, level, data[pos:pos + size]
        pos += size


def _build_tree(data: bytes) -> _Rec:
    root = _Rec(tag=-1, level=-1, payload=b"")
    stack = [root]
    for tag, level, payload in _iter_records(data):
        node = _Rec(tag, level, payload)
        while stack[-1].level >= level:
            stack.pop()
        stack[-1].children.append(node)
        stack.append(node)
    return root


def decode_para_text(payload: bytes) -> str:
    count = len(payload) // 2
    chars = struct.unpack(f"<{count}H", payload[: count * 2])
    out: list[str] = []
    i = 0
    while i < count:
        c = chars[i]
        if c >= 32:
            out.append(chr(c))
            i += 1
            continue
        if c in _CHAR_CONTROLS:
            if c == 10:
                out.append("\n")
            elif c == 24:
                out.append("-")
            elif c in (30, 31):
                out.append(" ")
            i += 1
        else:
            if c == 9:
                out.append("\t")
            i += 8
    # 서로게이트 쌍(한자 확장 등)을 정상 문자로 합친다.
    return "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", errors="replace")


class _SectionReader:
    def __init__(self, section_no: int, para_start: int, table_start: int):
        self.section_no = section_no
        self.para_no = para_start
        self.table_no = table_start
        self.segments: list[Segment] = []
        # HWPX 변환용 블록(문서 순서): ("para", 글, 종류) · ("table", [(행, 열, 행병합, 열병합, 글)], 행 수, 열 수)
        self.blocks: list[tuple] = []

    def paragraph(self, node: _Rec, kind: str = "paragraph") -> None:
        text = ""
        for ch in node.children:
            if ch.tag == TAG_PARA_TEXT:
                text = decode_para_text(ch.payload)
                break
        text = clean_text(text)
        if text:
            self.para_no += 1
            self.segments.append(Segment(
                text=text, kind=kind,
                loc={"section": self.section_no, "para": self.para_no},
                label=f"문단 {self.para_no}",
            ))
            self.blocks.append(("para", text, kind))
        for ch in node.children:
            if ch.tag != TAG_CTRL_HEADER or len(ch.payload) < 4:
                continue
            (ctrl_id,) = struct.unpack_from("<I", ch.payload, 0)
            if ctrl_id == CTRL_TABLE:
                self.table(ch)
            elif ctrl_id in CTRL_SKIP:
                continue
            else:
                note_kind = "note" if ctrl_id in CTRL_NOTES else kind
                for para in _descendant_paragraphs(ch):
                    self.paragraph(para, note_kind)

    def table(self, ctrl: _Rec) -> None:
        self.table_no += 1
        table_no = self.table_no
        nrows = ncols = 0
        cells: list[tuple[int, int, int, int, str]] = []
        current: list | None = None  # [row, col, rs, cs, [texts]]

        def close() -> None:
            if current is not None:
                cells.append((current[0], current[1], current[2], current[3], clean_text(" ".join(current[4]))))

        seq_index = 0
        for ch in ctrl.children:
            if ch.tag == TAG_TABLE and len(ch.payload) >= 8:
                nrows, ncols = struct.unpack_from("<HH", ch.payload, 4)
            elif ch.tag == TAG_LIST_HEADER:
                close()
                row, col, rs, cs = _cell_address(ch.payload, nrows, ncols, seq_index)
                seq_index += 1
                current = [row, col, rs, cs, []]
                for sub in ch.children:  # 문단이 LIST_HEADER 의 자식으로 오는 경우
                    if sub.tag == TAG_PARA_HEADER:
                        current[4].append(_paragraph_plain(sub))
            elif ch.tag == TAG_PARA_HEADER and current is not None:
                current[4].append(_paragraph_plain(ch))
        close()
        if not cells:
            return
        max_r = max([r + rs for r, _, rs, _, _ in cells] + [nrows])
        max_c = max([c + cs for _, c, _, cs, _ in cells] + [ncols])
        grid = fill_merged(cells, max_r, max_c)
        self.segments.extend(table_to_segments(grid, {"section": self.section_no, "table": table_no}, f"표 {table_no}"))
        self.blocks.append(("table", cells, max_r, max_c))


def _cell_address(payload: bytes, nrows: int, ncols: int, seq_index: int) -> tuple[int, int, int, int]:
    """셀 LIST_HEADER 에서 (행, 열, 행병합, 열병합)을 읽는다.

    문서 버전에 따라 리스트 헤더 길이가 6 또는 8바이트라서 두 위치를 모두 시도하고 표 크기로 검증한다.
    """
    for off in (8, 6):
        if len(payload) >= off + 8:
            col, row, cs, rs = struct.unpack_from("<HHHH", payload, off)
            if (ncols == 0 or col < ncols) and (nrows == 0 or row < nrows) and 1 <= cs <= max(ncols, 1) and 1 <= rs <= max(nrows, 1):
                return row, col, rs, cs
    # 주소를 못 읽으면 순서대로 배치
    width = max(ncols, 1)
    return seq_index // width, seq_index % width, 1, 1


def _paragraph_plain(node: _Rec) -> str:
    """셀 안 문단의 글자(셀 안의 표 글자 포함)."""
    parts = []
    for ch in node.children:
        if ch.tag == TAG_PARA_TEXT:
            parts.append(decode_para_text(ch.payload))
        elif ch.tag == TAG_CTRL_HEADER:
            for para in _descendant_paragraphs(ch):
                parts.append(_paragraph_plain(para))
    return " ".join(p for p in parts if p.strip())


def _descendant_paragraphs(node: _Rec):
    """컨트롤 아래의 문단을 문서 순서대로 찾는다(표 안 표는 상위 표에서 처리)."""
    for ch in node.children:
        if ch.tag == TAG_PARA_HEADER:
            yield ch
        elif ch.tag != TAG_CTRL_HEADER:
            yield from _descendant_paragraphs(ch)


def _meta_str(value) -> str:
    """요약정보 문자열. olefile 이 bytes 로 돌려주면 한국어 코드페이지로 해석한다."""
    if not value:
        return ""
    if isinstance(value, str):
        return value.strip("\x00 ")
    for enc in ("utf-8", "cp949", "utf-16-le"):
        try:
            return value.decode(enc).strip("\x00 ")
        except UnicodeDecodeError:
            continue
    return ""


def extract_hwp(data: bytes) -> ExtractResult:
    segments, _blocks, meta, warnings = parse_hwp(data)
    return ExtractResult(segments=segments, meta=meta, warnings=warnings)


def parse_hwp(data: bytes) -> tuple[list[Segment], list[tuple], dict, list[str]]:
    """(추출 단위, HWPX 변환용 블록, 메타, 경고). 변환기(app/convert)와 추출기가 같은 해석을 쓴다 — 문단·표 번호가 같다."""
    import olefile

    head = data[:32]
    if head.startswith(b"HWP Document File V3"):
        raise ExtractError("HWP 3.0 이하 문서는 지원하지 않습니다. 한글에서 HWP 5.0 또는 HWPX로 다시 저장하세요.")
    if not olefile.isOleFile(data=data):
        raise ExtractError("HWP 5.0(OLE) 형식이 아닙니다.")

    ole = olefile.OleFileIO(data)
    try:
        if not ole.exists("FileHeader"):
            raise ExtractError("HWP FileHeader 가 없습니다.")
        fh = ole.openstream("FileHeader").read()
        if not fh.startswith(b"HWP Document File"):
            raise ExtractError("HWP 문서 서명이 올바르지 않습니다.")
        version, flags = struct.unpack_from("<II", fh, 32)
        compressed = bool(flags & 0x01)
        if flags & 0x02:
            raise ExtractError("암호가 설정된 HWP 문서는 읽을 수 없습니다.")
        if flags & 0x04:
            raise ExtractError("배포용 HWP 문서는 본문이 암호화되어 있어 읽을 수 없습니다.")

        section_names = sorted(
            (e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText" and e[1].startswith("Section")),
            key=lambda e: int(e[1][7:] or 0),
        )
        segments: list[Segment] = []
        blocks: list[tuple] = []
        warnings: list[str] = []
        para_no = table_no = 0
        for entry in section_names:
            raw = ole.openstream(entry).read()
            if compressed:
                try:
                    raw = zlib.decompress(raw, -15)
                except zlib.error as e:
                    warnings.append(f"{entry[1]} 압축을 풀지 못했습니다: {e}")
                    continue
            reader = _SectionReader(int(entry[1][7:] or 0), para_no, table_no)
            root = _build_tree(raw)
            for node in root.children:
                if node.tag == TAG_PARA_HEADER:
                    reader.paragraph(node)
            para_no, table_no = reader.para_no, reader.table_no
            segments.extend(reader.segments)
            blocks.extend(reader.blocks)

        if not segments and ole.exists("PrvText"):
            preview = ole.openstream("PrvText").read().decode("utf-16-le", errors="replace")
            for i, para in enumerate(p for p in clean_text(preview).split("\n") if p.strip()):
                segments.append(Segment(text=para, loc={"preview": i + 1}, label=f"미리보기 {i + 1}행"))
                blocks.append(("para", para, "paragraph"))
            warnings.append("본문을 해석하지 못해 미리보기 텍스트(앞부분)만 사용했습니다.")

        meta: dict = {"hwp_version": f"{version >> 24}.{(version >> 16) & 0xFF}.{(version >> 8) & 0xFF}.{version & 0xFF}"}
        try:
            md = ole.get_metadata()
            meta["title"] = _meta_str(md.title)
            meta["creator"] = _meta_str(md.author)
            if md.create_time:
                meta["created"] = md.create_time.isoformat()
        except Exception:
            pass
    finally:
        ole.close()

    if not meta.get("title"):
        meta["title"] = next((s.text[:80] for s in segments if s.kind == "paragraph"), "")
    return segments, blocks, meta, warnings
