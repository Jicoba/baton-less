"""[5단계] 인수인계서 저장 · 검토 · 승인 · 게시 · 판(버전) 비교 · 복원.

상태: draft(초안) → in_review(검토 중) → approved(승인) → published(후임자에게 게시)
- 바뀔 때마다 handover_revisions 에 내용 전체를 남긴다(판 비교·복원의 기준).
- 승인·게시 뒤에 다시 고치면 검토 중으로 돌아가고, 후임자 화면은 마지막 게시판을 계속 보여 준다.
"""
from __future__ import annotations

import copy
import datetime as dt
import difflib

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Document, Handover, HandoverRevision, Project
from ..settings import get_settings
from .draft import FLAG_LABELS, SectionResult, new_id

STATUS_LABELS = {"draft": "초안", "in_review": "검토 중", "approved": "승인", "published": "게시"}
ACTION_LABELS = {"generate": "초안 생성", "save": "검토·수정 저장", "approve": "전임자 승인", "publish": "후임자에게 게시",
                 "reopen": "검토 다시 열기", "restore": "이전 판 복원"}
INFO_KEYS = ("org", "dept", "task", "predecessor", "successor", "date")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def get(db: Session, project_id: int) -> Handover | None:
    return db.scalar(select(Handover).where(Handover.project_id == project_id))


def default_info(project: Project) -> dict:
    return {"task": project.name, "date": dt.date.today().isoformat()}


def clean_info(info: dict | None) -> dict:
    return {k: str((info or {}).get(k, "") or "").strip()[:200] for k in INFO_KEYS}


def _revision(db: Session, h: Handover, action: str, author: str, comment: str = "") -> HandoverRevision:
    h.version_no += 1
    rev = HandoverRevision(handover_id=h.id, version_no=h.version_no, action=action, status=h.status,
                           author=(author or "")[:100], comment=comment or ACTION_LABELS.get(action, action),
                           content=copy.deepcopy(h.content))
    db.add(rev)
    return rev


def _section_dict(r: SectionResult) -> dict:
    return {"key": r.key, "title": r.title, "generated_by": r.generated_by, "notice": r.notice, "review": "pending",
            "items": r.items}


def save_generated(db: Session, project: Project, results: list[SectionResult], info: dict, author: str = "",
                   partial: bool = False) -> Handover:
    """생성 결과를 저장한다. partial 이면 만든 섹션만 바꾸고 나머지(사람이 고친 것 포함)는 그대로 둔다."""
    h = get(db, project.id)
    if h is None:
        h = Handover(project_id=project.id, title=get_settings().handover.title, info=clean_info(info), content={"sections": []})
        db.add(h)
        db.flush()
    new = {r.key: _section_dict(r) for r in results}
    if partial and h.content.get("sections"):
        order = [s.key for s in get_settings().handover.sections]
        current = {s["key"]: s for s in h.content["sections"]}
        current.update(new)
        sections = [current[k] for k in order if k in current] + [s for k, s in current.items() if k not in order]
    else:
        sections = list(new.values())
    h.content = {"sections": sections}
    h.info = clean_info(info or h.info)
    used = sorted({s.get("generated_by", "rules") for s in sections})
    h.generated_with = ", ".join(used)[:300]
    h.status, h.approved_by, h.approved_at = "draft", "", None
    names = ", ".join(r.title for r in results) if partial else ""
    _revision(db, h, "generate", author or "시스템", f"초안 생성 — {h.generated_with}" + (f" ({names})" if names else ""))
    db.commit()
    return h


def replace_content(db: Session, h: Handover, content: dict, generated_with: str, author: str, comment: str) -> Handover:
    """내용 전체를 바꿔 새 판으로 남긴다(데모의 미리 만든 AI 초안 등)."""
    h.content = content
    h.generated_with = (generated_with or "")[:300]
    h.status = "draft"
    _revision(db, h, "generate", author, comment)
    db.commit()
    return h


def _clean_citation(c: dict, doc_paths: dict[int, str]) -> dict | None:
    try:
        did = int(c.get("document_id")) if c.get("document_id") is not None else None
    except (TypeError, ValueError):
        return None
    if did is not None and did not in doc_paths:
        return None
    chunk = c.get("chunk_id")
    return {"document_id": did, "chunk_id": int(chunk) if isinstance(chunk, int) else None,
            "seg": int(c.get("seg") or 0) if str(c.get("seg") or "0").isdigit() else 0,
            "label": str(c.get("label") or "")[:200], "rel_path": doc_paths.get(did, str(c.get("rel_path") or ""))[:500],
            "quote": str(c.get("quote") or "")[:400], "kind": str(c.get("kind") or "")[:20]}


def apply_edit(db: Session, h: Handover, payload: dict, author: str, comment: str = "") -> Handover:
    """화면에서 보낸 섹션·항목 전체를 반영한다. id 가 없는 항목은 새 항목(사람이 씀), 빠진 항목은 지운 것으로 본다."""
    doc_paths = dict(db.execute(select(Document.id, Document.rel_path).where(Document.project_id == h.project_id)).all())
    current = {s["key"]: s for s in h.content.get("sections", [])}
    sections = []
    for sp in payload.get("sections", []):
        sec = current.get(sp.get("key"))
        if sec is None:
            continue
        old_items = {it["id"]: it for it in sec.get("items", [])}
        items = []
        for ip in sp.get("items", []):
            text = str(ip.get("text") or "").strip()
            if not text:
                continue
            old = old_items.get(ip.get("id"))
            if old is None:
                it = {"id": new_id(), "text": text[:2000], "origin": "user", "certainty": "high", "flags": [],
                      "review": "edited", "data": {}, "citations": []}
            else:
                it = copy.deepcopy(old)
                if it["text"] != text:
                    it["data"].setdefault("original_text", it["text"])
                    it["text"] = text[:2000]
                    it["review"] = "edited"
            if "flags" in ip:
                it["flags"] = [f for f in ip["flags"] if f in FLAG_LABELS]
            if ip.get("review") in ("draft", "edited", "confirmed"):
                it["review"] = ip["review"]
            if ip.get("certainty") in ("high", "medium", "low"):
                it["certainty"] = ip["certainty"]
            if isinstance(ip.get("citations"), list):
                it["citations"] = [c for c in (_clean_citation(x, doc_paths) for x in ip["citations"][:12]) if c]
            if isinstance(ip.get("data"), dict) and sec["key"] == "schedule":
                for k in ("month", "day"):  # 달력 위치를 사람이 바로잡을 수 있게
                    v = ip["data"].get(k)
                    if v in (None, "") or (isinstance(v, int) and 0 <= v <= 31):
                        it["data"][k] = v or None
                if it["data"].get("month"):
                    from .dates import display_of
                    it["data"]["display"] = display_of(it["data"]["month"], it["data"].get("day"),
                                                       it["data"].get("recurrence") or "once", it["data"].get("part", ""))
            items.append(it)
        sec = {**sec, "items": items}
        if sp.get("review") in ("pending", "reviewed"):
            sec["review"] = sp["review"]
        if "note" in sp:
            sec["note"] = str(sp.get("note") or "")[:2000]
        sections.append(sec)
    # 화면이 보내지 않은 섹션은 그대로 둔다.
    sent = {s["key"] for s in sections}
    sections += [s for k, s in current.items() if k not in sent]
    order = [s["key"] for s in h.content.get("sections", [])]
    sections.sort(key=lambda s: order.index(s["key"]) if s["key"] in order else 999)
    h.content = {"sections": sections}
    if "info" in payload:
        h.info = clean_info(payload["info"])
    if payload.get("title"):
        h.title = str(payload["title"]).strip()[:300]
    if h.status in ("draft", "approved", "published"):
        h.status = "in_review"
    _revision(db, h, "save", author, comment)
    db.commit()
    return h


def set_status(db: Session, h: Handover, action: str, author: str, comment: str = "") -> Handover:
    if action == "approve":
        if not (author or "").strip():
            raise ValueError("승인하는 사람 이름을 적어 주세요.")
        h.status, h.approved_by, h.approved_at = "approved", author.strip()[:100], _now()
    elif action == "publish":
        if h.status != "approved":
            raise ValueError("전임자가 승인한 뒤에 게시할 수 있습니다.")
        h.status, h.published_at = "published", _now()
    elif action == "reopen":
        h.status = "in_review"
    else:
        raise ValueError(f"알 수 없는 동작입니다: {action}")
    rev = _revision(db, h, action, author, comment)
    if action == "publish":
        h.published_version = rev.version_no
    db.commit()
    return h


def revision(db: Session, h: Handover, version_no: int) -> HandoverRevision | None:
    return db.scalar(select(HandoverRevision).where(HandoverRevision.handover_id == h.id,
                                                    HandoverRevision.version_no == version_no))


def restore(db: Session, h: Handover, version_no: int, author: str) -> Handover:
    rev = revision(db, h, version_no)
    if rev is None:
        raise ValueError("그 판이 없습니다.")
    h.content = copy.deepcopy(rev.content)
    h.status = "in_review"
    _revision(db, h, "restore", author, f"v{version_no} 복원")
    db.commit()
    return h


def published_content(db: Session, h: Handover | None) -> tuple[dict | None, str]:
    """후임자 화면에 쓸 내용: 게시판이 있으면 그것, 없으면 지금 내용(검토 중)."""
    if h is None:
        return None, ""
    if h.published_version and (rev := revision(db, h, h.published_version)):
        return rev.content, f"게시판 v{h.published_version}"
    return h.content, f"{STATUS_LABELS.get(h.status, h.status)} v{h.version_no}"


# ───────────────────────── 판 비교 ─────────────────────────

def _text_ops(a: str, b: str) -> list[list]:
    """글자 단위 차이: [['equal'|'insert'|'delete', 글자], ...]"""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            ops.append(["equal", a[i1:i2]])
            continue
        if i2 > i1:
            ops.append(["delete", a[i1:i2]])
        if j2 > j1:
            ops.append(["insert", b[j1:j2]])
    return ops


def diff(old: dict, new: dict) -> dict:
    """항목 단위(추가·삭제·수정)와 글자 단위 차이. id 가 달라졌으면(다시 생성) 같은 섹션의 비슷한 문장끼리 짝짓는다."""
    out, summary = [], {"added": 0, "removed": 0, "changed": 0, "unchanged": 0}
    old_secs = {s["key"]: s for s in old.get("sections", [])}
    for ns in new.get("sections", []):
        os_ = old_secs.get(ns["key"], {"items": []})
        old_items = list(os_.get("items", []))
        used: set[int] = set()
        rows = []
        for ni in ns.get("items", []):
            match = next((k for k, oi in enumerate(old_items) if k not in used and oi.get("id") == ni.get("id")), None)
            if match is None:
                scored = [(difflib.SequenceMatcher(None, oi["text"], ni["text"]).ratio(), k)
                          for k, oi in enumerate(old_items) if k not in used]
                best = max(scored, default=(0.0, None))
                match = best[1] if best[0] >= 0.6 else None
            if match is None:
                rows.append({"type": "added", "new": ni["text"]})
                summary["added"] += 1
                continue
            used.add(match)
            oi = old_items[match]
            if oi["text"] == ni["text"] and oi.get("flags") == ni.get("flags"):
                rows.append({"type": "unchanged", "new": ni["text"]})
                summary["unchanged"] += 1
            else:
                rows.append({"type": "changed", "old": oi["text"], "new": ni["text"], "ops": _text_ops(oi["text"], ni["text"]),
                             "flags_old": oi.get("flags", []), "flags_new": ni.get("flags", [])})
                summary["changed"] += 1
        for k, oi in enumerate(old_items):
            if k not in used:
                rows.append({"type": "removed", "old": oi["text"]})
                summary["removed"] += 1
        out.append({"key": ns["key"], "title": ns["title"], "rows": rows})
    return {"summary": summary, "sections": out}


# ───────────────────────── 화면용 ─────────────────────────

def stats(content: dict) -> dict:
    flags: dict[str, int] = {k: 0 for k in FLAG_LABELS}
    items = cited = confirmed = ai = 0
    for sec in content.get("sections", []):
        for it in sec.get("items", []):
            items += 1
            cited += bool(it.get("citations"))
            confirmed += it.get("review") == "confirmed"
            ai += it.get("origin") == "llm"
            for f in it.get("flags", []):
                if f in flags:
                    flags[f] += 1
    secs = content.get("sections", [])
    return {"items": items, "cited": cited, "confirmed": confirmed, "ai_items": ai, "flags": flags,
            "sections": len(secs), "reviewed": sum(s.get("review") == "reviewed" for s in secs)}


def out(db: Session, h: Handover) -> dict:
    revs = db.scalars(select(HandoverRevision).where(HandoverRevision.handover_id == h.id)
                      .order_by(HandoverRevision.version_no.desc())).all()
    return {
        "id": h.id, "project_id": h.project_id, "title": h.title, "status": h.status,
        "status_label": STATUS_LABELS.get(h.status, h.status), "version_no": h.version_no,
        "published_version": h.published_version, "info": h.info or {}, "content": h.content,
        "generated_with": h.generated_with, "approved_by": h.approved_by, "approved_at": h.approved_at,
        "published_at": h.published_at, "updated_at": h.updated_at, "stats": stats(h.content),
        "flag_labels": FLAG_LABELS,
        "revisions": [{"version_no": r.version_no, "action": r.action, "action_label": ACTION_LABELS.get(r.action, r.action),
                       "status": r.status, "author": r.author, "comment": r.comment, "created_at": r.created_at}
                      for r in revs],
    }
