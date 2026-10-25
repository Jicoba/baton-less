"""인수인계서 내보내기: 한글(HWPX) · 마크다운. 항목마다 출처(파일 · 위치)를 함께 적는다.

산출물은 내려받기로만 만든다(원본 자료는 바꾸지 않는다). 연락망·일정은 표로, 나머지는 개조식 문단으로 쓴다.
"""
from __future__ import annotations

import datetime as dt

from ..export import Block, to_hwpx
from .draft import FLAG_LABELS
from .store import STATUS_LABELS

INFO_ROWS = [("org", "기관"), ("dept", "부서"), ("task", "담당 업무"), ("predecessor", "인계자(전임자)"),
             ("successor", "인수자(후임자)"), ("date", "인계일")]


def _source_names(it: dict) -> str:
    cites = it.get("citations") or []
    names = [f"{(c.get('rel_path') or '').rsplit('/', 1)[-1]} · {c.get('label', '')}".strip(" ·") for c in cites[:3]]
    return "; ".join(names) + (f" 외 {len(cites) - 3}건" if len(cites) > 3 else "")


def _source(it: dict) -> str:
    if names := _source_names(it):
        return "출처: " + names
    return "출처 없음(직접 작성)" if it.get("origin") == "user" else ""


def _flags(it: dict) -> str:
    return " ".join(f"[{FLAG_LABELS[f]}]" for f in it.get("flags", []) if f in FLAG_LABELS)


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
    return "\n".join(lines).rstrip() + "\n"
