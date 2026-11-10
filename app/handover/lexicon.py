"""업무 의미 사전: 사용자가 묻는 말과 업무자료가 쓰는 말을 업무 의미(카테고리)로 잇는다. AI 를 쓰지 않는다.

· 카테고리 — 질문 표현(사용자가 묻는 말) · 자료 표현(자료가 같은 뜻을 쓰는 말) · 넓혀 찾을 검색어 · 연관 카테고리 ·
  인수인계서에서 먼저 볼 섹션 · AI 에게 알려 줄 정리 방식. 목록 순서가 우선순위다(앞의 것이 주 의도).
· 상태 표현 — 근거 문장이 완료·대기·지연·확인 필요·정기·예정 가운데 무엇으로 적혔는지(업무 신호). AI 없이 답할 때
  묶어 보이고, '할 일'을 묻는 질문에서 완료로 적힌 일을 뒤로 미룬다.
· 비슷한 말(질문 낱말 → 자료 표현) · 주제가 아닌 말(질문에서 주제로 세지 않는 말).

기본값은 lexicon.json, 관리자 화면에서 고친 것은 DB(app_settings 'lexicon')에 카테고리·상태 단위로 따로 두고 그 위에 덮는다
— 고치지 않은 것은 기본 사전이 바뀌면 새 값을 따른다. 사전은 검색어를 넓히고 근거의 순서를 정하는 데만 쓰며
날짜·담당자·완료 여부 같은 사실을 정하지 않는다(답의 근거는 늘 원문).
표현 문법: 띄어 쓴 자리는 붙여 써도 맞는다('해야 할 일' = '해야할일'). 're:' 로 시작하면 정규식.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

BASE_PATH = Path(__file__).with_name("lexicon.json")
STATE_KEY = "lexicon"
MAX_EXPR = 200   # 목록 하나의 표현 수
MAX_LEN = 120    # 표현 하나의 글자 수
QUERY_PACK = 3   # 넓혀 찾을 검색어가 비어 있으면 자료 표현을 이만큼씩 묶어 한 번에 찾는다
_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
_FLAGS = ("enabled", "broad", "guide_with_topic", "skip_done")
_LISTS = ("user_expressions", "document_expressions", "search_queries", "related")

log = logging.getLogger(__name__)
_lock = threading.Lock()
_cache: Lexicon | None = None


class LexiconError(ValueError):
    """사전 값이 잘못됨(관리자 화면에 그대로 보인다)."""


def to_regex(expr: str) -> str:
    expr = expr.strip()
    if expr.startswith("re:"):
        return expr[3:]
    return r"\s*".join(re.escape(p) for p in expr.split())


def _compile(exprs: list[str]) -> re.Pattern | None:
    parts = [to_regex(e) for e in exprs if e.strip()]
    return re.compile("|".join(f"(?:{p})" for p in parts), re.I) if parts else None


def plain(exprs: list[str]) -> list[str]:
    """정규식이 아닌 표현(검색어로 묶거나 안내 글에 쓴다)."""
    return [e.strip() for e in exprs if e.strip() and not e.strip().startswith("re:")]


@dataclass
class Category:
    id: str
    label: str
    description: str = ""
    enabled: bool = True
    broad: bool = False             # 주제 없이 물으면 업무 전체에서 찾는다(넓힌 검색어 · 인수인계서 항목 먼저)
    guide_with_topic: bool = False  # 주제가 있는 질문에도 AI 에게 정리 방식을 알린다
    skip_done: bool = False         # 완료로 적힌 일은 뒤로 미룬다
    user_expressions: list[str] = field(default_factory=list)
    document_expressions: list[str] = field(default_factory=list)
    search_queries: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    sections: dict[str, float] = field(default_factory=dict)
    guide: str = ""
    cue: re.Pattern | None = None
    doc: re.Pattern | None = None

    def queries(self) -> list[str]:
        """넓혀 찾을 검색어: 따로 적은 것이 없으면 자료 표현을 QUERY_PACK 개씩 묶는다."""
        if self.search_queries:
            return [q for q in self.search_queries if q.strip()]
        words = plain(self.document_expressions)
        return [" ".join(words[i:i + QUERY_PACK]) for i in range(0, len(words), QUERY_PACK)]

    def guide_text(self) -> str:
        return self.guide.replace("{표현}", "'" + "·".join(plain(self.document_expressions)[:10]) + "'")

    def matched(self, text: str) -> str:
        """질문에 맞은 질문 표현(관리자 화면의 시험용)."""
        for e in self.user_expressions:
            if e.strip() and re.search(to_regex(e), text, re.I):
                return e
        return ""


@dataclass
class Status:
    id: str
    label: str
    expressions: list[str]
    rx: re.Pattern | None = None


@dataclass
class Lexicon:
    categories: list[Category]          # 쓰는 것만, 우선순위 순서
    labels: dict[str, str]
    statuses: list[Status]              # done 이 맨 앞(먼저 가린다)
    synonyms: dict[str, list[str]]
    ignore_words: frozenset[str]
    version: str
    _by_id: dict[str, Category] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._by_id = {c.id: c for c in self.categories}

    def category(self, key: str) -> Category | None:
        return self._by_id.get(key)

    def label(self, key: str) -> str:
        return self.labels.get(key, "일반 질문" if key == "general" else key)

    def is_done(self, text: str) -> bool:
        st = self.statuses[0] if self.statuses and self.statuses[0].id == "done" else None
        return bool(st and st.rx and st.rx.search(text))

    def status_of(self, text: str) -> Status | None:
        """근거 문장의 상태 표현(먼저 맞는 것 하나). 완료가 가장 먼저다 — '완료 필요'는 완료가 아니다(표현이 다르다)."""
        return next((s for s in self.statuses if s.rx and s.rx.search(text)), None)


# ───────────────────────── 읽기 · 합치기 ─────────────────────────

def base() -> dict:
    return json.loads(BASE_PATH.read_text(encoding="utf-8"))


def overrides() -> dict:
    from .. import state

    try:
        return state.get_value(STATE_KEY) or {}
    except Exception as e:  # noqa: BLE001 — DB 를 아직 못 쓰면(시작 중·스크립트) 기본 사전
        log.debug("업무 의미 사전 덮어쓰기를 읽지 못함: %s", e)
        return {}


def merged(over: dict | None = None) -> dict:
    """기본 사전 + 관리자가 고친 것. 카테고리마다 builtin(기본 사전에 있음)·changed(고침) 표시를 붙인다.
    직접 더한 카테고리는 맨 앞(먼저 살핀다) — 기본 카테고리보다 좁은 뜻으로 더하는 것이 보통이다."""
    b = base()
    over = overrides() if over is None else over
    cats = {c["id"]: c for c in over.get("categories") or [] if isinstance(c, dict) and c.get("id")}
    base_ids = {c["id"] for c in b["categories"]}
    out = [dict(c, builtin=False, changed=True) for cid, c in cats.items() if cid not in base_ids]
    for c in b["categories"]:
        o = cats.get(c["id"])
        out.append(dict(c, **{k: v for k, v in (o or {}).items() if k != "id"}, builtin=True, changed=bool(o)))
    sts = {s["id"]: s for s in over.get("statuses") or [] if isinstance(s, dict) and s.get("id")}
    statuses = [dict(s, **{k: v for k, v in (sts.get(s["id"]) or {}).items() if k != "id"}, changed=s["id"] in sts)
                for s in b["statuses"]]
    words_changed = "synonyms" in over or "ignore_words" in over
    return {"categories": out, "statuses": statuses, "synonyms": over.get("synonyms", b["synonyms"]),
            "ignore_words": over.get("ignore_words", b["ignore_words"]), "words_changed": words_changed}


def build(data: dict) -> Lexicon:
    cats, labels = [], {}
    for c in data["categories"]:
        labels[c["id"]] = c.get("label") or c["id"]
        if not c.get("enabled", True):
            continue
        cat = Category(id=c["id"], label=labels[c["id"]], description=c.get("description", ""),
                       **{k: bool(c.get(k, k == "enabled")) for k in _FLAGS},
                       **{k: list(c.get(k) or []) for k in _LISTS},
                       sections={str(k): float(v) for k, v in (c.get("sections") or {}).items()}, guide=c.get("guide", ""))
        cat.cue, cat.doc = _compile(cat.user_expressions), _compile(cat.document_expressions)
        if cat.cue is not None:
            cats.append(cat)
    statuses = [Status(s["id"], s.get("label") or s["id"], list(s.get("expressions") or [])) for s in data["statuses"]]
    for s in statuses:
        s.rx = _compile(s.expressions)
    statuses.sort(key=lambda s: s.id != "done")
    stamp = json.dumps({k: data[k] for k in ("categories", "statuses", "synonyms", "ignore_words")}, ensure_ascii=False, sort_keys=True)
    return Lexicon(categories=cats, labels=labels, statuses=statuses,
                   synonyms={str(k): [str(x) for x in v] for k, v in (data.get("synonyms") or {}).items()},
                   ignore_words=frozenset(str(w) for w in data.get("ignore_words") or []),
                   version=hashlib.sha256(stamp.encode("utf-8")).hexdigest()[:8])


def get() -> Lexicon:
    """지금 쓰는 사전(처음 한 번 읽고, 관리자 화면에서 고치면 invalidate 로 다시 읽는다)."""
    global _cache
    lex = _cache
    if lex is not None:
        return lex
    with _lock:
        if _cache is None:
            try:
                _cache = build(merged())
            except Exception as e:  # noqa: BLE001 — 고친 값이 깨졌어도 질의응답은 기본 사전으로 돈다
                log.warning("업무 의미 사전을 합치지 못해 기본 사전을 씁니다: %s", e)
                _cache = build(merged({}))
        return _cache


def invalidate() -> None:
    global _cache
    with _lock:
        _cache = None


# ───────────────────────── 고치기(관리자 화면) ─────────────────────────

def _clean_list(values, name: str, regex: bool = True) -> list[str]:
    out = []
    for v in values or []:
        v = " ".join(str(v).split())
        if not v:
            continue
        if len(v) > MAX_LEN:
            raise LexiconError(f"{name}: 표현 하나는 {MAX_LEN}자까지입니다('{v[:20]}…').")
        if regex:
            try:
                re.compile(to_regex(v))
            except re.error as e:
                raise LexiconError(f"{name}: 정규식 '{v}' 이(가) 잘못되었습니다({e}).") from None
        out.append(v)
    out = list(dict.fromkeys(out))
    if len(out) > MAX_EXPR:
        raise LexiconError(f"{name}: {MAX_EXPR}개까지 적을 수 있습니다.")
    return out


def clean_category(cid: str, body: dict, known: set[str], sections: set[str]) -> dict:
    if not _ID.match(cid):
        raise LexiconError("카테고리 ID 는 영문 소문자로 시작하는 영문·숫자·-·_ 2~40자입니다.")
    label = " ".join(str(body.get("label") or "").split())[:40]
    if not label:
        raise LexiconError("이름을 적으세요.")
    out = {"id": cid, "label": label, "description": " ".join(str(body.get("description") or "").split())[:200],
           **{k: bool(body.get(k, k == "enabled")) for k in _FLAGS},
           "user_expressions": _clean_list(body.get("user_expressions"), "질문 표현"),
           "document_expressions": _clean_list(body.get("document_expressions"), "자료 표현"),
           "search_queries": _clean_list(body.get("search_queries"), "넓혀 찾을 검색어", regex=False)[:10],
           "related": [r for r in dict.fromkeys(body.get("related") or []) if r in known and r != cid],
           "sections": {}, "guide": str(body.get("guide") or "").strip()[:1500]}
    if not out["user_expressions"]:
        raise LexiconError("질문 표현을 하나 이상 적으세요(이 말이 질문에 있으면 이 카테고리로 봅니다).")
    for k, v in (body.get("sections") or {}).items():
        if k in sections:
            try:
                out["sections"][k] = max(0.0, min(1.0, float(v)))
            except (TypeError, ValueError):
                raise LexiconError(f"섹션 '{k}' 의 비중은 0~1 사이 숫자입니다.") from None
    return out


def _save(over: dict) -> None:
    from .. import state

    build(merged(over))  # 합쳐서 깨지면 저장하지 않는다
    state.set_value(STATE_KEY, over or None)
    invalidate()


def save_category(cid: str, body: dict, sections: set[str]) -> None:
    over = copy.deepcopy(overrides())
    known = {c["id"] for c in merged(over)["categories"]}
    entry = clean_category(cid, body, known, sections)
    over["categories"] = [c for c in over.get("categories") or [] if c.get("id") != cid] + [entry]
    _save(over)


def reset_category(cid: str) -> None:
    """기본 카테고리는 기본값으로, 직접 더한 카테고리는 지운다."""
    over = copy.deepcopy(overrides())
    over["categories"] = [c for c in over.get("categories") or [] if c.get("id") != cid]
    if not over["categories"]:
        over.pop("categories")
    _save(over)


def save_status(sid: str, body: dict) -> None:
    if sid not in {s["id"] for s in base()["statuses"]}:
        raise LexiconError("없는 상태입니다.")
    label = " ".join(str(body.get("label") or "").split())[:30]
    exprs = _clean_list(body.get("expressions"), "상태 표현")
    if not label or not exprs:
        raise LexiconError("이름과 표현을 하나 이상 적으세요.")
    over = copy.deepcopy(overrides())
    over["statuses"] = [s for s in over.get("statuses") or [] if s.get("id") != sid] + [{"id": sid, "label": label, "expressions": exprs}]
    _save(over)


def reset_status(sid: str) -> None:
    over = copy.deepcopy(overrides())
    over["statuses"] = [s for s in over.get("statuses") or [] if s.get("id") != sid]
    if not over["statuses"]:
        over.pop("statuses")
    _save(over)


def save_words(synonyms: dict | None, ignore_words: list | None) -> None:
    syn = {}
    for k, v in (synonyms or {}).items():
        k = "".join(str(k).split())
        vals = _clean_list(v if isinstance(v, list) else [v], f"비슷한 말 '{k}'", regex=False)
        if k and vals:
            syn[k[:30]] = vals[:10]
    if len(syn) > 500:
        raise LexiconError("비슷한 말은 500개까지입니다.")
    ign = [w for w in _clean_list(ignore_words, "주제가 아닌 말", regex=False) if " " not in w][:MAX_EXPR * 2]
    over = copy.deepcopy(overrides())
    over["synonyms"], over["ignore_words"] = syn, ign
    _save(over)


def reset_words() -> None:
    over = copy.deepcopy(overrides())
    over.pop("synonyms", None)
    over.pop("ignore_words", None)
    _save(over)
