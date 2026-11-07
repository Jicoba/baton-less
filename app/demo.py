"""데모 모드: 합성 모의데이터 폴더(demo/mock_data)와 미리 만든 색인(demo/snapshot.json.gz)을 불러온다.

스냅샷에는 추출 결과·청크·벡터가 들어 있어, 첫 실행에서 임베딩 모델을 내려받기 전에도 화면과 키워드 검색을
바로 확인할 수 있다. 원본 파일이 바뀌었거나 다른 임베딩 모델을 쓰면 그 부분만 다시 계산한다.
"""
from __future__ import annotations

import base64
import datetime as dt
import gzip
import json
import logging
from pathlib import Path

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from .embed import get_embedder
from .ingest import Registered, process_project, register_file
from .jobs import JobBusy, start_job
from .models import Chunk, Document, Project, Segment
from .pii.service import detect_project
from .search import build_search_text
from .settings import ROOT_DIR, get_settings

log = logging.getLogger(__name__)
MOCK_DIR = ROOT_DIR / "demo" / "mock_data"
SNAPSHOT = ROOT_DIR / "demo" / "snapshot.json.gz"
HANDOVER_SNAPSHOT = ROOT_DIR / "demo" / "handover_ai.json.gz"  # 미리 만든 AI 초안(키 없이도 AI 결과를 보여 준다)
DEMO_INFO = {"org": "가온시", "dept": "디지털혁신과 디지털역량팀", "task": "공무원 디지털·AI 역량강화 교육 운영",
             "predecessor": "김도윤 주무관", "successor": "", "date": ""}
DEMO_NAME = "데모 · 가온시 디지털교육 업무"
DEMO_DESC = "합성 모의데이터(가상의 가온시 디지털교육 담당자 업무 폴더). 실제 개인정보는 없습니다."


def _mock_files() -> list[tuple[str, bytes]]:
    return [(p.relative_to(MOCK_DIR).as_posix(), p.read_bytes()) for p in sorted(MOCK_DIR.rglob("*")) if p.is_file()]


def _vec_to_b64(vec) -> str:
    return base64.b64encode(np.asarray(vec, dtype=np.float32).tobytes()).decode()


def _b64_to_vec(text: str) -> list[float]:
    return np.frombuffer(base64.b64decode(text), dtype=np.float32).astype(float).tolist()


def demo_project(db: Session, owner: str = "") -> Project | None:
    return db.scalar(select(Project).where(Project.is_demo.is_(True), Project.owner == owner).order_by(Project.id))


def load_demo(db: Session, force: bool = False, owner: str = "") -> Project | None:
    """데모 프로젝트를 불러온다. owner 를 주면 그 작업공간(웹 체험판의 브라우저)만의 사본을 만든다."""
    if not MOCK_DIR.exists():
        log.info("모의데이터 폴더가 없어 데모를 건너뜁니다.")
        return None
    existing = demo_project(db, owner)
    if existing and not force:
        demo_handover(db, existing)  # 예전에 불러온 데모에 인수인계서가 없으면 채운다(있으면 그대로)
        return existing
    if existing:
        db.delete(existing)
        db.commit()
    project = Project(name=DEMO_NAME, description=DEMO_DESC, is_demo=True, owner=owner)
    db.add(project)
    db.commit()
    summary, restored = fill_from_mock(db, project)
    log.info("데모 불러옴: 문서 %d개(스냅샷 %d개)", summary.added, restored)

    pending = db.scalar(select(Document.id).where(Document.project_id == project.id, Document.status == "pending"))
    missing_vec = db.scalar(select(Chunk.id).where(Chunk.project_id == project.id, Chunk.embedding.is_(None)))
    pid = project.id
    if not pending:
        demo_handover(db, project)
    if pending or (missing_vec and get_embedder().enabled):
        def run(s: Session, prog):
            result = process_project(s, pid, prog)
            demo_handover(s, s.get(Project, pid))
            return result
        try:
            start_job(db, pid, "ingest", run, "데모 자료 처리 대기 중")
        except JobBusy:
            pass
    return project


def fill_from_mock(db: Session, project: Project) -> tuple[Registered, int]:
    """모의데이터 파일을 프로젝트에 등록하고, 스냅샷과 내용이 같은 문서는 추출 결과·청크·벡터를 그대로 넣는다.

    스냅샷이 없거나 내용이 다른 문서는 '대기'로 남는다(process_project 로 처리). 반환: (등록 요약, 스냅샷으로 채운 문서 수)
    """
    snapshot = {}
    if SNAPSHOT.exists():
        snapshot = json.loads(gzip.decompress(SNAPSHOT.read_bytes()))
    snap_docs = {d["rel_path"]: d for d in snapshot.get("documents", [])}
    use_vectors = snapshot.get("embed_model") == get_embedder().model_id and get_embedder().enabled
    summary = Registered()
    restored = 0
    for rel_path, data in _mock_files():
        doc = register_file(db, project.id, rel_path, data, get_settings(), summary)
        snap = snap_docs.get(rel_path)
        if doc is None or doc.status != "pending" or not snap or snap.get("sha256") != doc.sha256:
            continue
        _restore_document(db, doc, snap, use_vectors)
        restored += 1
    db.commit()
    detect_project(db, project.id)
    return summary, restored


def demo_handover(db: Session, project: Project) -> None:
    """데모 인수인계서: v1 규칙 기반 초안(지금 만듦) → v2 미리 만든 AI 초안(있고 자료가 같으면). 이미 있으면 그대로 둔다."""
    from .handover import draft, plan, questions, store

    if store.get(db, project.id) is not None:
        return
    try:
        results = draft.generate(db, project, DEMO_INFO, profile="none")
        store.save_generated(db, project, results, DEMO_INFO, author="데모")
        snap = _load_handover_snapshot(db, project.id)
        if snap:
            # 미리 만든 AI 초안에 없는 추천 섹션은 방금 만든 규칙 초안의 것을 문서 순서대로 끼운다
            known = {s["key"] for s in snap["content"]["sections"]}
            extra = [s for s in store.get(db, project.id).content.get("sections", []) if s["key"] not in known]
            order = {k: i for i, k in enumerate(plan.order_keys(project))}
            snap["content"]["sections"] = sorted([*snap["content"]["sections"], *extra], key=lambda s: order.get(s["key"], len(order)))
            store.replace_content(db, store.get(db, project.id), snap["content"], snap.get("generated_with", ""), "데모",
                                  f"AI 초안 — {snap.get('label', '')} (미리 만든 결과, {snap.get('created', '')[:10]})")
        questions.sync(db, project)  # 초안의 빈 곳(누락·충돌·불확실)으로 전임자 질문함을 채운다
    except Exception:  # noqa: BLE001 — 데모 초안이 실패해도 앱은 동작
        db.rollback()
        log.exception("데모 인수인계서를 만들지 못했습니다")


def _load_handover_snapshot(db: Session, project_id: int) -> dict | None:
    """미리 만든 AI 초안의 출처(파일 경로 · 청크 순번)를 이 DB 의 문서·청크 번호로 바꾼다. 자료가 바뀌었으면 쓰지 않는다."""
    if not HANDOVER_SNAPSHOT.exists():
        return None
    snap = json.loads(gzip.decompress(HANDOVER_SNAPSHOT.read_bytes()))
    docs = {d.rel_path: d for d in db.scalars(select(Document).where(Document.project_id == project_id))}
    if any(docs.get(p) is None or docs[p].sha256 != sha for p, sha in snap.get("files", {}).items()):
        log.info("모의데이터가 바뀌어 미리 만든 AI 초안을 쓰지 않습니다.")
        return None
    chunks = {(c.document_id, c.ord): c.id for c in db.scalars(select(Chunk).where(Chunk.project_id == project_id))}
    for sec in snap["content"]["sections"]:
        for it in sec["items"]:
            for c in it["citations"]:
                d = docs.get(c.pop("rel_path_key", c.get("rel_path")))
                c["document_id"] = d.id if d else None
                c["chunk_id"] = chunks.get((d.id, c.pop("chunk_ord", -1))) if d else None
    return snap


def export_handover_snapshot(db: Session, project_id: int, label: str, path: Path = HANDOVER_SNAPSHOT) -> dict:
    """인수인계서 지금 내용을 출처를 파일 경로·청크 순번으로 바꿔 저장한다(scripts/build_demo_snapshot.py --handover)."""
    from .handover import store

    h = store.get(db, project_id)
    docs = {d.id: d for d in db.scalars(select(Document).where(Document.project_id == project_id))}
    ords = dict(db.execute(select(Chunk.id, Chunk.ord).where(Chunk.project_id == project_id)).all())
    content = json.loads(json.dumps(h.content))
    for sec in content["sections"]:
        for it in sec["items"]:
            for c in it["citations"]:
                d = docs.get(c.get("document_id"))
                c["rel_path_key"] = d.rel_path if d else c.get("rel_path")
                c["chunk_ord"] = ords.get(c.get("chunk_id"), -1)
    out = {"version": 1, "created": dt.datetime.now(dt.timezone.utc).isoformat(), "label": label,
           "generated_with": h.generated_with, "files": {d.rel_path: d.sha256 for d in docs.values() if d.status == "done"},
           "content": content}
    path.write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False).encode("utf-8"), mtime=0))
    return {"bytes": path.stat().st_size, "items": sum(len(s["items"]) for s in content["sections"])}


def _restore_document(db: Session, doc: Document, snap: dict, use_vectors: bool) -> None:
    doc.status, doc.error = snap["status"], snap.get("error", "")
    doc.title, doc.meta, doc.warnings = snap.get("title", ""), snap.get("meta", {}), snap.get("warnings", [])
    doc.processed_at = dt.datetime.now(dt.timezone.utc)
    segs = [Segment(document_id=doc.id, ord=i, kind=k, text=t, loc=loc, label=label)
            for i, (k, t, loc, label) in enumerate(snap.get("segments", []))]
    db.add_all(segs)
    doc.segment_count = len(segs)
    doc.char_count = sum(len(s.text) for s in segs)
    for ch in snap.get("chunks", []):
        db.add(Chunk(
            project_id=doc.project_id, document_id=doc.id, ord=ch["ord"], seg_start=ch["seg_start"],
            seg_end=ch["seg_end"], text=ch["text"], label=ch["label"], heading=ch["heading"],
            search_text=build_search_text(doc.title, doc.filename, ch["heading"], ch["text"]),
            embedding=_b64_to_vec(ch["vec"]) if use_vectors and ch.get("vec") else None,
            embed_model=ch.get("model", "") if use_vectors and ch.get("vec") else "",
        ))


def snapshot_document(db: Session, doc: Document, model_id: str) -> dict:
    """문서 하나의 추출 결과·검색 단위·벡터(지금 검색 모델의 것만)를 옮길 수 있는 꼴로(데모 스냅샷 · 옮기기 파일)."""
    segs = db.scalars(select(Segment).where(Segment.document_id == doc.id).order_by(Segment.ord)).all()
    chunks = db.scalars(select(Chunk).where(Chunk.document_id == doc.id).order_by(Chunk.ord)).all()
    return {
        "rel_path": doc.rel_path, "sha256": doc.sha256, "status": doc.status, "error": doc.error,
        "title": doc.title, "meta": doc.meta, "warnings": doc.warnings,
        "segments": [[s.kind, s.text, s.loc, s.label] for s in segs],
        "chunks": [{"ord": c.ord, "seg_start": c.seg_start, "seg_end": c.seg_end, "text": c.text, "label": c.label,
                    "heading": c.heading, "model": c.embed_model,
                    "vec": _vec_to_b64(c.embedding) if c.embedding is not None and c.embed_model == model_id else ""}
                   for c in chunks],
    }


def export_snapshot(db: Session, project_id: int, path: Path = SNAPSHOT) -> dict:
    """프로젝트의 추출 결과·청크·벡터를 스냅샷 파일로 저장한다(scripts/build_demo_snapshot.py 가 사용)."""
    model_id = get_embedder().model_id
    out = {"version": 1, "created": dt.datetime.now(dt.timezone.utc).isoformat(), "embed_model": model_id, "documents": []}
    for doc in db.scalars(select(Document).where(Document.project_id == project_id, Document.status.in_(("done", "failed")))
                          .order_by(Document.rel_path)):
        out["documents"].append(snapshot_document(db, doc, model_id))
    path.write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False).encode("utf-8"), mtime=0))
    return {"documents": len(out["documents"]), "bytes": path.stat().st_size, "embed_model": model_id}

