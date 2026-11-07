"""섹션 구성: 표준 서식(늘) + 자료에 맞는 업무별 섹션(추천) + 사람이 더한 섹션.

- 표준 서식: config.yaml handover.sections — '사무 인계·인수서' 항목. 모든 프로젝트에 들어간다(화면에서 끌 수 있다).
- 업무별 섹션: config.yaml handover.optional_sections — 계약·위원회·정보시스템처럼 업무에 따라 있거나 없는 항목.
  올린 문서의 파일 이름·제목 줄·본문에서 단서 낱말을 찾아 추천한다. AI·인터넷을 쓰지 않아 내부망·GPU 없는 PC 에서도 같다.
- 프로젝트마다 projects.section_plan 에 저장한다: {"chosen": true, "on": [...], "off": [...], "custom": [{key, title, keywords}]}
  사람이 저장하기 전(chosen 없음)에는 자료가 바뀔 때마다 추천을 다시 계산한다.
"""
from __future__ import annotations

import hashlib
import math
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Document, Project, Segment
from ..settings import HandoverSectionCfg, get_settings

AUTO_MAX = 4          # 추천으로 저절로 켜는 섹션 수(섹션마다 AI 호출·검토 부담이 늘어난다)
MENTIONS_PER_DOC = 2  # 본문에 이만큼 나와야 그 문서를 근거로 센다(한 번 스친 낱말은 세지 않는다)
MIN_DOCS = 2
MAX_DOCS_NEEDED = 8   # 문서가 아주 많아도 이만큼이면 충분한 근거로 본다
MIN_SHARE = 0.12
MAX_CUSTOM = 10
FALLBACK_GROUP = "경험·기타"
CUSTOM_GROUP = "직접 추가"

_cache: dict[tuple, dict] = {}


def catalog() -> list[HandoverSectionCfg]:
    h = get_settings().handover
    return [*h.sections, *h.optional_sections]


def _plan(project: Project) -> dict:
    """저장된 구성(옮기기 파일로 들어온 값일 수 있어 모양을 맞춘다)."""
    raw = project.section_plan if isinstance(project.section_plan, dict) else {}
    lists = {k: [x for x in raw.get(k) or [] if isinstance(x, str)] if isinstance(raw.get(k), list) else [] for k in ("on", "off")}
    custom = [c for c in raw.get("custom") or [] if isinstance(c, dict) and c.get("key") and c.get("title")] if isinstance(raw.get("custom"), list) else []
    return {"chosen": bool(raw.get("chosen")), "custom": custom} | lists


def custom_sections(project: Project) -> list[HandoverSectionCfg]:
    out = []
    for c in _plan(project).get("custom", []):
        words = c.get("keywords") or [c["title"]]
        out.append(HandoverSectionCfg(
            key=c["key"], title=c["title"], builder="cue", core=False, group=CUSTOM_GROUP, cpu="rules", after="tips", max_items=10,
            desc="직접 더한 섹션 — 적은 낱말이 든 문장을 자료에서 모읍니다.", queries=[c["title"], *words], cues=words,
            guide=f"'{c['title']}'에 관한 내용을 자료에서 찾아 항목으로 정리하세요. 근거가 없으면 items 를 비우세요."))
    return out


def all_sections(project: Project) -> list[HandoverSectionCfg]:
    """이 프로젝트가 쓸 수 있는 모든 섹션을 문서 순서로(표준 서식 사이에 업무별 섹션을 끼운다)."""
    h = get_settings().handover
    ordered = list(h.sections)
    keys = [s.key for s in ordered]
    for s in [*h.optional_sections, *custom_sections(project)]:
        at = keys.index(s.after) + 1 if s.after in keys else len(ordered)
        while at < len(ordered) and not ordered[at].core:  # 같은 자리에 끼우는 섹션은 적은 순서대로
            at += 1
        ordered.insert(at, s)
        keys.insert(at, s.key)
    return ordered


def order_keys(project: Project) -> list[str]:
    return [s.key for s in all_sections(project)]


def _signal_re(sec: HandoverSectionCfg) -> re.Pattern | None:
    words = [w for w in sec.signals if len(w) >= 2]
    return re.compile("|".join(re.escape(w).replace(r"\ ", r"\s*") for w in words)) if words else None


def evidence(db: Session, project: Project) -> dict[str, dict]:
    """업무별 섹션마다 단서가 있는 문서를 센다: {key: {docs, strong, samples}}. 문서·세그먼트가 그대로면 다시 세지 않는다."""
    n, last, stamp = db.execute(select(func.count(Document.id), func.max(Document.id), func.max(Document.processed_at))
                                .where(Document.project_id == project.id, Document.status == "done")).one()
    sig = (project.id, n, last, str(stamp))
    if sig in _cache:
        return _cache[sig]
    sections = [(s.key, _signal_re(s)) for s in get_settings().handover.optional_sections]
    sections = [(k, rx) for k, rx in sections if rx]
    names = dict(db.execute(select(Document.id, Document.rel_path)
                            .where(Document.project_id == project.id, Document.status == "done")).all())
    strong: dict[str, set[int]] = {k: set() for k, _ in sections}
    mentions: dict[str, dict[int, int]] = {k: {} for k, _ in sections}
    for did, path in names.items():
        for k, rx in sections:
            if rx.search(path):
                strong[k].add(did)
    rows = db.execute(select(Segment.document_id, Segment.kind, Segment.text)
                      .join(Document, Document.id == Segment.document_id)
                      .where(Document.project_id == project.id, Document.status == "done"))
    for did, kind, text in rows:
        if not text:
            continue
        for k, rx in sections:
            found = len(rx.findall(text))
            if not found:
                continue
            if kind == "heading":
                strong[k].add(did)
            mentions[k][did] = mentions[k].get(did, 0) + found
    out = {}
    for k, _ in sections:
        hit = strong[k] | {d for d, c in mentions[k].items() if c >= MENTIONS_PER_DOC}
        first = sorted(hit, key=lambda d: (d not in strong[k], -mentions[k].get(d, 0)))[:3]
        out[k] = {"docs": len(hit), "strong": len(strong[k]), "samples": [names[d].rsplit("/", 1)[-1] for d in first]}
    out["__total__"] = {"docs": n}
    if len(_cache) > 64:
        _cache.clear()
    _cache[sig] = out
    return out


def recommended(db: Session, project: Project) -> list[str]:
    """자료에 충분한 근거가 있는 업무별 섹션(근거 많은 순, 최대 AUTO_MAX 개)."""
    ev = evidence(db, project)
    total = ev.get("__total__", {}).get("docs", 0)
    if not total:
        return []
    need = min(max(MIN_DOCS, math.ceil(MIN_SHARE * total)), MAX_DOCS_NEEDED)
    hits = [(k, v) for k, v in ev.items() if k != "__total__" and (v["docs"] >= need or (total <= 5 and v["strong"]))]
    hits.sort(key=lambda kv: (-kv[1]["docs"], -kv[1]["strong"]))
    return [k for k, _ in hits[:AUTO_MAX]]


def resolve(db: Session, project: Project) -> list[HandoverSectionCfg]:
    """이번에 만들 섹션(문서 순서)."""
    plan = _plan(project)
    if plan.get("chosen"):
        on, off = set(plan.get("on", [])) | {c["key"] for c in plan.get("custom", [])}, set(plan.get("off", []))
        return [s for s in all_sections(project) if s.key not in off and (s.core or s.key in on)]
    auto = set(recommended(db, project))
    return [s for s in all_sections(project) if s.core or s.key in auto]


def explicitly_on(project: Project) -> set[str]:
    """사람이 고른 섹션: 근거가 없어도 빈 칸('누락')으로 남긴다. 추천으로 켠 섹션은 항목이 없으면 뺀다."""
    plan = _plan(project)
    return set(plan.get("on", [])) | {c["key"] for c in plan.get("custom", [])} if plan.get("chosen") else set()


def section_info(project: Project) -> dict[str, dict]:
    """화면이 섹션을 묶고 설명하는 데 쓰는 값(지금 꺼져 있어도 내용에 남은 섹션이 있을 수 있어 전부)."""
    return {s.key: {"title": s.title, "group": s.group or FALLBACK_GROUP, "desc": s.desc, "builder": s.builder, "core": s.core}
            for s in all_sections(project)}


def describe(db: Session, project: Project) -> dict:
    """[섹션 구성] 창에 보일 목록."""
    plan = _plan(project)
    ev = evidence(db, project)
    rec = set(recommended(db, project))
    active = {s.key for s in resolve(db, project)}
    custom = {c["key"]: c for c in plan.get("custom", [])}
    rows = []
    for s in all_sections(project):
        e = ev.get(s.key) or {}
        rows.append({"key": s.key, "title": s.title, "group": s.group or FALLBACK_GROUP, "desc": s.desc, "core": s.core,
                     "custom": s.key in custom, "keywords": custom.get(s.key, {}).get("keywords", []), "mode": s.mode,
                     "on": s.key in active, "recommended": s.key in rec, "docs": e.get("docs", 0), "samples": e.get("samples", [])})
    return {"sections": rows, "chosen": bool(plan.get("chosen")), "total_docs": ev.get("__total__", {}).get("docs", 0)}


def custom_key(title: str) -> str:
    return "custom-" + hashlib.sha256(title.encode("utf-8")).hexdigest()[:8]


def save(project: Project, on: list[str], off: list[str], custom: list[dict]) -> None:
    """화면에서 고른 구성을 저장한다. 표준 서식은 off 로, 업무별 섹션은 on 으로 적는다."""
    cleaned, seen = [], set()
    for c in custom[:MAX_CUSTOM]:
        title = re.sub(r"\s+", " ", str(c.get("title") or "")).strip()[:40]
        if len(title) < 2 or title in seen:
            continue
        seen.add(title)
        words = [re.sub(r"\s+", " ", str(w)).strip()[:30] for w in (c.get("keywords") or [])]
        cleaned.append({"key": custom_key(title), "title": title, "keywords": [w for w in words if len(w) >= 2][:10] or [title]})
    known = {s.key: s for s in catalog()}
    project.section_plan = {
        "chosen": True,
        "on": [k for k in dict.fromkeys(on) if k in known and not known[k].core],
        "off": [k for k in dict.fromkeys(off) if k in known and known[k].core],
        "custom": cleaned,
    }
