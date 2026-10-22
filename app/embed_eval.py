"""임베딩 모델 검색 품질 시험: 데모 자료(합성 모의데이터)에 대해 미리 정한 질문으로 의미(벡터) 검색을 해 본다.

질문은 문서 낱말을 그대로 옮기지 않고 사용자가 칠 법하게 바꿔 썼다(사례5 Docufinder 검색 품질 회귀셋 방식).
정답 판정: 상위 결과의 청크에 정답 낱말 중 하나가 있으면 맞힌 것으로 본다.
결과(1위 적중률·3위 안 적중률·MRR)는 모델별로 DB 에 남겨, 이 PC 에서 바꿔 써 본 모델끼리 비교한다.
"""
from __future__ import annotations

import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import state
from .embed import Embedder
from .models import Chunk

EVAL_PREFIX = "embedding.eval:"

# (질문, 정답 청크에 들어 있는 낱말 — 하나라도 있으면 정답)
QUERIES: list[tuple[str, list[str]]] = [
    ("강의실을 빌리는 일정은 언제까지 확정해야 하나", ["대관"]),
    ("외부 강사 수당은 시간당 얼마인가", ["시간당"]),
    ("교육 신청은 어디에서 하나요", ["신청 방법"]),
    ("담당자가 전보되면 업무를 누가 대신 맡나", ["대행"]),
    ("상반기 교육을 끝까지 마친 인원", ["수료"]),
    ("다음 위원회 회의는 언제 열리나", ["3차"]),
    ("내년 예산을 늘리는 방안", ["증액"]),
    ("학습관리시스템 접속 장애는 누구에게 연락하나", ["계정"]),
    ("누리도에 실적 보고를 내야 하는 기한", ["성과보고"]),
    ("강사에게 강사료를 보낼 은행 계좌 정보", ["계좌번호"]),
    ("수강생들이 과정을 어떻게 평가했나", ["만족도"]),
    ("교육장에 준비해야 할 장비", ["빔프로젝터"]),
    ("위탁 운영 업체 담당자와 통화하기 좋은 시간", ["오전에"]),
    ("교육 계획은 매년 언제까지 세워야 하나", ["제5조"]),
    ("새로 생기는 심화 과정 강사 섭외 상황", ["심화"]),
    ("교재가 몇 부 들어오나", ["130부"]),
    ("근무시간 외 긴급하게 연락할 휴대전화 번호", ["휴대전화"]),
    ("강사 계약서는 언제까지 서명받아야 하나", ["계약서"]),
]


def score(ranked_texts: list[list[str]]) -> dict:
    """질문마다 순위대로 나열한 청크 글 → 1위 적중률·3위 안 적중률·MRR(10위까지)."""
    hit1 = hit3 = 0
    rr = 0.0
    misses = []
    for (q, answers), texts in zip(QUERIES, ranked_texts):
        rank = next((i for i, t in enumerate(texts[:10]) if any(a in t for a in answers)), None)
        if rank is None:
            misses.append(q)
            continue
        hit1 += rank == 0
        hit3 += rank < 3
        rr += 1 / (rank + 1)
    n = len(QUERIES)
    return {"n": n, "hit1": round(hit1 / n, 3), "hit3": round(hit3 / n, 3), "mrr": round(rr / n, 3), "misses": misses}


def run_eval(db: Session, project_id: int, embedder: Embedder) -> dict:
    """데모 프로젝트에 저장된 벡터로 시험한다(활성 모델의 벡터가 모두 있어야 한다)."""
    from .search import vector_count, vector_search

    total = db.scalar(select(Chunk.id).where(Chunk.project_id == project_id).limit(1))
    have = vector_count(db, project_id, embedder.model_id)
    if not total or not have:
        raise ValueError("데모 자료에 지금 모델의 벡터가 없습니다. 벡터 계산이 끝난 뒤 다시 시험하세요.")
    t0 = time.perf_counter()
    ranked = []
    for q, _ in QUERIES:
        ids = [cid for cid, _ in vector_search(db, project_id, embedder.embed_query(q), embedder.model_id, 10)]
        texts = dict(db.execute(select(Chunk.id, Chunk.text).where(Chunk.id.in_(ids))).all()) if ids else {}
        ranked.append([texts[i] for i in ids if i in texts])
    result = score(ranked) | {"model_id": embedder.model_id, "seconds": round(time.perf_counter() - t0, 2),
                              "at": time.strftime("%Y-%m-%d %H:%M")}
    state.safe_set(EVAL_PREFIX + embedder.key, result)
    return result
