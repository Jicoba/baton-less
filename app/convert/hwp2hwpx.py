"""내장 HWP → HWPX 변환: HWP 5.0 해석기(app/extract/hwp.parse_hwp)의 블록을 python-hwpx 로 다시 쓴다.

추출기와 같은 해석을 쓰므로 변환본을 HWPX 추출기로 읽어도 문단·표 번호(출처 위치)가 HWP 직접 추출과 같다.
옮기는 것: 문단(줄바꿈 포함) · 각주 글(본문 뒤 작은 글씨) · 표(칸 합치기 · 테두리). 옮기지 않는 것: 글꼴 · 정렬 · 그림 · 머리말.
"""
from __future__ import annotations

from ..extract.base import ExtractError
from ..extract.hwp import parse_hwp
from . import Conversion, ConvertError

NOTICE = "내장 변환기로 구조(문단·표)만 옮겼습니다 — 글꼴·정렬·그림은 원본 HWP 에서 확인하세요."


def convert(data: bytes) -> Conversion:
    from hwpx import HwpxDocument

    try:
        _segments, blocks, meta, warnings = parse_hwp(data)
    except ExtractError as e:
        raise ConvertError(str(e)) from e
    if not blocks:
        raise ConvertError("옮길 본문이 없습니다.")
    doc = HwpxDocument.new()
    styles = doc.styles
    note_run = styles.ensure_run(size=9, color="#555555")
    border = styles.ensure_border_fill(border_color="#000000", border_width="0.12 mm")
    for block in blocks:
        if block[0] == "para":
            _kind, text, kind = block
            if kind == "note":
                doc.add_paragraph(text, char_pr_id_ref=note_run)
            else:
                doc.add_paragraph(text)
            continue
        _kind, cells, nrows, ncols = block
        if not cells or nrows < 1 or ncols < 1:
            continue
        table = doc.add_table(nrows, ncols, border_fill_id_ref=border)
        for r, c, _rs, _cs, text in cells:
            if r < nrows and c < ncols and text:
                table.set_cell_text(r, c, text)
        # 큰 칸부터 합친다(합친 뒤 행·열이 줄어드는 일을 막으려고 덮이는 칸은 비워 둔 채로 합친다)
        for r, c, rs, cs, _text in sorted(cells, key=lambda x: -(x[2] * x[3])):
            if (rs > 1 or cs > 1) and r + rs <= nrows and c + cs <= ncols:
                try:
                    table.merge_cells(r, c, r + rs - 1, c + cs - 1)
                except (ValueError, IndexError) as e:
                    warnings.append(f"표 칸 합치기를 옮기지 못했습니다({r + 1}행 {c + 1}열): {e}")
    title = str(meta.get("title") or "")
    if title:
        try:
            doc.set_title(title)  # python-hwpx 판에 따라 없을 수 있다
        except AttributeError:
            pass
    return Conversion(doc.to_bytes(), "builtin", [NOTICE, *warnings], meta)
