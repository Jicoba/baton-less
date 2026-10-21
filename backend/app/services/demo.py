"""데모 모드: 동봉한 합성 모의데이터를 처리하고, 미리 만든 인수인계서 버전 이력을 불러온다.

API 키 없이도 심사위원이 첫 화면에서 '초안 → 전임자 수정 → 승인 → 게시' 흐름과 출처 확인을 볼 수 있게 한다.
스냅샷(demo/snapshot/demo_project.json)은 scripts/build_demo_snapshot.py 로 만든다.
출처는 (문서 상대경로, 청크 순번)으로 저장되어 있어 다시 처리해도 같은 위치를 가리킨다.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import ROOT_DIR, get_settings
from ..models import AppSetting, Chunk, Document, Handover, HandoverItem, HandoverSection, ItemCitation, Project, QALog, Revision
from .ingest import process_project, register_files
from .storage import OriginalStore, is_excluded

log = logging.getLogger(__name__)
SNAPSHOT = ROOT_DIR / "demo" / "snapshot" / "demo_project.json"
MOCK_ROOT = ROOT_DIR / "demo" / "mock_data"


def _import_folder(db: Session, project_id: int, folder: str) -> None:
    settings = get_settings()
    base = MOCK_ROOT / folder
    if not base.exists():
        raise FileNotFoundError(f"모의데이터 폴더가 없습니다: {base}")
    store = OriginalStore(settings, project_id)
    files = []
    for f in sorted(p for p in base.rglob("*") if p.is_file()):
        rel = f"{base.name}/{f.relative_to(base).as_posix()}"
        if not is_excluded(rel, settings):
            files.append(store.put_file(rel, f))
    register_files(db, settings, project_id, files, "demo")
    process_project(db, settings, project_id)


def _chunk_maps(db: Session, project_id: int):
    rows = db.execute(select(Chunk.id, Chunk.ord, Document.id, Document.rel_path)
                      .join(Document, Document.id == Chunk.document_id).where(Chunk.project_id == project_id)).all()
    to_ref = {cid: (rel, ord_) for cid, ord_, _, rel in rows}
    from_ref = {(rel, ord_): (cid, did) for cid, ord_, did, rel in rows}
    docs = dict(db.execute(select(Document.rel_path, Document.id).where(Document.project_id == project_id)).all())
    return to_ref, from_ref, docs


def _resolve_snapshot(snap: dict, from_ref, docs) -> dict:
    """스냅샷의 (문서, 청크 순번) 출처를 현재 DB 의 id 로 바꾼다."""
    for sec in snap["sections"]:
        for it in sec["items"]:
            for c in it.get("citations", []):
                ref = c.pop("ref", None)
                if ref:
                    cid, did = from_ref.get((ref[0], ref[1]), (None, docs.get(ref[0])))
                    c["chunk_id"], c["document_id"] = cid, did
            if "document_ref" in (it.get("data") or {}):
                it["data"]["document_id"] = docs.get(it["data"].pop("document_ref"))
    return snap


def _write_state(db: Session, h: Handover, snap: dict) -> dict:
    """스냅샷을 현재 상태로 쓴다. {스냅샷 항목 id: 새 항목 id} 를 돌려준다."""
    db.execute(delete(HandoverSection).where(HandoverSection.handover_id == h.id))
    db.flush()
    mapping: dict = {}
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
            if ip.get("id") is not None:
                mapping[ip["id"]] = item.id
            ip["id"] = item.id
            for cp in ip.get("citations", []):
                c = ItemCitation(item_id=item.id, chunk_id=cp.get("chunk_id"), document_id=cp.get("document_id"),
                                 label=cp.get("label", ""), quote=cp.get("quote", ""), verified=cp.get("verified", True))
                db.add(c)
                db.flush()
                cp["id"] = c.id
        sp["id"] = sec.id
    db.expire(h)
    return mapping


def load_demo(db: Session, force: bool = False) -> int:
    existing = db.scalars(select(Project).where(Project.is_demo.is_(True))).all()
    if existing and not force:
        return existing[0].id
    if not SNAPSHOT.exists():
        raise FileNotFoundError(f"데모 스냅샷이 없습니다: {SNAPSHOT}")
    for p in existing:
        db.delete(p)
    db.commit()

    data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    pinfo = data["project"]
    project = Project(**{k: v for k, v in pinfo.items() if k in ("name", "org", "dept", "task_name", "predecessor", "successor", "description")},
                      handover_date=dt.date.fromisoformat(pinfo["handover_date"]) if pinfo.get("handover_date") else None,
                      is_demo=True)
    db.add(project)
    db.commit()
    log.info("데모 프로젝트 불러오는 중: %s", project.name)
    _import_folder(db, project.id, data["source_dir"])
    _, from_ref, docs = _chunk_maps(db, project.id)

    revisions = data.get("revisions", [])
    if revisions:
        h = Handover(project_id=project.id, title=data["handover"]["title"], generated_with=data["handover"].get("generated_with", ""))
        db.add(h)
        db.flush()
        snaps = [_resolve_snapshot(rev["snapshot"], from_ref, docs) for rev in revisions]
        final = json.loads(json.dumps(snaps[-1]))
        mapping = _write_state(db, h, final)
        sec_ids = {s["key"]: s["id"] for s in final["sections"]}
        for rev, snap in zip(revisions, snaps):
            # 이전 버전의 항목 id 를 현재 id 로 바꿔 버전 비교가 같은 항목끼리 짝짓게 한다.
            for sec in snap["sections"]:
                sec["id"] = sec_ids.get(sec["key"])
                for it in sec["items"]:
                    it["id"] = mapping.get(it.get("id"))
                    for c in it.get("citations", []):
                        c["id"] = None
            db.add(Revision(handover_id=h.id, version_no=rev["version_no"], action=rev["action"], author=rev["author"],
                            comment=rev.get("comment", ""), snapshot=snap))
        hs = data["handover"]
        h.status, h.version_no = hs["status"], revisions[-1]["version_no"]
        h.published_version = hs.get("published_version")
        h.approved_by = hs.get("approved_by", "")
        now = dt.datetime.now(dt.timezone.utc)
        h.approved_at = now if h.status in ("approved", "published") else None
        h.published_at = now if h.published_version else None
        db.commit()
    for q in data.get("qa", []):
        cites = q.get("citations", [])
        for c in cites:
            ref = c.pop("ref", None)
            if ref:
                c["chunk_id"], c["document_id"] = from_ref.get((ref[0], ref[1]), (None, docs.get(ref[0])))
        db.add(QALog(project_id=project.id, question=q["question"], answer=q["answer"], citations=cites,
                     model=q.get("model", ""), mode=q.get("mode", "rules")))
    if data.get("manual"):
        db.merge(AppSetting(key=f"manual:{project.id}", value={"v": data["manual"]}))
    db.commit()
    log.info("데모 프로젝트 준비 완료 (id=%s)", project.id)
    return project.id


def export_demo(db: Session, project_id: int, source_dir: str, out: Path = SNAPSHOT) -> Path:
    """현재 프로젝트 상태를 데모 스냅샷으로 저장한다(출처를 문서 경로·청크 순번으로 바꿔 저장)."""
    project = db.get(Project, project_id)
    h = db.scalar(select(Handover).where(Handover.project_id == project_id))
    to_ref, _, _ = _chunk_maps(db, project_id)
    doc_paths = dict(db.execute(select(Document.id, Document.rel_path).where(Document.project_id == project_id)).all())

    def conv(snap: dict) -> dict:
        snap = json.loads(json.dumps(snap))
        for sec in snap["sections"]:
            for it in sec["items"]:
                for c in it.get("citations", []):
                    ref = to_ref.get(c.get("chunk_id"))
                    c["ref"] = list(ref) if ref else [doc_paths.get(c.get("document_id")), -1]
                    c.pop("chunk_id", None)
                    c.pop("document_id", None)
                    c.pop("id", None)
                if (it.get("data") or {}).get("document_id"):
                    it["data"]["document_ref"] = doc_paths.get(it["data"].pop("document_id"))
                # 항목 id 는 남겨 둔다(불러올 때 버전 간 같은 항목을 잇는 열쇠로 쓴다).
            sec.pop("id", None)
        return snap

    revs = db.scalars(select(Revision).where(Revision.handover_id == h.id).order_by(Revision.version_no)).all() if h else []
    qa = []
    for q in db.scalars(select(QALog).where(QALog.project_id == project_id).order_by(QALog.id)):
        cites = []
        for c in q.citations:
            c = dict(c)
            ref = to_ref.get(c.pop("chunk_id", None))
            c["ref"] = list(ref) if ref else None
            c.pop("document_id", None)
            cites.append(c)
        qa.append({"question": q.question, "answer": q.answer, "citations": cites, "model": q.model, "mode": q.mode})
    manual = db.get(AppSetting, f"manual:{project_id}")
    data = {
        "version": 1,
        "exported_at": dt.datetime.now().isoformat(timespec="seconds"),
        "source_dir": source_dir,
        "project": {"name": project.name, "org": project.org, "dept": project.dept, "task_name": project.task_name,
                    "predecessor": project.predecessor, "successor": project.successor, "description": project.description,
                    "handover_date": project.handover_date.isoformat() if project.handover_date else None},
        "handover": {"title": h.title, "status": h.status, "published_version": h.published_version,
                     "approved_by": h.approved_by, "generated_with": h.generated_with} if h else None,
        "revisions": [{"version_no": r.version_no, "action": r.action, "author": r.author, "comment": r.comment,
                       "snapshot": conv(r.snapshot)} for r in revs],
        "qa": qa,
        "manual": manual.value["v"] if manual else None,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
