"""인수인계서 내보내기: DOCX · Markdown (항목마다 출처 번호, 섹션 끝에 출처 목록)."""
from __future__ import annotations

import datetime as dt
import io

from ..models import Project
from .store import FLAG_LABELS, STATUS_LABELS


def _flag_text(item: dict) -> str:
    flags = [FLAG_LABELS[f] for f in item.get("flags", []) if f in FLAG_LABELS]
    return f" [{', '.join(flags)}]" if flags else ""


def _item_text(sec_key: str, item: dict) -> str:
    d = item.get("data") or {}
    if sec_key == "schedule" and d.get("display") and not item["text"].startswith(d["display"]):
        return f"{d['display']} — {item['text']}"
    return item["text"]


def _info_rows(project: Project, snap: dict, version: int) -> list[tuple[str, str]]:
    return [
        ("기관·부서", " ".join(x for x in (project.org, project.dept) if x)),
        ("담당 업무", project.task_name or project.name),
        ("전임자 → 후임자", f"{project.predecessor or '-'} → {project.successor or '-'}"),
        ("인수인계 기준일", project.handover_date.isoformat() if project.handover_date else "-"),
        ("문서 상태", f"{STATUS_LABELS.get(snap.get('status'), snap.get('status'))} (v{version})"),
        ("작성 방식", snap.get("generated_with") or "-"),
    ]


def to_markdown(project: Project, snap: dict, version: int) -> str:
    lines = [f"# {snap.get('title') or project.name}", ""]
    lines += [f"- **{k}**: {v}" for k, v in _info_rows(project, snap, version)]
    lines += ["", "> 이 문서는 Baton-less 로 자료를 분석해 만든 초안을 전임자가 검토한 것입니다. [n]은 출처 번호입니다.", ""]
    for sec in snap["sections"]:
        lines += [f"## {sec['title']}", ""]
        sources: list[str] = []
        for it in sec["items"]:
            refs = []
            for c in it.get("citations", []):
                label = c.get("label", "")
                if label not in sources:
                    sources.append(label)
                refs.append(sources.index(label) + 1)
            ref_txt = "".join(f"[{r}]" for r in dict.fromkeys(refs))
            lines.append(f"- {_item_text(sec['key'], it)}{_flag_text(it)} {ref_txt}".rstrip())
        if sources:
            lines += ["", "<sub>출처: " + " · ".join(f"[{i + 1}] {s}" for i, s in enumerate(sources)) + "</sub>"]
        lines.append("")
    lines.append(f"_내보낸 시각: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}_")
    return "\n".join(lines)


def to_docx(project: Project, snap: dict, version: int) -> bytes:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    d = docx.Document()
    style = d.styles["Normal"]
    style.font.name = "맑은 고딕"
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    style.font.size = Pt(10.5)

    title = d.add_heading(snap.get("title") or project.name, level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    table = d.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for k, v in _info_rows(project, snap, version):
        row = table.add_row().cells
        row[0].text, row[1].text = k, v
    d.add_paragraph()
    note = d.add_paragraph("이 문서는 자료 분석 초안을 전임자가 검토한 인수인계서입니다. 각 항목 끝의 [n]은 섹션 아래 출처 번호입니다.")
    note.runs[0].font.size = Pt(9)
    note.runs[0].font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    for sec in snap["sections"]:
        d.add_heading(sec["title"], level=1)
        sources: list[str] = []
        for it in sec["items"]:
            refs = []
            for c in it.get("citations", []):
                label = c.get("label", "")
                if label not in sources:
                    sources.append(label)
                refs.append(sources.index(label) + 1)
            p = d.add_paragraph(style="List Bullet")
            p.add_run(_item_text(sec["key"], it))
            if flag := _flag_text(it):
                r = p.add_run(flag)
                r.font.color.rgb = RGBColor(0xB4, 0x3C, 0x00)
                r.font.size = Pt(9)
            if refs:
                r = p.add_run(" " + "".join(f"[{x}]" for x in dict.fromkeys(refs)))
                r.font.superscript = True
                r.font.color.rgb = RGBColor(0x1F, 0x4E, 0x99)
        if sources:
            p = d.add_paragraph()
            r = p.add_run("출처  " + "   ".join(f"[{i + 1}] {s}" for i, s in enumerate(sources)))
            r.font.size = Pt(8)
            r.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
