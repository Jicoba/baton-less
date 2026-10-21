"""후임자 질의응답과 업무매뉴얼.

- 근거: 게시(또는 최신) 인수인계서 항목 + 원문 하이브리드 검색 결과
- AI 미연결 시: 관련 근거 문장을 발췌해 보여 준다(답을 지어내지 않음).
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analyze.classify import KIND_LABELS
from ..config import get_settings
from ..index.search import hybrid_search
from ..pii import PIIDetector, mask_sensitive
from ..index.tokenize import tokens
from ..llm.gateway import call_llm
from ..models import Fact, Handover, Project, QALog, Revision
from ..services.runtime import get_embedder
from .prompts import SYSTEM_MANUAL, SYSTEM_QA, manual_schema, qa_schema
from .verify import best_quote, overlap_score, split_sentences

NOT_FOUND = "자료에서 찾을 수 없습니다."


def _approved_snapshot(db: Session, project_id: int) -> tuple[dict | None, str]:
    h = db.scalar(select(Handover).where(Handover.project_id == project_id))
    if h is None:
        return None, ""
    if h.published_version:
        rev = db.scalar(select(Revision).where(Revision.handover_id == h.id, Revision.version_no == h.published_version))
        if rev:
            return rev.snapshot, f"게시본 v{h.published_version}"
    rev = db.scalar(select(Revision).where(Revision.handover_id == h.id).order_by(Revision.version_no.desc()).limit(1))
    return (rev.snapshot, f"검토 중 v{rev.version_no}") if rev else (None, "")


def _handover_evidence(snap: dict | None, question: str, limit: int = 6) -> list[dict]:
    if not snap:
        return []
    asked_months = {int(m) for m in re.findall(r"(\d{1,2})\s*월", question) if 1 <= int(m) <= 12}
    cands = []
    for sec in snap["sections"]:
        for it in sec["items"]:
            if "missing" in (it.get("flags") or []):
                continue
            s = overlap_score(question, f"{sec['title']} {it['text']}")
            data = it.get("data") or {}
            months = set(data.get("months") or [data.get("month")])
            if asked_months and sec["key"] == "schedule" and asked_months & months:
                s += 0.6  # '11월에 할 일' → 11월 일정 항목 우선
            if it.get("review_status") == "confirmed":
                s += 0.05
            if s > 0:
                cands.append((s, sec, it))
    cands.sort(key=lambda x: -x[0])
    out = []
    for s, sec, it in cands[:limit]:
        cite = (it.get("citations") or [{}])[0]
        when = (it.get("data") or {}).get("display", "") if sec["key"] == "schedule" else ""
        text = f"[{sec['title']}] {when + ' — ' if when else ''}{it['text']}"
        out.append({"kind": "handover", "text": text, "label": f"인수인계서 · {sec['title']}", "score": s,
                    "chunk_id": cite.get("chunk_id"), "document_id": cite.get("document_id"), "doc_kind": "handover"})
    return out


def answer_question(db: Session, project: Project, question: str, profile: str | None = None) -> dict:
    snap, snap_label = _approved_snapshot(db, project.id)
    embedder = get_embedder(db)
    hits = hybrid_search(db, project.id, question, embedder, limit=8)
    evidence = _handover_evidence(snap, question, 5)
    settings = get_settings()
    detector = PIIDetector(settings.pii.enabled_types)
    for h in hits:
        # 답변·대화 기록에 주민번호·계좌번호 같은 민감 정보가 그대로 남지 않게 근거에서 미리 가린다.
        text = mask_sensitive(h.text[:1100], detector, settings.pii.restorable_types)
        evidence.append({"kind": "source", "text": text, "label": f"{h.filename} · {h.label}", "chunk_id": h.chunk_id,
                         "document_id": h.document_id, "doc_kind": h.doc_kind})
    for i, ev in enumerate(evidence):
        ev["eid"] = f"E{i + 1}"

    if not evidence:
        result = {"answer": NOT_FOUND + " 질문과 관련된 자료가 없습니다.", "citations": [], "mode": "rules", "found": False, "model": ""}
        _log(db, project.id, question, result)
        return result

    names = sorted({f.data.get("name") for f in db.scalars(select(Fact).where(Fact.project_id == project.id, Fact.kind == "contact")) if f.data.get("name")})
    block = "\n\n".join(
        f"[{ev['eid']}] ({'인수인계서' if ev['kind'] == 'handover' else KIND_LABELS.get(ev['doc_kind'], '미분류')}) {ev['label']}\n{ev['text']}"
        for ev in evidence
    )
    user = f"[질문]\n{question}\n\n[근거]\n{block}\n\nJSON 형식: {{\"answer\":\"…[E1]…\",\"evidence\":[\"E1\"],\"found\":true}}"
    res = call_llm(db, "qa", SYSTEM_QA, user, qa_schema(), project.id, profile, known_names=names, max_tokens=4000)
    if not res.is_rules and isinstance(res.data, dict):
        ids = [str(e).strip("[] ") for e in res.data.get("evidence", [])]
        ids += re.findall(r"\[(E\d+)\]", res.data.get("answer", ""))
        by_id = {ev["eid"]: ev for ev in evidence}
        cited = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
        answer = res.data.get("answer", "")
        result = {
            "answer": answer, "found": bool(res.data.get("found", True)), "mode": "llm", "model": f"{res.profile}:{res.model}",
            "citations": [_citation(ev, answer) for ev in cited], "basis": snap_label,
        }
    else:
        result = _extractive(question, evidence, res.notice)
        result["basis"] = snap_label
    _log(db, project.id, question, result)
    return result


def _citation(ev: dict, statement: str) -> dict:
    return {"eid": ev["eid"], "label": ev["label"], "chunk_id": ev.get("chunk_id"), "document_id": ev.get("document_id"),
            "quote": best_quote(statement, ev["text"]), "kind": ev["kind"]}


def _extractive(question: str, evidence: list[dict], notice: str = "") -> dict:
    """AI 없이: 질문과 가장 많이 겹치는 근거 문장을 보여 준다."""
    qt = set(tokens(question))
    asked_months = set(re.findall(r"(\d{1,2})\s*월", question))
    scored = []
    for ev in evidence:
        lines = [ev["text"]] if ev["kind"] == "handover" else split_sentences(ev["text"])
        for line in lines:
            if len(line) < 6 or (" | " in line and ":" not in line):  # 표 머리행은 답이 아니다
                continue
            lt = set(tokens(line))
            s = len(qt & lt) / (len(qt) or 1)
            if ev["kind"] == "handover":
                s += 0.1 + min(ev.get("score", 0), 1.0) * 0.5
            if asked_months and any(re.search(rf"(?<!\d){m}\s*월|(?<![\d.]){m}\.\s?\d{{1,2}}\.|(?<!\d){m}/\d", line) for m in asked_months):
                s += 0.3
            scored.append((s, line, ev))
    scored.sort(key=lambda x: -x[0])
    picked, seen = [], set()
    for s, line, ev in scored:
        if s <= 0 or line in seen:
            continue
        seen.add(line)
        picked.append((line, ev))
        if len(picked) >= 4:
            break
    if not picked:
        return {"answer": NOT_FOUND, "citations": [], "mode": "rules", "found": False, "model": "", "notice": notice}
    lines = [f"• {line} [{ev['eid']}]" for line, ev in picked]
    answer = "AI 미연결 상태라 관련 근거 문장을 그대로 보여 드립니다.\n" + "\n".join(lines)
    cites = []
    for line, ev in picked:
        c = _citation(ev, line)
        c["quote"] = line[:220]
        cites.append(c)
    return {"answer": answer, "citations": cites, "mode": "rules", "found": True, "model": "", "notice": notice}


def _log(db: Session, project_id: int, question: str, result: dict) -> None:
    db.add(QALog(project_id=project_id, question=question, answer=result["answer"], citations=result["citations"],
                 model=result.get("model", ""), mode=result.get("mode", "rules")))
    db.commit()


# ───────────────────────────── 업무매뉴얼 ─────────────────────────────

def build_manual(db: Session, project: Project, profile: str | None = None) -> dict:
    snap, snap_label = _approved_snapshot(db, project.id)
    if not snap:
        return {"error": "인수인계서를 먼저 만들어 주세요."}
    items = []
    for sec in snap["sections"]:
        for it in sec["items"]:
            if "missing" in (it.get("flags") or []):
                continue
            items.append((sec, it))
    evidence = [{"eid": f"E{i + 1}", "section": sec["key"], "text": f"[{sec['title']}] {it['text']}", "item": it}
                for i, (sec, it) in enumerate(items[:120])]
    block = "\n".join(f"[{e['eid']}] {e['text']}" for e in evidence)
    user = f"[업무]\n{project.task_name or project.name}\n\n[근거: 인수인계서 항목]\n{block}"
    res = call_llm(db, "manual", SYSTEM_MANUAL, user, manual_schema(), project.id, profile, max_tokens=8000)
    by_id = {e["eid"]: e for e in evidence}
    if not res.is_rules and isinstance(res.data, dict):
        def refs(ids):
            return [{"eid": i, "text": by_id[i]["text"]} for i in ids if i in by_id]
        d = res.data
        return {
            "mode": "llm", "model": f"{res.profile}:{res.model}", "basis": snap_label, "summary": d.get("summary", ""),
            "first_week": [{"text": s["text"], "refs": refs(s.get("evidence", []))} for s in d.get("first_week", [])],
            "monthly": [{"month": m.get("month"), "tasks": [{"text": t["text"], "refs": refs(t.get("evidence", []))} for t in m.get("tasks", [])]}
                        for m in sorted(d.get("monthly", []), key=lambda x: x.get("month") or 13)],
            "faq": [{"q": f["q"], "a": f["a"], "refs": refs(f.get("evidence", []))} for f in d.get("faq", [])],
        }
    return _rules_manual(snap, snap_label, res.notice)


def _rules_manual(snap: dict, basis: str, notice: str = "") -> dict:
    secs = {s["key"]: s for s in snap["sections"]}

    def texts(key, n=8):
        return [{"text": it["text"], "refs": []} for it in secs.get(key, {}).get("items", [])[:n] if "missing" not in it.get("flags", [])]

    first_week = []
    first_week += [{"text": f"진행 중 현안 확인: {t['text']}", "refs": []} for t in texts("issues", 5)]
    first_week += [{"text": f"연락처 확인·인사: {t['text']}", "refs": []} for t in texts("contacts", 4)]
    first_week += [{"text": f"주요 문서 위치 확인: {t['text']}", "refs": []} for t in texts("documents", 3)]
    monthly: dict[int, list] = {}
    for it in secs.get("schedule", {}).get("items", []):
        m = (it.get("data") or {}).get("month")
        if m:
            monthly.setdefault(m, []).append({"text": it["text"], "refs": []})
    return {
        "mode": "rules", "model": "", "basis": basis, "notice": notice,
        "summary": "AI 미연결 상태라 인수인계서 항목을 그대로 묶어 첫 주 할 일과 월별 할 일을 구성했습니다.",
        "first_week": first_week,
        "monthly": [{"month": m, "tasks": monthly[m]} for m in sorted(monthly)],
        "faq": [{"q": "유의할 점은 무엇인가요?", "a": t["text"], "refs": []} for t in texts("tips", 5)],
    }
