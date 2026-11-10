"""인수인계서·업무매뉴얼 한글(HWPX) — 공문서 보고서 관례를 python-hwpx 로 만든다.

글꼴·크기·앞 기호·들여쓰기·여백·꾸밈은 서식(doc_style.py — 기본 서식 · 개조식 보고서 · 기관 보고서 · 사용자가 올린 양식)에서 온다.
첫 쪽: 제목(위아래 선 · 바탕 상자) · 담당·날짜 줄 · 요약 상자 · 인계 정보 표 · 목차.
본문: 장 제목(번호 상자 + 밑줄 · 장 띠 · 글) · □ 항목 · ※ 출처 · 확인 필요 표시(빨강) · 연락망·일정 표(머리행 음영, 양옆 선 없음).
끝: 맺음말 · 서명란 · 출처 자료 목록 · 머리말(문서 이름) · 쪽 번호(- 1 -).

출처: 문서에 처음 나온 차례로 파일마다 번호(① ②)를 매기고, 항목 아래에는 '① 파일 · 위치'를 파일별로 띄어 적는다.
위치는 줄여 쓴다('문단 4 ~ 문단 6' → '문단 4~6'). 파일 전체 경로·폴더는 끝의 [출처 자료] 목록에 한 번만 적는다.
기본 서식의 글꼴은 한글 기본 글꼴(본문 함초롬바탕 · 제목·표 함초롬돋움)이라 한컴오피스·한컴 뷰어가 있는 PC 면 따로 설치할 것이 없다.
"""
from __future__ import annotations

import copy
import datetime as dt
import re
from collections import Counter
from collections.abc import Sequence

from . import doc_style
from .draft import item_flag_text

NAVY, BAND, BOX = doc_style.NAVY, doc_style.BAND, "#F2F2F2"
GRAY, RED, LINE = doc_style.GRAY, "#C00000", "#7F7F7F"
INK, SOFT = "#404040", "#8C8C8C"  # 출처의 파일 이름 · 위치(번호보다 옅게)
MM = doc_style.MM
PATHISH = re.compile(r"[/_]\S{14,}")  # 파일 경로처럼 끊을 곳 없는 긴 낱말 — 양쪽 맞춤이면 앞 줄이 크게 벌어짐
PAPER_W = 210  # A4 폭(mm)
THIN, THICK, DOUBLE = ("SOLID", "0.12 mm"), ("SOLID", "0.5 mm"), ("DOUBLE_SLIM", "0.7 mm")
SIDES = ("left", "right", "top", "bottom")


def _roman(n: int) -> str:
    return doc_style.chapter_no(n, "roman").rstrip(".")


def text_mm(text: str, pt: float) -> float:
    """글의 대략 폭(mm): 한글·한자 1em, 영문·숫자 0.55em, 띄어쓰기 0.3em."""
    em = pt * 25.4 / 72
    return sum(em * (0.3 if c == " " else 0.55 if ord(c) < 0x2E80 else 1.0) for c in text)


# ───────────────────────── 출처 ─────────────────────────

def glyph(n: int) -> str:
    """출처 번호: ①~⑳ · ㉑~㉟ · ㊱~㊿, 그 뒤는 [51]."""
    if 1 <= n <= 20:
        return chr(0x2460 + n - 1)
    if 21 <= n <= 35:
        return chr(0x3251 + n - 21)
    if 36 <= n <= 50:
        return chr(0x32B1 + n - 36)
    return f"[{n}]"


_RANGE_CELL = re.compile(r"^(.+?)!([A-Z]{1,3}\d+)(?::[A-Z]{1,3}\d+)?$")
_RANGE_END = re.compile(r"^(.+?)!(?:[A-Z]{1,3}\d+:)?([A-Z]{1,3}\d+)$")
_NUM_UNIT = re.compile(r"^(\d+)(\D*)$")


def short_loc(label: str) -> str:
    """출처 위치를 줄여 쓴다. 같은 말을 되풀이하지 않을 뿐 위치는 그대로 남긴다.
    '문단 4 ~ 문단 6' → '문단 4~6' · '1행 ~ 9행' → '1~9행' · '표 1 2행 ~ 표 1 5행' → '표 1 2~5행' ·
    '예산!A1 ~ 예산!A7:D7' → '예산!A1:D7' · '문단 10 ~ 표 1 6행' → '문단 10~표 1 6행'."""
    label = re.sub(r"\s+", " ", (label or "").strip())
    if " ~ " not in label:
        return label
    a, b = (x.strip() for x in label.split(" ~ ", 1))
    if (ma := _RANGE_CELL.match(a)) and (mb := _RANGE_END.match(b)) and ma.group(1) == mb.group(1):
        return f"{ma.group(1)}!{ma.group(2)}:{mb.group(2)}"
    pa, pb = a.split(" "), b.split(" ")
    i = 0
    while i < min(len(pa), len(pb)) - 1 and pa[i] == pb[i]:
        i += 1
    head, ra, rb = " ".join(pa[:i]), " ".join(pa[i:]), " ".join(pb[i:])
    if (na := _NUM_UNIT.match(ra)) and (nb := _NUM_UNIT.match(rb)) and na.group(2) == nb.group(2):
        tail = f"{na.group(1)}~{nb.group(1)}{na.group(2)}"
        return f"{head} {tail}".strip()
    return f"{head} {ra}~{rb}".strip() if head else f"{a}~{b}"


def short_name(path: str, limit: int = 26) -> str:
    """파일 이름(폴더 없이). 길면 가운데를 줄이고 확장자는 남긴다."""
    name = (path or "").rsplit("/", 1)[-1]
    if len(name) <= limit:
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot or len(ext) > 5:
        return name[: limit - 1] + "…"
    keep = limit - len(ext) - 2
    return stem[:keep] + "…." + ext


def _key(c: dict) -> tuple[str, str]:
    """(출처 묶음 열쇠, 위치). 원문 파일은 경로로, 전임자 답변은 한 묶음으로."""
    if c.get("rel_path"):
        return c["rel_path"], short_loc(c.get("label", ""))
    if c.get("kind") == "interview":
        return "@전임자 답변", (c.get("label") or "").removeprefix("전임자 답변").strip()
    return "@" + (c.get("label") or "출처"), ""


class Sources:
    """문서 안의 출처 파일 번호(처음 나온 차례). mode: detail 파일과 위치 · file 파일만 · end 번호만."""

    def __init__(self, mode: str = "detail"):
        self.mode = mode if mode in doc_style.CITE_MODES else "detail"
        self.no: dict[str, int] = {}
        self.uses: Counter = Counter()
        self.locs: dict[str, list[str]] = {}

    def see(self, cites: Sequence[dict] | None) -> None:
        for c in cites or []:
            key, loc = _key(c)
            if key not in self.no:
                self.no[key] = len(self.no) + 1
                self.locs[key] = []
            if loc and loc not in self.locs[key]:
                self.locs[key].append(loc)

    def groups(self, cites: Sequence[dict] | None) -> list[tuple[int, str, list[str]]]:
        """[(번호, 열쇠, 위치들)] — 한 항목 안에서 같은 파일은 한 번만."""
        self.see(cites)
        out: dict[str, list[str]] = {}
        for c in cites or []:
            key, loc = _key(c)
            locs = out.setdefault(key, [])
            if loc and loc not in locs:
                locs.append(loc)
        for key in out:
            self.uses[key] += 1
        return sorted(((self.no[k], k, v) for k, v in out.items()), key=lambda g: g[0])

    @staticmethod
    def name(key: str, limit: int = 34) -> str:
        return key[1:] if key.startswith("@") else short_name(key, limit)

    def one(self, group: tuple[int, str, list[str]], *, names: bool = True) -> list[tuple[str, str]]:
        """출처 하나: '① 파일 · 문단 4~6'(detail) · '① 파일'(file) · '①'(end)."""
        no, key, locs = group
        out = [(glyph(no), "src_no")]
        if self.mode != "end" and names:
            out.append((" " + self.name(key), "src_file"))
        if self.mode == "detail" and locs:
            out.append(((" · " if names else " ") + ", ".join(locs[:3]) + (" 등" if len(locs) > 3 else ""), "src_loc"))
        return out

    def parts(self, cites: Sequence[dict] | None, *, most: int = 4, names: bool = True) -> list[tuple[str, str]]:
        """한 줄에 이어 쓴 출처: '① 파일 · 문단 4~6   ② 파일 · 표 1'. 넷을 넘으면 '외 N건'."""
        gs = self.groups(cites)
        out: list[tuple[str, str]] = []
        for i, g in enumerate(gs[:most]):
            if i:
                out.append(("   ", "src_file"))
            out += self.one(g, names=names)
        if len(gs) > most:
            out.append((f"   외 {len(gs) - most}건", "src_loc"))
        return out


# ───────────────────────── 문서 쓰기 ─────────────────────────

class Writer:
    """python-hwpx 문서에 서식 이름(title·item·src …)으로 문단·표를 붙인다. 글꼴·크기는 서식의 역할(role)에서."""

    def __init__(self, style: dict | None = None):
        from hwpx import HwpxDocument

        self.style = st = doc_style.normalize(style)
        self.R = R = st["roles"]
        self.doc = HwpxDocument.new()
        self.header = self.doc.parts.headers[0]
        s = self.doc.styles

        def run(base: dict, **over) -> str:
            x = {**base, **over}
            return s.ensure_run(bold=True if x["bold"] else None, size=x["size"], font=x["font"],
                                color=x["color"] if x["color"] != "#000000" else None,
                                ratio=x["ratio"] if x["ratio"] != 100 else None, letter_spacing=x["spacing"] or None)

        T, C, I, S, N, TB, TH = (R[k] for k in doc_style.ROLES)
        plain = {"bold": False, "ratio": 100, "spacing": 0}
        accent = st["accent"]
        box_size = min(I["size"], TB["size"] + 2)
        self.run = {
            "title": run(T),
            "meta": run(TB, size=TB["size"] + (1 if TB["size"] < 11 else 0), color=GRAY, **plain),
            "box": run(TB, size=box_size, color="#000000", **plain),
            "box_b": run(TB, size=box_size, color="#000000", **{**plain, "bold": True}),
            "band_no": run(C, color="#FFFFFF"),
            "chapter_no": run(C, color="#FFFFFF", bold=True),
            "band": run(C),
            "toc": run(TB, size=TB["size"] + 1, **plain),
            "toc_n": run(TB, size=TB["size"], color=SOFT, **plain),
            "item": run(I),
            "item_b": run(I, bold=True),
            "sub": run(S),
            "sub_b": run(S, bold=True),
            "src": run(N),
            "src_no": run(N, bold=True, color=accent, ratio=100, spacing=0),
            "src_file": run(N, color=INK if N["color"] in ("#000000", GRAY, "#555555") else N["color"], **plain),
            "src_loc": run(N, color=SOFT, **plain),
            "flag": run(N, size=N["size"] + 1, bold=True, color=RED, ratio=100, spacing=0),
            "note": run(I, size=TB["size"], **plain),
            "th": run(TH),
            "td": run(TB),
            "td_flag": run(TB, bold=True, color=RED, ratio=100, spacing=0),
            "td_src": run(TB, size=max(TB["size"] - 1.5, 7), color=N["color"], **plain),
            "td_no": run(TB, size=max(TB["size"] - 1.5, 7), bold=True, color=accent, ratio=100, spacing=0),
            "td_loc": run(TB, size=max(TB["size"] - 1.5, 7), color=SOFT, **plain),
            "td_sm": run(TB, size=max(TB["size"] - 1, 7), **plain),
            "fine": run(TB, size=max(TB["size"] - 1, 7), color=GRAY, **plain),  # 끝 안내 상자
            "closing": run(I, size=I["size"] + 1, color="#000000", **plain),
            "tiny": s.ensure_run(size=1),
        }
        self.head_fill = TH["fill"]
        self.after_table = False  # 표 바로 뒤 문단은 '문단 위 간격'이 먹지 않는다 — 앞에 작은 빈 문단을 둔다
        self._fills: dict[tuple, str] = {}
        self.none = self.fill()
        pg = st["page"]
        self.text_w = PAPER_W - pg["left"] - pg["right"]
        self.doc.page.set_margins(left=int(pg["left"] * MM), right=int(pg["right"] * MM), top=int(pg["top"] * MM),
                                  bottom=int(pg["bottom"] * MM), header=int(pg["header"] * MM), footer=int(pg["footer"] * MM))

    # ── 테두리·바탕 ──
    def fill(self, *, color: str | None = None, **sides: tuple[str, str, str] | None) -> str:
        """쪽마다 다른 선(종류 · 굵기 · 색)과 바탕색을 가진 borderFill. sides 에 없는 쪽은 선 없음."""
        key = (color, *(sides.get(k) for k in SIDES))
        if key in self._fills:
            return self._fills[key]
        base = self.doc.styles.ensure_border_fill(border_color=LINE, border_width="0.12 mm", fill_color=color, active_borders=[])
        parent = self.header._border_fills_element(create=True)
        src = next(e for e in parent if e.get("id") == base)
        ns = src.tag.split("}")[0] + "}"
        el = copy.deepcopy(src)
        el.set("id", self.header._allocate_border_fill_id(parent))
        for side in SIDES:
            child = el.find(f"{ns}{side}Border")
            spec = sides.get(side)
            if child is None:
                continue
            if spec:
                child.set("type", spec[0])
                child.set("width", spec[1])
                child.set("color", spec[2])
            else:
                child.set("type", "NONE")
        parent.append(el)
        parent.set("itemCnt", str(sum(1 for e in parent if e.tag.endswith("borderFill"))))
        self.header.mark_dirty()
        self._fills[key] = el.get("id")
        return self._fills[key]

    # ── 문단 ──
    def _spacer(self) -> None:
        """표 바로 뒤의 아주 작은 빈 문단 — 다음 문단의 '문단 위 간격'이 먹게 한다."""
        p = self.doc.add_paragraph("", char_pr_id_ref=self.run["tiny"])
        self.doc.styles.apply_paragraph_format(paragraphs=[p], alignment="LEFT", line_spacing_percent=100, indent_left_mm=0,
                                               first_line_indent_mm=0, spacing_before_pt=0, spacing_after_pt=0,
                                               page_break_before=False, keep_with_next=False)

    def para(self, text: str = "", run: str = "item", *, align: str | None = None, line: int = 160,
             left: float | None = None, indent: float | None = None, before: float | None = None,
             after: float | None = None, page_break: bool = False, keep: bool = False):
        """indent: 첫 줄 들여쓰기(mm, 음수면 내어쓰기 — 둘째 줄부터 그만큼 안으로).
        값은 모두 적는다: 새 문단은 앞 문단의 모양(정렬 · 여백 · 쪽 나눔)을 이어받아, 비워 두면 장 제목의 쪽 나눔이나
        출처 줄의 왼쪽 정렬이 뒤 문단마다 붙는다(표 다음 문단만 기본 모양으로 돌아간다)."""
        if self.after_table and (before or 0) > 0 and not page_break:
            self._spacer()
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

    def cite(self, src: Sources, cites: Sequence[dict] | None, *, empty: str = "", most: int = 4) -> None:
        """항목 아래 출처: '※ ① 파일 · 위치   ② 파일 · 위치'. 한 줄에 다 들어가지 않으면 파일마다 한 줄씩,
        둘째 줄부터는 기호 없이 번호를 첫 줄 번호에 맞춘다 — 여러 출처가 한 줄 끝에서 끊겨 섞이지 않게."""
        gs = src.groups(cites)
        if not gs:
            if empty:
                self.line("note", [(empty, "src_loc")], align="LEFT")
            return
        x = self.R["note"]
        head = " " * x["lead"] + (f"{x['mark']} " if x["mark"] else "")
        joined = []
        for i, g in enumerate(gs[:most]):
            joined += ([("   ", "src_file")] if i else []) + src.one(g)
        if len(gs) > most:
            joined.append((f"   외 {len(gs) - most}건", "src_loc"))
        room = self.text_w - x["left"] - 2
        if len(gs) == 1 or text_mm(head + "".join(t for t, _ in joined), x["size"]) <= room:
            self.line("note", joined, align="LEFT")
            return
        shift = text_mm(head, x["size"])
        for i, g in enumerate(gs[:most]):
            parts = src.one(g)
            if i == len(gs[:most]) - 1 and len(gs) > most:
                parts.append((f"   외 {len(gs) - most}건", "src_loc"))
            if i == 0:
                self.line("note", parts, align="LEFT")
            else:
                p = self.para("", "src", align="LEFT", line=x["line"], left=x["left"] + max(shift, 0), indent=0, before=0.5)
                self.runs(p, parts)

    def chapter(self, n: int | str, title: str, *, page_break: bool = False, keep: bool = True) -> None:
        """장 제목. 서식의 chapter_style — box 번호 상자 + 밑줄 · band 장 띠 · plain 장 제목 문단(1. · Ⅰ. · 가.).
        표가 바로 이어지면 keep=False — 표 앞 문단에 '다음과 붙이기'를 걸면 한글이 표를 다음 쪽으로 밀어 빈 쪽이 생긴다."""
        no = n if isinstance(n, str) else doc_style.chapter_no(n, self.style["chapter_num"])
        kind = self.style["chapter_style"]
        if kind == "band":
            self.band(no if isinstance(n, str) else _roman(n), title, page_break)
            return
        x = self.R["chapter"]
        if kind == "box":
            self.chapter_box(no if isinstance(n, str) else no.rstrip("."), title, page_break, max(x["before"], 12))
            return
        if self.after_table:
            self._spacer()
        self.para(" " * x["lead"] + f"{no} {title}", "band", align=x["align"] or None, line=x["line"], left=x["left"] or None,
                  indent=x["indent"], before=max(x["before"], 12), after=max(x["after"], 5), page_break=page_break, keep=keep)

    def chapter_box(self, no: str, title: str, page_break: bool, before: float) -> None:
        """[Ⅰ](색 상자, 흰 글자) [ ] [제목(밑줄)] [빈 칸] — 공공기관 보고서의 장 제목.
        한 줄짜리라 글자처럼 취급한다: 그래야 품은 문단의 '문단 위 간격'과 '다음 문단과 함께'가 먹어
        장 제목이 쪽 끝에 홀로 남지 않는다(떠 있는 표는 다음 문단과 묶이지 않는다)."""
        x = self.R["chapter"]
        if self.after_table and not page_break:
            self._spacer()
        no_w = max(9.5, text_mm(no, x["size"]) + 4)
        title_w = min(max(text_mm(title, x["size"]) + 8, 72), self.text_w - no_w - 2)
        widths = [no_w, 1.8, title_w, max(self.text_w - no_w - 1.8 - title_w, 0.5)]
        line = self.style["chapter_line"]
        t = self._table(1, 4, widths, inline=True)
        for ci, bf in enumerate((self.fill(color=self.style["chapter_fill"]), self.none,
                                 self.fill(bottom=("SOLID", "0.4 mm", line)) if line else self.none, self.none)):
            t.set_cell_border_fill(0, ci, bf)
        self.cell(t, 0, 0, no, "chapter_no")
        self.cell(t, 0, 2, title, "band")
        self.cell(t, 0, 1, "", "tiny")
        self.cell(t, 0, 3, "", "tiny")
        self._fmt([t.cell(0, 0).paragraphs[0]], "CENTER", 120)
        self._fmt([t.cell(0, 2).paragraphs[0]], "LEFT", 120)
        self._pad(t, 1.5, 1.0)
        self._anchor(t, before=before, page_break=page_break, keep=True)
        self.after_table = False

    def _anchor(self, t, *, before: float = 0, after: float = 0, page_break: bool = False, keep: bool = False) -> None:
        """글자처럼 취급한 표를 품은 문단의 모양(위아래 간격 · 쪽 나눔 · 다음 문단과 함께)."""
        anchor = getattr(t, "paragraph", None)
        if anchor is not None:
            self.doc.styles.apply_paragraph_format(
                paragraphs=[anchor], alignment="LEFT", line_spacing_percent=100, indent_left_mm=0, first_line_indent_mm=0,
                spacing_before_pt=before, spacing_after_pt=after, page_break_before=page_break, keep_with_next=keep)

    # ── 표 ──
    def _table(self, rows: int, cols: int, widths: Sequence[float], *, width: float | None = None, inline: bool = False):
        t = self.doc.add_table(rows, cols, border_fill_id_ref=self.none)
        # 글자처럼 취급하면 긴 표가 쪽을 넘어 나뉘지 못하고 쪽 번호를 덮는다 — 한 줄짜리 꾸밈 표(장 제목 · 제목 선)만 글자처럼
        t.set_treat_as_char(inline)
        sz = next((c for c in t.element if c.tag.endswith("}sz")), None)
        if sz is not None:
            sz.set("width", str(int((width or self.text_w) * MM)))
        t.set_column_widths(list(widths))
        return t

    @staticmethod
    def _pad(t, lr: float, tb: float, *, out_top: float = 0, out_bottom: float = 0) -> None:
        """표 안 여백(칸 글과 선 사이) · 바깥 여백(mm)."""
        for c in t.element:
            if c.tag.endswith("}inMargin"):
                c.set("left", str(int(lr * MM)))
                c.set("right", str(int(lr * MM)))
                c.set("top", str(int(tb * MM)))
                c.set("bottom", str(int(tb * MM)))
            elif c.tag.endswith("}outMargin") and (out_top or out_bottom):
                c.set("top", str(int(out_top * MM)))
                c.set("bottom", str(int(out_bottom * MM)))

    def _fmt(self, paras: list, align: str, line: int) -> None:
        if paras:
            self.doc.styles.apply_paragraph_format(paragraphs=paras, alignment=align, line_spacing_percent=line, indent_left_mm=0,
                                                   first_line_indent_mm=0, spacing_before_pt=0, spacing_after_pt=0,
                                                   page_break_before=False, keep_with_next=False)

    def _cell_fill(self, ri: int, ci: int, nrows: int, ncols: int, header: bool, color: str | None) -> str:
        """칸 테두리. 양옆 선 없는 표(table_open): 위아래 굵은 선 · 머리행 아래 두 줄 · 안쪽 가는 선."""
        if not self.style["table_open"]:
            return self.fill(color=color, **dict.fromkeys(SIDES, (*THIN, LINE)))
        ink = "#000000"
        top = THICK if ri == 0 else DOUBLE if header and ri == 1 else THIN
        bottom = THICK if ri == nrows - 1 else DOUBLE if header and ri == 0 else THIN
        return self.fill(color=color, left=None if ci == 0 else (*THIN, ink), right=None if ci == ncols - 1 else (*THIN, ink),
                         top=(*top, ink), bottom=(*bottom, ink))

    def table(self, rows: list[list[str]], widths: Sequence[float], *, header: bool = True, run: str = "td",
              shade: dict[tuple[int, int], str] | None = None, border: bool = True, center: Sequence[int] = ()):
        nrows, ncols = len(rows), len(rows[0])
        t = self._table(nrows, ncols, widths)
        left, mid = [], []
        for ri, row in enumerate(rows):
            for ci, text in enumerate(row):
                head = header and ri == 0
                self.cell(t, ri, ci, text, "th" if head else run)
                (mid if head or ci in center else left).append(t.cell(ri, ci).paragraphs[0])
                color = (shade or {}).get((ri, ci)) or (self.head_fill if head and self.head_fill else None)
                t.set_cell_border_fill(ri, ci, self._cell_fill(ri, ci, nrows, ncols, header, color) if border else self.fill(color=color))
        # 기본 문단은 양쪽 맞춤이라 좁은 칸에서 글자가 벌어진다 — 칸은 왼쪽, 머리행은 가운데
        line = self.R["table"]["line"]
        self._fmt(left, "LEFT", line)
        self._fmt(mid, "CENTER", line)
        self._pad(t, 2.0, 1.1, out_top=1.0, out_bottom=1.5)
        if header and nrows > 2:  # 쪽을 넘는 표는 다음 쪽에도 머리행을
            t.element.set("repeatHeader", "1")
            for ci in range(ncols):
                t.cell(0, ci).element.set("header", "1")
        self.after_table = True
        return t

    def cell(self, t, ri: int, ci: int, text: str, run: str, extra: Sequence[tuple[str, str]] = ()) -> None:
        cell = t.cell(ri, ci)
        p = cell.paragraphs[0]
        p.clear_text()
        if not text and not extra:  # 빈 칸(제목 선 · 사이 칸): 글자 모양이 없으면 한글이 10pt 줄로 그려 선이 두꺼워진다
            runs = [r for r in p.element if r.tag.endswith("}run")]
            for r in runs:
                r.set("charPrIDRef", self.run[run])
            if not runs:
                p.add_run("", char_pr_id_ref=self.run[run])
            return
        self.runs(p, [(text, run), *extra])

    def cell_lines(self, t, ri: int, ci: int, lines: Sequence[Sequence[tuple[str, str]]]) -> None:
        """한 칸에 여러 줄(출처 파일마다 한 줄)."""
        cell = t.cell(ri, ci)
        first = cell.paragraphs[0]
        first.clear_text()
        paras = [first]
        for i, parts in enumerate(lines):
            p = first if i == 0 else cell.add_paragraph("", char_pr_id_ref=self.run["td_src"])
            if i:
                paras.append(p)
            self.runs(p, parts)
        self._fmt(paras, "LEFT", 125)

    def box(self, text_parts: Sequence[tuple[str, str]], fill: str | None = None, line: str | None = None):
        """1×1 바탕 상자(요약 · 맺음 안내). 선은 서식의 summary_line(점선 · 실선 · 없음)."""
        kind = line or self.style["summary_line"]
        color = fill or self.style["summary_fill"]
        sides = {} if kind == "NONE" else dict.fromkeys(SIDES, (kind, "0.12 mm", "#595959"))
        t = self._table(1, 1, [1])
        t.set_cell_border_fill(0, 0, self.fill(color=color, **sides))
        p = t.cell(0, 0).paragraphs[0]
        p.clear_text()
        self.runs(p, text_parts)
        self._fmt([p], "JUSTIFY", 165)
        self._pad(t, 3.5, 2.6)
        self.after_table = True
        return t

    def band(self, no: str, title: str, page_break: bool = False) -> None:
        """장 띠: [Ⅰ](남색) [제목](연한 파랑). 앞 문단에 '다음과 붙이기'를 걸면 한글이 표를 한 쪽 더 밀어내 빈 쪽이 생긴다."""
        self.para("", "note", line=100, before=12, page_break=page_break)
        t = self.table([[no, title]], [1, 11], header=False, run="band", shade={(0, 0): self.style["chapter_fill"] or NAVY, (0, 1): BAND})
        self.cell(t, 0, 0, no, "band_no")

    def title_block(self, title: str) -> None:
        """문서 제목. rules: 위아래 색 선 사이 · box: 바탕 상자 · plain: 가운데 글."""
        kind = self.style["title_style"]
        if kind == "plain":
            self.para(title, "title", align="CENTER", line=150, before=4, after=6)
            return
        if kind == "box":
            t = self.table([[title]], [1], header=False, run="title", shade={(0, 0): self.style["title_fill"] or BAND})
            self._fmt([t.cell(0, 0).paragraphs[0]], "CENTER", 180)
            return
        accent = self.style["accent"]
        t = self._table(3, 1, [1], inline=True)
        bar = self.fill(color=accent)
        for ri, h in ((0, 0.9), (2, 1.3)):
            t.set_cell_border_fill(ri, 0, bar)
            self.cell(t, ri, 0, "", "tiny")
            t.cell(ri, 0).set_size(height=int(h * MM))
            t.cell(ri, 0).set_margins(left=0, right=0, top=0, bottom=0)
            self._fmt([t.cell(ri, 0).paragraphs[0]], "CENTER", 100)
        t.set_cell_border_fill(1, 0, self.none)
        self.cell(t, 1, 0, title, "title")
        t.cell(1, 0).set_margins(left=int(3 * MM), right=int(3 * MM), top=int(3.2 * MM), bottom=int(3.2 * MM))
        self._fmt([t.cell(1, 0).paragraphs[0]], "CENTER", 130)
        self._anchor(t)
        self.after_table = False

    def label_shade(self, cells: Sequence[tuple[int, int]]) -> dict[tuple[int, int], str]:
        return {c: self.head_fill for c in cells} if self.head_fill else {}

    def sources_list(self, src: Sources, title: str = "출처 자료") -> None:
        """끝의 출처 자료 목록: 번호 · 파일 · 폴더 · 쓴 곳(항목 수). 번호만 쓰는 서식이면 위치도."""
        if not src.no:
            return
        self.para("", "note", line=100, before=14)
        self.para(f"붙임  {title}", "item_b", align="LEFT", line=150, before=4, after=4, keep=True)
        end = src.mode == "end"
        rows = [["번호", "파일", "폴더", "인용 위치" if end else "쓴 곳"]]
        for key, no in sorted(src.no.items(), key=lambda kv: kv[1]):
            folder = key.rsplit("/", 1)[0] if "/" in key and not key.startswith("@") else ""
            name = key[1:] if key.startswith("@") else key.rsplit("/", 1)[-1]
            locs = src.locs.get(key) or []
            rows.append([glyph(no), name, folder or "-",
                         (", ".join(locs[:8]) + (" 등" if len(locs) > 8 else "")) if end else f"{src.uses[key]}곳"])
        t = self.table(rows, [1.2, 7.4, 5.0, 3.4] if end else [1.2, 9.0, 6.2, 1.6], run="td_src", center=(0, 3) if not end else (0,))
        for ri in range(1, len(rows)):
            self.cell(t, ri, 0, rows[ri][0], "td_no")
            self.cell(t, ri, 1, rows[ri][1], "td_sm")

    def to_bytes(self) -> bytes:
        return self.doc.to_bytes()


def _src(it: dict) -> str:
    """출처 글(앞 기호 없이) — 마크다운·시험용 짧은 글. 한글 파일은 Sources 로 번호를 붙인다."""
    cites = it.get("citations") or []
    names = [f"{(c.get('rel_path') or '').rsplit('/', 1)[-1]} · {short_loc(c.get('label', ''))}".strip(" ·") for c in cites[:3]]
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


def _table_cites(w: Writer, src: Sources, cites: Sequence[dict] | None) -> list[list[tuple[str, str]]]:
    """표 칸의 출처: 파일마다 한 줄 '③ 표 2 2행'(파일 이름은 끝 목록에). 파일만 쓰는 서식이면 '③ 파일 이름'."""
    lines = []
    for no, key, locs in src.groups(cites)[:4]:
        parts = [(glyph(no), "td_no")]
        if src.mode == "detail" and locs:
            parts.append((" " + ", ".join(locs[:2]), "td_loc"))
        elif src.mode == "file":
            parts.append((" " + src.name(key, 16), "td_loc"))
        lines.append(parts)
    return lines or [[("-", "td_loc")]]


def build(title: str, info: dict, content: dict, version: str, *, flag_labels: dict[str, str],
          info_rows: list[tuple[str, str]], blocking: list[dict], sign: list[list[str]], style: dict | None = None) -> bytes:
    w = Writer(style)
    src = Sources(w.style["cite"])
    secs = content.get("sections", [])
    items = [it for s in secs for it in s.get("items", [])]
    for it in items:  # 번호는 읽는 차례대로
        src.see(it.get("citations"))
    cited = sum(1 for it in items if it.get("citations"))
    flagged = sum(1 for it in items if set(it.get("flags", [])) & {"unverified", "conflict", "uncertain", "missing"}
                  and (it.get("review") != "confirmed" or "missing" in it.get("flags", [])))  # 확인한 곳은 세지 않는다
    files = {c.get("rel_path") for it in items for c in it.get("citations") or [] if c.get("rel_path")}
    task, d = info.get("task") or "", dt.date.today()
    today = f"{d.year}. {d.month}. {d.day}."  # 공문서 날짜 표기(앞자리 0 없음)
    w.doc.page.set_header(text=f"사무 인계·인수서 · {task or title}")
    w.doc.page.set_page_number(prefix="- ", suffix=" -")

    # ── 첫 쪽 ──
    w.title_block(title)
    who = " · ".join(x for x in (info.get("dept"), f"인계자 {info['predecessor']}" if info.get("predecessor") else "",
                                 f"인수자 {info['successor']}" if info.get("successor") else "") if x)
    w.para(f"({info.get('date') or today}{', ' + who if who else ''} · {version})", "meta",
           align="RIGHT", before=8, after=10)
    w.box([("이 인수인계서는 전임자 업무 자료 ", "box"), (f"{len(files)}건", "box_b"), ("에서 만든 초안을 전임자가 검토·수정한 것입니다. ", "box"),
           (f"항목 {len(items)}개 중 {cited}개에 출처가 있고, ", "box"),
           (f"원문과 대조할 곳 {flagged}개" if flagged else "원문과 대조할 곳은 없습니다", "td_flag" if flagged else "box"),
           ("는 [검증 필요]·[충돌]·[불확실]로 표시했습니다." if flagged else ".", "box")])
    rows = [[label, info.get(k, "") or "-"] for k, label in info_rows] + [["버전", version]]
    half = (len(rows) + 1) // 2
    grid = [[*rows[i], *(rows[i + half] if i + half < len(rows) else ["", ""])] for i in range(half)]
    w.para("", "note", line=100, before=8)
    w.table(grid, [2.2, 4, 2.2, 4], header=False, shade=w.label_shade([(r, c) for r in range(half) for c in (0, 2)]), center=(0, 2))
    w.para("목  차", "band", align="LEFT", line=150, before=20, after=6)
    for n, sec in enumerate(secs, 1):
        n_items = len(sec.get("items", []))
        p = w.para(f"{doc_style.chapter_no(n, w.style['chapter_num'])} {sec['title']}", "toc", left=6, line=175, before=0, after=0)
        if n_items:
            w.runs(p, [(f"  ({n_items})", "toc_n")])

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
            w.para("", "note", line=100, before=4)
            t = w.table(rows, [3.2, 1.8, 2.6, 3.4, 4.6, 4.4])
            for ri, it in enumerate(its, 1):
                if fl := item_flag_text(it, flag_labels):  # 이름 칸은 짧게 — 표시는 담당 업무 칸 끝에
                    w.cell(t, ri, 5, rows[ri][5], "td", [(" " + fl, "td_flag")])
            allc = [c for it in its for c in it.get("citations") or []]
            if allc:
                w.line("note", src.parts([{**c, "label": ""} for c in allc], most=6), align="LEFT", before=5)
        elif as_table:
            rows = [["시기", "할 일", "출처"]] + [[(it.get("data") or {}).get("display", "") or "-", it["text"], ""] for it in its]
            w.para("", "note", line=100, before=4)
            t = w.table(rows, [3.2, 9.6, 3.2])
            for ri, it in enumerate(its, 1):
                w.cell_lines(t, ri, 2, _table_cites(w, src, it.get("citations")))
                if fl := item_flag_text(it, flag_labels):
                    w.cell(t, ri, 1, it["text"], "td", [(" " + fl, "td_flag")])
            w.line("note", [("출처 번호는 끝의 [출처 자료] 목록에서 파일을 볼 수 있습니다.", "src_loc")], align="LEFT", before=5)
        else:
            for it in its:
                w.line("item", [*_item_parts(w, it["text"]), (" " + item_flag_text(it, flag_labels), "flag")],
                       align="LEFT" if PATHISH.search(it["text"]) else None)
                w.cite(src, it.get("citations"), empty="출처 없음(직접 작성)" if it.get("origin") == "user" else "")
        if sec.get("note"):
            w.para(f"{w.R['note']['mark'] or '※'} 검토 의견: {sec['note']}", "note", left=w.R["item"]["left"] or None, before=6)

    if blocking:
        w.chapter("※", "확인이 끝나지 않은 사항")
        for b in blocking:
            w.line("item", [(f"[{b['section_title']}] {b['text']}", "item"), (" " + _flags(b["flags"], flag_labels), "flag")],
                   before=min(w.R["item"]["before"], 5))

    # ── 맺음 · 서명 ──
    w.para("", "note", line=100, before=24)
    w.para("위와 같이 사무를 인계·인수합니다.", "closing", align="CENTER", before=4, after=6)
    w.para(info.get("date") or today, "closing", align="CENTER", after=12)
    t = w.table(sign, [2, 3, 3, 3], center=(0, 1, 2, 3))
    for r in range(1, len(sign)):  # 서명할 자리
        for c in range(len(sign[0])):
            t.cell(r, c).set_size(height=int(12 * MM))
    w.para("", "note", line=100, before=8)
    w.box([("※ 이 문서는 전임자 업무 자료로 만든 초안을 전임자가 검토·수정한 것입니다. ", "fine"),
           ("[검증 필요]·[충돌]·[불확실]", "td_flag"),
           (" 표시는 원문과 대조해 확인할 곳이고, 출처 번호(① ②)의 파일과 위치에서 원문을 볼 수 있습니다.", "fine")], fill=BOX, line="NONE")
    w.sources_list(src)
    return w.to_bytes()


def build_manual(name: str, info: dict, m: dict, version: str, style: dict | None = None) -> bytes:
    """후임자 업무매뉴얼: 표지 · 요약 · Ⅰ 첫 주에 할 일 · Ⅱ 달마다 할 일(표) · Ⅲ 꼭 챙길 점 · 출처 자료. 인수인계서와 같은 서식.
    개조식으로 쓴다: □ 할 일 제목 → ○(또는 -) 내용 → ※(또는 *) 출처."""
    w = Writer(style)
    src = Sources(w.style["cite"])
    for s in m.get("first_week", []):
        src.see(s.get("refs"))
    for mo in m.get("monthly", []):
        for s in mo.get("tasks", []):
            src.see(s.get("refs"))
    for f in m.get("faq", []):
        src.see(f.get("refs"))
    task, d = (info or {}).get("task") or name, dt.date.today()
    today = f"{d.year}. {d.month}. {d.day}."
    w.doc.page.set_header(text=f"후임자 업무매뉴얼 · {task}")
    w.doc.page.set_page_number(prefix="- ", suffix=" -")

    w.title_block("후임자 업무매뉴얼")
    w.para(f"({today} · {version})", "meta", align="RIGHT", before=8, after=10)
    rows = [["담당 업무", task], ["대상", m.get("who") or "-"], ["근거", m.get("basis") or "-"], ["작성", m.get("model_label") or "규칙"]]
    w.table(rows, [2.2, 10], header=False, shade=w.label_shade([(r, 0) for r in range(len(rows))]), center=(0,))
    if m.get("summary"):
        w.para("", "note", line=100, before=8)
        w.box([(m["summary"], "box")])

    def step(title: str, text: str, refs: list[dict] | None, *, bold_head: bool = True) -> None:
        if title:
            w.line("item", [(title, "item_b" if bold_head else "item")], keep=bool(text))
            if text:
                w.line("sub", [(text, "sub")], align="LEFT" if PATHISH.search(text) else None)
        else:
            w.line("item", [(text, "item")], align="LEFT" if PATHISH.search(text) else None)
        w.cite(src, refs)

    w.chapter(1, "첫 주에 할 일", keep=bool(m.get("first_week")))
    for s in m.get("first_week", []):
        step(s.get("title") or "", s.get("text", ""), s.get("refs"))
    if not m.get("first_week"):
        w.para("첫 주 항목이 없습니다.", "note", left=2, before=6)

    table, refs = [["시기", "할 일", "출처"]], []
    for mo in m.get("monthly", []):
        for s in mo.get("tasks", []):
            text = f"{s['title']}: {s.get('text', '')}" if s.get("title") else s.get("text", "")
            table.append([f"{mo.get('month')}월", text, ""])
            refs.append(s.get("refs"))
    w.chapter(2, "달마다 할 일", keep=len(table) == 1)
    if len(table) > 1:
        w.para("", "note", line=100, before=4)
        t = w.table(table, [2, 10.6, 3.4], center=(0,))
        for ri in range(1, len(table)):
            w.cell_lines(t, ri, 2, _table_cites(w, src, refs[ri - 1]))
    else:
        w.para("일정 항목이 없습니다.", "note", left=2, before=6)

    w.chapter(3, "꼭 챙길 점", keep=bool(m.get("faq")))
    for f in m.get("faq", []):
        step(f.get("q", ""), f.get("a", ""), f.get("refs"))
    if not m.get("faq"):
        w.para("꼭 챙길 점이 없습니다.", "note", left=2, before=6)

    w.para("", "note", line=100, before=14)
    w.box([("※ 이 매뉴얼은 인수인계서 항목을 근거로 만들었습니다. 출처 번호(① ②)의 파일과 위치에서 원문을 볼 수 있으니 중요한 내용은 원문과 함께 확인하세요.", "fine")],
          fill=BOX, line="NONE")
    w.sources_list(src)
    return w.to_bytes()


# ── 서식 견본(화면 [한글 서식]의 '견본 받기') — 프로젝트에 인수인계서가 아직 없을 때 쓰는 모의 내용 ──
SAMPLE_INFO = {"org": "가온시", "dept": "디지털혁신과", "task": "공무원 디지털 역량 교육 운영", "predecessor": "김가온 주무관",
               "successor": "이누리 주무관", "date": ""}
_CITE = [{"rel_path": "01_계획/교육_추진계획.hwpx", "label": "2쪽 □ 추진 개요"}]
_CITE2 = [*_CITE, {"rel_path": "03_회의/운영위원회_회의록.pdf", "label": "문단 4 ~ 문단 6"}]
SAMPLE_CONTENT = {"sections": [
    {"key": "overview", "title": "담당 사무", "items": [
        {"text": "업무명: 공무원 디지털 역량 교육 운영 — 상·하반기 2회, 회차마다 120명", "citations": _CITE, "flags": []},
        {"text": "교육 과정은 위탁운영사와 함께 운영하고, 결과 보고는 과정이 끝난 뒤 2주 안에 합니다.", "citations": _CITE2, "flags": []}]},
    {"key": "issues", "title": "주요 현안 사항", "items": [
        {"text": "현재 상태: 학습관리시스템 계정 연동 오류 — 정보통신과 회신 대기", "citations": _CITE, "flags": ["uncertain"]}]},
    {"key": "schedule", "title": "시기별 할 일(연간 일정)", "items": [
        {"text": "연간 교육 추진계획 수립·결재", "data": {"display": "1월 31일까지"}, "citations": _CITE, "flags": []},
        {"text": "하반기 교육생 모집 공고", "data": {"display": "7월 중"}, "citations": _CITE2, "flags": []}]},
    {"key": "contacts", "title": "업무 관련 관계자 명단(연락망)", "items": [
        {"text": "", "data": {"org": "디지털혁신과", "title": "팀장", "name": "박하늘", "phones": ["010-0123-4567"],
                              "emails": ["sky@gaon.example.kr"], "roles": ["팀 업무 총괄"]}, "citations": _CITE, "flags": []}]},
]}
SAMPLE_MANUAL = {"who": "처음 맡는 후임자", "basis": "인수인계서 v1", "model_label": "규칙", "summary": "첫 주에는 계정과 문서철을 확인하고, 달마다 할 일을 달력에 넣습니다.",
                 "first_week": [{"title": "업무 시스템 계정 받기", "text": "학습관리시스템 관리자 권한을 정보통신과에 신청합니다.", "refs": _CITE}],
                 "monthly": [{"month": 1, "tasks": [{"title": "추진계획 수립", "text": "1월 31일까지 결재", "refs": _CITE}]}],
                 "faq": [{"q": "교육생 명단은 어디로 주고받나요?", "a": "개인정보이므로 내부망 공유폴더로만 주고받습니다.", "refs": _CITE2}]}
