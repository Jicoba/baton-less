"""검색 API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..embed import get_embedder
from ..models import Project, Segment
from ..pii.service import Context, segment_matches
from ..search import MODES, search
from ..settings import get_settings
from .common import get_project_or_404

router = APIRouter()


@router.get("/projects/{pid}/search")
def search_project(
    pid: int,
    q: str = Query(..., min_length=1, max_length=500),
    mode: str = "",
    ext: list[str] = Query(default=[]),
    path: str = "",
    limit: int = Query(default=0, ge=0, le=100),
    mask: bool = True,
    db: Session = Depends(get_db),
):
    """mode: hybrid(기본) | vector | keyword · ext: 형식 필터(여러 개) · path: 폴더 경로 접두어 · mask: 개인정보 가리기

    q 에 검색 연산자를 쓸 수 있다: "구문" · -빼기 · 형식:pdf(한글·엑셀·워드·메일) · 폴더:회의
    """
    project: Project = get_project_or_404(db, pid)
    settings = get_settings()
    mode = mode or settings.search.default_mode
    if mode not in MODES:
        raise HTTPException(400, f"알 수 없는 검색 방식입니다: {mode}")
    try:
        res = search(db, pid, q.strip(), get_embedder(), mode=mode, limit=limit or settings.search.top_k,
                     exts=[e.lower() for e in ext if e] or None, path_prefix=path.strip())
    except ValueError as e:
        raise HTTPException(400, str(e))
    ctx = Context(db, project) if mask else None
    match_cache: dict[int, dict] = {}
    hits = []
    for h in res.hits:
        text = h.text
        if ctx:
            if h.document_id not in match_cache:
                match_cache[h.document_id] = segment_matches(db, h.document_id)
            segs = db.scalars(select(Segment).where(Segment.document_id == h.document_id, Segment.ord >= h.seg_start,
                                                    Segment.ord <= h.seg_end).order_by(Segment.ord))
            text = "\n".join(ctx.deid.apply(s.text, match_cache[h.document_id].get(s.id, [])) for s in segs)
        hits.append({
            "chunk_id": h.chunk_id, "document_id": h.document_id, "rel_path": ctx.path(h.rel_path) if ctx else h.rel_path,
            "filename": ctx.free_text(h.filename) if ctx else h.filename, "ext": h.ext,
            "title": ctx.free_text(h.title) if ctx else h.title, "label": h.label, "heading": h.heading, "text": text,
            "seg_start": h.seg_start, "seg_end": h.seg_end, "score": h.score, "keyword_score": h.keyword_score,
            "vector_score": None if h.vector_score is None else round(h.vector_score, 4), "via": h.via,
        })
    return {"query": q, "mode": res.mode, "mode_label": MODES[res.mode], "notice": res.notice,
            "embed_model": res.embed_model, "masked": mask, "operators": res.operators, "terms": res.terms, "hits": hits}
