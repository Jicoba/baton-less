"""인수인계서 한글(HWPX) 서식 — 공문서 보고서 관례(kordoc 서식 실측 참고)를 python-hwpx 로 만든다.

첫 쪽: 제목 상자 · 담당·날짜 줄 · 요약 상자 · 인계 정보 표 · 목차.
본문: 장 띠(Ⅰ. Ⅱ.) · □ 항목 · ※ 출처(작은 회색) · 확인 필요 표시(빨강) · 연락망·일정 표(머리행 음영).
끝: 맺음말 · 서명란 · 머리말(문서 이름) · 쪽 번호(- 1 -).
글꼴은 한글 기본 글꼴(본문 함초롬바탕 · 제목·표 함초롬돋움)이라 한컴오피스·한컴 뷰어가 있는 PC 면 따로 설치할 것이 없다.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence

from .draft import item_flag_text

ROMAN = "Ⅰ Ⅱ Ⅲ Ⅳ Ⅴ Ⅵ Ⅶ Ⅷ Ⅸ Ⅹ Ⅺ Ⅻ ⅩⅢ ⅩⅣ ⅩⅤ ⅩⅥ".split()
NAVY, BAND, HEAD, BOX = "#1F3864", "#DCE6F2", "#E7ECF4", "#F2F2F2"
GRAY, RED, LINE = "#666666", "#C00000", "#7F7F7F"
BODY, GOTHIC = "함초롬바탕", "함초롬돋움"
MM = 283.465  # HWPUNIT
PATHISH = re.compile(r"[/_]\S{14,}")  # 파일 경로처럼 끊을 곳 없는 긴 낱말 — 양쪽 맞춤이면 앞 줄이 크게 벌어짐


def _roman(n: int) -> str:
    return ROMAN[n - 1] if n <= len(ROMAN) else str(n)


class Writer:
    """python-hwpx 문서에 서식 이름(title·body·src …)으로 문단·표를 붙인다."""

    def __init__(self):
        from hwpx import HwpxDocument

        self.doc = HwpxDocument.new()
        s = self.doc.styles
        r = s.ensure_run
        self.run = {
            "title": r(bold=True, size=20, font=GOTHIC),
            "sub": r(size=11, font=GOTHIC, color=GRAY),
            "box": r(size=11, font=BODY),
            "band_no": r(bold=True, size=14, font=GOTHIC, color="#FFFFFF"),
            "band": r(bold=True, size=14, font=GOTHIC, color=NAVY),
            "toc": r(size=11, font=GOTHIC),
            "item": r(size=12, font=BODY),
            "src": r(size=9, font=GOTHIC, color=GRAY),
            "flag": r(bold=True, size=10, font=GOTHIC, color=RED),
            "note": r(size=10, font=BODY),
            "th": r(bold=True, size=10, font=GOTHIC),
            "td": r(size=10, font=GOTHIC),
            "td_src": r(size=8, font=GOTHIC, color=GRAY),
            "closing": r(size=13, font=BODY),
        }
        self.border = s.ensure_border_fill(border_color=LINE, border_width="0.12 mm")
        self.none = s.ensure_border_fill(border_color="#FFFFFF", border_width="0.1 mm", active_borders=[])
        self.doc.page.set_margins(left=int(20 * MM), right=int(20 * MM), top=int(15 * MM), bottom=int(15 * MM),
                                  header=int(10 * MM), footer=int(10 * MM))

    # ── 문단 ──
    def para(self, text: str = "", run: str = "item", *, align: str | None = None, line: int = 160,
             left: float | None = None, hanging: float | None = None, before: float | None = None,
             after: float | None = None, page_break: bool = False, keep: bool = False):
        p = self.doc.add_paragraph(text, char_pr_id_ref=self.run[run])
        self.doc.styles.apply_paragraph_format(
            paragraphs=[p], alignment=align, line_spacing_percent=line, indent_left_mm=left,
            first_line_indent_mm=-hanging if hanging else None, spacing_before_pt=before, spacing_after_pt=after,
            page_break_before=page_break or None, keep_with_next=keep or None)
        return p

    def runs(self, p, parts: Sequence[tuple[str, str]]) -> None:
        for text, run in parts:
            if text:
                p.add_run(text, char_pr_id_ref=self.run[run])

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
                if head:
                    t.set_cell_shading(ri, ci, HEAD)
        for (ri, ci), color in (shade or {}).items():
            t.set_cell_shading(ri, ci, color)
        # 기본 문단은 양쪽 맞춤이라 좁은 칸에서 글자가 벌어진다 — 칸은 왼쪽, 머리행은 가운데
        for paras, align in ((left, "LEFT"), (center, "CENTER")):
            if paras:
                self.doc.styles.apply_paragraph_format(paragraphs=paras, alignment=align, line_spacing_percent=130)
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

    def to_bytes(self) -> bytes:
        return self.doc.to_bytes()


def _src(it: dict) -> str:
    cites = it.get("citations") or []
    names = [f"{(c.get('rel_path') or '').rsplit('/', 1)[-1]} · {c.get('label', '')}".strip(" ·") for c in cites[:3]]
    if names:
        return "※ 출처: " + "; ".join(names) + (f" 외 {len(cites) - 3}건" if len(cites) > 3 else "")
    return "※ 출처 없음(직접 작성)" if it.get("origin") == "user" else ""


def _flags(flags: list[str], labels: dict[str, str]) -> str:
    return " ".join(f"[{labels[f]}]" for f in flags if f in labels)


def build(title: str, info: dict, content: dict, version: str, *, flag_labels: dict[str, str],
          info_rows: list[tuple[str, str]], blocking: list[dict], sign: list[list[str]]) -> bytes:
    w = Writer()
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
    t = w.table([[title]], [1], header=False, run="title", shade={(0, 0): BAND})
    w.doc.styles.apply_paragraph_format(paragraphs=[t.cell(0, 0).paragraphs[0]], alignment="CENTER", line_spacing_percent=180)
    who = " · ".join(x for x in (info.get("dept"), f"인계자 {info['predecessor']}" if info.get("predecessor") else "",
                                 f"인수자 {info['successor']}" if info.get("successor") else "") if x)
    w.para(f"({info.get('date') or today}{', ' + who if who else ''} · {version})", "sub",
           align="RIGHT", before=6, after=8)
    w.box([("이 인수인계서는 전임자 업무 자료 ", "box"), (f"{len(files)}건", "th"), ("에서 만든 초안을 전임자가 검토·수정한 것입니다. ", "box"),
           (f"항목 {len(items)}개 중 {cited}개에 출처가 있고, ", "box"),
           (f"원문과 대조할 곳 {flagged}개" if flagged else "원문과 대조할 곳은 없습니다", "flag" if flagged else "box"),
           ("는 [검증 필요]·[충돌]·[불확실]로 표시했습니다." if flagged else ".", "box")])
    w.para("", "note", line=100, after=6)
    rows = [[label, info.get(k, "") or "-"] for k, label in info_rows] + [["판", version]]
    half = (len(rows) + 1) // 2
    grid = [[*rows[i], *(rows[i + half] if i + half < len(rows) else ["", ""])] for i in range(half)]
    w.table(grid, [2, 4, 2, 4], header=False, shade={(r, c): HEAD for r in range(half) for c in (0, 2)})
    w.para("목  차", "band", before=14, after=4)
    for n, sec in enumerate(secs, 1):
        n_items = len(sec.get("items", []))
        w.para(f"{_roman(n)}. {sec['title']}{'' if n_items == 0 else f'  ({n_items})'}", "toc", left=6, line=140,
               before=0, after=0)

    # ── 본문 ──
    for n, sec in enumerate(secs, 1):
        w.band(f"{_roman(n)}", sec["title"], page_break=n == 1)
        its = sec.get("items", [])
        if sec["key"] == "contacts" and its and all((it.get("data") or {}).get("name") for it in its):
            rows = [["소속", "직", "성명", "전화", "이메일", "담당 업무"]]
            for it in its:
                d = it.get("data") or {}
                rows.append([d.get("org", ""), d.get("title", ""), d.get("name", ""), ", ".join(d.get("phones", [])),
                             ", ".join(d.get("emails", [])), (d.get("roles") or [""])[0][:60]])
            t = w.table(rows, [3.2, 1.8, 2.6, 3.4, 4.6, 4.4])
            for ri, it in enumerate(its, 1):
                if fl := item_flag_text(it, flag_labels):  # 이름 칸은 짧게 — 표시는 담당 업무 칸 끝에
                    w.cell(t, ri, 5, rows[ri][5], "td", [(" " + fl, "flag")])
            names = sorted({(c.get("rel_path") or "").rsplit("/", 1)[-1] for it in its for c in it.get("citations") or []} - {""})
            if names:
                w.para("※ 출처: " + ", ".join(names[:6]) + (f" 외 {len(names) - 6}개" if len(names) > 6 else ""),
                       "src", before=3, line=130, align="LEFT")
        elif sec["key"] == "schedule" and its:
            rows = [["시기", "할 일", "출처"]] + [[(it.get("data") or {}).get("display", "") or "-", it["text"],
                                                _src(it).removeprefix("※ 출처: ")] for it in its]
            t = w.table(rows, [3.2, 9, 3.8])
            for ri, it in enumerate(its, 1):
                w.cell(t, ri, 2, rows[ri][2], "td_src")
                if fl := item_flag_text(it, flag_labels):
                    w.cell(t, ri, 1, it["text"], "td", [(" " + fl, "flag")])
        else:
            for it in its:
                p = w.para("", "item", left=2, hanging=4.5, before=4, line=160,
                           align="LEFT" if PATHISH.search(it["text"]) else None)
                w.runs(p, [("□ " + it["text"], "item"), (" " + item_flag_text(it, flag_labels), "flag")])
                if src := _src(it):
                    w.para(src, "src", left=6.5, line=130, align="LEFT")
        if sec.get("note"):
            w.para(f"※ 검토 의견: {sec['note']}", "note", left=2, before=4)

    if blocking:
        w.band("※", "확인이 끝나지 않은 사항")
        for b in blocking:
            p = w.para("", "item", left=2, hanging=4.5, before=3)
            w.runs(p, [(f"□ [{b['section_title']}] {b['text']}", "item"), (" " + _flags(b["flags"], flag_labels), "flag")])

    # ── 맺음 · 서명 ──
    w.para("", "note", line=100, before=16)
    w.para("위와 같이 사무를 인계·인수합니다.", "closing", align="CENTER", after=4)
    w.para(info.get("date") or today, "closing", align="CENTER", after=10)
    t = w.table(sign, [2, 3, 3, 3])
    for r in range(1, len(sign)):  # 서명할 자리
        for c in range(len(sign[0])):
            t.cell(r, c).set_size(height=int(11 * MM))
    w.para("", "note", line=100, after=4)
    w.box([("※ 이 문서는 전임자 업무 자료로 만든 초안을 전임자가 검토·수정한 것입니다. ", "src"),
           ("[검증 필요]·[충돌]·[불확실]", "flag"), (" 표시는 원문과 대조해 확인할 곳이고, 출처의 파일·위치에서 원문을 볼 수 있습니다.", "src")])
    return w.to_bytes()
