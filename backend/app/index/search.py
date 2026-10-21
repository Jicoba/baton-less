"""하이브리드 검색: bi-gram 전문 검색 + pgvector 코사인 거리, RRF(Reciprocal Rank Fusion)로 결합."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..embed.providers import Embedder, EmbeddingError
from ..models import Chunk, Document
from .tokenize import build_tsquery

log = logging.getLogger(__name__)


@dataclass
class Hit:
    chunk_id: int
    document_id: int
    text: str
    text_masked: str
    label: str
    heading: str
    filename: str
    rel_path: str
    doc_kind: str
    doc_title: str
    score: float = 0.0
    via: list[str] = field(default_factory=list)  # keyword | vector

    @property
    def source_label(self) -> str:
        return f"{self.filename} · {self.label}" if self.label else self.filename


def keyword_search(db: Session, project_id: int, query: str, limit: int = 30,
                   document_ids: list[int] | None = None) -> list[tuple[int, float]]:
    q = build_tsquery(query)
    if not q:
        return []
    tsq = func.to_tsquery("simple", q)
    rank = func.ts_rank_cd(Chunk.search_tsv, tsq, 32).label("score")
    stmt = select(Chunk.id, rank).where(Chunk.project_id == project_id, Chunk.search_tsv.op("@@")(tsq))
    if document_ids:
        stmt = stmt.where(Chunk.document_id.in_(document_ids))
    stmt = stmt.order_by(rank.desc()).limit(limit)
    return [(r.id, float(r.score)) for r in db.execute(stmt)]


def vector_search(db: Session, project_id: int, qvec: list[float], model_id: str, limit: int = 30,
                  document_ids: list[int] | None = None) -> list[tuple[int, float]]:
    dist = Chunk.embedding.cosine_distance(qvec).label("dist")
    stmt = select(Chunk.id, dist).where(
        Chunk.project_id == project_id, Chunk.embed_model == model_id, Chunk.embedding.is_not(None))
    if document_ids:
        stmt = stmt.where(Chunk.document_id.in_(document_ids))
    stmt = stmt.order_by(dist).limit(limit)
    return [(r.id, 1.0 - float(r.dist)) for r in db.execute(stmt)]


def has_vectors(db: Session, project_id: int, model_id: str) -> bool:
    if not model_id:
        return False
    return db.scalar(select(func.count(Chunk.id)).where(
        Chunk.project_id == project_id, Chunk.embed_model == model_id, Chunk.embedding.is_not(None))) > 0


def load_hits(db: Session, ids_scores: list[tuple[int, float, list[str]]]) -> list[Hit]:
    if not ids_scores:
        return []
    ids = [i for i, _, _ in ids_scores]
    rows = db.execute(
        select(Chunk, Document).join(Document, Document.id == Chunk.document_id).where(Chunk.id.in_(ids))
    ).all()
    by_id = {c.id: (c, d) for c, d in rows}
    hits = []
    for cid, score, via in ids_scores:
        if cid not in by_id:
            continue
        c, d = by_id[cid]
        hits.append(Hit(
            chunk_id=c.id, document_id=d.id, text=c.text, text_masked=c.text_masked, label=c.label, heading=c.heading,
            filename=d.filename, rel_path=d.rel_path, doc_kind=d.doc_kind, doc_title=d.title, score=score, via=via,
        ))
    return hits


def hybrid_search(db: Session, project_id: int, query: str, embedder: Embedder | None = None, limit: int = 10,
                  document_ids: list[int] | None = None, k: int = 60,
                  kind_weight: dict[str, float] | None = None) -> list[Hit]:
    """키워드·벡터 순위를 RRF 로 합친다. 임베딩이 없거나 실패하면 키워드 결과만 쓴다."""
    kw = keyword_search(db, project_id, query, limit=limit * 3, document_ids=document_ids)
    vec: list[tuple[int, float]] = []
    if embedder is not None and embedder.enabled and has_vectors(db, project_id, embedder.model_id):
        try:
            vec = vector_search(db, project_id, embedder.embed_query(query), embedder.model_id,
                                limit=limit * 3, document_ids=document_ids)
        except EmbeddingError as e:
            log.warning("벡터 검색을 건너뜁니다: %s", e)
    fused: dict[int, float] = {}
    via: dict[int, list[str]] = {}
    for name, ranked in (("keyword", kw), ("vector", vec)):
        for rank, (cid, _) in enumerate(ranked):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (k + rank + 1)
            via.setdefault(cid, []).append(name)
    if not fused:
        return []
    hits = load_hits(db, [(cid, s, via[cid]) for cid, s in fused.items()])
    if kind_weight:
        for h in hits:
            h.score *= kind_weight.get(h.doc_kind, 1.0)
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:limit]


def project_has_text(db: Session, project_id: int) -> bool:
    return db.scalar(text("select exists(select 1 from chunks where project_id=:p)"), {"p": project_id})
