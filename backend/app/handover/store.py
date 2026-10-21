"""인수인계서 저장·버전·검토 흐름.

상태: draft(초안) → in_review(검토 중) → approved(승인) → published(게시)
- 저장할 때마다 revisions 에 전체 스냅샷을 남긴다(버전 비교·복원의 기준).
- 승인 후 다시 고치면 검토 중으로 돌아가며, 후임자 화면은 마지막 게시 버전을 계속 보여 준다.
"""
from __future__ import annotations

import datetime as dt
import difflib

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Handover, HandoverItem, HandoverSection, ItemCitation, Project, Revision
from .generate import DraftSection

STATUS_LABELS = {"draft": "초안", "in_review": "검토 중", "approved": "승인", "published": "게시"}
FLAG_LABELS = {"unverified": "검증 필요", "memo_only": "개인메모 근거", "conflict": "충돌", "uncertain": "불확실", "missing": "누락"}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def snapshot(h: Handover) -> dict:
    return {
        "title": h.title,
        "status": h.status,
        "version_no": h.version_no,
        "generated_with": h.generated_with,
        "sections": [
            {
                "id": s.id, "key": s.key, "title": s.title, "review_status": s.review_status, "note": s.note,
                "items": [
                    {
                        "id": it.id, "text": it.text, "origin": it.origin, "certainty": it.certainty, "flags": list(it.flags or []),
                        "review_status": it.review_status, "data": it.data or {},
                        "citations": [
                            {"id": c.id, "chunk_id": c.chunk_id, "document_id": c.document_id, "label": c.label,
                             "quote": c.quote, "verified": c.verified}
                            for c in it.citations
                        ],
                    }
                    for it in s.items
                ],
            }
            for s in h.sections
        ],
    }


def get_handover(db: Session, project_id: int) -> Handover | None:
    return db.scalar(select(Handover).where(Handover.project_id == project_id))


def _add_revision(db: Session, h: Handover, action: str, author: str, comment: str = "") -> Revision:
    h.version_no += 1
    db.flush()
    db.refresh(h)
    rev = Revision(handover_id=h.id, version_no=h.version_no, action=action, author=author, comment=comment, snapshot=snapshot(h))
    db.add(rev)
    return rev


def save_generated(db: Session, project: Project, sections: list[DraftSection], author: str = "시스템") -> Handover:
    h = get_handover(db, project.id)
    if h is None:
        h = Handover(project_id=project.id, title=f"{project.task_name or project.name} 인수인계서")
        db.add(h)
        db.flush()
    else:
        for s in list(h.sections):
            db.delete(s)
        db.flush()
    used = sorted({s.generated_by for s in sections})
    h.generated_with = ", ".join(used)
    h.status = "draft"
    h.approved_at = None
    h.approved_by = ""
    for i, ds in enumerate(sections):
        sec = HandoverSection(handover_id=h.id, key=ds.key, title=ds.title, ord=i, note=ds.notice[:1000] if ds.notice else "")
        db.add(sec)
        db.flush()
        for j, it in enumerate(ds.items):
            item = HandoverItem(section_id=sec.id, ord=j, text=it.text, origin=it.origin, certainty=it.certainty,
                                flags=it.flags, data=it.data | {"generated_by": ds.generated_by})
            db.add(item)
            db.flush()
            for c in it.citations:
                db.add(ItemCitation(item_id=item.id, chunk_id=c.get("chunk_id"), document_id=c.get("document_id"),
                                    label=c.get("label", "")[:300], quote=c.get("quote", ""), verified=c.get("verified", True)))
    db.flush()
    db.expire(h)
    rev = _add_revision(db, h, "generate", author, f"초안 생성 ({h.generated_with})")
    db.commit()
    return h


def apply_edit(db: Session, h: Handover, payload: dict, author: str, comment: str = "") -> Handover:
    """화면에서 보낸 전체 문서 구조를 반영한다. 항목 id 가 없으면 새 항목, 빠진 항목은 삭제."""
    sections = {s.id: s for s in h.sections}
    for s_ord, sp in enumerate(payload.get("sections", [])):
        sec = sections.get(sp.get("id"))
        if sec is None:
            continue
        sec.review_status = sp.get("review_status", sec.review_status)
        sec.note = sp.get("note", sec.note) or ""
        existing = {it.id: it for it in sec.items}
        keep_ids = set()
        for i_ord, ip in enumerate(sp.get("items", [])):
            text = (ip.get("text") or "").strip()
            if not text:
                continue
            item = existing.get(ip.get("id"))
            if item is None:
                item = HandoverItem(section_id=sec.id, ord=i_ord, text=text, origin="user", certainty="high",
                                    flags=[], review_status="edited", data={})
                db.add(item)
                db.flush()
            else:
                if item.text != text:
                    data = dict(item.data or {})
                    data.setdefault("original_text", item.text)
                    item.data = data
                    item.text = text
                    item.review_status = "edited"
                item.ord = i_ord
            if "flags" in ip:
                item.flags = [f for f in ip["flags"] if f in FLAG_LABELS]
            if ip.get("review_status") in ("draft", "edited", "confirmed"):
                item.review_status = ip["review_status"]
            if "certainty" in ip and ip["certainty"] in ("high", "medium", "low"):
                item.certainty = ip["certainty"]
            if "citations" in ip:
                current = {c.id: c for c in item.citations}
                wanted = []
                for cp in ip["citations"]:
                    if cp.get("id") in current:
                        wanted.append(current[cp["id"]])
                    elif cp.get("chunk_id") or cp.get("document_id"):
                        c = ItemCitation(item_id=item.id, chunk_id=cp.get("chunk_id"), document_id=cp.get("document_id"),
                                         label=(cp.get("label") or "")[:300], quote=cp.get("quote", ""), verified=True)
                        db.add(c)
                        wanted.append(c)
                for c in item.citations:
                    if c not in wanted:
                        db.delete(c)
            keep_ids.add(item.id)
        for iid, item in existing.items():
            if iid not in keep_ids:
                db.delete(item)
    if h.status in ("draft", "approved", "published"):
        h.status = "in_review"
    db.flush()
    db.expire(h)
    _add_revision(db, h, "save", author, comment or "검토·수정 저장")
    db.commit()
    return h


def set_status(db: Session, h: Handover, action: str, author: str, comment: str = "") -> Handover:
    if action == "approve":
        h.status, h.approved_by, h.approved_at = "approved", author, _now()
        label = "전임자 승인"
    elif action == "publish":
        if h.status != "approved":
            raise ValueError("승인한 뒤에 게시할 수 있습니다.")
        h.status, h.published_at = "published", _now()
        label = "후임자에게 게시"
    elif action == "reopen":
        h.status = "in_review"
        label = "검토 재개"
    else:
        raise ValueError(f"알 수 없는 동작: {action}")
    rev = _add_revision(db, h, action, author, comment or label)
    if action == "publish":
        h.published_version = rev.version_no
    db.commit()
    return h


def restore_version(db: Session, h: Handover, version_no: int, author: str) -> Handover:
    rev = db.scalar(select(Revision).where(Revision.handover_id == h.id, Revision.version_no == version_no))
    if rev is None:
        raise ValueError("해당 버전이 없습니다.")
    snap = rev.snapshot
    for s in list(h.sections):
        db.delete(s)
    db.flush()
    for i, sp in enumerate(snap["sections"]):
        sec = HandoverSection(handover_id=h.id, key=sp["key"], title=sp["title"], ord=i,
                              review_status=sp.get("review_status", "pending"), note=sp.get("note", ""))
        db.add(sec)
        db.flush()
        for j, ip in enumerate(sp["items"]):
            item = HandoverItem(section_id=sec.id, ord=j, text=ip["text"], origin=ip.get("origin", "rule"),
                                certainty=ip.get("certainty", "medium"), flags=ip.get("flags", []),
                                review_status=ip.get("review_status", "draft"), data=ip.get("data", {}))
            db.add(item)
            db.flush()
            for cp in ip.get("citations", []):
                db.add(ItemCitation(item_id=item.id, chunk_id=cp.get("chunk_id"), document_id=cp.get("document_id"),
                                    label=cp.get("label", ""), quote=cp.get("quote", ""), verified=cp.get("verified", True)))
    h.status = "in_review"
    db.flush()
    db.expire(h)
    _add_revision(db, h, "restore", author, f"v{version_no} 복원")
    db.commit()
    return h


def get_revision(db: Session, h: Handover, version_no: int) -> Revision | None:
    return db.scalar(select(Revision).where(Revision.handover_id == h.id, Revision.version_no == version_no))


def _text_ops(a: str, b: str) -> list[list]:
    """글자 단위 차이: [['equal'|'insert'|'delete', 글자], ...]"""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            ops.append(["equal", a[i1:i2]])
        else:
            if i2 > i1:
                ops.append(["delete", a[i1:i2]])
            if j2 > j1:
                ops.append(["insert", b[j1:j2]])
    return ops


def diff_snapshots(old: dict, new: dict) -> dict:
    """항목 단위(추가·삭제·수정)와 글자 단위 차이. 생성·복원으로 id 가 바뀐 경우 같은 섹션의 비슷한 문장끼리 짝짓는다."""
    out_sections = []
    summary = {"added": 0, "removed": 0, "changed": 0, "unchanged": 0}
    old_secs = {s["key"]: s for s in old.get("sections", [])}
    for ns in new.get("sections", []):
        os_ = old_secs.get(ns["key"], {"items": []})
        old_items = list(os_.get("items", []))
        used: set[int] = set()
        rows = []
        for ni in ns["items"]:
            match = next((k for k, oi in enumerate(old_items) if k not in used and oi.get("id") == ni.get("id")), None)
            if match is None:
                best, best_r = None, 0.0
                for k, oi in enumerate(old_items):
                    if k in used:
                        continue
                    r = difflib.SequenceMatcher(None, oi["text"], ni["text"]).ratio()
                    if r > best_r:
                        best, best_r = k, r
                if best is not None and best_r >= 0.6:
                    match = best
            if match is None:
                rows.append({"type": "added", "new": ni["text"], "item_id": ni.get("id")})
                summary["added"] += 1
                continue
            used.add(match)
            oi = old_items[match]
            if oi["text"] == ni["text"] and oi.get("flags") == ni.get("flags"):
                rows.append({"type": "unchanged", "new": ni["text"], "item_id": ni.get("id")})
                summary["unchanged"] += 1
            else:
                rows.append({"type": "changed", "old": oi["text"], "new": ni["text"], "ops": _text_ops(oi["text"], ni["text"]),
                             "item_id": ni.get("id"), "flags_old": oi.get("flags", []), "flags_new": ni.get("flags", [])})
                summary["changed"] += 1
        for k, oi in enumerate(old_items):
            if k not in used:
                rows.append({"type": "removed", "old": oi["text"]})
                summary["removed"] += 1
        out_sections.append({"key": ns["key"], "title": ns["title"], "rows": rows,
                             "review_old": os_.get("review_status"), "review_new": ns.get("review_status")})
    return {"summary": summary, "sections": out_sections}
