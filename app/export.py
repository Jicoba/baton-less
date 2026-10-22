"""문서 내보내기: 추출 결과를 표·제목을 살린 마크다운과 한글(HWPX) 문서로 바꾼다(사례4 Kordoc 참고).

  · 마크다운: 후임자가 읽거나 다른 AI 도구에 넣기 좋게(비식별 선택). 표는 마크다운 표로 다시 짠다.
  · HWPX   : 한글 문서(HWP·HWPX·DOCX)의 비식별본을 한글 문서로 내려받게(문단·표 유지, python-hwpx).
표 행 Segment 의 loc.cells(칸 값)로 표를 다시 짜고, 칸 값이 없는 예전 자료는 행 글을 한 칸에 넣는다.
"""
from __future__ import annotations

import datetime as dt
import io
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from .extract import FORMAT_LABELS
from .models import Document, Project, Segment


@dataclass
class Block:
    kind: str  # group(쪽·시트 구분) | heading | paragraph | table | header(메일 머리글) | note
    text: str = ""
    rows: list[list[str]] = field(default_factory=list)
    header: bool = False  # 표 첫 행이 머리행인지
    caption: str = ""
    label: str = ""       # 원문 위치(첫 Segment)


def _group_key(seg: Segment) -> str:
    loc = seg.loc or {}
    if "page" in loc:
        return f"{loc['page']}쪽"
    if "sheet" in loc:
        return f"시트: {loc['sheet']}"
    if "attachment" in loc:
        return f"첨부: {loc['attachment']}"
    return ""


def _table_key(seg: Segment) -> tuple | None:
    loc = seg.loc or {}
    if seg.kind == "table_row":
        return ("t", loc.get("page"), loc.get("attachment"), loc.get("section"), loc.get("table"))
    if seg.kind == "sheet_row":
        return ("s", loc.get("attachment"), loc.get("sheet"))
    return None


def document_blocks(db: Session, doc: Document, ctx=None) -> list[Block]:
    """Segment 를 순서대로 읽어 블록으로 묶는다. ctx(pii.service.Context)를 주면 개인정보를 비식별화한다."""
    from .pii.service import segment_matches

    matches = segment_matches(db, doc.id) if ctx else {}
    blocks: list[Block] = []
    group = None
    table: Block | None = None
    last_key, last_row = None, None
    for seg in db.scalars(select(Segment).where(Segment.document_id == doc.id).order_by(Segment.ord)):
        loc = seg.loc or {}
        g = _group_key(seg)
        if g and g != group:
            blocks.append(Block("group", g, label=seg.label))
            group, table = g, None
        text = ctx.deid.apply(seg.text, matches.get(seg.id, [])) if ctx else seg.text
        key = _table_key(seg)
        if key is None:
            table = None
            kind = {"heading": "heading", "email_header": "header", "note": "note"}.get(seg.kind, "paragraph")
            blocks.append(Block(kind, text, label=seg.label))
            continue
        cells = loc.get("cells")
        cells = [ctx.free_text(c) if ctx else c for c in cells] if isinstance(cells, list) else [text]
        row_no = loc.get("row") or 0
        # 표가 바뀌거나, 시트에서 빈 행을 건너뛰었거나, 머리행이 새로 나오면 새 표를 시작한다.
        gap = key[0] == "s" and last_row is not None and row_no - last_row > 1
        if table is None or key != last_key or gap or (loc.get("header") and table.rows):
            table = Block("table", label=seg.label)
            blocks.append(table)
        if loc.get("caption"):
            table.caption = cells[0] if cells else text
        else:
            if loc.get("header") and not table.rows:
                table.header = True
            table.rows.append([str(c) for c in cells])
        last_key, last_row = key, row_no
    return [b for b in blocks if b.kind != "table" or b.rows or b.caption]


def _md_cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>").strip()


def to_markdown(doc: Document, blocks: list[Block], title: str, path: str, note: str = "") -> str:
    meta = doc.meta or {}
    info = [f"원본: {path}", FORMAT_LABELS.get(doc.ext, doc.ext.upper())]
    if meta.get("page_count"):
        info.append(f"{meta['page_count']}쪽")
    if note:
        info.append(note)
    lines = [f"# {title}", "", "> " + " · ".join(info), ""]
    for b in blocks:
        if b.kind == "group":
            lines += [f"## {b.text}", ""]
        elif b.kind == "heading":
            lines += [f"### {b.text}", ""]
        elif b.kind == "header":
            lines.append(f"- {b.text}")
        elif b.kind == "note":
            lines += [f"> {b.text}", ""]
        elif b.kind == "table":
            if lines and lines[-1].startswith("- "):
                lines.append("")
            if b.caption:
                lines += [f"**{b.caption}**", ""]
            if not b.rows:
                continue
            width = max(len(r) for r in b.rows)
            rows = [r + [""] * (width - len(r)) for r in b.rows]
            head, body = rows[0], rows[1:]  # 마크다운 표는 머리행이 있어야 하므로 첫 행을 머리행으로 쓴다
            lines.append("| " + " | ".join(_md_cell(c) for c in head) + " |")
            lines.append("|" + "---|" * width)
            lines += ["| " + " | ".join(_md_cell(c) for c in r) + " |" for r in body]
            lines.append("")
        else:
            if lines and lines[-1].startswith("- "):
                lines.append("")
            lines += [b.text, ""]
    return "\n".join(lines).rstrip() + "\n"


def _header_like(b: Block) -> bool:
    """머리행으로 볼 만한 첫 행: 추출 때 머리행으로 잡았거나, 행이 둘 이상이고 첫 행 칸이 모두 짧은 항목명."""
    return b.header or (len(b.rows) >= 2 and all(len(c) <= 15 for c in b.rows[0]) and any(b.rows[0]))


def to_hwpx(blocks: list[Block], title: str, subtitle: str = "") -> bytes:
    """블록을 한글(HWPX) 문서로 만든다. 표는 테두리를 두르고 머리행은 회색 바탕으로 한다."""
    from hwpx import HwpxDocument

    doc = HwpxDocument.new()
    styles = doc.styles
    title_run = styles.ensure_run(bold=True, size=16)
    head_run = styles.ensure_run(bold=True, size=12)
    small_run = styles.ensure_run(size=9, color="#555555")
    border = styles.ensure_border_fill(border_color="#000000", border_width="0.12 mm")
    shade = styles.ensure_border_fill(border_color="#000000", border_width="0.12 mm", fill_color="#E7E6E6")
    doc.add_paragraph(title, char_pr_id_ref=title_run)
    if subtitle:
        doc.add_paragraph(subtitle, char_pr_id_ref=small_run)
    doc.add_paragraph("")
    for b in blocks:
        if b.kind in ("group", "heading"):
            doc.add_paragraph(b.text, char_pr_id_ref=head_run)
        elif b.kind == "table":
            if b.caption:
                doc.add_paragraph(b.caption, char_pr_id_ref=head_run)
            if not b.rows:
                continue
            width = max(len(r) for r in b.rows)
            shaded = _header_like(b)
            table = doc.add_table(len(b.rows), width, border_fill_id_ref=border)
            for r, row in enumerate(b.rows):
                for c in range(width):
                    table.set_cell_text(r, c, row[c] if c < len(row) else "")
                    if r == 0 and shaded:
                        table.set_cell_border_fill(r, c, shade)
            doc.add_paragraph("")
        else:
            doc.add_paragraph(b.text)
    return doc.to_bytes()


def markdown_file(db: Session, doc: Document, ctx=None) -> tuple[str, str]:
    """(파일 이름, 마크다운). ctx 가 있으면 비식별(파일 이름·경로 포함)."""
    title = doc.title or doc.filename
    path = doc.rel_path
    note = ""
    if ctx:
        title, path = ctx.free_text(title), ctx.path(path)
        note = f"비식별 처리 {dt.date.today().isoformat()}"
    stem = str(PurePosixPath(path).with_suffix(""))
    text = to_markdown(doc, document_blocks(db, doc, ctx), title, path, note)
    return f"{stem}{'_비식별' if ctx else ''}.md", text


def project_markdown_zip(db: Session, project: Project, deid: bool) -> bytes:
    """프로젝트의 처리된 문서를 폴더 구조 그대로 마크다운 ZIP 으로 만든다(목차 포함)."""
    from .pii.service import Context

    ctx = Context(db, project) if deid else None
    docs = db.scalars(select(Document).where(Document.project_id == project.id, Document.status == "done")
                      .order_by(Document.rel_path)).all()
    index = [f"# {project.name} — 자료 마크다운", "",
             f"> 문서 {len(docs)}개 · {'개인정보 비식별' if deid else '원문(개인정보 포함, 외부 공유 주의)'} · "
             f"{dt.date.today().isoformat()} 내보냄", ""]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc in docs:
            name, text = markdown_file(db, doc, ctx)
            zf.writestr(name, text)
            index.append(f"- [{name}]({name.replace(' ', '%20')})")
        zf.writestr("목차.md", "\n".join(index) + "\n")
    return buf.getvalue()
