"""작성 규칙(스킬): 기관의 문서 작성 규칙을 SKILL.md 한 장으로 적어 두면 AI 기능이 그 규칙대로 쓴다.

SKILL.md 는 머리말(--- 사이, YAML) + 본문(마크다운)이다. 머리말의 name · description 은 Claude 스킬과 같고, 나머지는 이 앱의 덧붙임이다.

    ---
    name: 공문서 보고서 작성 규칙
    description: 보고서·계획서 초안을 쓸 때 쓴다. 개조식 · 「」 법령 표기 · '26. 연도 표기 · 표 구성.
    tasks: [qa]                         # (선택) 늘 쓰는 기능 — TASKS
    keywords: [보고서, 계획서]           # (선택) 요청·질문에 이 낱말이 있으면 쓴다
    fix: [date_dots, short_year]         # (선택) AI 없이도 글을 고쳐 쓰는 규칙 — FIXES
    ---
    ## 규칙
    - 문장은 개조식으로 끝맺는다(~함, ~임).
    ## 예시
    - 고치기 전: 교육을 운영합니다.
    - 고친 뒤: 교육 운영함

쓰는 곳과 세 환경:
  · AI 없음(내부망): 규칙 문장을 읽을 AI 가 없다. fix 에 적은 규칙만 질의응답의 답과 내려받는 한글·마크다운 문서(tasks 에 export)에 적용한다.
  · 작은 모델(이 PC 바로 실행 · 문맥이 짧은 LLM 서버): 규칙 줄(- …)만 짧게 주고 채운 예시 하나를 붙인다 — 작은 모델은 틀보다 예를 따른다.
    지키지 못한 것은 fix 가 고친다.
  · 외부 API · 문맥이 긴 LLM 서버: 본문을 길이 한도 안에서 그대로 준다.
고친 글은 저장한 인수인계서·매뉴얼에 넣지 않는다 — 출처 대조(원문 검증)가 읽는 문장은 그대로 두고, 보이는 답과 내려받는 문서에만 적용한다.
기본 규칙은 이 폴더의 builtin/<이름>/SKILL.md, 사용자가 올린 규칙과 켜고 끈 상태는 DB(app_settings).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .. import state
from ..settings import get_settings

log = logging.getLogger(__name__)
BUILTIN_DIR = Path(__file__).parent / "builtin"
USER_KEY, ENABLED_KEY = "skills.user", "skills.enabled"
MAX_TEXT, MAX_USER = 20000, 30
TASKS = {"draft": "인수인계서 초안", "manual": "업무매뉴얼", "qa": "질의응답·도우미", "export": "한글·마크다운 내려받기"}
# AI 에게 줄 규칙 글의 길이 한도(글자). 작은 모델은 입력이 길면 지시를 놓치고 근거를 덜 읽는다
BUDGETS = {"api": 3500, "server": 1800, "server_small": 900, "local": 600}
# 머리말에 'JSON' 같은 형식 이름을 넣지 않는다 — 작은 모델(EXAONE 2.4B)은 줄 글로 답할 자리에서도 그 말을 보고 JSON 으로 감쌌다(측정)
HEAD = ("[작성 규칙] 아래 규칙은 글의 표현(끝맺음 · 표기 · 짜임)에만 씁니다. 답하는 형식과 근거 번호([E1]) 붙이기는 위 지시를 그대로 따르고, "
        "규칙을 지키려고 근거에 없는 내용을 더하지 않습니다.")


@dataclass
class Skill:
    slug: str
    name: str
    description: str = ""
    tasks: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    fix: list[str] = field(default_factory=list)
    body: str = ""
    text: str = ""
    source: str = "user"  # builtin | user
    enabled: bool = True

    def rules(self) -> list[str]:
        """본문의 규칙 줄(- · * · 1.) — 예시 묶음은 빼고."""
        out, section = [], ""
        for line in self.body.splitlines():
            s = line.strip()
            if s.startswith("#"):
                section = s.lstrip("#").strip()
                continue
            if "예시" in section or "예)" in section:
                continue
            m = re.match(r"^(?:[-*•]|\d{1,2}[.)])\s+(.+)$", s)
            if m:
                out.append(m.group(1).strip())
        return out

    def examples(self) -> list[str]:
        """예시 묶음의 줄(고치기 전 · 고친 뒤)."""
        out, on = [], False
        for line in self.body.splitlines():
            s = line.strip()
            if s.startswith("#"):
                on = "예시" in s
                continue
            if on and (m := re.match(r"^(?:[-*•]|\d{1,2}[.)])\s+(.+)$", s)):
                out.append(m.group(1).strip())
        return out

    def out(self) -> dict:
        return {"slug": self.slug, "name": self.name, "description": self.description, "tasks": self.tasks, "keywords": self.keywords,
                "fix": self.fix, "source": self.source, "enabled": self.enabled, "rules": len(self.rules()), "chars": len(self.body)}


class SkillError(ValueError):
    """SKILL.md 를 읽지 못함 — 화면에 그대로 보일 문장."""


# ───────────────────────── 읽기 ─────────────────────────

def _slug(name: str) -> str:
    s = re.sub(r"[^0-9A-Za-z가-힣]+", "-", name.strip()).strip("-").lower()
    return s[:40] or "skill"


def _words(v) -> list[str]:
    if isinstance(v, str):
        v = [x for x in re.split(r"[,\n]", v)]
    if not isinstance(v, list):
        return []
    return [str(x).strip()[:30] for x in v if str(x).strip()][:30]


def parse(text: str, source: str = "user", slug: str = "") -> Skill:
    """SKILL.md 글 → Skill. 머리말이 없으면 첫 제목(#)을 이름으로 쓴다."""
    text = (text or "").replace("\r\n", "\n").lstrip("﻿")
    if len(text) > MAX_TEXT:
        raise SkillError(f"SKILL.md 가 너무 깁니다({MAX_TEXT:,}글자까지). 규칙은 짧을수록 작은 모델이 잘 지킵니다.")
    meta: dict = {}
    body = text
    m = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.S)
    if m:
        try:
            meta = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError as e:
            raise SkillError(f"머리말(--- 사이)을 읽지 못했습니다: {str(e).splitlines()[0]}") from e
        if not isinstance(meta, dict):
            raise SkillError("머리말(--- 사이)은 'name: …' 처럼 '이름: 값' 줄이어야 합니다.")
        body = text[m.end():]
    name = str(meta.get("name") or "").strip()
    if not name and (h := re.search(r"^#\s+(.+)$", body, re.M)):
        name = h.group(1).strip()
    if not name:
        raise SkillError("이름이 없습니다. 머리말에 'name: 규칙 이름' 을 적어 주세요.")
    if not body.strip():
        raise SkillError("본문에 규칙이 없습니다. '- 문장은 개조식으로 끝맺는다' 처럼 한 줄에 하나씩 적어 주세요.")
    tasks = [t for t in _words(meta.get("tasks")) if t in TASKS]
    fixes = [f for f in _words(meta.get("fix")) if f in FIXES]
    enabled = meta.get("enabled", True)
    return Skill(slug=slug or _slug(str(meta.get("slug") or name)), name=re.sub(r"[\x00-\x1f<>]", "", name)[:60],
                 description=re.sub(r"[\x00-\x1f<>]", " ", str(meta.get("description") or "")).strip()[:400],
                 tasks=tasks, keywords=_words(meta.get("keywords")), fix=fixes, body=body.strip(), text=text, source=source,
                 enabled=bool(enabled) if isinstance(enabled, bool) else True)


def _builtin() -> list[Skill]:
    out = []
    for f in sorted(BUILTIN_DIR.glob("*/SKILL.md")):
        try:
            out.append(parse(f.read_text(encoding="utf-8"), "builtin", f.parent.name))
        except (OSError, SkillError) as e:
            log.warning("기본 작성 규칙을 읽지 못함(%s): %s", f, e)
    return out


def _read(key: str) -> dict:
    """DB 의 규칙 값. 읽지 못하면(DB 없이 도는 스크립트 등) 기본 규칙만 쓴다 — 규칙 때문에 AI 기능이 멈추지 않게."""
    if not state.enabled():
        return {}
    try:
        v = state.get_value(key, {})
    except Exception as e:  # noqa: BLE001
        log.warning("작성 규칙 설정을 읽지 못함(%s): %s", key, e)
        return {}
    return v if isinstance(v, dict) else {}


def _user_texts() -> dict[str, str]:
    return _read(USER_KEY)


def _enabled_map() -> dict[str, bool]:
    return _read(ENABLED_KEY)


def all_skills() -> list[Skill]:
    """기본 규칙 + 올린 규칙. 켜고 끈 상태(화면)를 머리말의 enabled 보다 앞에 둔다."""
    on = _enabled_map()
    skills = _builtin()
    names = {s.slug for s in skills}
    for slug, text in _user_texts().items():
        if slug in names:
            continue
        try:
            skills.append(parse(text, "user", slug))
        except SkillError as e:
            log.warning("작성 규칙 %s 를 읽지 못함: %s", slug, e)
    for s in skills:
        if s.slug in on:
            s.enabled = bool(on[s.slug])
    return skills


def get(slug: str) -> Skill | None:
    return next((s for s in all_skills() if s.slug == slug), None)


# ───────────────────────── 저장 ─────────────────────────

def save(text: str, slug: str = "") -> Skill:
    """올린·고친 SKILL.md 를 저장한다. 기본 규칙과 같은 이름이면 거절(기본 규칙은 켜고 끄기만)."""
    sk = parse(text, "user", slug)
    base = _builtin()
    if sk.slug in {s.slug for s in base} or _norm(sk.name) in {_norm(s.name) for s in base}:
        raise SkillError("같은 이름의 기본 규칙이 있습니다. name 을 바꿔 새 규칙으로 저장해 주세요(기본 규칙은 켜고 끌 수 있습니다).")
    users = _user_texts()
    if sk.slug not in users and len(users) >= MAX_USER:
        raise SkillError(f"작성 규칙은 {MAX_USER}개까지 둘 수 있습니다. 쓰지 않는 규칙을 지워 주세요.")
    users[sk.slug] = text.replace("\r\n", "\n")
    state.set_value(USER_KEY, users)
    return get(sk.slug) or sk


def set_enabled(slug: str, on: bool) -> None:
    m = _enabled_map()
    m[slug] = bool(on)
    state.set_value(ENABLED_KEY, m)


def delete(slug: str) -> bool:
    users = _user_texts()
    if slug not in users:
        return False
    users.pop(slug)
    state.set_value(USER_KEY, users)
    m = _enabled_map()
    if m.pop(slug, None) is not None:
        state.set_value(ENABLED_KEY, m)
    return True


# ───────────────────────── 고르기 · AI 에게 주기 ─────────────────────────

def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def pick(task: str, query: str = "", skills: list[Skill] | None = None) -> list[Skill]:
    """이 기능에서 쓸 규칙: 켜진 것 가운데 tasks 에 그 기능이 있거나, 요청·질문에 keywords 낱말이 있는 것.
    낱말 맞추기는 띄어쓰기를 무시한다('결과 보고' = '결과보고'). 내려받기(export)는 tasks 로만 고른다."""
    q = _norm(query)
    out = []
    for s in skills if skills is not None else all_skills():
        if not s.enabled:
            continue
        if task in s.tasks or (task != "export" and q and any(_norm(k) and _norm(k) in q for k in s.keywords)):
            out.append(s)
    return out


def budget(profile_key: str | None) -> int:
    """AI 에게 줄 규칙 글의 한도(글자). 이 PC 모델 · 문맥이 짧은 LLM 서버는 짧게."""
    if not profile_key or profile_key == "none":
        return 0
    prof = get_settings().llm.profiles.get(profile_key)
    if prof is None or prof.provider == "none":
        return 0
    if prof.provider == "local":
        return BUDGETS["local"]
    if prof.kind == "server":
        return BUDGETS["server"] if prof.max_context >= 12000 else BUDGETS["server_small"]
    return BUDGETS["api"]


def block(skills: list[Skill], limit: int) -> str:
    """AI 에게 줄 규칙 글. 한도가 넉넉하면 본문 그대로, 짧으면 규칙 줄과 예시 하나만(작은 모델은 채운 예를 따른다)."""
    if not skills or limit <= 0:
        return ""
    parts, room = [HEAD], limit - len(HEAD)
    share = max(room // len(skills), 200)
    for s in skills:
        head = f"■ {s.name}" + (f" — {s.description}" if s.description and limit >= 1500 else "")
        if limit >= 1500 and len(s.body) + len(head) <= share:
            parts.append(f"{head}\n{s.body}")
            continue
        lines, used = [head], len(head)
        ex = s.examples()
        ex_text = "예) " + " → ".join(re.sub(r"^(고치기 전|고친 뒤)\s*[:：]\s*", "", e) for e in ex[:2]) if ex else ""
        keep = share - (len(ex_text) + 1 if ex_text else 0)
        for r in s.rules():
            line = f"- {r}"
            if used + len(line) + 1 > keep:
                break
            lines.append(line)
            used += len(line) + 1
        if ex_text and used + len(ex_text) + 1 <= share:
            lines.append(ex_text)
        parts.append("\n".join(lines))
    return "\n\n".join(parts)[: max(limit, 0)]


def system(base: str, task: str, profile_key: str | None, query: str = "") -> tuple[str, list[Skill]]:
    """시스템 지시에 이 기능의 작성 규칙을 덧붙인다. 규칙은 끝에 둔다 — 앞부분이 같아야 상용 API 의 프롬프트 캐시가 맞는다."""
    skills = pick(task, query)
    extra = block(skills, budget(profile_key))
    return (f"{base}\n\n{extra}" if extra else base), skills


def extra_chars(task: str, profile_key: str | None, query: str = "") -> int:
    """규칙 글이 차지하는 글자 수 — 근거 몫(문맥)에서 뺀다."""
    return len(block(pick(task, query), budget(profile_key)))


# ───────────────────────── 고쳐 쓰기(AI 없이) ─────────────────────────

_SYL0, _SYLN = 0xAC00, 11172
J_N, J_B, J_M, J_SS = 4, 17, 16, 20  # 받침 ㄴ ㅂ ㅁ ㅆ


def _jong(ch: str) -> int:
    c = ord(ch) - _SYL0
    return c % 28 if 0 <= c < _SYLN else -1


def _with_jong(ch: str, j: int) -> str:
    c = ord(ch) - _SYL0
    return chr(_SYL0 + c - c % 28 + j)


def _end_gaejosik(core: str) -> str | None:
    """문장 끝 '합니다·입니다·한다·있다' → '함·임·함·있음'. 바꿀 수 없으면 None."""
    if len(core) < 3:
        return None
    if core.endswith("습니다"):
        return core[:-3] + "음"
    if core.endswith("니다") and _jong(core[-3]) == J_B:
        return core[:-3] + _with_jong(core[-3], J_M)
    if core.endswith("다"):
        c = core[-2]
        if core.endswith("아니다"):
            return core[:-2] + "님"
        if c == "하":  # 필요하다 · 가능하다
            return core[:-2] + "함"
        if _jong(c) == J_N:
            return core[:-2] + _with_jong(c, J_M)
        if _jong(c) == J_SS or c in "없":
            return core[:-1] + "음"
        if c == "이" and _jong(c) == 0:
            return core[:-2] + "임"
    return None


_SENT = re.compile(r"^(.*?)((?:\s*\[E\d+\])*)\s*([.。])?\s*$", re.S)


def gaejosik(text: str) -> str:
    """개조식 끝맺음: 문장 끝의 '~합니다.' · '~입니다.' · '~한다.' 를 '~함' · '~임' 으로, 줄 끝 마침표는 뺀다. 근거 번호([E3])는 지킨다."""
    out = []
    for line in (text or "").split("\n"):
        # '…합니다. [E1]' 처럼 마침표 뒤에 붙인 근거 번호는 마침표 앞으로 — 끝맺음을 찾을 수 있게
        line = re.sub(r"([.。])((?:\s*\[E\d+\])+)(?=\s|$)", r"\2\1", line)
        pieces = re.split(r"(?<=[.。])(\s+)", line)
        sents, seps = pieces[0::2], pieces[1::2]
        new = []
        for i, sent in enumerate(sents):
            m = _SENT.match(sent)
            core, marks, dot = (m.group(1), m.group(2), m.group(3)) if m else (sent, "", "")
            changed = _end_gaejosik(core.rstrip())
            if changed is None:
                new.append(sent)
                continue
            if i and core.strip() in ("입니다", "이다"):  # '11. 5. 입니다' — 날짜 점에서 끊긴 말은 앞에 붙인다(11. 5.임)
                seps[i - 1] = ""
            last = i == len(sents) - 1
            new.append(changed + marks + ("" if last or not dot else dot))
        rebuilt = "".join(x for pair in zip(new, [*seps, ""]) for x in pair)
        out.append(rebuilt)
    return "\n".join(out)


def short_year(text: str) -> str:
    """연도 줄임: '2026년' → ''26년' · '2026. 3. 15.' → ''26. 3. 15.' (파일 이름의 2026_ 같은 숫자는 그대로)."""
    text = re.sub(r"(?<![\d'’.])20(\d{2})(?=년)", r"'\1", text or "")
    return re.sub(r"(?<![\d'’.])20(\d{2})\.(?=\s*\d{1,2}\.)", r"'\1.", text)


def date_dots(text: str) -> str:
    """날짜는 점으로: '2026-03-15' · '2026년 3월 15일' → '2026. 3. 15.' · '3월 15일' → '3. 15.'."""
    t = re.sub(r"(?<!\d)(20\d{2})-(\d{1,2})-(\d{1,2})(?!\d)", lambda m: f"{m[1]}. {int(m[2])}. {int(m[3])}.", text or "")
    t = re.sub(r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일", lambda m: f"{m[1]}. {int(m[2])}. {int(m[3])}.", t)
    t = re.sub(r"(20\d{2})년\s*(\d{1,2})월(?!\s*\d)", lambda m: f"{m[1]}. {int(m[2])}.", t)
    return re.sub(r"(?<![\d.])(\d{1,2})월\s*(\d{1,2})일", lambda m: f"{int(m[1])}. {int(m[2])}.", t)


_LAW_END = r"(?:법|법률|시행령|시행규칙|조례|규칙|규정|지침|훈령|예규|고시|계획|방침)"


def law_brackets(text: str) -> str:
    """따옴표로 묶은 법령·계획 이름을 「」로: ''개인정보 보호법'' → '「개인정보 보호법」'.
    따옴표 없는 이름은 어디서 시작하는지 글자만으로 알 수 없어 고치지 않는다(AI 에게 주는 규칙이 맡는다)."""
    t = re.sub(rf"[\"'“‘]([^\"'“”‘’\n]{{2,40}}?{_LAW_END})[\"'”’]", r"「\1」", text or "")
    return re.sub(r"」(?=제\s*\d+\s*조)", "」 ", t)


_ROMAN = "Ⅰ Ⅱ Ⅲ Ⅳ Ⅴ Ⅵ Ⅶ Ⅷ Ⅸ Ⅹ Ⅺ Ⅻ".split()
_BULLET = re.compile(r"^([*\-•+·]|\d{1,2}[.)])\s+(.+)$")
_MARKS = ["□", "○", "-", "·"]


def outline(text: str) -> str:
    """마크다운 목록·제목을 개조식 기호로: '## 제목'·'**1. 개요**' → 'Ⅰ. 개요', 목록은 들여쓰기 단계마다 □ → ○ → - → ·.
    작은 모델은 □ ○ 대신 마크다운(** · * 목록)을 쓰는 일이 많고, 화면은 마크다운을 그리지 않아 ** 가 그대로 보인다.
    맨 처음 제목은 문서 제목으로 두고, 코드 울타리(```)는 뺀다."""
    out, n, first = [], 0, True
    stack: list[int] = []  # 목록의 들여쓰기 폭들 — 2칸이든 4칸이든 한 단계로 센다
    for raw in (text or "").split("\n"):
        line = raw.replace("\t", "    ").rstrip()
        s = line.strip()
        if s.startswith("```"):
            continue
        if not s:
            out.append("")
            continue
        width = len(line) - len(line.lstrip(" "))
        bold_only = re.fullmatch(r"\*\*(.+?)\*\*:?", s) or re.fullmatch(r"(\d{1,2}[.)]\s+)\*\*(.+?)\*\*:?", s)
        plain = s.replace("**", "").replace("__", "")
        head = re.match(r"^#{1,6}\s+(.+)$", plain)
        if head or (bold_only and width == 0):
            stack = []
            title = re.sub(r"^(\d{1,2}[.)]|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\.)\s*", "", (head.group(1) if head else plain).strip()).rstrip(":")
            if first:
                out.append(title)
            else:
                out.append(f"{_ROMAN[n] if n < len(_ROMAN) else n + 1}. {title}")
                n += 1
            first = False
            continue
        first = False
        m = _BULLET.match(plain)
        if m:
            while stack and stack[-1] > width:
                stack.pop()
            if not stack or stack[-1] < width:
                stack.append(width)
            depth = min(len(stack) - 1, 3)
            out.append("  " * depth + f"{_MARKS[depth]} {m.group(2).strip()}")
        else:
            if width == 0:
                stack = []
            out.append(plain)
    return "\n".join(out).strip("\n")


FIXES = {"outline": ("마크다운 목록·제목을 Ⅰ. □ ○ - 로", outline), "date_dots": ("날짜를 점으로(2026. 3. 15.)", date_dots),
         "law_brackets": ("따옴표 친 법령·계획 이름을 「」로", law_brackets), "short_year": ("연도 줄임('26.)", short_year),
         "gaejosik": ("개조식 끝맺음(~함 · ~임)", gaejosik)}
# 짜임 → 날짜를 점으로 → 따옴표 이름 → 연도 줄임 → 끝맺음(앞의 것이 뒤의 것이 볼 글을 정리한다)
ORDER = ["outline", "date_dots", "law_brackets", "short_year", "gaejosik"]


def fix(text: str, skills: list[Skill]) -> str:
    """규칙들의 fix 를 정한 차례대로 적용한다."""
    want = {f for s in skills for f in s.fix}
    for name in ORDER:
        if name in want and text:
            text = FIXES[name][1](text)
    return text


def fix_by(text: str, slugs: list[str] | None) -> str:
    if not slugs:
        return text
    by = {s.slug: s for s in all_skills()}
    return fix(text, [by[s] for s in slugs if s in by])


def fix_handover(content: dict) -> dict:
    """내려받기용 인수인계서: 항목 글만 고쳐 쓴 사본(저장한 내용은 그대로)."""
    skills = pick("export")
    if not skills or not any(s.fix for s in skills):
        return content
    secs = []
    for sec in content.get("sections", []):
        secs.append({**sec, "items": [{**it, "text": fix(it.get("text", ""), skills)} for it in sec.get("items", [])]})
    return {**content, "sections": secs}


def fix_manual(m: dict) -> dict:
    """내려받기용 업무매뉴얼 사본."""
    skills = pick("export")
    if not skills or not any(s.fix for s in skills):
        return m
    f = lambda t: fix(t or "", skills)  # noqa: E731
    return {**m, "summary": f(m.get("summary")),
            "first_week": [{**s, "title": f(s.get("title")), "text": f(s.get("text"))} for s in m.get("first_week", [])],
            "monthly": [{**mo, "tasks": [{**s, "title": f(s.get("title")), "text": f(s.get("text"))} for s in mo.get("tasks", [])]}
                        for mo in m.get("monthly", [])],
            "faq": [{**q, "q": f(q.get("q")), "a": f(q.get("a"))} for q in m.get("faq", [])]}


TEMPLATE = """---
name: 우리 기관 보고서 작성 규칙
description: 보고서·계획서·결과 보고 초안을 쓸 때 쓴다. (언제 쓰는 규칙인지 한두 문장으로)
tasks: []
keywords: [보고서, 계획서, 결과 보고]
fix: [date_dots, short_year, gaejosik]
---
# 우리 기관 보고서 작성 규칙

## 문장
- 문장은 개조식으로 끝맺는다(~함, ~임, ~예정).
- 한 줄에 한 가지 내용만 적는다.

## 예시
- 고치기 전: 2026년 3월 15일까지 점검합니다.
- 고친 뒤: '26. 3. 15.까지 점검함
"""
