"""인수인계서 저장 · 검토 · 승인 · 게시 · 버전 비교 · 복원.

상태: draft(초안) → in_review(검토 중) → approved(승인) → published(후임자에게 게시)
- 바뀔 때마다 handover_revisions 에 내용 전체를 남긴다(버전 비교·복원의 기준).
- 승인·게시 뒤에 다시 고치면 검토 중으로 돌아가고, 후임자 화면은 마지막으로 게시한 버전을 계속 보여 준다.
"""
from __future__ import annotations

import copy
import datetime as dt
import difflib

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Document, Handover, HandoverAck, HandoverRevision, Project
from ..settings import get_settings
from . import plan, versions
from .draft import FLAG_LABELS, SectionResult, new_id
from .verify import similar

STATUS_LABELS = {"draft": "초안", "in_review": "검토 중", "approved": "승인", "published": "게시", "acknowledged": "인수 확인"}
ACTION_LABELS = {"generate": "초안 생성", "save": "검토·수정 저장", "approve": "전임자 승인", "publish": "후임자에게 게시",
                 "acknowledge": "후임자 인수 확인",
                 "reopen": "검토 다시 열기", "restore": "이전 버전 복원"}
INFO_KEYS = ("org", "dept", "task", "predecessor", "successor", "witness", "date")  # witness: 입회자(감독자·팀장)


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


def _has_human(sec: dict) -> bool:
    return any(it.get("origin") == "user" or it.get("review") in ("edited", "confirmed") for it in sec.get("items", []))


def keep_human(old: dict | None, new: dict) -> dict:
    """다시 만든 섹션에 사람이 고치거나 확인한 항목(직접 쓴 항목 포함)과 검토 의견을 남긴다. 그와 비슷한 새 항목은 뺀다."""
    kept = [it for it in (old or {}).get("items", [])
            if it.get("origin") == "user" or it.get("review") in ("edited", "confirmed")]
    if not kept:
        return new
    fresh = [it for it in new["items"] if "missing" not in it.get("flags", [])
             and not any(similar(it["text"], k["text"]) >= 0.6 for k in kept)]
    items = kept + fresh
    if new["key"] == "schedule":
        items.sort(key=lambda it: ((it.get("data") or {}).get("month") or 13, (it.get("data") or {}).get("day") or 15))
    note = f"고치거나 확인한 항목 {len(kept)}개는 그대로 두었습니다."
    out = {**new, "items": items, "notice": " ".join(x for x in (new.get("notice"), note) if x)}
    if old.get("note"):
        out["note"] = old["note"]
    return out


def save_generated(db: Session, project: Project, results: list[SectionResult], info: dict, author: str = "",
                   partial: bool = False, keep_edits: bool = True, comment: str = "") -> Handover:
    """생성 결과를 저장한다. partial 이면 만든 섹션만 바꾸고 나머지(사람이 고친 것 포함)는 그대로 둔다.
    keep_edits 면 다시 만든 섹션에서도 사람이 고치거나 확인한 항목을 남긴다(keep_human)."""
    h = get(db, project.id)
    if h is None:
        h = Handover(project_id=project.id, title=get_settings().handover.title, info=clean_info(info), content={"sections": []})
        db.add(h)
        db.flush()
    else:
        db.refresh(h)  # 백그라운드 작업이 오래 도는 사이 화면에서 저장한 내용을 읽는다
    current = {s["key"]: s for s in h.content.get("sections", [])}
    new = {r.key: _section_dict(r) for r in results}
    if keep_edits:
        new = {k: keep_human(current.get(k), sec) for k, sec in new.items()}
    order = plan.order_keys(project)
    if partial and current:
        current.update(new)
        sections = [current[k] for k in order if k in current] + [s for k, s in current.items() if k not in order]
    else:
        # 자료가 바뀌어 추천에서 빠진 섹션도 사람이 고친 내용이 있으면 남긴다(사람이 끈 섹션만 뺀다)
        off = set((project.section_plan or {}).get("off", []))
        kept = {k: s for k, s in current.items() if keep_edits and k not in new and k not in off and _has_human(s)
                and (not (project.section_plan or {}).get("chosen") or k in plan.explicitly_on(project))}
        merged = new | kept
        sections = [merged[k] for k in order if k in merged] + [s for k, s in merged.items() if k not in order]
    h.content = {"sections": sections}
    h.info = clean_info(info or h.info)
    used = sorted({s.get("generated_by", "rules") for s in sections})
    h.generated_with = ", ".join(used)[:300]
    h.status, h.approved_by, h.approved_at = "draft", "", None
    names = ", ".join(r.title for r in results) if partial else ""
    _revision(db, h, "generate", author or "시스템",
              comment or f"초안 생성 — {h.generated_with}" + (f" ({names})" if names else ""))
    db.commit()
    return h


def save_content(db: Session, h: Handover, content: dict, author: str, comment: str) -> Handover:
    """사람의 수정(예: 전임자 답변 반영)을 새 버전으로 남긴다. 승인·게시 뒤면 검토 중으로 돌아간다(apply_edit 와 같다)."""
    h.content = content
    if h.status in ("draft", "approved", "published", "acknowledged"):
        h.status = "in_review"
    _revision(db, h, "save", author, comment)
    db.commit()
    return h


def replace_content(db: Session, h: Handover, content: dict, generated_with: str, author: str, comment: str) -> Handover:
    """내용 전체를 바꿔 새 버전으로 남긴다(데모의 미리 만든 AI 초안 등)."""
    h.content = content
    h.generated_with = (generated_with or "")[:300]
    h.status = "draft"
    _revision(db, h, "generate", author, comment)
    db.commit()
    return h


def _clean_citation(c: dict, docs: dict[int, tuple[str, str]]) -> dict | None:
    """화면에서 보낸 출처를 정리한다. docs: 문서 id → (경로, SHA-256). 원문 표시(sha)는 처음 붙일 때의 값을 지킨다."""
    try:
        did = int(c.get("document_id")) if c.get("document_id") is not None else None
    except (TypeError, ValueError):
        return None
    if did is not None and did not in docs:
        return None
    path, sha = docs.get(did, (str(c.get("rel_path") or ""), ""))
    chunk = c.get("chunk_id")
    return {"document_id": did, "chunk_id": int(chunk) if isinstance(chunk, int) else None,
            "seg": int(c.get("seg") or 0) if str(c.get("seg") or "0").isdigit() else 0,
            "label": str(c.get("label") or "")[:200], "rel_path": path[:500],
            "quote": str(c.get("quote") or "")[:400], "kind": str(c.get("kind") or "")[:20],
            "sha": str(c.get("sha") or sha[:12])[:12], "heading": str(c.get("heading") or "")[:300]}


class NotReady(ValueError):
    """승인 전 점검에 걸렸다(확인하지 않은 검증 필요·충돌·누락)."""


class StaleEdit(ValueError):
    """화면이 읽은 버전(base_version) 뒤에 다른 곳에서 저장했다(AI 초안 생성 말고 사람의 저장·승인 등)."""


def _actions_after(db: Session, h: Handover, version_no: int) -> list[str]:
    return list(db.scalars(select(HandoverRevision.action).where(HandoverRevision.handover_id == h.id,
                                                                 HandoverRevision.version_no > version_no)))


def check_base(db: Session, h: Handover, base_version: int | None, allow_generate: bool = False) -> bool:
    """화면이 읽은 버전이 지금 버전인지 확인한다. 돌려주는 값: 그사이 AI 초안만 새로 생겼는지(합쳐 저장할 수 있음).

    그사이 사람이 저장·승인·복원했으면 StaleEdit — 나중 저장이 앞 저장을 덮어쓰지 않게 한다.
    """
    if base_version is None or base_version == h.version_no:
        return False
    newer = [a for a in _actions_after(db, h, base_version) if a != "acknowledge"]  # 인수 확인은 내용을 바꾸지 않는다
    if not newer:
        return False
    if allow_generate and newer and all(a == "generate" for a in newer):
        return True
    raise StaleEdit(f"다른 곳에서 먼저 저장했습니다(지금 v{h.version_no}, 화면은 v{base_version}). 다시 불러온 뒤 고쳐 주세요.")


def _human_view(content: dict) -> list:
    """사람이 화면에서 바꿀 수 있는 값만 모은다. 출처는 저장할 때 모양이 정리되므로(_clean_citation) 문서·위치만 비교한다."""
    return [(s["key"], s.get("review"), s.get("note") or "",
             [(it.get("id"), it.get("text"), sorted(it.get("flags") or []), it.get("review"),
               [(c.get("document_id"), c.get("label") or "") for c in it.get("citations") or []],
               (it.get("data") or {}).get("month") or None, (it.get("data") or {}).get("day") or None)
              for it in s.get("items", [])])
            for s in content.get("sections", [])]


def apply_edit(db: Session, h: Handover, payload: dict, author: str, comment: str = "",
               base_version: int | None = None) -> Handover:
    """화면에서 보낸 섹션·항목 전체를 반영한다. id 가 없는 항목은 새 항목(사람이 씀), 빠진 항목은 지운 것으로 본다.

    화면이 읽은 버전 뒤에 AI 초안만 새로 생겼으면(규칙 초안을 검토하는 사이 AI 다듬기가 끝난 경우), 화면에서 고치거나 확인한
    항목을 AI 결과에 합쳐 저장한다(keep_human). 그사이 사람이 저장했으면 StaleEdit.
    """
    before = _human_view(h.content)
    if check_base(db, h, base_version, allow_generate=True):
        base = revision(db, h, base_version)
        client = {s["key"]: s for s in edited_content(db, h, base.content if base else h.content, payload)["sections"]}
        h.content = {"sections": [keep_human(client.get(s["key"]), s) for s in h.content.get("sections", [])]}
        comment = " · ".join(x for x in (comment, "AI 초안과 합쳐 저장") if x)
    else:
        h.content = edited_content(db, h, h.content, payload)
    if "info" in payload:
        h.info = clean_info(payload["info"])
    if payload.get("title"):
        h.title = str(payload["title"]).strip()[:300]
    # 인계·인수 정보만 적은 저장(게시 뒤 후임자 이름·인계일)은 상태를 되돌리지 않는다
    if h.status in ("draft", "approved", "published", "acknowledged") and _human_view(h.content) != before:
        h.status = "in_review"
    _revision(db, h, "save", author, comment)
    db.commit()
    return h


def edited_content(db: Session, h: Handover, base: dict, payload: dict) -> dict:
    """base 내용에 화면에서 보낸 섹션·항목을 반영한 새 내용(저장하지 않는다)."""
    docs = {d.id: (d.rel_path, d.sha256 or "") for d in db.execute(
        select(Document.id, Document.rel_path, Document.sha256).where(Document.project_id == h.project_id))}
    current = {s["key"]: s for s in base.get("sections", [])}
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
            if it["review"] == "draft" and it["data"].get("original_text"):  # 사람이 문장을 고친 항목은 '고침' 이상
                it["review"] = "edited"
            if ip.get("certainty") in ("high", "medium", "low"):
                it["certainty"] = ip["certainty"]
            if isinstance(ip.get("citations"), list):
                it["citations"] = [c for c in (_clean_citation(x, docs) for x in ip["citations"][:12]) if c]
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
    order = [s["key"] for s in base.get("sections", [])]
    sections.sort(key=lambda s: order.index(s["key"]) if s["key"] in order else 999)
    return {"sections": sections}


KST = dt.timezone(dt.timedelta(hours=9))  # 공문에 적는 날짜는 서버 시간대(웹 체험판은 UTC)와 상관없이 한국 시각으로
BLOCKING_FLAGS = ("unverified", "conflict", "missing")  # 승인 전에 확인(또는 고치기)해야 하는 표시
OVERRIDE_PREFIX = "확인하지 않은 항목"


def readiness(content: dict) -> dict:
    """승인 전 점검. blocking: 확인하지 않은 검증 필요·충돌과 남은 누락(사유 없이는 승인 못 함), warnings: 참고할 것."""
    blocking, unconfirmed, uncited, stale, unreviewed = [], 0, 0, 0, []
    for sec in content.get("sections", []):
        if sec.get("review") != "reviewed":
            unreviewed.append(sec["title"])
        for it in sec.get("items", []):
            flags = [f for f in it.get("flags") or [] if f in BLOCKING_FLAGS]
            if flags and ("missing" in flags or it.get("review") != "confirmed"):
                blocking.append({"section": sec["key"], "section_title": sec["title"], "id": it.get("id"),
                                 "flags": flags, "text": it["text"][:120]})
            unconfirmed += it.get("review") != "confirmed"
            uncited += not it.get("citations") and it.get("origin") != "user"
            stale += any(c.get("stale") for c in it.get("citations") or [])  # mark_stale 을 거친 내용일 때
    return {"blocking": blocking, "ok": not blocking,
            "warnings": {"unconfirmed": unconfirmed, "uncited": uncited, "stale": stale, "unreviewed_sections": unreviewed}}


def set_status(db: Session, h: Handover, action: str, author: str, comment: str = "",
               base_version: int | None = None, override: str = "") -> Handover:
    check_base(db, h, base_version)
    if action == "approve":
        if not (author or "").strip():
            raise ValueError("승인하는 사람 이름을 적어 주세요.")
        left = readiness(h.content)["blocking"]
        if left and not override.strip():
            raise NotReady(f"확인하지 않은 검증 필요·충돌·누락 항목이 {len(left)}개 있습니다. 확인하거나 고친 뒤 승인하세요"
                           f"(그대로 승인하려면 사유를 적습니다).")
        if left:
            comment = f"{OVERRIDE_PREFIX} {len(left)}개를 남기고 승인 — 사유: {override.strip()[:300]}"
        h.status, h.approved_by, h.approved_at = "approved", author.strip()[:100], _now()
    elif action == "publish":
        if h.status != "approved":
            raise ValueError("전임자가 승인한 뒤에 게시할 수 있습니다.")
        h.status, h.published_at = "published", _now()
    elif action == "acknowledge":  # 후임자: 게시한 버전의 모든 섹션을 확인한 뒤(그 뒤 전임자가 고치는 중이어도 게시한 버전 기준)
        if not h.published_version:
            raise ValueError("후임자에게 게시한 뒤에 인수 확인을 할 수 있습니다.")
        if not (author or "").strip():
            raise ValueError("인수하는 후임자 이름을 적어 주세요.")
        if left := [s["title"] for s in ack_status(db, h)["sections"] if not s["acked_by"]]:
            raise NotReady(f"확인하지 않은 섹션이 {len(left)}개 있습니다: {', '.join(left[:4])}")
        if h.status == "published":  # 전임자가 새 버전을 고치거나 승인해 둔 중이면 그 상태를 지킨다(확인 사실은 버전 기록으로 남음)
            h.status = "acknowledged"
    elif action == "reopen":
        h.status = "in_review"
    else:
        raise ValueError(f"알 수 없는 동작입니다: {action}")
    rev = _revision(db, h, action, author, comment)
    if action == "publish":
        h.published_version = rev.version_no
    db.commit()
    return h


def acknowledgement(db: Session, h: Handover) -> dict:
    """지금 게시한 버전을 후임자가 인수 확인했으면 {by, at}, 아니면 {}. 다시 게시하면 새 버전 기준으로 처음부터 한다."""
    if not h.published_version:
        return {}
    rev = db.scalar(select(HandoverRevision).where(HandoverRevision.handover_id == h.id, HandoverRevision.action == "acknowledge",
                                                   HandoverRevision.version_no > h.published_version)
                    .order_by(HandoverRevision.version_no.desc()).limit(1))
    return {"by": rev.author, "at": rev.created_at.astimezone(KST).date().isoformat()} if rev else {}


def ack_status(db: Session, h: Handover) -> dict:
    """게시한 버전의 섹션별 인수 확인 상태."""
    content, _ = published_content(db, h)
    acks = {a.section_key: a for a in db.scalars(select(HandoverAck).where(HandoverAck.handover_id == h.id,
                                                                            HandoverAck.version_no == (h.published_version or -1)))}
    secs = [{"key": s["key"], "title": s["title"], "items": len(s.get("items", [])),
             "acked_by": acks[s["key"]].by if s["key"] in acks else "", "acked_at": acks[s["key"]].at if s["key"] in acks else None}
            for s in (content or {}).get("sections", [])] if h.published_version else []
    ack = acknowledgement(db, h)
    return {"version_no": h.published_version, "sections": secs, "done": bool(secs) and all(s["acked_by"] for s in secs),
            "acknowledged": bool(ack), "acknowledged_by": ack.get("by", ""), "acknowledged_at": ack.get("at", "")}


def ack_section(db: Session, h: Handover, section_key: str, by: str, undo: bool = False) -> dict:
    """후임자가 게시한 버전의 섹션 하나를 읽고 확인한다(undo 면 확인을 거둔다)."""
    if not h.published_version:
        raise ValueError("아직 후임자에게 게시하지 않았습니다.")
    row = db.scalar(select(HandoverAck).where(HandoverAck.handover_id == h.id, HandoverAck.version_no == h.published_version,
                                              HandoverAck.section_key == section_key))
    if undo:
        if row is not None:
            db.delete(row)
    elif row is None:
        if not (by or "").strip():
            raise ValueError("확인하는 후임자 이름을 적어 주세요.")
        db.add(HandoverAck(handover_id=h.id, version_no=h.published_version, section_key=section_key[:40], by=by.strip()[:100]))
    db.commit()
    return ack_status(db, h)


def revision(db: Session, h: Handover, version_no: int) -> HandoverRevision | None:
    return db.scalar(select(HandoverRevision).where(HandoverRevision.handover_id == h.id,
                                                    HandoverRevision.version_no == version_no))


def restore(db: Session, h: Handover, version_no: int, author: str) -> Handover:
    rev = revision(db, h, version_no)
    if rev is None:
        raise ValueError("그 버전이 없습니다.")
    h.content = copy.deepcopy(rev.content)
    h.status = "in_review"
    _revision(db, h, "restore", author, f"v{version_no} 복원")
    db.commit()
    return h


def published_content(db: Session, h: Handover | None) -> tuple[dict | None, str]:
    """후임자 화면에 쓸 내용: 게시한 버전이 있으면 그것, 없으면 지금 내용(검토 중)."""
    if h is None:
        return None, ""
    if h.published_version and (rev := revision(db, h, h.published_version)):
        return rev.content, f"게시한 버전 v{h.published_version}"
    return h.content, f"{STATUS_LABELS.get(h.status, h.status)} v{h.version_no}"


# ───────────────────────── 버전 비교 ─────────────────────────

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
                if f in flags and (f == "missing" or it.get("review") != "confirmed"):  # 전임자가 확인한 곳은 세지 않는다
                    flags[f] += 1
    secs = content.get("sections", [])
    return {"items": items, "cited": cited, "confirmed": confirmed, "ai_items": ai, "flags": flags,
            "sections": len(secs), "reviewed": sum(s.get("review") == "reviewed" for s in secs)}


def mark_stale(db: Session, project_id: int, content: dict) -> dict:
    """출처를 붙인 뒤 원문 파일이 바뀌었거나(같은 경로에 다른 내용을 올림) 지워졌으면 출처에 stale 을 단 사본을 돌려준다.

    저장 내용은 바꾸지 않는다(원문을 되돌리면 표시도 사라진다). changed: 내용이 바뀜 · deleted: 문서가 지워짐
    """
    shas = dict(db.execute(select(Document.id, Document.sha256).where(Document.project_id == project_id)).all())
    content = copy.deepcopy(content)
    for sec in content.get("sections", []):
        for it in sec.get("items", []):
            for c in it.get("citations") or []:
                did = c.get("document_id")
                if did is None or c.get("kind") == "interview":
                    continue
                if did not in shas:
                    c["stale"] = "deleted"
                elif c.get("sha") and not (shas[did] or "").startswith(c["sha"]):
                    c["stale"] = "changed"
    return content


def version_row(r: HandoverRevision) -> dict:
    """버전 하나의 요약: 어떤 AI 가 썼고 항목·출처·글자 수가 얼마인지(버전 목록·비교 머리글)."""
    models = versions.models_of(r.content)
    return {"version_no": r.version_no, "action": r.action, "action_label": ACTION_LABELS.get(r.action, r.action),
            "status": r.status, "author": r.author, "comment": r.comment, "created_at": r.created_at, "models": models,
            "main_model": versions.main_model(models), "stats": stats(r.content), "chars": versions.char_count(r.content),
            "usage": r.usage or {}}


def out(db: Session, h: Handover) -> dict:
    revs = db.scalars(select(HandoverRevision).where(HandoverRevision.handover_id == h.id)
                      .order_by(HandoverRevision.version_no.desc())).all()
    return {
        "id": h.id, "project_id": h.project_id, "title": h.title, "status": h.status,
        "status_label": STATUS_LABELS.get(h.status, h.status), "version_no": h.version_no,
        "published_version": h.published_version, "info": h.info or {}, "content": mark_stale(db, h.project_id, h.content),
        "generated_with": h.generated_with, "approved_by": h.approved_by, "approved_at": h.approved_at,
        "published_at": h.published_at, "updated_at": h.updated_at, "stats": stats(h.content),
        "flag_labels": FLAG_LABELS,
        "revisions": [{"version_no": r.version_no, "action": r.action, "action_label": ACTION_LABELS.get(r.action, r.action),
                       "status": r.status, "author": r.author, "comment": r.comment, "created_at": r.created_at,
                       "models": versions.models_of(r.content)}
                      for r in revs],
    }
