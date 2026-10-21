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
DEMO_NAME = "데모 · 가온시 디지털교육 업무"
DEMO_DESC = "합성 모의데이터(가상의 가온시 디지털교육 담당자 업무 폴더). 실제 개인정보는 없습니다."


def _mock_files() -> list[tuple[str, bytes]]:
    return [(p.relative_to(MOCK_DIR).as_posix(), p.read_bytes()) for p in sorted(MOCK_DIR.rglob("*")) if p.is_file()]


def _vec_to_b64(vec) -> str:
    return base64.b64encode(np.asarray(vec, dtype=np.float32).tobytes()).decode()


def _b64_to_vec(text: str) -> list[float]:
    return np.frombuffer(base64.b64decode(text), dtype=np.float32).astype(float).tolist()


def demo_project(db: Session) -> Project | None:
    return db.scalar(select(Project).where(Project.is_demo.is_(True)).order_by(Project.id))


def load_demo(db: Session, force: bool = False) -> Project | None:
    if not MOCK_DIR.exists():
        log.info("모의데이터 폴더가 없어 데모를 건너뜁니다.")
        return None
    existing = demo_project(db)
    if existing and not force:
        return existing
    if existing:
        db.delete(existing)
        db.commit()
    settings = get_settings()
    project = Project(name=DEMO_NAME, description=DEMO_DESC, is_demo=True)
    db.add(project)
    db.commit()

    snapshot = {}
    if SNAPSHOT.exists():
        snapshot = json.loads(gzip.decompress(SNAPSHOT.read_bytes()))
    snap_docs = {d["rel_path"]: d for d in snapshot.get("documents", [])}
    use_vectors = snapshot.get("embed_model") == get_embedder().model_id and get_embedder().enabled

    summary = Registered()
    restored = 0
    for rel_path, data in _mock_files():
        doc = register_file(db, project.id, rel_path, data, settings, summary)
        snap = snap_docs.get(rel_path)
        if doc is None or doc.status != "pending" or not snap or snap.get("sha256") != doc.sha256:
            continue
        _restore_document(db, doc, snap, use_vectors)
        restored += 1
    db.commit()
    detect_project(db, project.id)
    log.info("데모 불러옴: 문서 %d개(스냅샷 %d개)", summary.added, restored)

    pending = db.scalar(select(Document.id).where(Document.project_id == project.id, Document.status == "pending"))
    missing_vec = db.scalar(select(Chunk.id).where(Chunk.project_id == project.id, Chunk.embedding.is_(None)))
    if pending or (missing_vec and get_embedder().enabled):
        pid = project.id
        try:
            start_job(db, pid, "ingest", lambda s, prog: process_project(s, pid, prog), "데모 자료 처리 대기 중")
        except JobBusy:
            pass
    return project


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


def export_snapshot(db: Session, project_id: int, path: Path = SNAPSHOT) -> dict:
    """프로젝트의 추출 결과·청크·벡터를 스냅샷 파일로 저장한다(scripts/build_demo_snapshot.py 가 사용)."""
    model_id = get_embedder().model_id
    out = {"version": 1, "created": dt.datetime.now(dt.timezone.utc).isoformat(), "embed_model": model_id, "documents": []}
    for doc in db.scalars(select(Document).where(Document.project_id == project_id, Document.status.in_(("done", "failed")))
                          .order_by(Document.rel_path)):
        segs = db.scalars(select(Segment).where(Segment.document_id == doc.id).order_by(Segment.ord)).all()
        chunks = db.scalars(select(Chunk).where(Chunk.document_id == doc.id).order_by(Chunk.ord)).all()
        out["documents"].append({
            "rel_path": doc.rel_path, "sha256": doc.sha256, "status": doc.status, "error": doc.error,
            "title": doc.title, "meta": doc.meta, "warnings": doc.warnings,
            "segments": [[s.kind, s.text, s.loc, s.label] for s in segs],
            "chunks": [{"ord": c.ord, "seg_start": c.seg_start, "seg_end": c.seg_end, "text": c.text, "label": c.label,
                        "heading": c.heading, "model": c.embed_model,
                        "vec": _vec_to_b64(c.embedding) if c.embedding is not None and c.embed_model == model_id else ""}
                       for c in chunks],
        })
    path.write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False).encode("utf-8"), mtime=0))
    return {"documents": len(out["documents"]), "bytes": path.stat().st_size, "embed_model": model_id}

