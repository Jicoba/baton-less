"""한글 문서 서식: 인수인계서·업무매뉴얼 HWPX 의 글꼴·크기·앞 기호·들여쓰기·여백·꾸밈.

서식은 넷 가운데 하나다 — 기본 서식(함초롬, 남색 제목 선 · 장 번호 상자) · 개조식 보고서(휴먼명조, □ - *) ·
기관 보고서(HY헤드라인M · 휴먼명조, 회색 장 번호 상자 · 점선 요약 상자) · 사용자가 올린 양식(HWPX, 한컴오피스가 있는
PC 면 HWP 도)에서 읽은 서식.

양식에서는 글자 모양 · 문단 모양 · 문단 앞 기호(□ ○ - * ※ 1. 가. (말머리)) · 꾸밈(제목 위아래 선, 장 번호 상자,
요약 상자 바탕, 표 머리행 바탕)만 읽는다. 기호를 가리려고 문단 글을 잠깐 보지만 저장하지 않으므로, 실제 업무 내용이
든 인수인계서를 양식으로 올려도 남는 것은 서식뿐이다. 고른 서식은 프로젝트(projects.doc_style)에 통째로 담겨
옮기기 파일로 함께 옮겨진다.

역할(role): title 문서 제목 · chapter 장 제목 · item 항목(□) · sub 세부(○·-) · note 출처·덧붙임(*·※) ·
table 표 칸 · table_head 표 머리행. 문단 값의 단위는 mm(들여쓰기) · pt(문단 위아래) · %(줄 간격).
꾸밈: title_style(rules 위아래 선 · box 바탕 상자 · plain) · chapter_style(box 번호 상자+밑줄 · band 띠 · plain) ·
accent(제목 선·번호 상자 색) · summary_fill/summary_line(요약 상자) · table_open(표 양옆 선 없음) ·
cite(출처 표시: detail 파일과 위치 · file 파일만 · end 끝에 모아서).
"""
from __future__ import annotations

import copy
import io
import re
import zipfile
from collections import Counter
from typing import Any

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

ROLES = ("title", "chapter", "item", "sub", "note", "table", "table_head")
ROLE_LABELS = {"title": "문서 제목", "chapter": "장 제목", "item": "항목", "sub": "세부 내용", "note": "출처·덧붙임",
               "table": "표 내용", "table_head": "표 머리행"}
# 화면의 글꼴 고르기 목록(직접 적을 수도 있다). 한컴오피스·Windows 에 들어 있는 글꼴
FONTS = ["휴먼명조", "맑은 고딕", "한양중고딕", "HY헤드라인M", "HY신명조", "함초롬바탕", "함초롬돋움", "바탕", "돋움", "굴림", "나눔명조", "나눔고딕"]
CHAPTER_NUMS = ("roman", "arabic", "hangul")
TITLE_STYLES = ("rules", "box", "plain")
CHAPTER_STYLES = ("box", "band", "plain")
LINE_TYPES = ("DASH", "SOLID", "DOT", "NONE")
# 출처 표시: 항목마다 '① 파일 · 위치' / '① 파일' / 번호만 두고 문서 끝 목록에서 파일·위치를 본다
CITE_MODES = {"detail": "파일과 위치", "file": "파일만", "end": "번호만(끝에 목록)"}
NAVY, BAND, HEAD, GRAY = "#1F3864", "#DCE6F2", "#E7ECF4", "#666666"
ACCENT, SKY, STEEL = "#2D629C", "#DFE6F7", "#808080"  # 공공기관 보고서에서 흔한 남색 제목 선 · 연한 파랑 바탕 · 회색 번호 상자
MM = 283.465  # HWPUNIT(1/7200 인치) → mm
MAX_FILE = 30 * 1024 * 1024
MAX_PART = 40 * 1024 * 1024  # 압축을 푼 XML 한 개의 상한(압축 폭탄 막기)


class StyleError(ValueError):
    """양식을 읽지 못함 — 화면에 그대로 보일 문장."""


def _role(font: str, size: float, bold: bool = False, *, mark: str = "", color: str = "#000000", left: float = 0, indent: float = 0,
          before: float = 0, after: float = 0, line: int = 160, align: str = "", lead: int = 0, ratio: int = 100,
          spacing: int = 0, fill: str = "") -> dict:
    return {"font": font, "size": size, "bold": bold, "mark": mark, "color": color, "left": left, "indent": indent,
            "before": before, "after": after, "line": line, "align": align, "lead": lead, "ratio": ratio, "spacing": spacing,
            "fill": fill}


PAGE = {"left": 20, "right": 20, "top": 15, "bottom": 15, "header": 10, "footer": 10}
DECOR = {"title_style": "rules", "chapter_style": "box", "accent": ACCENT, "chapter_fill": ACCENT, "chapter_line": STEEL,
         "summary_fill": SKY, "summary_line": "DASH", "table_open": True, "cite": "detail"}

# 기본 서식: 한글 기본 글꼴(함초롬)이라 한컴오피스·한컴 뷰어가 있으면 따로 설치할 것이 없다.
# 문단 사이를 넉넉히(항목 위 7pt · 줄 간격 170%) 두고, 제목은 남색 위아래 선 · 장 제목은 번호 상자 + 밑줄로 나눈다.
DEFAULT: dict = {
    "key": "default", "name": "기본 서식", "source": "", "desc": "함초롬바탕 12pt · □ ○ ※ · 남색 제목 선 · 장 번호 상자 · 표 함초롬돋움 10pt",
    "band": False, "labels": False, "chapter_num": "roman", "title_fill": "", "page": dict(PAGE), **DECOR,
    "roles": {
        "title": _role("함초롬돋움", 21, True),
        "chapter": _role("함초롬돋움", 15, True, before=18, after=6),
        "item": _role("함초롬바탕", 12, mark="□", left=2, indent=-4.5, before=8, line=170),
        "sub": _role("함초롬바탕", 12, mark="○", left=6.5, indent=-4.5, before=3, line=165),
        "note": _role("함초롬돋움", 9.5, mark="※", color=GRAY, left=6.5, before=2, line=145),
        "table": _role("함초롬돋움", 10, line=145),
        "table_head": _role("함초롬돋움", 10, True, line=145, fill=SKY),
    },
    "found": [], "notes": [],
}

# 개조식 보고서: 본문 휴먼명조 15pt · □ - * · 덧붙임 맑은 고딕 12pt · 표 맑은 고딕 11pt(공공기관 보고서에서 흔한 짜임)
REPORT: dict = {
    "key": "report", "name": "개조식 보고서", "source": "", "desc": "휴먼명조 15pt · □ - * · 덧붙임 맑은 고딕 12pt · 표 맑은 고딕 11pt",
    "band": False, "labels": True, "chapter_num": "roman", "title_fill": "", "page": dict(PAGE),
    **DECOR, "chapter_style": "plain", "accent": "#404040", "summary_fill": "#F2F2F2", "summary_line": "SOLID",
    "roles": {
        "title": _role("HY헤드라인M", 21, False),
        "chapter": _role("HY헤드라인M", 17, False, before=20, after=6),
        "item": _role("휴먼명조", 15, mark="□", left=0, indent=-6.5, before=11, line=160),
        "sub": _role("휴먼명조", 15, mark="-", left=5, indent=-4.5, before=4, line=155),
        "note": _role("맑은 고딕", 12, mark="*", color="#555555", left=9, indent=-3.5, before=2, line=140),
        "table": _role("맑은 고딕", 11, line=140),
        "table_head": _role("맑은 고딕", 11, True, line=140, fill=HEAD),
    },
    "found": [], "notes": [],
}

# 기관 보고서: 계획(안)·결과 보고서에서 흔한 꾸밈 — 제목 위아래 남색 선 · 점선 요약 상자 · 회색 장 번호 상자 + 밑줄 ·
# □ ◦ ※ · 표는 양옆 선 없이 머리행 연한 파랑. 글꼴은 한컴오피스에 들어 있는 HY헤드라인M · 휴먼명조 · 한양중고딕 · 맑은 고딕.
GOV: dict = {
    "key": "gov", "name": "기관 보고서", "source": "", "desc": "HY헤드라인M 제목 · 휴먼명조 15pt · □ ◦ ※ · 회색 장 번호 상자 · 점선 요약 상자",
    "band": False, "labels": True, "chapter_num": "roman", "title_fill": "", "page": dict(PAGE),
    **DECOR, "chapter_fill": STEEL,
    "roles": {
        "title": _role("HY헤드라인M", 22, False),
        "chapter": _role("HY헤드라인M", 17, False, before=20, after=8),
        "item": _role("휴먼명조", 15, mark="□", left=0, indent=-6.5, before=11, line=160),
        "sub": _role("휴먼명조", 15, mark="◦", left=5, indent=-4.5, before=5, line=150),
        "note": _role("한양중고딕", 12, mark="※", color="#555555", left=9, indent=-4, before=3, line=140),
        "table": _role("맑은 고딕", 11, line=140),
        "table_head": _role("맑은 고딕", 11, True, line=140, fill=SKY),
    },
    "found": [], "notes": [],
}
PRESETS = {"default": DEFAULT, "report": REPORT, "gov": GOV}


# ───────────────────────── 값 다듬기 ─────────────────────────
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_FONT_BAD = re.compile(r"[^0-9A-Za-z가-힣ㄱ-ㆎ \-_.]")


def _num(v: Any, lo: float, hi: float, default: float, step: float = 0.1) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if x != x:  # NaN
        return default
    x = min(hi, max(lo, x))
    return round(round(x / step) * step, 2)


def _int(v: Any, lo: int, hi: int, default: int) -> int:
    return int(_num(v, lo, hi, default, 1))


def _text(v: Any, n: int) -> str:
    return re.sub(r"[\x00-\x1f\x7f<>]", "", str(v or "")).strip()[:n]


def _clean_role(r: Any, base: dict) -> dict:
    r = r if isinstance(r, dict) else {}
    font = _FONT_BAD.sub("", str(r.get("font") or "")).strip()[:40] or base["font"]
    color, fill = str(r.get("color") or ""), str(r.get("fill") or "")
    return {
        "font": font, "size": _num(r.get("size"), 6, 40, base["size"], 0.5), "bold": bool(r.get("bold", base["bold"])),
        "mark": _text(r.get("mark", base["mark"]), 3), "color": color.upper() if _COLOR.match(color) else base["color"],
        "left": _num(r.get("left"), -20, 80, base["left"]), "indent": _num(r.get("indent"), -40, 40, base["indent"]),
        "before": _num(r.get("before"), 0, 60, base["before"]), "after": _num(r.get("after"), 0, 60, base["after"]),
        "line": _int(r.get("line"), 80, 400, base["line"]),
        "align": r.get("align") if r.get("align") in ("LEFT", "JUSTIFY", "CENTER", "RIGHT") else "",
        "lead": _int(r.get("lead"), 0, 8, base["lead"]), "ratio": _int(r.get("ratio"), 50, 200, base["ratio"]),
        "spacing": _int(r.get("spacing"), -50, 50, base["spacing"]),
        "fill": fill.upper() if _COLOR.match(fill) else ("" if "fill" in r else base["fill"]),
    }


def _color(v: Any, default: str) -> str:
    v = str(v or "")
    return v.upper() if _COLOR.match(v) else default


def _cite(style: Any) -> str:
    c = style.get("cite") if isinstance(style, dict) else None
    return c if c in CITE_MODES else DECOR["cite"]


def normalize(style: Any) -> dict:
    """화면·DB·옮기기 파일에서 온 서식을 믿을 수 있는 값으로. 비어 있으면 기본 서식.
    손대지 않은 미리 정한 서식(key default·report·gov)은 저장된 값 대신 지금의 서식을 쓴다 — 서식을 다듬으면
    예전에 고른 프로젝트도 함께 나아진다. 출처 표시(cite)만 프로젝트의 선택을 지킨다."""
    if not isinstance(style, dict) or not isinstance(style.get("roles"), dict):
        out = copy.deepcopy(DEFAULT)
        out["cite"] = _cite(style)
        return out
    if style.get("key") in PRESETS:
        out = copy.deepcopy(PRESETS[style["key"]])
        out["cite"] = _cite(style)
        return out
    base = DEFAULT
    page = style.get("page") if isinstance(style.get("page"), dict) else {}
    tf = _color(style.get("title_fill"), "")
    band = bool(style.get("band", False))
    # 꾸밈 값이 없는 서식은 예전 서식(장 띠 · 제목 상자)으로 저장된 것 — 예전 모양을 지킨다
    title_style = style.get("title_style") if style.get("title_style") in TITLE_STYLES else ("box" if tf else "plain")
    chapter_style = style.get("chapter_style") if style.get("chapter_style") in CHAPTER_STYLES else ("band" if band else "plain")
    legacy = "table_open" not in style
    return {
        "key": _text(style.get("key"), 20) or "file", "name": _text(style.get("name"), 60) or "올린 양식",
        "source": _text(style.get("source"), 200), "desc": _text(style.get("desc"), 160),
        "band": chapter_style == "band", "labels": bool(style.get("labels", base["labels"])),
        "chapter_num": style.get("chapter_num") if style.get("chapter_num") in CHAPTER_NUMS else base["chapter_num"],
        "title_fill": tf,
        "title_style": title_style, "chapter_style": chapter_style,
        "accent": _color(style.get("accent"), NAVY if legacy else ACCENT),
        "chapter_fill": _color(style.get("chapter_fill"), NAVY if legacy else ACCENT),
        "chapter_line": "" if style.get("chapter_line") == "" else _color(style.get("chapter_line"), STEEL),
        "summary_fill": _color(style.get("summary_fill"), "#F2F2F2" if legacy else SKY),
        "summary_line": style.get("summary_line") if style.get("summary_line") in LINE_TYPES else ("SOLID" if legacy else "DASH"),
        "table_open": bool(style.get("table_open", False)), "cite": _cite(style),
        "page": {k: _num(page.get(k), 0, 60, v) for k, v in PAGE.items()},
        "roles": {k: _clean_role(style["roles"].get(k), base["roles"][k]) for k in ROLES},
        "found": [k for k in style.get("found") or [] if k in ROLES],
        "notes": [_text(n, 200) for n in (style.get("notes") or [])[:12]],
    }


def describe(style: dict) -> str:
    r = style["roles"]
    marks = " ".join(m for m in (r["item"]["mark"], r["sub"]["mark"], r["note"]["mark"]) if m)
    return (f"{r['item']['font']} {r['item']['size']:g}pt · {marks} · 덧붙임 {r['note']['font']} {r['note']['size']:g}pt"
            f" · 표 {r['table']['font']} {r['table']['size']:g}pt")


def chapter_no(n: int, kind: str) -> str:
    """장 번호: roman Ⅰ. · arabic 1. · hangul 가."""
    if kind == "arabic":
        return f"{n}."
    if kind == "hangul":
        return f"{'가나다라마바사아자차카타파하'[(n - 1) % 14]}."
    roman = "Ⅰ Ⅱ Ⅲ Ⅳ Ⅴ Ⅵ Ⅶ Ⅷ Ⅸ Ⅹ Ⅺ Ⅻ".split()
    return f"{roman[n - 1]}." if n <= len(roman) else f"{n}."


def label_of(text: str) -> tuple[str, str] | None:
    """'현재 상태: 회신 대기' → ('현재 상태', '회신 대기'). 개조식 말머리 '(현재 상태) 회신 대기' 로 쓸 때만 쓴다.
    짧은 머리말만(기관 이름처럼 괄호가 든 머리말 · 시각 · 주소는 아님)."""
    m = re.match(r"^([^:：\n()（）]{2,10})\s*[:：]\s*(\S.*)$", text or "", re.S)
    if not m or re.search(r"\d$", m.group(1)) or m.group(2).startswith("//"):
        return None
    return m.group(1).strip(), m.group(2).strip()


# ───────────────────────── 양식 읽기 ─────────────────────────
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _first(el, name: str):
    for x in el.iter():
        if _local(x.tag) == name:
            return x
    return None


def _xml(zf: zipfile.ZipFile, name: str):
    info = zf.getinfo(name)
    if info.file_size > MAX_PART:
        raise StyleError("양식 파일이 너무 큽니다.")
    try:
        return ET.fromstring(zf.read(name))
    except (ET.ParseError, DefusedXmlException) as e:
        raise StyleError("양식 파일을 읽지 못했습니다(HWPX 안의 XML 이 올바르지 않음).") from e


MARKERS = [
    ("roman", re.compile(r"^([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,3})\s*[.．]\s*")),
    ("num", re.compile(r"^(\d{1,2})\s*[.．]\s+(?!\d)")),  # '1. 개요' (‘2026. 1.’ · '1.5' 는 아님)
    ("hangul", re.compile(r"^([가나다라마바사아자차카타파하])\s*[.．]\s+")),
    ("square", re.compile(r"^([□■▣◻◼❏])\s*")),
    ("circle", re.compile(r"^([○◦●◯]|ㅇ(?=\s))\s*")),
    ("dash", re.compile(r"^([-–—‐−])\s+")),
    ("dot", re.compile(r"^([·ㆍ•∙])\s*")),
    ("star", re.compile(r"^(\*)\s*")),
    ("ref", re.compile(r"^(※)\s*")),
    ("paren", re.compile(r"^\(([^()]{1,14})\)\s*\S")),
]


class _Reader:
    """header.xml 의 글자·문단 모양과 section*.xml 의 문단(앞 기호별)·표 칸을 센다. 글은 담아 두지 않는다."""

    def __init__(self, head):
        faces: dict[str, str] = {}
        for ff in head.iter():
            if _local(ff.tag) == "fontface" and ff.get("lang") == "HANGUL":
                faces = {f.get("id"): f.get("face") or "" for f in ff if _local(f.tag) == "font"}
        self.chars: dict[str, dict] = {}
        for cp in head.iter():
            if _local(cp.tag) != "charPr":
                continue
            fr, ratio, sp = _first(cp, "fontRef"), _first(cp, "ratio"), _first(cp, "spacing")
            self.chars[cp.get("id")] = {
                "font": faces.get(fr.get("hangul") if fr is not None else "0", ""), "size": int(cp.get("height") or 1000) / 100,
                "bold": _first(cp, "bold") is not None, "color": (cp.get("textColor") or "#000000").upper(),
                "ratio": int((ratio.get("hangul") if ratio is not None else None) or 100),
                "spacing": int((sp.get("hangul") if sp is not None else None) or 0)}
        self.paras: dict[str, dict] = {}
        for pp in head.iter():
            if _local(pp.tag) != "paraPr":
                continue
            margin = _first(pp, "margin")  # hp:switch 가 있으면 첫 margin 이 hp:case(한글이 쓰는 실제 값)
            vals = {_local(c.tag): int(c.get("value") or 0) for c in (margin if margin is not None else [])}
            ls, al = _first(pp, "lineSpacing"), _first(pp, "align")
            line = int(ls.get("value") or 160) if ls is not None and ls.get("type") == "PERCENT" else 160
            self.paras[pp.get("id")] = {
                "align": (al.get("horizontal") if al is not None else "") or "", "left": vals.get("left", 0) / MM,
                "indent": vals.get("intent", 0) / MM, "before": vals.get("prev", 0) / 100, "after": vals.get("next", 0) / 100, "line": line}
        self.fills: dict[str, str] = {}
        self.sides: dict[str, dict[str, tuple[str, str]]] = {}  # 테두리: 쪽 → (선 종류, 색)
        for bf in head.iter():
            if _local(bf.tag) == "borderFill":
                wb = _first(bf, "winBrush")
                color = (wb.get("faceColor") or "") if wb is not None else ""
                self.fills[bf.get("id")] = color.upper() if _COLOR.match(color) and color.upper() != "#FFFFFF" else ""
                self.sides[bf.get("id")] = {
                    _local(x.tag)[:-6]: ((x.get("type") or "NONE").upper(), (x.get("color") or "#000000").upper())
                    for x in bf if _local(x.tag) in ("leftBorder", "rightBorder", "topBorder", "bottomBorder")}
        self.marks: dict[str, Counter] = {}
        self.cells: Counter = Counter()
        self.heads: Counter = Counter()
        self.head_fills: Counter = Counter()
        self.top: list[tuple[float, str, str]] = []  # 앞쪽 문단: (크기, 글자 모양, 칸 음영)
        self.page: dict | None = None
        # 꾸밈: 제목 위아래 선 색 · 장 번호 상자(바탕 · 밑줄) · 요약 상자(바탕 · 선) · 양옆 선 없는 표의 수
        self.deco: dict[str, Any] = {}
        self.open_tables = Counter()

    def _runs(self, p) -> list[tuple[str, str]]:
        out = []
        for r in p:
            if _local(r.tag) != "run":
                continue
            text = "".join("".join(t.itertext()) for t in r if _local(t.tag) == "t")
            out.append((r.get("charPrIDRef") or "0", text))
        return out

    def paragraph(self, p, where: str, fill: str = "") -> None:
        runs = self._runs(p)
        text = "".join(t for _, t in runs)
        body = text.lstrip(" 　\t")
        if not body.strip():
            return
        lead = len(text) - len(body)
        main = max((r for r in runs if r[1].strip()), key=lambda r: len(r[1].strip()))[0]
        size = self.chars.get(main, {}).get("size", 10)
        if len(self.top) < 8:
            self.top.append((max(self.chars.get(c, {}).get("size", 10) for c, t in runs if t.strip()), main, fill))
        if where == "deco":  # 꾸밈 상자 안의 글(제목 · 장 번호)은 본문 기호로 세지 않는다
            return
        if where == "chapter":  # 장 번호 상자 옆 칸의 장 제목
            self.marks.setdefault("box", Counter())[(p.get("paraPrIDRef") or "0", main, "", 0, size)] += 1
            return
        if where == "head":
            self.heads[main] += len(body)
            return
        if where == "cell":
            self.cells[main] += len(body)
            return
        for name, rx in MARKERS:
            m = rx.match(body)
            if m:
                mark = m.group(1) if name not in ("paren", "num", "roman", "hangul") else ""
                self.marks.setdefault(name, Counter())[(p.get("paraPrIDRef") or "0", main, mark, min(lead, 8), size)] += 1
                break

    @staticmethod
    def _cell_text(tc) -> str:
        return "".join("".join(t.itertext()) for t in tc.iter() if _local(t.tag) == "t").strip()

    @staticmethod
    def _cell_height(tc) -> int:
        sz = next((x for x in tc if _local(x.tag) == "cellSz"), None)
        return int(sz.get("height") or 0) if sz is not None else 0

    def _decoration(self, grid: list[list[Any]]) -> str:
        """꾸밈 표인지: title(위아래 색 띠 사이의 제목) · chapter(번호 칸 + 제목 칸) · ''(보통 표)."""
        fill = lambda tc: self.fills.get(tc.get("borderFillIDRef") or "", "")  # noqa: E731
        cols = max((len(r) for r in grid), default=0)
        if cols == 1 and len(grid) >= 3:
            first, last = grid[0][0], grid[-1][0]
            if (fill(first) and fill(last) and self._cell_height(first) < 900 and self._cell_height(last) < 900
                    and not self._cell_text(first) and not self._cell_text(last)):
                self.deco.setdefault("title_rule", fill(first))
                return "title"
        if len(grid) == 1 and 2 <= cols <= 4:
            no = self._cell_text(grid[0][0])
            if fill(grid[0][0]) and re.fullmatch(r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,3}|\d{1,2}|[가-하]", no or "-"):
                if "chapter_fill" not in self.deco:
                    self.deco["chapter_fill"] = fill(grid[0][0])
                    self.deco["chapter_num"] = "roman" if re.match(r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]", no) else "arabic" if no.isdigit() else "hangul"
                    title = next((tc for tc in grid[0][1:] if self._cell_text(tc)), grid[0][-1])
                    side = self.sides.get(title.get("borderFillIDRef") or "", {}).get("bottom", ("NONE", ""))
                    self.deco["chapter_line"] = side[1] if side[0] != "NONE" else ""
                return "chapter"
        return ""

    def table(self, tbl) -> None:
        rows = [tr for tr in tbl if _local(tr.tag) == "tr"]
        cols = int(tbl.get("colCnt") or 0)
        grid = [[tc for tc in tr if _local(tc.tag) == "tc"] for tr in rows]
        deco = self._decoration(grid)
        boxed = not deco and len(rows) <= 1 and cols <= 1  # 1×1 상자: 안의 문단은 본문처럼 센다
        if boxed and grid and grid[0]:
            bf = grid[0][0].get("borderFillIDRef") or ""
            if self.fills.get(bf) and "summary_fill" not in self.deco:
                self.deco["summary_fill"] = self.fills[bf]
                self.deco["summary_line"] = self.sides.get(bf, {}).get("top", ("SOLID", ""))[0]
        label = not deco and not boxed and len(grid) == 1  # 한 줄짜리 이름표('붙임 1 | 제목')는 머리행이 아니다
        if not deco and not boxed and not label and grid and grid[0]:
            left = self.sides.get(grid[0][0].get("borderFillIDRef") or "", {}).get("left", ("NONE", ""))[0]
            self.open_tables[left == "NONE"] += 1
        for ri, cells in enumerate(grid):
            for ci, tc in enumerate(cells):
                fill = self.fills.get(tc.get("borderFillIDRef") or "", "")
                if deco == "title" or label:
                    where = "deco"
                elif deco == "chapter":
                    where = "deco" if ci == 0 else "chapter"
                else:
                    where = "body" if boxed else ("head" if ri == 0 or tc.get("header") == "1" else "cell")
                if where == "head":
                    self.head_fills[fill] += 1
                for sub in tc:
                    if _local(sub.tag) == "subList":
                        self.walk(sub, where, fill)

    def walk(self, el, where: str = "body", fill: str = "") -> None:
        for p in el:
            if _local(p.tag) != "p":
                continue
            for r in p:
                if _local(r.tag) != "run":
                    continue
                for ch in r:
                    name = _local(ch.tag)
                    if name == "tbl":
                        self.table(ch)
                    elif name == "secPr" and self.page is None:
                        self._page(ch)
            self.paragraph(p, where, fill)

    def _page(self, sec) -> None:
        m = _first(sec, "margin")
        pp = _first(sec, "pagePr")
        if pp is not None:
            m = next((x for x in pp if _local(x.tag) == "margin"), m)
        if m is not None:
            self.page = {k: round(int(m.get(k) or 0) / MM, 1) for k in PAGE}

    # 모양 번호 → 역할 값
    def role(self, char_id: str, para_id: str | None = None, mark: str = "", lead: int = 0) -> dict:
        c = self.chars.get(char_id) or {"font": "", "size": 10, "bold": False, "color": "#000000", "ratio": 100, "spacing": 0}
        p = self.paras.get(para_id or "", {"align": "", "left": 0, "indent": 0, "before": 0, "after": 0, "line": 160})
        return _role(c["font"], c["size"], c["bold"], mark=mark, color=c["color"], left=round(p["left"], 1), indent=round(p["indent"], 1),
                     before=round(p["before"], 1), after=round(p["after"], 1), line=p["line"],
                     align=p["align"] if p["align"] in ("LEFT", "CENTER", "RIGHT") else "", lead=lead, ratio=c["ratio"], spacing=c["spacing"])

    def best(self, name: str) -> tuple[dict, int] | None:
        cnt = self.marks.get(name)
        if not cnt:
            return None
        ranked = cnt.most_common()
        top_n = ranked[0][1]
        # 굵은 글자는 강조한 문단일 때가 많다 — 굵지 않은 모양이 절반 넘게 쓰였으면 그것을 고른다
        plain = [k for k, n in ranked if not self.chars.get(k[1], {}).get("bold") and n * 2 >= top_n]
        para_id, char_id, mark, lead, _size = plain[0] if plain else ranked[0][0]
        return self.role(char_id, para_id, mark, lead), sum(cnt.values())


def _hwpx_bytes(data: bytes, filename: str) -> bytes:
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or filename.lower().endswith(".hwp"):
        from ..convert import ConvertError, hancom

        if not hancom.available():
            raise StyleError("HWP 양식의 글꼴은 한컴오피스가 있는 PC 에서만 읽을 수 있습니다. "
                             "한글에서 [파일 → 다른 이름으로 저장 → 한글 표준 문서(*.hwpx)]로 저장해 올려 주세요.")
        try:
            return hancom.convert(data)
        except ConvertError as e:
            raise StyleError(f"HWP 양식을 바꾸지 못했습니다: {e}") from e
    return data


def learn(data: bytes, filename: str = "") -> dict:
    """양식 파일(HWPX · HWP) → 서식. 찾은 역할은 found, 양식에 없어 이웃 역할로 정한 것은 notes 에 적는다."""
    if len(data) > MAX_FILE:
        raise StyleError("양식 파일이 너무 큽니다(30MB 까지).")
    data = _hwpx_bytes(data, filename)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        names = zf.namelist()
    except zipfile.BadZipFile as e:
        raise StyleError("한글 표준 문서(HWPX)가 아닙니다. 한글에서 HWPX 로 저장해 올려 주세요.") from e
    if "Contents/header.xml" not in names:
        raise StyleError("한글 표준 문서(HWPX)가 아닙니다. 한글에서 HWPX 로 저장해 올려 주세요.")
    rd = _Reader(_xml(zf, "Contents/header.xml"))
    sections = sorted((n for n in names if re.fullmatch(r"Contents/section\d+\.xml", n)), key=lambda n: int(re.sub(r"\D", "", n)))
    for n in sections[:20]:
        rd.walk(_xml(zf, n))
    if not rd.marks and not rd.cells and not rd.top:
        raise StyleError("양식에서 글을 찾지 못했습니다. □ · - · * 같은 기호로 시작하는 문단이 있는 문서를 올려 주세요.")

    found: list[str] = []
    notes: list[str] = []
    roles: dict[str, dict] = {}

    def take(role: str, names: tuple[str, ...]) -> str | None:
        for n in names:
            got = rd.best(n)
            if got:
                roles[role] = got[0]
                found.append(role)
                shown = got[0]["mark"] or {"box": "번호 상자", "roman": "Ⅰ.", "num": "1.", "hangul": "가."}.get(n, n)
                notes.append(f"{ROLE_LABELS[role]}: '{shown}' 문단 {got[1]}곳에서 읽음")
                return n
        return None

    chapter_kind = take("chapter", ("box", "roman", "num", "hangul"))  # 번호 상자 옆 제목이 있으면 그것을 장 제목으로
    item_kind = take("item", ("square", "circle"))
    take("sub", ("dash", "circle", "dot") if item_kind == "square" else ("dash", "dot"))
    take("note", tuple(sorted(("ref", "star"), key=lambda n: -sum((rd.marks.get(n) or Counter()).values()))))  # 많이 쓴 쪽
    if chapter_kind and "chapter" in roles:
        roles["chapter"]["mark"] = ""
    if rd.cells:
        roles["table"] = rd.role(rd.cells.most_common(1)[0][0], None)
        found.append("table")
    if rd.heads:
        roles["table_head"] = rd.role(rd.heads.most_common(1)[0][0], None)
        found.append("table_head")
    for r in ("table", "table_head"):
        if r in roles:
            roles[r].update(left=0, indent=0, before=0, after=0, align="", lead=0, line=max(100, min(roles[r]["line"], 160)))

    # 양식에 없는 역할은 가까운 역할에서 정한다(글꼴이 섞이지 않게)
    body = roles.get("item") or roles.get("sub") or roles.get("chapter")
    side = roles.get("table") or roles.get("note") or body
    if body is None:
        size, char_id, _ = max(rd.top) if rd.top else (12, "0", "")
        body = rd.role(char_id)
        body["size"] = min(max(body["size"], 10), 15)
    if side is None:
        side = body
    bs = body["size"]
    em = lambda size, n: -round(size * 25.4 / 72 * n, 1)  # noqa: E731 — 기호 + 띄어쓰기 폭(내어쓰기)
    if "item" not in roles:
        roles["item"] = {**body, "mark": "□", "bold": False, "left": 0, "indent": em(bs, 1.3), "before": 6, "align": ""}
    if "sub" not in roles:
        it = roles["item"]
        roles["sub"] = {**it, "mark": "-" if it["mark"] in "□■" else "·", "bold": False, "left": it["left"] - it["indent"] - 1.5,
                        "indent": em(it["size"], 0.9), "before": 2}
    if "note" not in roles:
        sub = roles["sub"]
        roles["note"] = {**side, "mark": "*", "size": max(bs - 2, 8), "bold": False, "left": sub["left"] - sub["indent"],
                         "indent": em(max(bs - 2, 8), 0.8), "before": 1, "line": 140, "align": ""}
    if "chapter" not in roles:
        roles["chapter"] = {**body, "mark": "", "size": bs + 2, "bold": True, "left": 0, "indent": 0, "before": 12, "after": 4, "align": ""}
    if "table" not in roles:
        roles["table"] = _role(side["font"], max(min(bs - 3, 12), 9), line=130)
    if "table_head" not in roles:
        roles["table_head"] = {**roles["table"], "bold": True}
    heads = [f for f, n in rd.head_fills.most_common() if f]
    roles["table_head"]["fill"] = heads[0] if heads else (HEAD if not rd.head_fills else "")

    # 제목: 앞쪽 문단 가운데 가장 큰 글자(장 제목보다 커야)
    title_fill = ""
    if rd.top:
        size, char_id, fill = max(rd.top)
        if size > roles["chapter"]["size"]:
            roles["title"] = {**rd.role(char_id), "align": ""}
            title_fill = fill
            found.append("title")
    if "title" not in roles:
        roles["title"] = _role(roles["chapter"]["font"], roles["chapter"]["size"] + 4, True)
    missing = [ROLE_LABELS[r] for r in ("chapter", "item", "sub", "note") if r not in found]
    if missing:
        notes.append(f"양식에 없어 가까운 서식으로 정함: {', '.join(missing)}")

    dc = rd.deco
    if "title_rule" in dc:
        notes.append("꾸밈: 제목 위아래 색 선")
    if chapter_kind == "box":
        notes.append("꾸밈: 장 번호 상자" + (" + 밑줄" if dc.get("chapter_line") else ""))
    if "summary_fill" in dc:
        notes.append("꾸밈: 요약 상자 바탕색")
    opened = rd.open_tables[True] > rd.open_tables[False]
    num_kind = dc.get("chapter_num", "roman") if chapter_kind == "box" else {"num": "arabic", "hangul": "hangul"}.get(chapter_kind or "", "roman")
    stem = re.sub(r"\.(hwpx|hwp)$", "", filename or "", flags=re.I).strip() or "올린 양식"
    style = normalize({
        "key": "file", "name": stem[:60], "source": filename, "band": False, "labels": "paren" in rd.marks,
        "chapter_num": num_kind, "title_fill": title_fill if "title_rule" not in dc else "",
        "title_style": "rules" if "title_rule" in dc else ("box" if title_fill else "plain"),
        "chapter_style": "box" if chapter_kind == "box" else "plain",
        "accent": dc.get("title_rule") or ACCENT, "chapter_fill": dc.get("chapter_fill") or ACCENT,
        "chapter_line": dc.get("chapter_line", STEEL), "summary_fill": dc.get("summary_fill") or "#F2F2F2",
        "summary_line": dc.get("summary_line") if dc.get("summary_line") in LINE_TYPES else "SOLID",
        "table_open": opened, "page": rd.page or dict(PAGE), "roles": roles, "found": found, "notes": notes})
    style["desc"] = describe(style)
    return style


def presets() -> list[dict]:
    return [normalize(copy.deepcopy(p)) for p in PRESETS.values()]
