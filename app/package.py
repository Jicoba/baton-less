"""옮기기 파일(.baton.zip): 전임자 PC 에서 내보내 후임자 PC 에서 가져온다.

담는 것: 원본(+HWP 의 HWPX 변환본) · 문서별 추출 결과(문단·표 행) · 검색 단위·벡터 · 사람이 정한 개인정보 규칙 ·
인수인계서(지금 내용 · 버전 기록 · 인수 확인) · 질의응답 기록 · 전임자 질문함.
담지 않는 것: 개인정보 탐지 위치(가져온 뒤 다시 탐지) · AI 호출 기록 · 작업 기록 · 설정 · API 키.
DB 번호는 PC 마다 다르므로 출처의 document_id·chunk_id 를 '파일 경로 + 청크 순번'으로 바꿔 담고, 가져올 때 되돌린다.
가져온 PC 의 검색 모델이 다르면 벡터는 버리고 다시 계산한다(데모 스냅샷과 같은 방식, app/demo.py).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import zipfile
from typing import IO, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import __version__
from .demo import _restore_document, snapshot_document
from .embed import get_embedder
from .handover import doc_style
from .ingest import _name_ext, safe_rel_path
from .models import (Chunk, Document, DocumentFile, Handover, HandoverAck, HandoverQuestion, HandoverRevision, PIIRule,
                     ManualVersion, Project, QALog)
from .pii.service import detect_project
from .settings import get_settings

FORMAT, VERSION = "baton-package", 1
SUFFIX = ".baton.zip"
CANNOT_OPEN = ("이 파일은 열 수 없습니다. 전임자가 [다른 PC 로 옮기기]로 만든 .baton.zip 파일인지 확인하고, "
               "받다가 끊겼을 수 있으니 다시 받아 보세요.")
MB = 1024 * 1024
OVERHEAD_MB = 200  # 추출 결과·벡터 JSON 몫(원본 총량 한도 위에 더 받아 줌)


class PackageError(ValueError):
    pass


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value else None


def _when(value: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _portable(obj: Any, docs: dict[int, Document], chunks: dict[int, tuple[int, int]]) -> Any:
    """출처(document_id · chunk_id)를 다른 PC 에서도 찾을 수 있게 파일 경로(_doc) · [파일 경로, 청크 순번](_chunk)으로 바꾼다."""
    if isinstance(obj, list):
        return [_portable(x, docs, chunks) for x in obj]
    if not isinstance(obj, dict):
        return obj
    out = {k: _portable(v, docs, chunks) for k, v in obj.items()}
    if "document_id" in obj:
        d = docs.get(obj["document_id"])
        out["document_id"], out["_doc"] = None, d.rel_path if d else None
    if "chunk_id" in obj:
        doc_id, ord_ = chunks.get(obj["chunk_id"], (None, None))
        d = docs.get(doc_id)
        out["chunk_id"], out["_chunk"] = None, [d.rel_path, ord_] if d else None
    return out


def _local(obj: Any, docs: dict[str, Document], chunks: dict[tuple[int, int], int]) -> Any:
    """_portable 을 되돌린다: 파일 경로 · 청크 순번 → 이 DB 의 문서 · 청크 번호."""
    if isinstance(obj, list):
        return [_local(x, docs, chunks) for x in obj]
    if not isinstance(obj, dict):
        return obj
    out = {k: _local(v, docs, chunks) for k, v in obj.items() if k not in ("_doc", "_chunk")}
    if "_doc" in obj:
        d = docs.get(obj["_doc"] or "")
        out["document_id"] = d.id if d else None
    if "_chunk" in obj:
        ref = obj["_chunk"] if isinstance(obj["_chunk"], list) and len(obj["_chunk"]) == 2 else None
        d = docs.get(str(ref[0])) if ref else None
        out["chunk_id"] = chunks.get((d.id, ref[1])) if d else None
    return out


# ───────────────────────── 내보내기 ─────────────────────────

def export_package(db: Session, project: Project, out: IO[bytes]) -> dict:
    """프로젝트를 옮기기 파일 ZIP 으로 out 에 쓴다. 원본은 하나씩 읽어 메모리를 아낀다."""
    model_id = get_embedder().model_id
    docs = list(db.scalars(select(Document).where(Document.project_id == project.id).order_by(Document.rel_path)))
    by_id = {d.id: d for d in docs}
    chunk_refs = {cid: (did, o) for cid, did, o in db.execute(
        select(Chunk.id, Chunk.document_id, Chunk.ord).where(Chunk.project_id == project.id))}
    port = lambda obj: _portable(obj, by_id, chunk_refs)  # noqa: E731
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        entries = []
        for i, doc in enumerate(docs):
            snap = snapshot_document(db, doc, model_id) | {"size": doc.size}
            row = db.get(DocumentFile, doc.id)
            if row is not None:
                zf.writestr(f"originals/{i}", row.data)
                snap["original"] = i
                if row.converted:
                    zf.writestr(f"converted/{i}", row.converted)
                    snap["converted"] = True
                db.expunge(row)  # 큰 원본을 세션에 붙잡아 두지 않는다
            entries.append(snap)
        zf.writestr("documents.json", json.dumps(entries, ensure_ascii=False))

        h = db.scalar(select(Handover).where(Handover.project_id == project.id))
        handover = None
        if h is not None:
            revs = db.scalars(select(HandoverRevision).where(HandoverRevision.handover_id == h.id).order_by(HandoverRevision.version_no))
            acks = db.scalars(select(HandoverAck).where(HandoverAck.handover_id == h.id))
            handover = {
                "title": h.title, "status": h.status, "version_no": h.version_no, "published_version": h.published_version,
                "info": h.info, "content": port(h.content), "generated_with": h.generated_with, "approved_by": h.approved_by,
                "approved_at": _iso(h.approved_at), "published_at": _iso(h.published_at),
                "revisions": [{"version_no": r.version_no, "action": r.action, "status": r.status, "author": r.author,
                               "comment": r.comment, "content": port(r.content), "usage": r.usage, "created_at": _iso(r.created_at)} for r in revs],
                "acks": [{"version_no": a.version_no, "section_key": a.section_key, "by": a.by, "at": _iso(a.at)} for a in acks],
            }
        qa = [{"id": q.id, "question": q.question, "answer": q.answer, "citations": port(q.citations), "mode": q.mode,
               "model": q.model, "basis": q.basis, "feedback": q.feedback, "unverified": q.unverified,
               "trace": q.trace or {}, "created_at": _iso(q.created_at)}
              for q in db.scalars(select(QALog).where(QALog.project_id == project.id).order_by(QALog.id))]
        questions = [{"key": q.key, "source": q.source, "section_key": q.section_key, "item_id": q.item_id, "question": q.question,
                      "context": q.context, "answer": q.answer, "status": q.status, "asked_by": q.asked_by,
                      "answered_by": q.answered_by, "qa_log_id": q.qa_log_id, "created_at": _iso(q.created_at),
                      "answered_at": _iso(q.answered_at)}
                     for q in db.scalars(select(HandoverQuestion).where(HandoverQuestion.project_id == project.id).order_by(HandoverQuestion.id))]
        manuals = [{"version_no": m.version_no, "level": m.level, "who": m.who, "mode": m.mode, "model": m.model, "basis": m.basis,
                    "notice": m.notice, "content": port(m.content), "usage": m.usage, "created_at": _iso(m.created_at)}
                   for m in db.scalars(select(ManualVersion).where(ManualVersion.project_id == project.id).order_by(ManualVersion.version_no))]
        rules = [{"pii_type": r.pii_type, "value": r.value, "action": r.action}
                 for r in db.scalars(select(PIIRule).where(PIIRule.project_id == project.id))]
        zf.writestr("project.json", json.dumps({
            "project": {"name": project.name, "description": project.description, "pii_policy": project.pii_policy,
                        "section_plan": project.section_plan or {}, "doc_style": project.doc_style or {}},
            "pii_rules": rules, "handover": handover, "qa": qa, "questions": questions, "manuals": manuals}, ensure_ascii=False))
        counts = {"documents": len(docs), "originals": sum(1 for e in entries if "original" in e),
                  "chunks": sum(len(e["chunks"]) for e in entries), "qa": len(qa), "questions": len(questions),
                  "handover_versions": len(handover["revisions"]) if handover else 0}
        manifest = {"format": FORMAT, "version": VERSION, "app_version": __version__, "embed_model": model_id,
                    "created": dt.datetime.now(dt.timezone.utc).isoformat(), "project": project.name, "counts": counts}
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    return manifest


# ───────────────────────── 가져오기 ─────────────────────────

def is_package(data: bytes) -> bool:
    """옮기기 파일인가(자료 화면에 잘못 넣는 것을 막는다)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if zf.getinfo("manifest.json").file_size > MB:
                return False
            return json.loads(zf.read("manifest.json")).get("format") == FORMAT
    except Exception:  # noqa: BLE001 — 암호·손상 등으로 못 읽으면 옮기기 파일이 아니라 보통 ZIP 으로 처리한다
        return False


def _json(zf: zipfile.ZipFile, name: str) -> Any:
    try:
        return json.loads(zf.read(name))
    except KeyError as e:
        raise PackageError(CANNOT_OPEN) from e
    except ValueError as e:
        raise PackageError(CANNOT_OPEN) from e


def import_package(db: Session, src: IO[bytes], owner: str = "") -> tuple[Project, dict]:
    """옮기기 파일을 새 프로젝트로 가져온다. 반환: (프로젝트, {"needs_embedding": 벡터를 다시 계산해야 하는지, ...})."""
    try:
        zf = zipfile.ZipFile(src)
    except zipfile.BadZipFile as e:
        raise PackageError(CANNOT_OPEN) from e
    with zf:
        limit = get_settings().app.max_project_mb
        total = sum(i.file_size for i in zf.infolist())  # 풀었을 때 크기(압축 폭탄 막기)
        if limit and total > (limit + OVERHEAD_MB) * MB:
            raise PackageError(f"이 파일을 풀면 {total / MB:,.0f}MB 로, 이 PC 의 프로젝트 한도({limit:,}MB)를 넘습니다(.env MAX_PROJECT_MB).")
        manifest = _json(zf, "manifest.json")
        if manifest.get("format") != FORMAT:
            raise PackageError(CANNOT_OPEN)
        if int(manifest.get("version", 0)) > VERSION:
            raise PackageError("더 새로운 Baton-less 에서 만든 파일입니다. 프로그램을 새로 받은 뒤 다시 열어 주세요.")
        entries, body = _json(zf, "documents.json"), _json(zf, "project.json")

        info = body.get("project") or {}
        style = info.get("doc_style") or {}
        p = Project(name=f"{(info.get('name') or '가져온 프로젝트').removesuffix(' (가져옴)')[:180]} (가져옴)", description=info.get("description") or "", section_plan=info.get("section_plan") or {},
                    pii_policy=info.get("pii_policy") or {}, doc_style=doc_style.normalize(style) if style else {}, owner=owner)
        db.add(p)
        db.flush()
        emb = get_embedder()
        use_vectors = emb.enabled and manifest.get("embed_model") == emb.model_id
        by_path: dict[str, Document] = {}
        for snap in entries:
            rel = safe_rel_path(str(snap.get("rel_path") or ""))
            if rel in by_path:
                continue
            doc = Document(project_id=p.id, rel_path=rel, size=int(snap.get("size") or 0), sha256=str(snap.get("sha256") or "")[:64])
            doc.filename, doc.ext = _name_ext(rel)
            db.add(doc)
            db.flush()
            if isinstance(snap.get("original"), int):
                data = zf.read(f"originals/{snap['original']}")
                if hashlib.sha256(data).hexdigest() != doc.sha256:
                    raise PackageError(f"옮기기 파일 안의 원본이 손상되었습니다: {rel}")
                conv = zf.read(f"converted/{snap['original']}") if snap.get("converted") else None
                db.add(DocumentFile(document_id=doc.id, data=data, converted=conv))
            _restore_document(db, doc, snap, use_vectors)
            by_path[rel] = doc
        db.flush()
        chunks = {(c.document_id, c.ord): c.id for c in db.scalars(select(Chunk).where(Chunk.project_id == p.id))}
        local = lambda obj: _local(obj, by_path, chunks)  # noqa: E731

        for r in body.get("pii_rules") or []:
            db.add(PIIRule(project_id=p.id, pii_type=str(r["pii_type"])[:20], value=str(r["value"])[:300], action=str(r["action"])[:10]))
        if h := body.get("handover"):
            row = Handover(project_id=p.id, title=h.get("title") or "", status=h.get("status") or "draft",
                           version_no=int(h.get("version_no") or 0), published_version=h.get("published_version"),
                           info=h.get("info") or {}, content=local(h.get("content") or {}), generated_with=h.get("generated_with") or "",
                           approved_by=h.get("approved_by") or "", approved_at=_when(h.get("approved_at")),
                           published_at=_when(h.get("published_at")))
            db.add(row)
            db.flush()
            for r in h.get("revisions") or []:
                db.add(HandoverRevision(handover_id=row.id, version_no=int(r["version_no"]), action=r.get("action") or "save",
                                        status=r.get("status") or "", author=r.get("author") or "", comment=r.get("comment") or "",
                                        content=local(r.get("content") or {}), usage=r.get("usage") or {},
                                        created_at=_when(r.get("created_at")) or dt.datetime.now(dt.timezone.utc)))
            for a in h.get("acks") or []:
                db.add(HandoverAck(handover_id=row.id, version_no=int(a["version_no"]), section_key=str(a["section_key"])[:40],
                                   by=a.get("by") or "", at=_when(a.get("at")) or dt.datetime.now(dt.timezone.utc)))
        for m in body.get("manuals") or []:
            db.add(ManualVersion(project_id=p.id, version_no=int(m["version_no"]), level=m.get("level") or "new", who=m.get("who") or "",
                                 mode=m.get("mode") or "rules", model=m.get("model") or "", basis=m.get("basis") or "",
                                 notice=m.get("notice") or "", content=local(m.get("content") or {}), usage=m.get("usage") or {},
                                 created_at=_when(m.get("created_at")) or dt.datetime.now(dt.timezone.utc)))
        qa_ids: dict[int, int] = {}
        for q in body.get("qa") or []:
            row = QALog(project_id=p.id, question=q.get("question") or "", answer=q.get("answer") or "",
                        citations=local(q.get("citations") or []), mode=q.get("mode") or "rules", model=q.get("model") or "",
                        basis=q.get("basis") or "", feedback=q.get("feedback") or "", unverified=q.get("unverified") or [],
                        trace=q.get("trace") or {}, created_at=_when(q.get("created_at")) or dt.datetime.now(dt.timezone.utc))
            db.add(row)
            db.flush()
            qa_ids[q.get("id")] = row.id
        for q in body.get("questions") or []:
            db.add(HandoverQuestion(
                project_id=p.id, key=q.get("key") or "", source=q.get("source") or "auto", section_key=q.get("section_key") or "",
                item_id=q.get("item_id") or "", question=q.get("question") or "", context=q.get("context") or "",
                answer=q.get("answer") or "", status=q.get("status") or "open", asked_by=q.get("asked_by") or "",
                answered_by=q.get("answered_by") or "", qa_log_id=qa_ids.get(q.get("qa_log_id")),
                created_at=_when(q.get("created_at")) or dt.datetime.now(dt.timezone.utc), answered_at=_when(q.get("answered_at"))))
        db.flush()
        pii = detect_project(db, p.id)  # 탐지 위치는 문장 번호에 묶여 있어 옮기지 않고 다시 찾는다
        db.commit()
    return p, {"documents": len(by_path), "chunks": len(chunks), "pii": pii, "vectors_reused": use_vectors,
               "needs_embedding": bool(emb.enabled and chunks and not use_vectors),
               "from": manifest.get("project"), "created": manifest.get("created")}
