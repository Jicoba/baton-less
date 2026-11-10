"""관리자 · 업무 의미 사전(질의응답이 질문의 뜻을 가리는 낱말 목록). 경로가 /api/admin/ 아래라 관리자 코드가 있어야 한다.

고친 것은 DB(app_settings)에 저장되어 다음 질문부터 바로 쓰인다(앱을 다시 켤 필요 없음). 기본값은 app/handover/lexicon.json.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..handover import lexicon, plan
from ..handover.intent import analyze, expand
from ..handover.qa import NOT_FOUND, _mask_sensitive
from ..models import Project, QALog

router = APIRouter(prefix="/admin/lexicon")
MISS_STATUS = {"NO_RESULTS", "LOW_RELEVANCE", "INSUFFICIENT_EVIDENCE"}


class CategoryIn(BaseModel):
    label: str
    description: str = ""
    enabled: bool = True
    broad: bool = False
    guide_with_topic: bool = False
    skip_done: bool = False
    user_expressions: list[str] = []
    document_expressions: list[str] = []
    search_queries: list[str] = []
    related: list[str] = []
    sections: dict[str, float] = {}
    guide: str = ""


class StatusIn(BaseModel):
    label: str
    expressions: list[str] = []


class WordsIn(BaseModel):
    synonyms: dict[str, list[str]] = {}
    ignore_words: list[str] = []


class TryIn(BaseModel):
    question: str


def _sections() -> list[dict]:
    return [{"key": s.key, "title": s.title} for s in plan.catalog()]


def _state() -> dict:
    data = lexicon.merged()
    lex = lexicon.get()
    return data | {"version": lex.version, "sections": _sections(),
                   "limits": {"expressions": lexicon.MAX_EXPR, "length": lexicon.MAX_LEN, "pack": lexicon.QUERY_PACK}}


def _run(fn, *args) -> dict:
    try:
        fn(*args)
    except lexicon.LexiconError as e:
        raise HTTPException(400, str(e)) from None
    return _state()


@router.get("")
def get_lexicon():
    return _state()


@router.put("/categories/{cid}")
def put_category(cid: str, body: CategoryIn):
    return _run(lexicon.save_category, cid, body.model_dump(), {s["key"] for s in _sections()})


@router.delete("/categories/{cid}")
def reset_category(cid: str):
    """기본 카테고리는 기본값으로 되돌리고, 직접 더한 카테고리는 지운다."""
    return _run(lexicon.reset_category, cid)


@router.put("/statuses/{sid}")
def put_status(sid: str, body: StatusIn):
    return _run(lexicon.save_status, sid, body.model_dump())


@router.delete("/statuses/{sid}")
def reset_status(sid: str):
    return _run(lexicon.reset_status, sid)


@router.put("/words")
def put_words(body: WordsIn):
    return _run(lexicon.save_words, body.synonyms, body.ignore_words)


@router.delete("/words")
def reset_words():
    return _run(lexicon.reset_words)


@router.post("/try")
def try_question(body: TryIn):
    """질문 하나를 지금 사전으로 살펴본다(검색·AI 없이): 의도 · 맞은 질문 표현 · 주제 낱말 · 넓힌 검색어."""
    q = body.question.strip()[:300]
    if not q:
        raise HTTPException(400, "질문을 적으세요.")
    lex = lexicon.get()
    it = analyze(q)
    hits = [{"id": c.id, "label": c.label, "expression": c.matched(q)} for c in lex.categories if c.cue.search(q)]
    return {"intent": it.key, "label": it.label, "secondary": [{"id": k, "label": lex.label(k)} for k in it.secondary],
            "broad": it.broad, "topic": it.topic, "months": sorted(it.months), "matched": hits,
            "queries": expand(q, it) if it.broad else [q]}


@router.get("/misses")
def misses(limit: int = 30, db: Session = Depends(get_db)):
    """최근 질의응답 가운데 자료를 찾지 못한 질문(사전에 표현을 더할 후보). 주민번호·계좌 같은 값은 가린다."""
    rows = db.execute(select(QALog, Project.name).join(Project, Project.id == QALog.project_id)
                      .order_by(QALog.id.desc()).limit(400)).all()
    out = []
    for r, pname in rows:
        t = r.trace or {}
        if t.get("found", not r.answer.startswith(NOT_FOUND)) and t.get("status") not in MISS_STATUS:
            continue
        out.append({"id": r.id, "question": _mask_sensitive(r.question)[:300], "project": pname, "intent": t.get("intent", ""),
                    "intent_label": t.get("intent_label") or lexicon.get().label(t.get("intent", "general")),
                    "status": t.get("status", ""), "created_at": r.created_at})
        if len(out) >= max(1, min(limit, 100)):
            break
    return out
