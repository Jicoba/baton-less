"""인수인계서·업무매뉴얼 한글(HWPX) — 공문서 보고서 관례를 python-hwpx 로 만든다.

글꼴·크기·앞 기호·들여쓰기·여백은 서식(doc_style.py — 기본 서식 · 개조식 보고서 · 사용자가 올린 양식)에서 온다.
첫 쪽: 제목 상자 · 담당·날짜 줄 · 요약 상자 · 인계 정보 표 · 목차.
본문: 장 제목(기본 서식은 장 띠 Ⅰ. Ⅱ.) · □ 항목 · ※ 출처 · 확인 필요 표시(빨강) · 연락망·일정 표(머리행 음영).
끝: 맺음말 · 서명란 · 머리말(문서 이름) · 쪽 번호(- 1 -).
기본 서식의 글꼴은 한글 기본 글꼴(본문 함초롬바탕 · 제목·표 함초롬돋움)이라 한컴오피스·한컴 뷰어가 있는 PC 면 따로 설치할 것이 없다.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence

from . import doc_style
from .draft import item_flag_text

NAVY, BAND, BOX = doc_style.NAVY, doc_style.BAND, "#F2F2F2"
GRAY, RED, LINE = doc_style.GRAY, "#C00000", "#7F7F7F"
MM = doc_style.MM
PATHISH = re.compile(r"[/_]\S{14,}")  # 파일 경로처럼 끊을 곳 없는 긴 낱말 — 양쪽 맞춤이면 앞 줄이 크게 벌어짐


def _roman(n: int) -> str:
    return doc_style.chapter_no(n, "roman").rstrip(".")


class Writer:
    """python-hwpx 문서에 서식 이름(title·item·src …)으로 문단·표를 붙인다. 글꼴·크기는 서식의 역할(role)에서."""

    def __init__(self, style: dict | None = None):
        from hwpx import HwpxDocument

        self.style = st = doc_style.normalize(style)
        self.R = R = st["roles"]
        self.doc = HwpxDocument.new()
        s = self.doc.styles

        def run(base: dict, **over) -> str:
            x = {**base, **over}
            return s.ensure_run(bold=True if x["bold"] else None, size=x["size"], font=x["font"],
                                color=x["color"] if x["color"] != "#000000" else None,
                                ratio=x["ratio"] if x["ratio"] != 100 else None, letter_spacing=x["spacing"] or None)

        T, C, I, S, N, TB, TH = (R[k] for k in doc_style.ROLES)
        plain = {"bold": False, "ratio": 100, "spacing": 0}
        self.run = {
            "title": run(T),
            "meta": run(TB, size=TB["size"] + 1, color=GRAY, **plain),
            "box": run(I, size=TB["size"] + 1, color="#000000", **plain),
            "band_no": run(C, color="#FFFFFF"),
            "band": run(C),
            "toc": run(TB, size=TB["size"] + 1, **plain),
            "item": run(I),
            "item_b": run(I, bold=True),
            "sub": run(S),
            "sub_b": run(S, bold=True),
            "src": run(N),
            "flag": run(N, size=N["size"] + 1, bold=True, color=RED, ratio=100, spacing=0),
            "note": run(I, size=TB["size"], **plain),
            "th": run(TH),
            "td": run(TB),
            "td_flag": run(TB, bold=True, color=RED, ratio=100, spacing=0),
            "td_src": run(TB, size=max(TB["size"] - 2, 7), color=N["color"], **plain),
            "fine": run(TB, size=max(TB["size"] - 1, 7), color=GRAY, **plain),  # 끝 안내 상자
            "closing": run(I, size=I["size"] + 1, color="#000000", **plain),
        }
        self.head_fill = TH["fill"]
        self.after_table = False  # 표 바로 뒤 문단은 '문단 위 간격'이 먹지 않는다 — 장 제목 앞에 빈 줄을 둔다
        self.border = s.ensure_border_fill(border_color=LINE, border_width="0.12 mm")
        self.none = s.ensure_border_fill(border_color="#FFFFFF", border_width="0.1 mm", active_borders=[])
        pg = st["page"]
        self.doc.page.set_margins(left=int(pg["left"] * MM), right=int(pg["right"] * MM), top=int(pg["top"] * MM),
                                  bottom=int(pg["bottom"] * MM), header=int(pg["header"] * MM), footer=int(pg["footer"] * MM))

    # ── 문단 ──
    def para(self, text: str = "", run: str = "item", *, align: str | None = None, line: int = 160,
             left: float | None = None, indent: float | None = None, before: float | None = None,
             after: float | None = None, page_break: bool = False, keep: bool = False):
        """indent: 첫 줄 들여쓰기(mm, 음수면 내어쓰기 — 둘째 줄부터 그만큼 안으로).
        값은 모두 적는다: 새 문단은 앞 문단의 모양(정렬 · 여백 · 쪽 나눔)을 이어받아, 비워 두면 장 제목의 쪽 나눔이나
        출처 줄의 왼쪽 정렬이 뒤 문단마다 붙는다(표 다음 문단만 기본 모양으로 돌아간다)."""
        self.after_table = False
        p = self.doc.add_paragraph(text, char_pr_id_ref=self.run[run])
        self.doc.styles.apply_paragraph_format(
            paragraphs=[p], alignment=align or "JUSTIFY", line_spacing_percent=line, indent_left_mm=left or 0,
            first_line_indent_mm=indent or 0, spacing_before_pt=before or 0, spacing_after_pt=after or 0,
            page_break_before=page_break, keep_with_next=keep)
        return p

    def runs(self, p, parts: Sequence[tuple[str, str]]) -> None:
        for text, run in parts:
            if text:
                p.add_run(text, char_pr_id_ref=self.run[run])

    def line(self, role: str, parts: Sequence[tuple[str, str]], *, mark: bool = True, align: str | None = None,
             before: float | None = None, keep: bool = False):
        """역할(item · sub · note) 서식 문단: 앞 칸 + 기호(□ ○ - * ※ …) + 글 조각. 글 조각의 run 은 이름으로."""
        x = self.R[role]
        run = {"item": "item", "sub": "sub", "note": "src"}[role]
        head = " " * x["lead"] + (f"{x['mark']} " if mark and x["mark"] else "")
        p = self.para("", run, align=align or x["align"] or None, line=x["line"], left=x["left"] or None, indent=x["indent"],
                      before=x["before"] if before is None else before, after=x["after"] or None, keep=keep)
        self.runs(p, [(head, run), *parts])
        return p

    def chapter(self, n: int | str, title: str, *, page_break: bool = False, keep: bool = True) -> None:
        """장 제목. 기본 서식은 장 띠(표), 그 밖에는 서식의 장 제목 문단(1. · Ⅰ. · 가.).
        표가 바로 이어지면 keep=False — 표 앞 문단에 '다음과 붙이기'를 걸면 한글이 표를 다음 쪽으로 밀어 빈 쪽이 생긴다."""
        no = n if isinstance(n, str) else doc_style.chapter_no(n, self.style["chapter_num"])
        if self.style["band"]:
            self.band(no if isinstance(n, str) else _roman(n), title, page_break)
            return
        x = self.R["chapter"]
        if self.after_table:
            self.para("", "note", line=100, before=4)
        self.para(" " * x["lead"] + f"{no} {title}", "band", align=x["align"] or None, line=x["line"], left=x["left"] or None,
                  indent=x["indent"], before=max(x["before"], 8), after=x["after"] or 3, page_break=page_break, keep=keep)

    # ── 표 ──
    def table(self, rows: list[list[str]], widths: Sequence[float], *, header: bool = True, run: str = "td",
              shade: dict[tuple[int, int], str] | None = None, border: bool = True):
        t = self.doc.add_table(len(rows), len(rows[0]), border_fill_id_ref=self.border if border else self.none)
        t.set_treat_as_char(False)  # 글자처럼 취급하면 긴 표가 쪽을 넘어 나뉘지 못하고 쪽 번호를 덮는다
        t.set_column_widths(list(widths))
        left, center = [], []
        for ri, row in enumerate(rows):
            for ci, text in enumerate(row):
                head = header and ri == 0
                self.cell(t, ri, ci, text, "th" if head else run)
                (center if head else left).append(t.cell(ri, ci).paragraphs[0])
                if head and self.head_fill:
                    t.set_cell_shading(ri, ci, self.head_fill)
        for (ri, ci), color in (shade or {}).items():
            if color:
                t.set_cell_shading(ri, ci, color)
        # 기본 문단은 양쪽 맞춤이라 좁은 칸에서 글자가 벌어진다 — 칸은 왼쪽, 머리행은 가운데
        for paras, align in ((left, "LEFT"), (center, "CENTER")):
            if paras:
                self.doc.styles.apply_paragraph_format(paragraphs=paras, alignment=align, line_spacing_percent=self.R["table"]["line"])
        self.after_table = True
        return t

    def cell(self, t, ri: int, ci: int, text: str, run: str, extra: Sequence[tuple[str, str]] = ()) -> None:
        cell = t.cell(ri, ci)
        p = cell.paragraphs[0]
        p.clear_text()
        self.runs(p, [(text, run), *extra])

    def box(self, text_parts: Sequence[tuple[str, str]], fill: str = BOX):
        """1×1 음영 상자(요약 · 맺음 안내)."""
        t = self.table([[""]], [1], header=False, shade={(0, 0): fill})
        p = t.cell(0, 0).paragraphs[0]
        p.clear_text()
        self.runs(p, text_parts)
        return t

    def band(self, no: str, title: str, page_break: bool = False) -> None:
        """장 띠: [Ⅰ](남색) [제목](연한 파랑). 앞 문단에 '다음과 붙이기'를 걸면 한글이 표를 한 쪽 더 밀어내 빈 쪽이 생긴다."""
        self.para("", "note", line=100, before=10, page_break=page_break)
        t = self.table([[no, title]], [1, 11], header=False, run="band", shade={(0, 0): NAVY, (0, 1): BAND})
        self.cell(t, 0, 0, no, "band_no")

    def title_box(self, title: str) -> None:
        t = self.table([[title]], [1], header=False, run="title", shade={(0, 0): self.style["title_fill"]})
        self.doc.styles.apply_paragraph_format(paragraphs=[t.cell(0, 0).paragraphs[0]], alignment="CENTER", line_spacing_percent=180)

    def label_shade(self, cells: Sequence[tuple[int, int]]) -> dict[tuple[int, int], str]:
        return {c: self.head_fill for c in cells} if self.head_fill else {}

    def to_bytes(self) -> bytes:
        return self.doc.to_bytes()


def _src(it: dict) -> str:
    """출처 글(앞 기호 없이). 기호(※ · *)는 서식의 덧붙임 역할이 붙인다."""
    cites = it.get("citations") or []
    names = [f"{(c.get('rel_path') or '').rsplit('/', 1)[-1]} · {c.get('label', '')}".strip(" ·") for c in cites[:3]]
    if names:
        return "출처: " + "; ".join(names) + (f" 외 {len(cites) - 3}건" if len(cites) > 3 else "")
    return "출처 없음(직접 작성)" if it.get("origin") == "user" else ""


def _flags(flags: list[str], labels: dict[str, str]) -> str:
    return " ".join(f"[{labels[f]}]" for f in flags if f in labels)


def _item_parts(w: Writer, text: str) -> list[tuple[str, str]]:
    """항목 글. 개조식 말머리를 쓰는 서식이면 '현재 상태: …' → '(현재 상태) …'."""
    if w.style["labels"] and (lab := doc_style.label_of(text)):
        return [(f"({lab[0]}) ", "item"), (lab[1], "item")]
    return [(text, "item")]


def build(title: str, info: dict, content: dict, version: str, *, flag_labels: dict[str, str],
          info_rows: list[tuple[str, str]], blocking: list[dict], sign: list[list[str]], style: dict | None = None) -> bytes:
    w = Writer(style)
    secs = content.get("sections", [])
    items = [it for s in secs for it in s.get("items", [])]
    cited = sum(1 for it in items if it.get("citations"))
    flagged = sum(1 for it in items if set(it.get("flags", [])) & {"unverified", "conflict", "uncertain", "missing"}
                  and (it.get("review") != "confirmed" or "missing" in it.get("flags", [])))  # 확인한 곳은 세지 않는다
    files = {c.get("rel_path") for it in items for c in it.get("citations") or [] if c.get("rel_path")}
    task, d = info.get("task") or "", dt.date.today()
    today = f"{d.year}. {d.month}. {d.day}."  # 공문서 날짜 표기(앞자리 0 없음)
    w.doc.page.set_header(text=f"사무 인계·인수서 · {task or title}")
    w.doc.page.set_page_number(prefix="- ", suffix=" -")

    # ── 첫 쪽 ──
    w.title_box(title)
    who = " · ".join(x for x in (info.get("dept"), f"인계자 {info['predecessor']}" if info.get("predecessor") else "",
                                 f"인수자 {info['successor']}" if info.get("successor") else "") if x)
    w.para(f"({info.get('date') or today}{', ' + who if who else ''} · {version})", "meta",
           align="RIGHT", before=6, after=8)
    w.box([("이 인수인계서는 전임자 업무 자료 ", "box"), (f"{len(files)}건", "th"), ("에서 만든 초안을 전임자가 검토·수정한 것입니다. ", "box"),
           (f"항목 {len(items)}개 중 {cited}개에 출처가 있고, ", "box"),
           (f"원문과 대조할 곳 {flagged}개" if flagged else "원문과 대조할 곳은 없습니다", "td_flag" if flagged else "box"),
           ("는 [검증 필요]·[충돌]·[불확실]로 표시했습니다." if flagged else ".", "box")])
    w.para("", "note", line=100, after=6)
    rows = [[label, info.get(k, "") or "-"] for k, label in info_rows] + [["버전", version]]
    half = (len(rows) + 1) // 2
    grid = [[*rows[i], *(rows[i + half] if i + half < len(rows) else ["", ""])] for i in range(half)]
    w.table(grid, [2, 4, 2, 4], header=False, shade=w.label_shade([(r, c) for r in range(half) for c in (0, 2)]))
    w.para("목  차", "band", before=14, after=4)
    for n, sec in enumerate(secs, 1):
        n_items = len(sec.get("items", []))
        w.para(f"{doc_style.chapter_no(n, w.style['chapter_num'])} {sec['title']}{'' if n_items == 0 else f'  ({n_items})'}", "toc",
               left=6, line=140, before=0, after=0)

    # ── 본문 ──
    for n, sec in enumerate(secs, 1):
        its = sec.get("items", [])
        as_contacts = sec["key"] == "contacts" and its and all((it.get("data") or {}).get("name") for it in its)
        as_table = as_contacts or (sec["key"] == "schedule" and its)
        w.chapter(n, sec["title"], page_break=n == 1, keep=not as_table)
        if as_contacts:
            rows = [["소속", "직", "성명", "전화", "이메일", "담당 업무"]]
            for it in its:
                d = it.get("data") or {}
                rows.append([d.get("org", ""), d.get("title", ""), d.get("name", ""), ", ".join(d.get("phones", [])),
                             ", ".join(d.get("emails", [])), (d.get("roles") or [""])[0][:60]])
            t = w.table(rows, [3.2, 1.8, 2.6, 3.4, 4.6, 4.4])
            for ri, it in enumerate(its, 1):
                if fl := item_flag_text(it, flag_labels):  # 이름 칸은 짧게 — 표시는 담당 업무 칸 끝에
                    w.cell(t, ri, 5, rows[ri][5], "td", [(" " + fl, "td_flag")])
            names = sorted({(c.get("rel_path") or "").rsplit("/", 1)[-1] for it in its for c in it.get("citations") or []} - {""})
            if names:
                w.line("note", [("출처: " + ", ".join(names[:6]) + (f" 외 {len(names) - 6}개" if len(names) > 6 else ""), "src")],
                       align="LEFT", before=3)
        elif as_table:
            rows = [["시기", "할 일", "출처"]] + [[(it.get("data") or {}).get("display", "") or "-", it["text"],
                                                _src(it).removeprefix("출처: ")] for it in its]
            t = w.table(rows, [3.2, 9, 3.8])
            for ri, it in enumerate(its, 1):
                w.cell(t, ri, 2, rows[ri][2], "td_src")
                if fl := item_flag_text(it, flag_labels):
                    w.cell(t, ri, 1, it["text"], "td", [(" " + fl, "td_flag")])
        else:
            for it in its:
                w.line("item", [*_item_parts(w, it["text"]), (" " + item_flag_text(it, flag_labels), "flag")],
                       align="LEFT" if PATHISH.search(it["text"]) else None)
                if src := _src(it):
                    w.line("note", [(src, "src")], align="LEFT")
        if sec.get("note"):
            w.para(f"{w.R['note']['mark'] or '※'} 검토 의견: {sec['note']}", "note", left=w.R["item"]["left"] or None, before=4)

    if blocking:
        w.chapter("※", "확인이 끝나지 않은 사항")
        for b in blocking:
            w.line("item", [(f"[{b['section_title']}] {b['text']}", "item"), (" " + _flags(b["flags"], flag_labels), "flag")],
                   before=min(w.R["item"]["before"], 3))

    # ── 맺음 · 서명 ──
    w.para("", "note", line=100, before=16)
    w.para("위와 같이 사무를 인계·인수합니다.", "closing", align="CENTER", after=4)
    w.para(info.get("date") or today, "closing", align="CENTER", after=10)
    t = w.table(sign, [2, 3, 3, 3])
    for r in range(1, len(sign)):  # 서명할 자리
        for c in range(len(sign[0])):
            t.cell(r, c).set_size(height=int(11 * MM))
    w.para("", "note", line=100, after=4)
    w.box([("※ 이 문서는 전임자 업무 자료로 만든 초안을 전임자가 검토·수정한 것입니다. ", "fine"),
           ("[검증 필요]·[충돌]·[불확실]", "td_flag"), (" 표시는 원문과 대조해 확인할 곳이고, 출처의 파일·위치에서 원문을 볼 수 있습니다.", "fine")])
    return w.to_bytes()


def _ref_src(refs: list[dict] | None) -> str:
    names = [f"{(r.get('rel_path') or '').rsplit('/', 1)[-1]} · {r.get('label', '')}".strip(" ·") for r in (refs or [])[:3]]
    names = [n for n in names if n]
    return "출처: " + "; ".join(names) if names else ""


def build_manual(name: str, info: dict, m: dict, version: str, style: dict | None = None) -> bytes:
    """후임자 업무매뉴얼: 표지 상자 · 요약 · Ⅰ 첫 주에 할 일 · Ⅱ 달마다 할 일(표) · Ⅲ 꼭 챙길 점. 인수인계서와 같은 서식.
    개조식으로 쓴다: □ 할 일 제목 → ○(또는 -) 내용 → ※(또는 *) 출처."""
    w = Writer(style)
    task, d = (info or {}).get("task") or name, dt.date.today()
    today = f"{d.year}. {d.month}. {d.day}."
    w.doc.page.set_header(text=f"후임자 업무매뉴얼 · {task}")
    w.doc.page.set_page_number(prefix="- ", suffix=" -")

    w.title_box("후임자 업무매뉴얼")
    w.para(f"({today} · {version})", "meta", align="RIGHT", before=6, after=8)
    rows = [["담당 업무", task], ["대상", m.get("who") or "-"], ["근거", m.get("basis") or "-"], ["작성", m.get("model_label") or "규칙"]]
    w.table(rows, [2, 10], header=False, shade=w.label_shade([(r, 0) for r in range(len(rows))]))
    if m.get("summary"):
        w.para("", "note", line=100, after=6)
        w.box([(m["summary"], "box")])

    def step(title: str, text: str, refs: list[dict] | None, *, bold_head: bool = True) -> None:
        if title:
            w.line("item", [(title, "item_b" if bold_head else "item")], keep=bool(text))
            if text:
                w.line("sub", [(text, "sub")], align="LEFT" if PATHISH.search(text) else None)
        else:
            w.line("item", [(text, "item")], align="LEFT" if PATHISH.search(text) else None)
        if src := _ref_src(refs):
            w.line("note", [(src, "src")], align="LEFT")

    w.chapter(1, "첫 주에 할 일", keep=bool(m.get("first_week")))
    for s in m.get("first_week", []):
        step(s.get("title") or "", s.get("text", ""), s.get("refs"))
    if not m.get("first_week"):
        w.para("첫 주 항목이 없습니다.", "note", left=2, before=4)

    table = [["시기", "할 일", "출처"]]
    for mo in m.get("monthly", []):
        for s in mo.get("tasks", []):
            text = f"{s['title']}: {s.get('text', '')}" if s.get("title") else s.get("text", "")
            table.append([f"{mo.get('month')}월", text, _ref_src(s.get("refs")).removeprefix("출처: ")])
    w.chapter(2, "달마다 할 일", keep=len(table) == 1)
    if len(table) > 1:
        t = w.table(table, [2, 10, 4])
        for ri in range(1, len(table)):
            w.cell(t, ri, 2, table[ri][2], "td_src")
    else:
        w.para("일정 항목이 없습니다.", "note", left=2, before=4)

    w.chapter(3, "꼭 챙길 점", keep=bool(m.get("faq")))
    for f in m.get("faq", []):
        step(f.get("q", ""), f.get("a", ""), f.get("refs"))
    if not m.get("faq"):
        w.para("꼭 챙길 점이 없습니다.", "note", left=2, before=4)

    w.para("", "note", line=100, after=6)
    w.box([("※ 이 매뉴얼은 인수인계서 항목을 근거로 만들었습니다. 출처의 파일·위치에서 원문을 볼 수 있으니 중요한 내용은 원문과 함께 확인하세요.", "fine")])
    return w.to_bytes()


# ── 서식 견본(화면 [한글 서식]의 '견본 받기') — 프로젝트에 인수인계서가 아직 없을 때 쓰는 모의 내용 ──
SAMPLE_INFO = {"org": "가온시", "dept": "디지털혁신과", "task": "공무원 디지털 역량 교육 운영", "predecessor": "김가온 주무관",
               "successor": "이누리 주무관", "date": ""}
_CITE = [{"rel_path": "01_계획/교육_추진계획.hwpx", "label": "2쪽 □ 추진 개요"}]
SAMPLE_CONTENT = {"sections": [
    {"key": "overview", "title": "담당 사무", "items": [
        {"text": "업무명: 공무원 디지털 역량 교육 운영 — 상·하반기 2회, 회차마다 120명", "citations": _CITE, "flags": []},
        {"text": "교육 과정은 위탁운영사와 함께 운영하고, 결과 보고는 과정이 끝난 뒤 2주 안에 합니다.", "citations": _CITE, "flags": []}]},
    {"key": "issues", "title": "주요 현안 사항", "items": [
        {"text": "현재 상태: 학습관리시스템 계정 연동 오류 — 정보통신과 회신 대기", "citations": _CITE, "flags": ["uncertain"]}]},
    {"key": "schedule", "title": "시기별 할 일(연간 일정)", "items": [
        {"text": "연간 교육 추진계획 수립·결재", "data": {"display": "1월 31일까지"}, "citations": _CITE, "flags": []},
        {"text": "하반기 교육생 모집 공고", "data": {"display": "7월 중"}, "citations": _CITE, "flags": []}]},
    {"key": "contacts", "title": "업무 관련 관계자 명단(연락망)", "items": [
        {"text": "", "data": {"org": "디지털혁신과", "title": "팀장", "name": "박하늘", "phones": ["010-0123-4567"],
                              "emails": ["sky@gaon.example.kr"], "roles": ["팀 업무 총괄"]}, "citations": _CITE, "flags": []}]},
]}
SAMPLE_MANUAL = {"who": "처음 맡는 후임자", "basis": "인수인계서 v1", "model_label": "규칙", "summary": "첫 주에는 계정과 문서철을 확인하고, 달마다 할 일을 달력에 넣습니다.",
                 "first_week": [{"title": "업무 시스템 계정 받기", "text": "학습관리시스템 관리자 권한을 정보통신과에 신청합니다.", "refs": _CITE}],
                 "monthly": [{"month": 1, "tasks": [{"title": "추진계획 수립", "text": "1월 31일까지 결재", "refs": _CITE}]}],
                 "faq": [{"q": "교육생 명단은 어디로 주고받나요?", "a": "개인정보이므로 내부망 공유폴더로만 주고받습니다.", "refs": _CITE}]}
