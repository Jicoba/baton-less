"""검색: 벡터(의미) 검색 · 키워드 검색 · 하이브리드(RRF 결합).

키워드 검색은 PostgreSQL 전문 검색('simple' 사전)에 한국어 2글자 단위(bi-gram) 토큰을 넣어 쓴다.
'회신대기', '회신 대기 중', '회신을' 이 모두 '회신' 토큰으로 만난다.
벡터 검색은 pgvector 코사인 거리로 찾는다. 같은 임베딩 모델로 만든 벡터끼리만 비교한다.

검색 연산자: "구문"(그대로 들어간 곳만) · -낱말(빼기) · 형식:pdf · 폴더:회의
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .embed import Embedder, EmbeddingError
from .models import Chunk, Document

log = logging.getLogger(__name__)

MODES = {"hybrid": "하이브리드(의미+키워드)", "vector": "의미(벡터)", "keyword": "키워드"}

# ───────────────────────── 한국어 bi-gram 토큰 ─────────────────────────
_TOKEN = re.compile(r"[가-힣]+|[a-zA-Z]+|\d+")
_STOP = {"및", "등", "의", "를", "을", "은", "는", "이", "가", "에", "와", "과", "로", "으로", "도", "만"}


def tokens(text: str) -> list[str]:
    out: list[str] = []
    for tok in _TOKEN.findall(text.lower()):
        if tok in _STOP:
            continue
        if "가" <= tok[0] <= "힣":
            if len(tok) == 1:
                continue
            out.append(tok)
            if len(tok) > 2:
                out.extend(tok[i:i + 2] for i in range(len(tok) - 1))
        elif len(tok) >= 2 or tok.isdigit():
            out.append(tok)
    return out


def build_search_text(*parts: str) -> str:
    """색인할 글(문서 제목·파일 이름·소제목·본문)을 토큰 문자열로 만든다."""
    return " ".join(tokens(" ".join(p for p in parts if p)))


def build_tsquery(query: str) -> str | None:
    """OR 질의(원 낱말 + bi-gram). 많이 겹칠수록 ts_rank_cd 점수가 높다."""
    terms = list(dict.fromkeys(tokens(query)))
    if not terms:
        return None
    return " | ".join(terms[:64])


# ───────────────────────── 검색 연산자 ─────────────────────────
_OP = re.compile(r'"([^"]+)"|(?<!\S)-(\S+)|(?<!\S)(형식|ext|폴더|path):(\S+)')
_EXT_ALIAS = {"한글": ["hwp", "hwpx"], "엑셀": ["xlsx", "xlsm", "xls", "csv"], "워드": ["docx", "odt"], "메일": ["eml"],
              "텍스트": ["txt", "md"], "공문": ["odt"], "ppt": ["pptx"], "파워포인트": ["pptx"]}


@dataclass
class Query:
    text: str  # 연산자를 뺀 검색어(키워드·벡터에 씀). "구문"의 글은 남긴다.
    phrases: list[str] = field(default_factory=list)
    excludes: list[str] = field(default_factory=list)
    exts: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)

    @property
    def operators(self) -> dict:
        return {k: v for k, v in (("phrases", self.phrases), ("excludes", self.excludes), ("exts", self.exts),
                                  ("paths", self.paths)) if v}


def parse_query(raw: str) -> Query:
    """'대관 "10. 31." -메일 형식:hwpx 폴더:추진' → 검색어 '대관 10. 31.' + 연산자."""
    q = Query("")
    for phrase, minus, op, value in _OP.findall(raw):
        if phrase.strip():
            q.phrases.append(phrase.strip())
        elif minus:
            q.excludes.append(minus)
        elif op in ("형식", "ext"):
            for v in value.lower().split(","):
                q.exts.extend(_EXT_ALIAS.get(v, [v.lstrip(".")]))
        elif op in ("폴더", "path"):
            q.paths.append(value)
    rest = _OP.sub(" ", raw)
    q.text = " ".join((rest + " " + " ".join(q.phrases)).split())
    return q


# ───────────────────────── 검색 ─────────────────────────

@dataclass
class Hit:
    chunk_id: int
    document_id: int
    rel_path: str
    filename: str
    ext: str
    title: str
    label: str
    heading: str
    text: str
    seg_start: int
    seg_end: int
    score: float = 0.0
    keyword_score: float | None = None
    vector_score: float | None = None
    via: list[str] = field(default_factory=list)


@dataclass
class SearchResult:
    hits: list[Hit]
    mode: str
    notice: str = ""
    embed_model: str = ""
    operators: dict = field(default_factory=dict)
    terms: list[str] = field(default_factory=list)  # 화면에서 강조할 낱말
    query_text: str = ""  # 연산자를 뺀 검색어(재정렬 모델에 줄 질문)


def _filters(stmt, project_id: int, exts: list[str] | None, path_prefix: str, q: Query | None = None):
    stmt = stmt.where(Chunk.project_id == project_id)
    if exts or path_prefix or (q and (q.exts or q.paths)):
        stmt = stmt.join(Document, Document.id == Chunk.document_id)
        if exts:
            stmt = stmt.where(Document.ext.in_(exts))
        if path_prefix:
            stmt = stmt.where(Document.rel_path.startswith(path_prefix.rstrip("/") + "/", autoescape=True))
        if q and q.exts:
            stmt = stmt.where(Document.ext.in_(q.exts))
        for path in q.paths if q else []:
            stmt = stmt.where(Document.rel_path.icontains(path, autoescape=True))
    for phrase in q.phrases if q else []:
        stmt = stmt.where(Chunk.text.icontains(phrase, autoescape=True))
    for word in q.excludes if q else []:
        stmt = stmt.where(~Chunk.text.icontains(word, autoescape=True))
    return stmt


def keyword_search(db: Session, project_id: int, query: str, limit: int, exts=None, path_prefix: str = "",
                   q: Query | None = None) -> list[tuple[int, float]]:
    tsquery = build_tsquery(query)
    if not tsquery:
        return []
    tsq = func.to_tsquery("simple", tsquery)
    rank = func.ts_rank_cd(Chunk.search_tsv, tsq, 32).label("score")
    stmt = _filters(select(Chunk.id, rank), project_id, exts, path_prefix, q).where(Chunk.search_tsv.op("@@")(tsq))
    return [(r.id, float(r.score)) for r in db.execute(stmt.order_by(rank.desc()).limit(limit))]


def vector_search(db: Session, project_id: int, qvec: list[float], model_id: str, limit: int, exts=None,
                  path_prefix: str = "", q: Query | None = None) -> list[tuple[int, float]]:
    dist = Chunk.embedding.cosine_distance(qvec).label("dist")
    stmt = _filters(select(Chunk.id, dist), project_id, exts, path_prefix, q).where(
        Chunk.embed_model == model_id, Chunk.embedding.is_not(None))
    return [(r.id, 1.0 - float(r.dist)) for r in db.execute(stmt.order_by(dist).limit(limit))]


def vector_count(db: Session, project_id: int, model_id: str) -> int:
    if not model_id:
        return 0
    return db.scalar(select(func.count(Chunk.id)).where(
        Chunk.project_id == project_id, Chunk.embed_model == model_id, Chunk.embedding.is_not(None))) or 0


def _load(db: Session, ranked: list[tuple[int, float]], kw: dict[int, float], vec: dict[int, float],
          via: dict[int, list[str]]) -> list[Hit]:
    if not ranked:
        return []
    rows = db.execute(select(Chunk, Document).join(Document, Document.id == Chunk.document_id)
                      .where(Chunk.id.in_([cid for cid, _ in ranked]))).all()
    by_id = {c.id: (c, d) for c, d in rows}
    hits = []
    for cid, score in ranked:
        if cid not in by_id:
            continue
        c, d = by_id[cid]
        hits.append(Hit(
            chunk_id=c.id, document_id=d.id, rel_path=d.rel_path, filename=d.filename, ext=d.ext, title=d.title,
            label=c.label, heading=c.heading, text=c.text, seg_start=c.seg_start, seg_end=c.seg_end,
            score=round(score, 5), keyword_score=kw.get(cid), vector_score=vec.get(cid), via=via.get(cid, []),
        ))
    return hits


def search(db: Session, project_id: int, query: str, embedder: Embedder, mode: str = "hybrid", limit: int = 20,
           exts: list[str] | None = None, path_prefix: str = "", rrf_k: int = 60) -> SearchResult:
    """mode: hybrid | vector | keyword. 벡터를 쓸 수 없으면 키워드 결과로 대신하고 그 사실을 notice 로 알린다.

    query 에는 검색 연산자를 쓸 수 있다("구문" · -빼기 · 형식:pdf · 폴더:회의).
    """
    mode = mode if mode in MODES else "hybrid"
    notice = ""
    parsed = parse_query(query)
    q = parsed if parsed.operators else None
    query = parsed.text
    if not query:
        raise ValueError("찾을 낱말을 함께 넣으세요(연산자만으로는 찾을 수 없습니다).")
    kw: list[tuple[int, float]] = []
    vec: list[tuple[int, float]] = []
    if mode in ("hybrid", "keyword"):
        kw = keyword_search(db, project_id, query, limit * 3, exts, path_prefix, q)
    if mode in ("hybrid", "vector"):
        have = vector_count(db, project_id, embedder.model_id) if embedder.enabled else 0
        if not embedder.enabled:
            notice = "임베딩을 쓰지 않는 설정이라 키워드 검색 결과만 보여 줍니다."
        elif have == 0:
            notice = "아직 벡터가 없습니다(계산 중이거나 다른 모델로 만든 벡터). 키워드 검색 결과만 보여 줍니다."
        elif embedder.status()["state"] not in ("ready",):
            notice = f"임베딩 모델 준비 중({embedder.status()['message']}). 키워드 검색 결과만 보여 줍니다."
        else:
            try:
                vec = vector_search(db, project_id, embedder.embed_query(query), embedder.model_id, limit * 3,
                                    exts, path_prefix, q)
            except EmbeddingError as e:
                notice = f"벡터 검색을 하지 못했습니다({e}). 키워드 검색 결과만 보여 줍니다."
        if notice and mode == "vector":
            kw = keyword_search(db, project_id, query, limit * 3, exts, path_prefix, q)
        if vec and (total := db.scalar(select(func.count(Chunk.id)).where(Chunk.project_id == project_id))) > have:
            notice = f"벡터 계산이 끝나지 않아 일부 자료({have:,}/{total:,} 청크)만 의미 검색에 들어갑니다."

    kw_scores, vec_scores = dict(kw), dict(vec)
    via: dict[int, list[str]] = {}
    if mode == "keyword" or not vec:
        ranked = kw[:limit]
        for cid, _ in ranked:
            via[cid] = ["keyword"]
    elif mode == "vector":
        ranked = vec[:limit]
        for cid, _ in ranked:
            via[cid] = ["vector"] + (["keyword"] if cid in kw_scores else [])
    else:
        fused: dict[int, float] = {}
        for name, lst in (("keyword", kw), ("vector", vec)):
            for rank, (cid, _) in enumerate(lst):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (rrf_k + rank + 1)
                via.setdefault(cid, []).append(name)
        ranked = sorted(fused.items(), key=lambda x: x[1], reverse=True)[:limit]
    hits = _load(db, ranked, kw_scores, vec_scores, via)
    terms = [t for t in query.split() if t not in " ".join(parsed.phrases).split()] + parsed.phrases
    return SearchResult(hits=hits, mode=mode, notice=notice, embed_model=embedder.model_id,
                        operators=parsed.operators, terms=terms, query_text=query)
