"""인수인계서 내보내기: 한글(HWPX) · 마크다운. 항목마다 출처(파일 · 위치)를 함께 적는다.

산출물은 내려받기로만 만든다(원본 자료는 바꾸지 않는다). 연락망·일정은 표로, 나머지는 개조식 문단으로 쓴다.
"""
from __future__ import annotations

import datetime as dt
import io
import zipfile

from ..export import Block, to_hwpx
from .dates import RECURRENCE_LABEL, next_occurrence
from .draft import FLAG_LABELS
from .store import STATUS_LABELS, readiness

INFO_ROWS = [("org", "기관"), ("dept", "부서"), ("task", "담당 업무"), ("predecessor", "인계자(전임자)"),
             ("successor", "인수자(후임자)"), ("witness", "입회자"), ("date", "인계일")]


def sign_rows(info: dict) -> list[list[str]]:
    """'사무 인계·인수서' 끝의 서명란: 인계자 · 인수자 · 입회자."""
    date = info.get("date", "") or ""
    return [["구분", "성명", "일자", "서명(인)"], ["인계자", info.get("predecessor", "") or "", date, ""],
            ["인수자", info.get("successor", "") or "", date, ""], ["입회자", info.get("witness", "") or "", date, ""]]


def _source_names(it: dict) -> str:
    cites = it.get("citations") or []
    names = [f"{(c.get('rel_path') or '').rsplit('/', 1)[-1]} · {c.get('label', '')}".strip(" ·") for c in cites[:3]]
    return "; ".join(names) + (f" 외 {len(cites) - 3}건" if len(cites) > 3 else "")


def _source(it: dict) -> str:
    if names := _source_names(it):
        return "출처: " + names
    return "출처 없음(직접 작성)" if it.get("origin") == "user" else ""


def _flag_names(flags: list[str]) -> str:
    return " ".join(f"[{FLAG_LABELS[f]}]" for f in flags if f in FLAG_LABELS)


def _flags(it: dict) -> str:
    return _flag_names(it.get("flags", []))


def blocks(title: str, info: dict, content: dict, version: str) -> list[Block]:
    out = [Block("table", rows=[["항목", "내용"]] + [[label, info.get(k, "") or "-"] for k, label in INFO_ROWS]
                 + [["판", version]], header=True)]
    for n, sec in enumerate(content.get("sections", []), 1):
        out.append(Block("heading", f"{n}. {sec['title']}"))
        items = sec.get("items", [])
        if sec["key"] == "contacts" and items and all(it.get("data", {}).get("name") for it in items):
            rows = [["소속", "직", "성명", "전화", "이메일", "담당 업무", "출처"]]
            for it in items:
                d = it.get("data") or {}
                rows.append([d.get("org", ""), d.get("title", ""), d.get("name", ""), ", ".join(d.get("phones", [])),
                             ", ".join(d.get("emails", [])), (d.get("roles") or [""])[0][:80], _source_names(it)])
            out.append(Block("table", rows=rows, header=True))
            continue
        if sec["key"] == "schedule" and items:
            rows = [["시기", "할 일", "출처"]]
            for it in items:
                d = it.get("data") or {}
                rows.append([d.get("display", "") or "-", f"{it['text']} {_flags(it)}".strip(), _source_names(it)])
            out.append(Block("table", rows=rows, header=True))
            continue
        for it in items:
            out.append(Block("paragraph", f"○ {it['text']} {_flags(it)}".rstrip()))
            if src := _source(it):
                out.append(Block("paragraph", f"   ({src})"))
        if sec.get("note"):
            out.append(Block("paragraph", f"※ 검토 의견: {sec['note']}"))
    if left := readiness(content)["blocking"]:  # 승인 때 사유를 적고 남긴 항목
        out.append(Block("heading", "확인이 끝나지 않은 사항"))
        out += [Block("paragraph", f"○ [{b['section_title']}] {b['text']} {_flag_names(b['flags'])}") for b in left]
    out.append(Block("paragraph", ""))
    out.append(Block("paragraph", "위와 같이 사무를 인계·인수합니다."))
    out.append(Block("table", rows=sign_rows(info), header=True))
    out.append(Block("paragraph", ""))
    out.append(Block("paragraph", "※ 이 문서는 전임자 업무 자료로 만든 초안을 전임자가 검토·수정한 것입니다. "
                                  "[검증 필요]·[충돌]·[불확실] 표시는 원문과 대조해 확인할 곳입니다."))
    return out


def version_label(h, published: bool) -> str:
    if published and h.published_version:
        return f"v{h.published_version} (게시)"
    return f"v{h.version_no} ({STATUS_LABELS.get(h.status, h.status)})"


def to_hwpx_bytes(h, content: dict, published: bool) -> bytes:
    version = version_label(h, published)
    sub = f"{(h.info or {}).get('task', '')} · {version} · {dt.date.today().isoformat()} 내보냄"
    return to_hwpx(blocks(h.title, h.info or {}, content, version), h.title, sub)


def to_markdown(h, content: dict, published: bool) -> str:
    info = h.info or {}
    lines = [f"# {h.title}", "", f"> {version_label(h, published)} · {dt.date.today().isoformat()} 내보냄", ""]
    lines += ["| 항목 | 내용 |", "| --- | --- |"] + [f"| {label} | {info.get(k, '') or '-'} |" for k, label in INFO_ROWS] + [""]
    for n, sec in enumerate(content.get("sections", []), 1):
        lines += [f"## {n}. {sec['title']}", ""]
        for it in sec.get("items", []):
            when = (it.get("data") or {}).get("display", "") if sec["key"] == "schedule" else ""
            lines.append(f"- {('**' + when + '** ') if when else ''}{it['text']} {_flags(it)}".rstrip())
            if src := _source(it):
                lines.append(f"  - <small>{src}</small>")
        if sec.get("note"):
            lines.append(f"\n> 검토 의견: {sec['note']}")
        lines.append("")
    if left := readiness(content)["blocking"]:
        lines += ["## 확인이 끝나지 않은 사항", ""] + [f"- [{b['section_title']}] {b['text']} {_flag_names(b['flags'])}" for b in left]
    rows = sign_rows(info)
    lines += ["", "위와 같이 사무를 인계·인수합니다.", "", "| " + " | ".join(rows[0]) + " |", "| --- | --- | --- | --- |"]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines).rstrip() + "\n"


# ───────────────────────── 후임자용 내려받기: 달력(ICS) · 연락망(엑셀) · 완료 보고(기안문) · 꾸러미 ─────────────────────────

_RRULE = {"yearly": "FREQ=YEARLY", "monthly": "FREQ=MONTHLY", "quarterly": "FREQ=MONTHLY;INTERVAL=3",
          "half": "FREQ=MONTHLY;INTERVAL=6"}


def _ics_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """iCalendar 줄 접기(75바이트). 한글이 잘리지 않게 글자 단위로 자른다."""
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 74:
            out.append(cur)
            cur = " " + ch
        else:
            cur += ch
    return "\r\n".join(out + [cur])


def calendar_ics(content: dict, info: dict, name: str, today: dt.date | None = None) -> str:
    """'시기별 할 일'을 달력 프로그램(Outlook·구글·네이버 달력)에 넣을 iCalendar 로. 해마다 하는 일은 반복 일정으로,
    마감은 사흘 전 알림을 단다. 날짜(일)가 없는 일은 그달 1일에 '(○월 중)'으로 넣는다."""
    today = today or dt.date.today()
    try:
        start = dt.date.fromisoformat(info.get("date") or "")
    except ValueError:
        start = today
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Baton-less//업무 달력//KO", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_ics_text(name)}"]
    for sec in content.get("sections", []):
        if sec["key"] != "schedule":
            continue
        for it in sec.get("items", []):
            d = it.get("data") or {}
            if "missing" in (it.get("flags") or []):
                continue
            for m in [m for m in (d.get("months") or [d.get("month")]) if m]:
                when = next_occurrence(int(m), d.get("day"), start, d.get("year"))
                if when is None:
                    continue
                rec = d.get("recurrence") or "once"
                summary = it["text"] if d.get("day") else f"({m}월 중) {it['text']}"
                src = "; ".join(f"{(c.get('rel_path') or c.get('label') or '').rsplit('/', 1)[-1]} {c.get('label', '')}".strip()
                                for c in (it.get("citations") or [])[:3])
                desc = " · ".join(x for x in (d.get("display", ""), RECURRENCE_LABEL.get(rec, ""), f"출처: {src}" if src else "") if x)
                event = ["BEGIN:VEVENT", f"UID:{it['id']}-{m}@baton-less", f"DTSTAMP:{stamp}",
                         f"DTSTART;VALUE=DATE:{when:%Y%m%d}", f"DTEND;VALUE=DATE:{when + dt.timedelta(days=1):%Y%m%d}",
                         f"SUMMARY:{_ics_text(summary[:200])}", f"DESCRIPTION:{_ics_text(desc)}"]
                if rec in _RRULE and not d.get("months"):  # 달 목록으로 묶인 일(분기 보고 3·6·9·12월)은 달마다 따로 넣었다
                    event.append(f"RRULE:{_RRULE[rec]}")
                if d.get("deadline") and d.get("day"):
                    event += ["BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-P3D", f"DESCRIPTION:{_ics_text(summary[:120])}",
                              "END:VALARM"]
                lines += event + ["END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


def contacts_xlsx(content: dict) -> bytes:
    """연락망 섹션을 엑셀로(소속 · 직 · 성명 · 전화 · 이메일 · 담당 업무 · 출처)."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "연락망"
    ws.append(["소속", "직", "성명", "전화", "이메일", "담당 업무", "출처"])
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="E8EEF6")
    for sec in content.get("sections", []):
        if sec["key"] != "contacts":
            continue
        for it in sec.get("items", []):
            d = it.get("data") or {}
            if "missing" in (it.get("flags") or []):
                continue
            if d.get("name"):
                ws.append([d.get("org", ""), d.get("title", ""), d.get("name", ""), ", ".join(d.get("phones") or []),
                           ", ".join(d.get("emails") or []), (d.get("roles") or [""])[0][:120], _source_names(it)])
            else:  # 사람이 직접 쓴 항목
                ws.append(["", "", it["text"][:200], "", "", "", _source_names(it)])
    for col, width in zip("ABCDEFG", (18, 8, 10, 26, 30, 44, 40)):
        ws.column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def report_blocks(h, content: dict, version: str, questions_open: int = 0) -> list[Block]:
    """인수인계 완료 보고(기안문) 본문: 관련 · 인계·인수 내용 · 주요 인계 사항 · 진행 중인 현안 · 미해결 사항 · 붙임."""
    info = h.info or {}
    task = info.get("task") or "담당"
    secs = content.get("sections", [])
    out = [Block("paragraph", f"1. 관련: 사무 인계·인수(인계일 {info.get('date') or '-'})"),
           Block("paragraph", f"2. {task} 업무를 아래와 같이 인계·인수하였음을 보고합니다."),
           Block("paragraph", "  가. 인계·인수 내용"),
           Block("table", rows=[["항목", "내용"], ["담당 업무", task], ["인계자", info.get("predecessor") or "-"],
                                ["인수자", info.get("successor") or "-"], ["입회자", info.get("witness") or "-"],
                                ["인계일", info.get("date") or "-"], ["인수인계서", version]], header=True),
           Block("paragraph", "  나. 주요 인계 사항"),
           Block("table", rows=[["구분", "항목 수", "확인함", "출처 연결"]] + [
               [s["title"], str(len(s.get("items", []))), str(sum(it.get("review") == "confirmed" for it in s.get("items", []))),
                str(sum(bool(it.get("citations")) for it in s.get("items", [])))] for s in secs], header=True)]
    issues = [it for s in secs if s["key"] == "issues" for it in s.get("items", []) if "missing" not in (it.get("flags") or [])]
    if issues:
        out.append(Block("paragraph", "  다. 진행 중인 현안"))
        out += [Block("paragraph", f"    {i}) {it['text'][:160]}") for i, it in enumerate(issues[:5], 1)]
    left = readiness(content)["blocking"]
    out.append(Block("paragraph", f"  {'라' if issues else '다'}. 미해결 사항: 확인이 끝나지 않은 항목 {len(left)}건, "
                                  f"전임자 답을 기다리는 질문 {questions_open}건"))
    out.append(Block("paragraph", ""))
    out.append(Block("paragraph", "붙임  사무 인계·인수서 1부.  끝."))
    return out


def report_hwpx(h, content: dict, version: str, questions_open: int = 0) -> bytes:
    sub = f"{(h.info or {}).get('dept') or ''} · {dt.date.today().isoformat()}".strip(" ·")
    return to_hwpx(report_blocks(h, content, version, questions_open), "업무 인수인계 결과 보고", sub)


def report_markdown(h, content: dict, version: str, questions_open: int = 0) -> str:
    lines = ["# 업무 인수인계 결과 보고", ""]
    for b in report_blocks(h, content, version, questions_open):
        if b.kind == "table":
            lines += ["| " + " | ".join(b.rows[0]) + " |", "|" + " --- |" * len(b.rows[0])]
            lines += ["| " + " | ".join(r) + " |" for r in b.rows[1:]] + [""]
        else:
            lines.append(b.text)
    return "\n".join(lines).rstrip() + "\n"


def package_zip(h, content: dict, published: bool, name: str, questions_open: int = 0) -> bytes:
    """이관 꾸러미: 인수인계서(한글·마크다운) · 업무 달력(ICS) · 연락망(엑셀) · 완료 보고(한글) 한 번에."""
    version = version_label(h, published)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{name}.hwpx", to_hwpx_bytes(h, content, published))
        zf.writestr(f"{name}.md", to_markdown(h, content, published))
        zf.writestr("업무_달력.ics", calendar_ics(content, h.info or {}, f"{(h.info or {}).get('task') or name} 업무 달력"))
        zf.writestr("연락망.xlsx", contacts_xlsx(content))
        zf.writestr("인수인계_결과_보고.hwpx", report_hwpx(h, content, version, questions_open))
    return buf.getvalue()

