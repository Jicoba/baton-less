"""[7단계] 전임자 질문함 — 초안의 빈 곳과, 후임자가 자료에서 답을 얻지 못한 질문을 전임자에게 묻고 답을 인수인계서에 반영한다.

  · 자동 질문(규칙, AI 없이): 누락 섹션 · 확인하지 않은 충돌(기한·연락처) · 불확실 표현 · 연락처 없는 관계자 ·
    노하우 고정 질문(config.yaml handover.questions). 초안이 바뀌면 다시 맞춘다(답하지 않은 질문만 지우고 새로 만든다).
  · 후임자 질문: 질의응답에서 '자료에서 못 찾음'이거나 '아님'을 누른 답 → [전임자에게 묻기], 또는 직접 묻기
  · 답 반영: 관련 항목이 있으면 그 항목에(충돌·불확실은 '전임자 확인'을 덧붙이고 표시를 지움), 없으면 섹션에 새 항목으로.
    출처는 '전임자 답변(날짜)' — 원문 파일이 아니라 사람이 확인한 근거다. 반영하지 않은 답도 질의응답 근거로 쓴다.
"""
from __future__ import annotations

import copy
import datetime as dt
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import HandoverQuestion, Project
from ..settings import get_settings
from . import store
from .draft import new_id
from .verify import overlap

STATUS_LABELS = {"open": "답 기다림", "answered": "답함", "applied": "인수인계서에 반영", "dismissed": "묻지 않음"}
KIND_LABELS = {"missing": "누락", "conflict": "충돌", "uncertain": "불확실", "contact": "연락처", "fixed": "노하우",
               "qa": "후임자 질문", "ask": "후임자 질문"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")[:60]


def auto_questions(content: dict) -> list[dict]:
    """초안에서 전임자에게 물을 것을 찾는다(규칙). 같은 빈 곳은 같은 key 를 가진다."""
    out: list[dict] = []
    for sec in content.get("sections", []):
        key, title = sec["key"], sec["title"]
        for it in sec.get("items", []):
            flags, d = it.get("flags") or [], it.get("data") or {}
            confirmed = it.get("review") == "confirmed"
            base = {"section_key": key, "item_id": it["id"]}
            if "missing" in flags:
                out.append(base | {"key": f"missing:{key}", "context": "",
                                   "question": f"'{title}'에 적을 내용이 자료에서 보이지 않습니다. 해당하는 일이 있으면 알려 주세요"
                                               f"(없으면 '해당 없음')."})
            elif "conflict" in flags and not confirmed:
                notes = " · ".join(d.get("conflicts") or [])
                out.append(base | {"key": f"conflict:{key}:{_norm(it['text'])}", "context": f"{it['text']}" + (f" — {notes}" if notes else ""),
                                   "question": "문서마다 내용(날짜·연락처)이 다릅니다. 어느 쪽이 맞나요?"})
            elif "uncertain" in flags and not confirmed:
                out.append(base | {"key": f"uncertain:{key}:{_norm(it['text'])}", "context": it["text"],
                                   "question": "확실하지 않게 적힌 내용입니다. 지금은 정해졌나요?"})
            if key == "contacts" and d.get("name") and not d.get("phones") and not d.get("emails"):
                out.append(base | {"key": f"contact:{d['name']}", "context": it["text"],
                                   "question": f"{d['name']} 님에게 연락할 전화번호나 이메일을 알려 주세요."})
    for q in get_settings().handover.questions:
        out.append({"key": f"fixed:{_norm(q)}", "section_key": "tips", "item_id": "", "context": "", "question": q})
    return out


def kind_of(q: HandoverQuestion) -> str:
    return (q.key or "ask").split(":", 1)[0]


def sync(db: Session, project: Project) -> None:
    """자동 질문을 지금 초안에 맞춘다: 새 빈 곳은 질문을 만들고, 해결되어 사라진 빈 곳의 답하지 않은 질문은 지운다."""
    h = store.get(db, project.id)
    wanted = {q["key"]: q for q in auto_questions(h.content)} if h else {}
    have = {q.key: q for q in db.scalars(select(HandoverQuestion).where(HandoverQuestion.project_id == project.id,
                                                                        HandoverQuestion.source == "auto"))}
    for key, q in have.items():
        if key not in wanted and q.status == "open":
            db.delete(q)
        elif key in wanted and q.status == "open":  # 다시 만든 초안: 항목 id·관련 문장을 새로
            q.item_id, q.context = wanted[key]["item_id"], wanted[key]["context"]
    for key, q in wanted.items():
        if key not in have:
            db.add(HandoverQuestion(project_id=project.id, source="auto", **q))
    db.commit()


def out(q: HandoverQuestion) -> dict:
    kind = kind_of(q)
    return {"id": q.id, "kind": kind, "kind_label": KIND_LABELS.get(kind, kind), "source": q.source,
            "section_key": q.section_key, "item_id": q.item_id, "question": q.question, "context": q.context,
            "answer": q.answer, "status": q.status, "status_label": STATUS_LABELS.get(q.status, q.status),
            "asked_by": q.asked_by, "answered_by": q.answered_by, "qa_log_id": q.qa_log_id,
            "created_at": q.created_at, "answered_at": q.answered_at}


def listing(db: Session, project: Project) -> dict:
    sync(db, project)
    rows = db.scalars(select(HandoverQuestion).where(HandoverQuestion.project_id == project.id)
                      .order_by(HandoverQuestion.id.desc())).all()
    order = {"open": 0, "answered": 1, "applied": 2, "dismissed": 3}
    rows = sorted(rows, key=lambda q: (order.get(q.status, 9), q.source != "successor"))  # 후임자 질문을 먼저
    counts = {k: sum(q.status == k for q in rows) for k in STATUS_LABELS}
    return {"questions": [out(q) for q in rows], "counts": counts, "status_labels": STATUS_LABELS}


def ask(db: Session, project: Project, question: str, asked_by: str = "", qa_log_id: int | None = None,
        section_key: str = "tips") -> HandoverQuestion:
    """후임자가 전임자에게 묻는다(직접 또는 질의응답에서 답을 못 얻은 질문)."""
    key = f"qa:{qa_log_id}" if qa_log_id else f"ask:{_norm(question)}"
    q = db.scalar(select(HandoverQuestion).where(HandoverQuestion.project_id == project.id, HandoverQuestion.key == key))
    if q is None:
        q = HandoverQuestion(project_id=project.id, key=key, source="successor", section_key=section_key,
                             question=question.strip()[:1000], asked_by=asked_by.strip()[:100], qa_log_id=qa_log_id,
                             context="질의응답에서 자료로 답을 얻지 못함" if qa_log_id else "")
        db.add(q)
        db.commit()
    return q


def answer(db: Session, q: HandoverQuestion, text: str, by: str) -> HandoverQuestion:
    q.answer, q.answered_by = text.strip()[:4000], by.strip()[:100]
    q.status, q.answered_at = "answered", dt.datetime.now(dt.timezone.utc)
    db.commit()
    return q


def interview_citation(q: HandoverQuestion) -> dict:
    when = (q.answered_at or dt.datetime.now(dt.timezone.utc)).astimezone().strftime("%Y-%m-%d")
    by = f" · {q.answered_by}" if q.answered_by else ""
    return {"document_id": None, "chunk_id": None, "seg": 0, "label": f"전임자 답변 {when}{by}", "rel_path": "",
            "quote": f"Q. {q.question} A. {q.answer}"[:400], "kind": "interview"}


def apply(db: Session, project: Project, q: HandoverQuestion, by: str) -> HandoverQuestion:
    """답을 인수인계서에 반영한다(새 판). 관련 항목이 있으면 그 항목을, 없으면 섹션에 새 항목을 더한다."""
    if not q.answer.strip():
        raise ValueError("답을 먼저 적어 주세요.")
    h = store.get(db, project.id)
    if h is None:
        raise ValueError("인수인계서 초안을 먼저 만들어 주세요.")
    content = copy.deepcopy(h.content)
    secs = {s["key"]: s for s in content.get("sections", [])}
    sec = secs.get(q.section_key) or secs.get("tips") or (content["sections"][-1] if content.get("sections") else None)
    if sec is None:
        raise ValueError("반영할 섹션이 없습니다.")
    cite = interview_citation(q)
    kind = kind_of(q)
    target = next((it for it in sec["items"] if it["id"] == q.item_id), None) if q.item_id else None
    if target is not None and kind == "missing":
        target.update(text=q.answer.strip()[:2000], origin="user", review="confirmed", certainty="high",
                      flags=[f for f in target["flags"] if f != "missing"], citations=[cite])
    elif target is not None:  # 충돌·불확실·연락처: 원래 문장은 두고 전임자 확인을 덧붙인다
        target["data"].setdefault("original_text", target["text"])
        target["text"] = f"{target['text']} (전임자 확인: {q.answer.strip()})"[:2000]
        target["flags"] = [f for f in target["flags"] if f not in ("conflict", "uncertain")]
        target["review"] = "confirmed"
        target["citations"] = [*target.get("citations", []), cite]
    else:
        text = q.answer.strip() if kind == "fixed" else f"{q.question.strip()} → {q.answer.strip()}"
        sec["items"].append({"id": new_id(), "text": text[:2000], "origin": "user", "certainty": "high", "flags": [],
                             "review": "confirmed", "data": {"question_id": q.id}, "citations": [cite]})
    store.save_content(db, h, content, by or q.answered_by, f"전임자 답변 반영 — {q.question[:60]}")
    q.status = "applied"
    db.commit()
    sync(db, project)  # 반영해서 풀린 빈 곳(충돌·불확실)의 다른 질문을 정리한다
    return q


def dismiss(db: Session, q: HandoverQuestion) -> HandoverQuestion:
    q.status = "dismissed"
    db.commit()
    return q


def evidence_for(db: Session, project_id: int, question: str, limit: int = 3) -> list[dict]:
    """질의응답 근거: 전임자가 답했지만 아직 인수인계서에 반영하지 않은 답(반영한 답은 인수인계서 항목으로 들어간다)."""
    rows = db.scalars(select(HandoverQuestion).where(HandoverQuestion.project_id == project_id,
                                                     HandoverQuestion.status == "answered")).all()
    scored = sorted(((overlap(question, f"{q.question} {q.answer}"), q) for q in rows), key=lambda x: -x[0])
    out = []
    for score, q in scored[:limit]:
        if score < 0.2:
            break
        c = interview_citation(q)
        out.append({"kind": "interview", "text": f"Q. {q.question}\nA. {q.answer}", "label": c["label"], "score": score,
                    "document_id": None, "chunk_id": None, "seg": 0, "rel_path": "", "doc_kind": "interview"})
    return out
