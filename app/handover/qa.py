"""[7단계] 후임자 질의응답 · 후임자 맞춤형 업무매뉴얼.

- 근거: 게시된(없으면 지금) 인수인계서 항목 + 원문 하이브리드 검색 결과. 답의 문장마다 근거 번호([E1])를 받아 출처로 잇는다.
- AI 를 쓸 수 없으면 질문과 가장 많이 겹치는 근거 문장을 그대로 보여 준다(답을 지어내지 않는다).
- 주민등록번호·계좌·카드 같은 민감한 값은 답과 기록에 남지 않게 근거에서 미리 가린다(이름·연락처는 인수인계에 필요해 둔다).
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import llm
from ..embed import get_embedder
from ..models import Project, QALog
from ..pii import Deidentifier
from ..pii.service import detector
from ..search import search, tokens
from . import store
from .classify import KIND_LABELS, ensure_kinds
from .verify import best_quote, overlap, split_sentences

NOT_FOUND = "자료에서 찾을 수 없습니다."
SENSITIVE = ("RRN", "FRN", "PASSPORT", "DRIVER", "CARD", "ACCOUNT")

SYSTEM_QA = """당신은 공공기관 업무 인수인계 자료를 근거로 후임자의 질문에 답하는 보조자입니다.
1. [근거]에 있는 내용만으로 답합니다. 근거에 없으면 found 를 false 로 두고 "자료에서 찾을 수 없습니다"라고 답한 뒤,
   누구에게 확인하면 좋을지 근거에 있으면 안내합니다.
2. 답의 문장마다 근거 번호를 [E1] 처럼 붙이고, evidence 배열에도 쓴 번호를 넣습니다.
3. 인수인계서(근거 종류 '인수인계서')와 원문이 다르면 둘 다 알려 줍니다.
4. 개인메모에서만 나온 내용은 '(개인 메모 기준)'이라고 밝힙니다.
5. 후임자가 바로 할 일을 중심으로 간결하게 답합니다.
출력은 JSON 하나입니다."""

QA_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}},
                   "found": {"type": "boolean"}},
    "required": ["answer", "evidence", "found"],
    "additionalProperties": False,
}


def _mask_sensitive(text: str) -> str:
    det = detector()
    deid = Deidentifier({t: "redact" for t in SENSITIVE} | {t: "keep" for t in det.enabled if t not in SENSITIVE})
    return deid.apply(text, [m for m in det.detect(text) if m.type in SENSITIVE])


def _handover_evidence(content: dict | None, question: str, limit: int = 6) -> list[dict]:
    if not content:
        return []
    asked = {int(m) for m in re.findall(r"(\d{1,2})\s*월", question) if 1 <= int(m) <= 12}
    cands = []
    for sec in content.get("sections", []):
        for it in sec.get("items", []):
            if "missing" in (it.get("flags") or []):
                continue
            score = overlap(question, f"{sec['title']} {it['text']}")
            data = it.get("data") or {}
            months = set(data.get("months") or [data.get("month")])
            if asked and sec["key"] == "schedule" and asked & months:
                score += 0.6  # '11월에 할 일' → 11월 일정 항목 먼저
            if it.get("review") == "confirmed":
                score += 0.05
            if score > 0:
                cands.append((score, sec, it))
    cands.sort(key=lambda x: -x[0])
    out = []
    for score, sec, it in cands[:limit]:
        c = (it.get("citations") or [{}])[0]
        when = (it.get("data") or {}).get("display", "") if sec["key"] == "schedule" else ""
        out.append({"kind": "handover", "text": f"[{sec['title']}] {when + ' — ' if when else ''}{it['text']}",
                    "label": f"인수인계서 · {sec['title']}", "score": score, "document_id": c.get("document_id"),
                    "chunk_id": c.get("chunk_id"), "seg": c.get("seg", 0), "rel_path": c.get("rel_path", ""),
                    "doc_kind": "handover"})
    return out


def _citation(ev: dict, statement: str) -> dict:
    return {"eid": ev["eid"], "label": ev["label"], "document_id": ev.get("document_id"), "chunk_id": ev.get("chunk_id"),
            "seg": ev.get("seg", 0), "rel_path": ev.get("rel_path", ""), "quote": best_quote(statement, ev["text"]),
            "kind": ev["kind"]}


def _extractive(question: str, evidence: list[dict], notice: str = "") -> dict:
    """AI 없이: 질문과 가장 많이 겹치는 근거 문장을 보여 준다."""
    qt = set(tokens(question))
    asked = set(re.findall(r"(\d{1,2})\s*월", question))
    scored = []
    for ev in evidence:
        for line in ([ev["text"]] if ev["kind"] == "handover" else split_sentences(ev["text"])):
            if len(line) < 6 or (" | " in line and ":" not in line):  # 표 머리행은 답이 아니다
                continue
            s = len(qt & set(tokens(line))) / (len(qt) or 1)
            if ev["kind"] == "handover":
                s += 0.1 + min(ev.get("score", 0), 1.0) * 0.5
            if asked and any(re.search(rf"(?<!\d){m}\s*월|(?<![\d.]){m}\.\s?\d{{1,2}}\.", line) for m in asked):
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
    answer = "AI 를 쓰지 않는 설정이라 관련 근거 문장을 그대로 보여 드립니다.\n" + "\n".join(
        f"• {line} [{ev['eid']}]" for line, ev in picked)
    cites = [_citation(ev, line) | {"quote": line[:240]} for line, ev in picked]
    return {"answer": answer, "citations": cites, "mode": "rules", "found": True, "model": "", "notice": notice}


def answer(db: Session, project: Project, question: str, profile: str | None = None) -> dict:
    """후임자 질문에 자료를 근거로 답한다. profile: 쓸 LLM(None: 지금 설정, 'none': AI 없이)."""
    h = store.get(db, project.id)
    content, basis = store.published_content(db, h)
    kinds = ensure_kinds(db, project.id)
    hits = search(db, project.id, question, get_embedder(), mode="hybrid", limit=8).hits
    evidence = _handover_evidence(content, question, 5)
    for hit in hits:
        evidence.append({"kind": "source", "text": _mask_sensitive(hit.text[:1100]), "label": f"{hit.filename} · {hit.label}",
                         "document_id": hit.document_id, "chunk_id": hit.chunk_id, "seg": hit.seg_start,
                         "rel_path": hit.rel_path, "doc_kind": kinds.get(hit.document_id, "unknown")})
    for i, ev in enumerate(evidence):
        ev["eid"] = f"E{i + 1}"
    if not evidence:
        result = {"answer": NOT_FOUND + " 질문과 관련된 자료가 없습니다.", "citations": [], "mode": "rules", "found": False,
                  "model": ""}
        return _log(db, project.id, question, result, basis)

    profile = llm.active_key() if profile is None else profile
    notice = ""
    if profile != "none":
        block = "\n\n".join(f"[{ev['eid']}] ({'인수인계서' if ev['kind'] == 'handover' else KIND_LABELS.get(ev['doc_kind'], '미분류')}) "
                            f"{ev['label']}\n{ev['text']}" for ev in evidence)
        prompt = (f"[질문]\n{question}\n\n[근거]\n{block}\n\n"
                  'JSON 형식: {"answer":"…[E1]…","evidence":["E1"],"found":true}')
        try:
            res = llm.generate(prompt, system=SYSTEM_QA, schema=QA_SCHEMA, profile=profile, task="질의응답",
                               project_id=project.id, max_tokens=1500)
            if isinstance(res.data, dict) and str(res.data.get("answer", "")).strip():
                ans = _mask_sensitive(str(res.data["answer"]))
                ids = [str(e).strip("[] ") for e in res.data.get("evidence") or []] + re.findall(r"\[(E\d+)\]", ans)
                by_id = {ev["eid"]: ev for ev in evidence}
                cited = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
                result = {"answer": ans, "found": bool(res.data.get("found", True)), "mode": "llm",
                          "model": f"{res.profile}:{res.model}", "citations": [_citation(ev, ans) for ev in cited],
                          "notice": res.notice, "elapsed_ms": res.elapsed_ms}
                return _log(db, project.id, question, result, basis)
            notice = "AI 응답에 답이 없어 근거 문장을 보여 드립니다."
        except llm.LLMUnavailable as e:
            notice = str(e)
        except llm.LLMError as e:
            notice = f"AI 호출에 실패해 근거 문장을 보여 드립니다: {e}"
    return _log(db, project.id, question, _extractive(question, evidence, notice), basis)


def _log(db: Session, project_id: int, question: str, result: dict, basis: str) -> dict:
    row = QALog(project_id=project_id, question=question[:2000], answer=result["answer"], citations=result["citations"],
                model=result.get("model", ""), mode=result.get("mode", "rules"), basis=basis)
    db.add(row)
    db.commit()
    return result | {"id": row.id, "basis": basis, "question": question, "created_at": row.created_at}


def history(db: Session, project_id: int, limit: int = 30) -> list[dict]:
    rows = db.scalars(select(QALog).where(QALog.project_id == project_id).order_by(QALog.id.desc()).limit(limit)).all()
    return [{"id": r.id, "question": r.question, "answer": r.answer, "citations": r.citations, "mode": r.mode,
             "model": r.model, "basis": r.basis, "feedback": r.feedback, "created_at": r.created_at} for r in rows]


# ───────────────────────── 업무매뉴얼 ─────────────────────────

SYSTEM_MANUAL = """당신은 후임자를 위한 업무매뉴얼을 만드는 보조자입니다.
[근거]의 인수인계서 항목만 써서 후임자가 첫 주와 달마다 무엇을 해야 하는지 정리합니다.
[후임자 상황]에 맞게 설명의 깊이를 조절합니다(처음 맡는 사람이면 용어·절차를 풀어 쓰고, 경력자면 핵심만).
항목마다 근거 번호(E1 …)를 넣고, 근거에 없는 내용은 만들지 않습니다. 출력은 JSON 하나입니다."""

_STEP = {"type": "object", "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}},
         "required": ["text", "evidence"], "additionalProperties": False}
MANUAL_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "first_week": {"type": "array", "items": _STEP},
        "monthly": {"type": "array", "items": {
            "type": "object", "properties": {"month": {"type": "integer"}, "tasks": {"type": "array", "items": _STEP}},
            "required": ["month", "tasks"], "additionalProperties": False}},
        "faq": {"type": "array", "items": {
            "type": "object", "properties": {"q": {"type": "string"}, "a": {"type": "string"},
                                              "evidence": {"type": "array", "items": {"type": "string"}}},
            "required": ["q", "a", "evidence"], "additionalProperties": False}},
    },
    "required": ["summary", "first_week", "monthly", "faq"],
    "additionalProperties": False,
}
LEVELS = {"new": "이 업무를 처음 맡는 신규 직원", "similar": "비슷한 업무 경험이 있는 직원", "expert": "같은 업무를 해 본 경력자"}


def _ref(it: dict) -> dict:
    c = (it.get("citations") or [{}])[0]
    return {"document_id": c.get("document_id"), "seg": c.get("seg", 0), "rel_path": c.get("rel_path", ""),
            "label": c.get("label", "")}


def manual(db: Session, project: Project, level: str = "new", note: str = "", profile: str | None = None) -> dict:
    """인수인계서 항목으로 첫 주 할 일 · 달마다 할 일 · 자주 묻는 것을 만든다(AI 가 없으면 항목을 묶어 만든다)."""
    h = store.get(db, project.id)
    content, basis = store.published_content(db, h)
    if not content or not content.get("sections"):
        raise ValueError("인수인계서 초안을 먼저 만들어 주세요.")
    items = [(sec, it) for sec in content["sections"] for it in sec.get("items", []) if "missing" not in it.get("flags", [])]
    evidence = [{"eid": f"E{i + 1}", "sec": sec, "item": it, "text": f"[{sec['title']}] "
                 f"{((it.get('data') or {}).get('display', '') + ' — ') if sec['key'] == 'schedule' and (it.get('data') or {}).get('display') else ''}"
                 f"{it['text']}"} for i, (sec, it) in enumerate(items[:120])]
    by_id = {e["eid"]: e for e in evidence}
    who = LEVELS.get(level, LEVELS["new"]) + (f" · {note.strip()[:300]}" if note.strip() else "")
    profile = llm.active_key() if profile is None else profile
    notice = ""
    if profile != "none":
        prompt = (f"[업무]\n{(h.info or {}).get('task') or project.name}\n\n[후임자 상황]\n{who}\n\n[근거: 인수인계서 항목]\n"
                  + "\n".join(f"[{e['eid']}] {e['text']}" for e in evidence))
        try:
            res = llm.generate(prompt, system=SYSTEM_MANUAL, schema=MANUAL_SCHEMA, profile=profile, task="업무매뉴얼",
                               project_id=project.id, max_tokens=4000)
            d = res.data if isinstance(res.data, dict) else {}

            def refs(ids):
                return [_ref(by_id[i]["item"]) | {"eid": i, "text": by_id[i]["text"]} for i in ids or [] if i in by_id]

            if d.get("first_week") or d.get("monthly"):
                return {"mode": "llm", "model": f"{res.profile}:{res.model}", "basis": basis, "level": level, "who": who,
                        "summary": d.get("summary", ""),
                        "first_week": [{"text": s.get("text", ""), "refs": refs(s.get("evidence"))} for s in d.get("first_week", [])],
                        "monthly": [{"month": m.get("month"), "tasks": [{"text": t.get("text", ""), "refs": refs(t.get("evidence"))}
                                                                         for t in m.get("tasks", [])]}
                                    for m in sorted(d.get("monthly", []), key=lambda x: x.get("month") or 13)],
                        "faq": [{"q": f.get("q", ""), "a": f.get("a", ""), "refs": refs(f.get("evidence"))} for f in d.get("faq", [])]}
            notice = "AI 응답이 비어 인수인계서 항목으로 만들었습니다."
        except llm.LLMUnavailable as e:
            notice = str(e)
        except llm.LLMError as e:
            notice = f"AI 호출에 실패해 인수인계서 항목으로 만들었습니다: {e}"
    return _rules_manual(content, basis, level, who, notice)


def _rules_manual(content: dict, basis: str, level: str, who: str, notice: str) -> dict:
    secs = {s["key"]: s for s in content["sections"]}

    def pick(key: str, n: int) -> list[dict]:
        return [it for it in secs.get(key, {}).get("items", []) if "missing" not in it.get("flags", [])][:n]

    first_week = [{"text": f"진행 중인 현안 확인: {it['text']}", "refs": [_ref(it)]} for it in pick("issues", 5)]
    first_week += [{"text": f"관계자 인사·연락처 확인: {it['text']}", "refs": [_ref(it)]} for it in pick("contacts", 4)]
    first_week += [{"text": f"주요 문서 위치 확인: {it['text']}", "refs": [_ref(it)]} for it in pick("documents", 3 if level != "expert" else 1)]
    if level == "new":
        first_week += [{"text": f"업무 개요 읽기: {it['text']}", "refs": [_ref(it)]} for it in pick("overview", 3)]
    monthly: dict[int, list] = {}
    for it in secs.get("schedule", {}).get("items", []):
        d = it.get("data") or {}
        for m in d.get("months") or [d.get("month")]:
            if m:
                monthly.setdefault(int(m), []).append({"text": f"{d.get('display', '')} — {it['text']}".strip(" —"),
                                                       "refs": [_ref(it)]})
    faq = [{"q": "꼭 챙길 점은 무엇인가요?", "a": it["text"], "refs": [_ref(it)]} for it in pick("tips", 5)]
    return {"mode": "rules", "model": "", "basis": basis, "level": level, "who": who, "notice": notice,
            "summary": "AI 를 쓰지 않아 인수인계서 항목을 그대로 묶어 첫 주 할 일과 달마다 할 일을 만들었습니다.",
            "first_week": first_week, "monthly": [{"month": m, "tasks": monthly[m]} for m in sorted(monthly)], "faq": faq}
