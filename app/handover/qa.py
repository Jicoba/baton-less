"""후임자 질의응답 · 후임자 맞춤형 업무매뉴얼.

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
from ..models import Document, Project, QALog
from ..pii import Deidentifier
from ..pii.service import detector
from ..search import search, tokens
from ..settings import get_settings
from . import store
from .draft import FLAG_LABELS, evidence_budget, superseded_drafts
from .questions import evidence_for
from .classify import KIND_LABELS, ensure_kinds
from .verify import best_quote, overlap, similar, split_sentences, unsupported_facts, unsupported_terms

NOT_FOUND = "자료에서 찾을 수 없습니다."
MIN_COVERAGE = 0.34      # 질문의 핵심 낱말 중 근거에 나오는 비율이 이보다 낮으면 '찾을 수 없음'
QA_LOCAL_CHARS = 2000    # 이 PC 모델에 보낼 근거 글자 수(CPU 입력 읽기 시간)
_QUESTION_WORDS = {"무엇", "무슨", "어떤", "어떻게", "언제", "누구", "누가", "어디", "어디서", "얼마", "얼마나", "며칠", "몇", "왜",
                   "알려", "주세요", "관련", "대해", "대한", "방법", "있나요", "되나요", "하나요", "인가요",
                   # 답의 종류를 묻는 말(주제가 아니다 — 자료에는 '031-…' 처럼 값으로만 나온다)
                   "전화", "전화번호", "번호", "연락처", "이메일", "메일", "주소", "담당자", "담당", "기한", "날짜", "일정", "금액", "규모"}
_UNCERTAIN = re.compile(r"것\s*같|\?\)|미정|불확실")
_PARTICLE_END = re.compile(r"(에서|으로|까지|부터|에게|한테|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
_VERB_END = re.compile(r"(해야|하면|하는|하나요|되나요|인가요|있나요|나요|까요|면|는지|할지)$")
_EV_KIND = {"handover": "인수인계서", "interview": "전임자 답변"}
SENSITIVE = ("RRN", "FRN", "PASSPORT", "DRIVER", "CARD", "ACCOUNT")

SYSTEM_QA = """당신은 공공기관 업무 인수인계 자료를 근거로 후임자의 질문에 답하는 보조자입니다.
1. [근거]에 있는 내용만으로 답합니다. 근거에 없으면 found 를 false 로 두고 "자료에서 찾을 수 없습니다"라고 답한 뒤,
   누구에게 확인하면 좋을지 근거에 있으면 안내합니다.
2. 답의 문장마다 근거 번호를 [E1] 처럼 붙이고, evidence 배열에도 쓴 번호를 넣습니다.
3. 인수인계서(근거 종류 '인수인계서')와 원문이 다르면 둘 다 알려 줍니다.
4. 개인메모에서만 나온 내용은 '(개인 메모 기준)'이라고 밝힙니다. '(표시: 불확실…)'이 붙은 근거보다 공식문서·표의 값을 먼저 씁니다.
5. 후임자가 바로 할 일을 중심으로 간결하게 답합니다.
출력은 JSON 하나입니다."""

SYSTEM_QA_PLAIN = """당신은 공공기관 업무 인수인계 자료를 근거로 후임자의 질문에 답하는 보조자입니다.
[근거]에 있는 내용만으로 짧게 답하고, 문장마다 근거 번호를 [E1] 처럼 붙입니다.
근거에 없으면 "자료에서 찾을 수 없습니다"라고만 답합니다. 개인메모에서만 나온 내용은 '(개인 메모 기준)'이라고 밝힙니다."""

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
            if "uncertain" in (it.get("flags") or []):  # '~것 같음' 같은 불확실한 항목은 확인된 자료 뒤로
                score *= 0.5
            if score > 0:
                cands.append((score, sec, it))
    cands.sort(key=lambda x: -x[0])
    out = []
    for score, sec, it in cands[:limit]:
        c = (it.get("citations") or [{}])[0]
        when = (it.get("data") or {}).get("display", "") if sec["key"] == "schedule" else ""
        # 표시(불확실·개인메모 근거·충돌)를 함께 줘 AI 가 공식 자료의 값을 먼저 쓰게 한다
        marks = ", ".join(FLAG_LABELS[f] for f in it.get("flags") or [] if f in FLAG_LABELS and f != "missing")
        out.append({"kind": "handover", "text": f"[{sec['title']}] {when + ' — ' if when else ''}{it['text']}"
                                                + (f" (표시: {marks})" if marks else ""),
                    "label": f"인수인계서 · {sec['title']}", "score": score, "document_id": c.get("document_id"),
                    "chunk_id": c.get("chunk_id"), "seg": c.get("seg", 0), "rel_path": c.get("rel_path", ""),
                    "doc_kind": "handover"})
    return out


def _citation(ev: dict, statement: str) -> dict:
    return {"eid": ev["eid"], "label": ev["label"], "document_id": ev.get("document_id"), "chunk_id": ev.get("chunk_id"),
            "seg": ev.get("seg", 0), "rel_path": ev.get("rel_path", ""), "quote": best_quote(statement, ev["text"]),
            "kind": ev["kind"]}


def _bare(line: str) -> str:
    """'[섹션] 문장 (표시: …)' 에서 문장만."""
    return re.sub(r"\s*\(표시: [^)]*\)$", "", re.sub(r"^\[[^\]]+\]\s*|^\d{1,2}[.)]\s*", "", line))


def _extractive(question: str, evidence: list[dict], notice: str = "") -> dict:
    """AI 없이: 질문과 가장 많이 겹치는 근거 문장을 보여 준다."""
    qt = set(tokens(question))
    asked = set(re.findall(r"(\d{1,2})\s*월", question))
    scored = []
    for ev in evidence:
        for line in ([ev["text"]] if ev["kind"] in ("handover", "interview") else split_sentences(ev["text"])):
            if len(line) < 6 or (" | " in line and ":" not in line):  # 표 머리행은 답이 아니다
                continue
            s = len(qt & set(tokens(line))) / (len(qt) or 1)
            if ev["kind"] in ("handover", "interview"):
                s += 0.1 + min(ev.get("score", 0), 1.0) * 0.5
            if "불확실" in line or _UNCERTAIN.search(line):  # 확인된 자료를 먼저
                s -= 0.3
            if asked and any(re.search(rf"(?<!\d){m}\s*월|(?<![\d.]){m}\.\s?\d{{1,2}}\.", line) for m in asked):
                s += 0.3
            scored.append((s, line, ev))
    scored.sort(key=lambda x: -x[0])
    picked = []
    for s, line, ev in scored:
        if s <= 0 or any(similar(_bare(line), _bare(x)) >= 0.8 for x, _ in picked):  # 같은 문장(출처만 다름)은 한 번
            continue
        picked.append((line, ev))
        if len(picked) >= 4:
            break
    if not picked:
        return {"answer": NOT_FOUND, "citations": [], "mode": "rules", "found": False, "model": "", "notice": notice}
    answer = "AI 를 쓰지 않는 설정이라 관련 근거 문장을 그대로 보여 드립니다.\n" + "\n".join(
        f"• {line} [{ev['eid']}]" for line, ev in picked)
    cites = [_citation(ev, line) | {"quote": line[:240]} for line, ev in picked]
    return {"answer": answer, "citations": cites, "mode": "rules", "found": True, "model": "", "notice": notice}


def coverage(question: str, texts: list[str]) -> float:
    """질문의 핵심 낱말(조사·어미·의문사를 뺀 것) 가운데 근거 글에 나오는 비율. 낱말이 없으면 1."""
    words = []
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", question):
        w = _PARTICLE_END.sub("", w) if len(w) > 2 else w
        if w in _QUESTION_WORDS:
            continue
        w = _VERB_END.sub("", w)
        if len(w) >= 2 and w not in _QUESTION_WORDS:
            words.append(w)
    if not words:
        return 1.0
    joined = re.sub(r"\s+", "", " ".join(texts))
    return sum(w in joined for w in words) / len(words)


def is_local(profile: str | None) -> bool:
    prof = get_settings().llm.profiles.get(profile or "")
    return prof is not None and prof.provider == "local"


def focus(text: str, question: str, limit: int) -> str:
    """긴 근거에서 질문과 겹치는 문장을 원래 순서대로 limit 글자 안에서 남긴다(이 PC 모델의 짧은 문맥용)."""
    if len(text) <= limit:
        return text
    parts = split_sentences(text)
    ranked = sorted(range(len(parts)), key=lambda i: -overlap(question, parts[i]))
    keep, total = set(), 0
    for i in ranked:
        if total + len(parts[i]) > limit and keep:
            continue
        keep.add(i)
        total += len(parts[i]) + 1
    return "\n".join(parts[i] for i in sorted(keep))[:limit]


def _renumber(evidence: list[dict]) -> list[dict]:
    return [ev | {"eid": f"E{i + 1}"} for i, ev in enumerate(evidence)]


def fit_evidence(question: str, evidence: list[dict], max_chars: int, max_count: int) -> list[dict]:
    """근거를 글자 수·개수 한도 안으로 줄인다. 인수인계서 항목은 근거 몫의 1/3 까지, 원문은 질문과 가까운 문장만."""
    handover = [ev for ev in evidence if ev["kind"] in ("handover", "interview")]
    sources = [ev for ev in evidence if ev["kind"] not in ("handover", "interview")]
    per_source = max(300, min(1100, max_chars // 4))
    out, total = [], 0
    for ev in handover:
        if total + len(ev["text"]) > max_chars // 3 or len(out) >= max(1, max_count // 3):
            break
        out.append(ev)
        total += len(ev["text"])
    for ev in sources:
        text = focus(ev["text"], question, per_source)
        if (total + len(text) > max_chars and len(out) > len(handover) // 2 + 1) or len(out) >= max_count:
            break
        out.append(ev | {"text": text})
        total += len(text)
    return _renumber(out)


def _plain_answers(profile: str | None) -> bool:
    """작은 모델(draft_format: lines)은 JSON 대신 '답 [E1]' 평문으로 받는다(형식을 자주 깨뜨린다)."""
    prof = get_settings().llm.profiles.get(profile or "")
    return prof is not None and prof.draft_format == "lines"


def _qa_prompt(question: str, evidence: list[dict], plain: bool = False) -> str:
    if plain:  # 작은 모델은 근거 머리글(파일·위치)을 답에 베껴 쓰므로 내용만 준다
        block = "\n".join(f"[{ev['eid']}] {ev['text']}" for ev in evidence)
    else:
        block = "\n\n".join(f"[{ev['eid']}] ({_EV_KIND.get(ev['kind']) or KIND_LABELS.get(ev['doc_kind'], '미분류')}) "
                            f"{ev['label']}\n{ev['text']}" for ev in evidence)
    tail = ("위 [근거]만으로 두세 문장으로 답하고, 문장마다 [E1] 처럼 근거 번호를 붙이세요." if plain
            else "위 [근거]만으로, 지정한 JSON 형식 하나로 답하세요.")
    return f"[질문]\n{question}\n\n[근거]\n{block}\n\n{tail}"


def answer(db: Session, project: Project, question: str, profile: str | None = None, log: bool = True,
           progress=None) -> dict:
    """후임자 질문에 자료를 근거로 답한다. profile: 쓸 LLM(None: 기능별 설정, 'none': AI 없이).
    log=False 면 질문 기록(qa_logs)에 남기지 않는다(기능 시험실). progress(비율, 글): 작업으로 돌 때 진행 표시."""
    step = progress or (lambda p, m: None)
    step(0.1, "근거를 찾는 중")
    h = store.get(db, project.id)
    content, basis = store.published_content(db, h)
    kinds = ensure_kinds(db, project.id)
    # 최종판이 따로 있는 초안은 근거로 쓰지 않는다(값이 최종판과 달라 틀린 답이 섞이고, 같은 글을 두 번 보내게 된다)
    drafts = superseded_drafts(db.scalars(select(Document).where(Document.project_id == project.id, Document.status == "done")))
    hits = [h for h in search(db, project.id, question, get_embedder(), mode="hybrid", limit=12).hits
            if h.document_id not in drafts][:8]
    # 근거: 인수인계서 항목 · 전임자 질문함에서 답했지만 아직 반영하지 않은 답 · 원문 검색 결과
    evidence = _handover_evidence(content, question, 5) + evidence_for(db, project.id, question)
    for hit in hits:
        evidence.append({"kind": "source", "text": _mask_sensitive(hit.text[:1100]), "label": f"{hit.filename} · {hit.label}",
                         "document_id": hit.document_id, "chunk_id": hit.chunk_id, "seg": hit.seg_start,
                         "rel_path": hit.rel_path, "doc_kind": kinds.get(hit.document_id, "unknown")})
    for i, ev in enumerate(evidence):
        ev["eid"] = f"E{i + 1}"
    profile = llm.task_key("qa") if profile is None else profile
    ref = "" if profile == "none" else f"{profile}:{llm.model_name(profile)}"  # 고른 AI(쓰지 못해도 무엇을 골랐는지 남긴다)
    if not evidence or coverage(question, [ev["text"] for ev in evidence]) < MIN_COVERAGE:
        # 질문의 핵심 낱말이 자료에 거의 없으면 AI 를 부르지 않는다(지어낸 답을 막는다) — mode skip: AI 를 골랐지만 부르지 않음
        result = {"answer": NOT_FOUND + " 질문의 핵심 낱말이 자료에 없습니다. 전임자 질문함에 물어보세요.", "citations": [],
                  "mode": "skip" if ref else "rules", "found": False, "model": ref}
        return _log(db, project.id, question, result, basis, log)

    notice = ""
    if profile != "none":
        local = is_local(profile)
        out_tokens = 600 if local else 1500  # 답은 짧다 — 이 PC 모델은 출력 몫을 줄여 근거를 더 읽는다
        chars, count = evidence_budget(profile, out_tokens)
        if local:  # CPU 는 입력을 읽는 데 오래 걸린다 — 질문에 가까운 근거만
            chars, count = min(chars, QA_LOCAL_CHARS), min(count, 8)
        sent = fit_evidence(question, evidence, chars, count)
        plain = _plain_answers(profile)
        step(0.35, f"{llm.model_label(ref)} 이(가) 근거 {len(sent)}개를 읽고 답을 쓰는 중")
        for attempt in range(3):
            try:
                res = llm.generate(_qa_prompt(question, sent, plain), system=SYSTEM_QA_PLAIN if plain else SYSTEM_QA,
                                   schema=None if plain else QA_SCHEMA, profile=profile, task="질의응답",
                                   project_id=project.id, max_tokens=out_tokens)
                if plain:
                    res.data = {"answer": res.text.strip(), "evidence": [], "found": not res.text.strip().startswith(NOT_FOUND[:9])}
            except llm.LLMUnavailable as e:
                notice = str(e)
                break
            except llm.LLMError as e:
                if attempt < 2 and "너무 깁니다" in str(e) and len(sent) > 2:  # 이 PC 모델 문맥을 넘으면 근거를 반으로
                    sent = _renumber(sent[:max(2, len(sent) // 2)])
                    continue
                notice = f"AI 호출에 실패해 근거 문장을 보여 드립니다: {e}"
                break
            if isinstance(res.data, dict) and str(res.data.get("answer", "")).strip():
                ans = _mask_sensitive(str(res.data["answer"]))
                ids = [str(e).strip("[] ") for e in res.data.get("evidence") or []] + re.findall(r"\[(E\d+)\]", ans)
                by_id = {ev["eid"]: ev for ev in sent}
                cited = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
                result = {"answer": ans, "found": bool(res.data.get("found", True)), "mode": "llm",
                          "model": f"{res.profile}:{res.model}", "citations": [_citation(ev, ans) for ev in cited],
                          "notice": res.notice, "elapsed_ms": res.elapsed_ms}
                texts = [ev["text"] for ev in sent]
                if missing := unsupported_facts(ans, texts) + unsupported_terms(ans, texts):  # 근거에 없는 숫자·날짜·이름
                    result["unverified"] = list(dict.fromkeys(missing))[:5]
                return _log(db, project.id, question, result, basis, log)
            notice = "AI 응답에 답이 없어 근거 문장을 보여 드립니다."
            break
    result = _extractive(question, evidence, notice)
    if ref:  # AI 를 골랐는데 쓰지 못함(연결 실패 등) — 규칙 발췌로 대신했음을 남긴다
        result |= {"mode": "fallback", "model": ref,
                   "answer": result["answer"].replace("AI 를 쓰지 않는 설정이라", "AI 답을 받지 못해", 1)}
    return _log(db, project.id, question, result, basis, log)


def _log(db: Session, project_id: int, question: str, result: dict, basis: str, log: bool = True) -> dict:
    result = result | {"model_label": llm.model_label(result.get("model", ""))}
    if not log:
        return result | {"id": None, "basis": basis, "question": question}
    row = QALog(project_id=project_id, question=question[:2000], answer=result["answer"], citations=result["citations"],
                model=result.get("model", ""), mode=result.get("mode", "rules"), basis=basis,
                unverified=result.get("unverified") or [])
    db.add(row)
    db.commit()
    return result | {"id": row.id, "basis": basis, "question": question, "created_at": row.created_at}


def history(db: Session, project_id: int, limit: int = 30) -> list[dict]:
    rows = db.scalars(select(QALog).where(QALog.project_id == project_id).order_by(QALog.id.desc()).limit(limit)).all()
    return [{"id": r.id, "question": r.question, "answer": r.answer, "citations": r.citations, "mode": r.mode,
             "model": r.model, "model_label": llm.model_label(r.model), "basis": r.basis, "feedback": r.feedback, "unverified": r.unverified or [],
             "found": not r.answer.startswith(NOT_FOUND), "created_at": r.created_at} for r in rows]


# ───────────────────────── 업무매뉴얼 ─────────────────────────

SYSTEM_MANUAL = """당신은 후임자를 위한 업무매뉴얼을 만드는 보조자입니다.
[근거]의 인수인계서 항목만 써서 후임자가 첫 주와 달마다 무엇을 해야 하는지 정리합니다.
[후임자 상황]에 맞게 설명의 깊이를 조절합니다(처음 맡는 사람이면 용어·절차를 풀어 쓰고, 경력자면 핵심만).
할 일마다 title(무엇을 하는지 15자 안팎)과 text(어떻게 하는지 1~3문장)를 씁니다. 첫 주 할 일은 하는 순서대로 적습니다.
항목마다 근거 번호(E1 …)를 넣고, 근거에 없는 내용은 만들지 않습니다. 출력은 JSON 하나입니다."""

_STEP = {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"},
                                          "evidence": {"type": "array", "items": {"type": "string"}}},
         "required": ["title", "text", "evidence"], "additionalProperties": False}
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
# 이 PC 모델용: 달마다 할 일은 규칙(일정 섹션)으로 만들고, AI 는 요약·첫 주·자주 묻는 것만 쓴다(짧은 문맥·느린 생성)
SYSTEM_MANUAL_LOCAL = """당신은 후임자를 위한 업무매뉴얼을 만드는 보조자입니다.
[근거]의 인수인계서 항목만 써서 요약, 후임자가 첫 주에 할 일, 자주 묻는 것을 정리합니다(달마다 할 일은 따로 만듭니다).
[후임자 상황]에 맞게 설명의 깊이를 조절합니다. 할 일마다 title(짧은 제목)과 text(어떻게 하는지)를 씁니다.
항목마다 근거 번호(E1 …)를 넣고, 근거에 없는 내용은 만들지 않습니다."""
MANUAL_LOCAL_SCHEMA = {
    "type": "object",
    "properties": {k: v for k, v in MANUAL_SCHEMA["properties"].items() if k != "monthly"},
    "required": ["summary", "first_week", "faq"],
    "additionalProperties": False,
}
MANUAL_LOCAL_SECTIONS = ("issues", "overview", "tips", "contacts", "tasks", "directives")  # 이 PC 모델에 먼저 줄 섹션
LEVELS = {"new": "이 업무를 처음 맡는 신규 직원", "similar": "비슷한 업무 경험이 있는 직원", "expert": "같은 업무를 해 본 경력자"}


def _ref(it: dict) -> dict:
    c = (it.get("citations") or [{}])[0]
    return {"document_id": c.get("document_id"), "seg": c.get("seg", 0), "rel_path": c.get("rel_path", ""),
            "label": c.get("label", ""), "quote": c.get("quote", ""), "kind": c.get("kind", "")}


def manual(db: Session, project: Project, level: str = "new", note: str = "", profile: str | None = None) -> dict:
    """인수인계서 항목으로 첫 주 할 일 · 달마다 할 일 · 자주 묻는 것을 만든다(AI 가 없으면 항목을 묶어 만든다)."""
    h = store.get(db, project.id)
    content, basis = store.published_content(db, h)
    if not content or not content.get("sections"):
        raise ValueError("인수인계서 초안을 먼저 만들어 주세요.")
    items = [(sec, it) for sec in content["sections"] for it in sec.get("items", []) if "missing" not in it.get("flags", [])]
    profile = llm.task_key("manual") if profile is None else profile
    local = is_local(profile)
    if local:
        order = {k: i for i, k in enumerate(MANUAL_LOCAL_SECTIONS)}
        items = sorted((x for x in items if x[0]["key"] in order), key=lambda x: order[x[0]["key"]])
    evidence = [{"eid": f"E{i + 1}", "sec": sec, "item": it, "text": f"[{sec['title']}] "
                 f"{((it.get('data') or {}).get('display', '') + ' — ') if sec['key'] == 'schedule' and (it.get('data') or {}).get('display') else ''}"
                 f"{it['text']}"} for i, (sec, it) in enumerate(items[:120])]
    # 생각도 한도에 든다 — 항목이 많으면 4000 으로는 답이 잘리고, Opus 는 8000 에서도 잘렸다(측정: 데모 133항목). 상용 API 는 프로필 한도(16000)
    prof = get_settings().llm.profiles.get(profile)
    max_tokens = 1500 if local else max(8000, prof.max_tokens if prof else 0)
    if local:  # 문맥에 들어가는 만큼만(앞 섹션부터)
        chars, kept, total = evidence_budget(profile, max_tokens)[0], [], 0
        for e in evidence:
            if kept and total + len(e["text"]) > chars:
                break
            kept.append(e)
            total += len(e["text"])
        evidence = kept
    by_id = {e["eid"]: e for e in evidence}
    who = LEVELS.get(level, LEVELS["new"]) + (f" · {note.strip()[:300]}" if note.strip() else "")
    notice = ""
    if profile != "none":
        prompt = (f"[업무]\n{(h.info or {}).get('task') or project.name}\n\n[후임자 상황]\n{who}\n\n[근거: 인수인계서 항목]\n"
                  + "\n".join(f"[{e['eid']}] {e['text']}" for e in evidence))
        try:
            res = llm.generate(prompt, system=SYSTEM_MANUAL_LOCAL if local else SYSTEM_MANUAL,
                               schema=MANUAL_LOCAL_SCHEMA if local else MANUAL_SCHEMA, profile=profile, task="업무매뉴얼",
                               project_id=project.id, max_tokens=max_tokens)
            d = res.data if isinstance(res.data, dict) else {}

            def refs(ids):
                out, seen = [], set()  # 근거 번호가 달라도 같은 곳을 가리키면 한 번만 보인다
                for i in ids or []:
                    if i in by_id:
                        r = _ref(by_id[i]["item"]) | {"eid": i, "text": by_id[i]["text"]}
                        place = (r["document_id"], r["label"])
                        if place not in seen:
                            seen.add(place)
                            out.append(r)
                return out

            if d.get("first_week") or d.get("monthly"):
                out = {"mode": "llm", "model": f"{res.profile}:{res.model}", "model_label": llm.model_label(f"{res.profile}:{res.model}"),
                       "basis": basis, "level": level, "who": who,
                       "summary": d.get("summary", ""),
                       "first_week": [{"title": s.get("title", ""), "text": s.get("text", ""), "refs": refs(s.get("evidence"))}
                                      for s in d.get("first_week", [])],
                       "monthly": [{"month": m.get("month"), "tasks": [{"title": t.get("title", ""), "text": t.get("text", ""),
                                                                        "refs": refs(t.get("evidence"))} for t in m.get("tasks", [])]}
                                   for m in sorted(d.get("monthly") or [], key=lambda x: x.get("month") or 13)],
                       "faq": [{"q": f.get("q", ""), "a": f.get("a", ""), "refs": refs(f.get("evidence"))} for f in d.get("faq", [])]}
                if local:  # 달마다 할 일은 일정 섹션 그대로(규칙)
                    out["monthly"] = _rules_manual(content, basis, level, who, "")["monthly"]
                return out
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

    def steps(title: str, key: str, n: int) -> list[dict]:
        return [{"title": title, "text": it["text"], "refs": [_ref(it)]} for it in pick(key, n)]

    first_week = steps("진행 중인 현안 확인", "issues", 5) + steps("관계자 인사·연락처 확인", "contacts", 4)
    first_week += steps("주요 문서 위치 확인", "documents", 3 if level != "expert" else 1)
    if level == "new":
        first_week += steps("업무 개요 읽기", "overview", 3)
    monthly: dict[int, list] = {}
    for it in secs.get("schedule", {}).get("items", []):
        d = it.get("data") or {}
        for m in d.get("months") or [d.get("month")]:
            if m:
                monthly.setdefault(int(m), []).append({"title": d.get("display", ""), "text": it["text"], "refs": [_ref(it)]})
    faq = [{"q": "꼭 챙길 점은 무엇인가요?", "a": it["text"], "refs": [_ref(it)]} for it in pick("tips", 5)]
    return {"mode": "rules", "model": "", "basis": basis, "level": level, "who": who, "notice": notice,
            "summary": "AI 를 쓰지 않아 인수인계서 항목을 그대로 묶어 첫 주 할 일과 달마다 할 일을 만들었습니다.",
            "first_week": first_week, "monthly": [{"month": m, "tasks": monthly[m]} for m in sorted(monthly)], "faq": faq}
