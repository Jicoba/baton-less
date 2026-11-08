"""AI 가 꼭 있어야 하는 자료 기능: 문서 요약 · 자료 분류 AI 보정.

- 문서 요약: 문서의 추출 단위(문단·표 행)에 [S1] 번호를 붙여 보내고, 요약 문장마다 근거 번호를 받는다.
  문장의 숫자·날짜가 그 근거에 없으면 '검증 필요'로 표시한다(app.handover.verify). 결과는 Document.meta['summary'] 에 둔다.
- 자료 분류 AI 보정: 규칙 분류가 '미분류'이거나 확신도가 낮은 문서만 AI 에게 묻는다. 사람이 정한 분류·문서시스템 분류는 건드리지 않는다.
쓸 수 있는 AI 가 없으면 부르는 쪽(API)이 capabilities.require 로 먼저 막는다.
"""
from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import llm
from ..models import Document, Segment
from ..settings import get_settings
from .classify import KIND_LABELS
from .draft import evidence_budget
from .verify import unsupported_facts

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "one_line": {"type": "string", "description": "문서가 무엇인지 한 문장"},
        "points": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string", "description": "요약 문장"},
            "refs": {"type": "array", "items": {"type": "string"}, "description": "근거 번호 S1 …"},
        }, "required": ["text", "refs"], "additionalProperties": False}},
        "actions": {"type": "array", "items": {"type": "string"}, "description": "후임자가 할 일(근거 번호 포함)"},
    },
    "required": ["one_line", "points", "actions"],
    "additionalProperties": False,  # Claude·OpenAI 의 JSON 형식 응답(structured outputs)은 객체마다 이것을 요구한다
}

SYSTEM_SUMMARY = """당신은 공공기관 업무 인수인계를 돕는 보조자입니다. 주어진 문서 하나를 후임자가 빨리 파악하도록 요약합니다.
1. [원문]에 있는 내용만 씁니다. 추측하지 않습니다.
2. 요약 문장(points)은 3~7개, 목적·주요 내용·일정·금액·담당·후속 조치를 우선합니다. 날짜·금액·숫자는 원문 그대로 씁니다.
3. 문장마다 근거 번호를 refs 에 넣습니다(예: ["S3", "S4"]).
4. actions 에는 후임자가 해야 할 일을 근거 번호와 함께 적습니다(예: "11. 6.까지 교재 납품 확인 [S12]"). 없으면 빈 배열.
출력은 JSON 하나입니다."""

SYSTEM_SUMMARY_LINES = """당신은 공공기관 업무 인수인계를 돕는 보조자입니다. 주어진 문서 하나를 [원문]에 있는 내용만으로 요약합니다.
첫 줄은 문서가 무엇인지 한 문장, 그다음 줄마다 '- 요약 문장 [S3]' 형식으로 3~6줄 씁니다. 날짜·금액은 원문 그대로 씁니다.
예)
가온시 공무원 AI 교육 추진계획입니다.
- 교육 대상은 공무원 240명입니다 [S4]"""

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["official", "memo", "reference", "email", "external"]},
        "reason": {"type": "string", "description": "판단 근거 한 문장"},
    },
    "required": ["kind", "reason"],
    "additionalProperties": False,
}

SYSTEM_CLASSIFY = """공공기관 업무 자료의 성격을 하나로 고릅니다.
official: 기관이 생산·접수한 공식문서(공문·계획·결과보고·회의록·현황표·예산표)
memo: 담당자 개인 메모·할 일 목록·노트(비공식)
reference: 법령·지침·매뉴얼·가이드 같은 참고자료
email: 업무 메일
external: 다른 기관·업체에서 받은 외부 자료
파일 경로와 앞부분 글을 보고 판단하고, reason 에 근거를 한 문장으로 씁니다. 출력은 JSON 하나입니다."""

_REF = re.compile(r"\[?S(\d{1,4})\]?")
LOW_CONFIDENCE = 0.55  # 규칙 분류 확신도가 이보다 낮으면 AI 에게 다시 묻는다


def _segments(db: Session, doc: Document) -> list[Segment]:
    return list(db.scalars(select(Segment).where(Segment.document_id == doc.id).order_by(Segment.ord)))


def _evidence(segs: list[Segment], max_chars: int) -> list[tuple[str, Segment]]:
    """앞에서부터 글자 한도 안의 추출 단위에 S 번호를 붙인다(요약은 문서 앞부분이 핵심인 경우가 많다)."""
    out, used = [], 0
    for seg in segs:
        text = seg.text.strip()
        if not text:
            continue
        if used + len(text) > max_chars and out:
            break
        out.append((f"S{len(out) + 1}", seg))
        used += len(text)
    return out


def _cite(sid: str, seg: Segment, doc: Document) -> dict:
    return {"sid": sid, "seg": seg.ord, "label": seg.label, "document_id": doc.id, "filename": doc.filename,
            "quote": seg.text[:220]}


def _point(text: str, refs: list[str], by_id: dict[str, Segment], doc: Document) -> dict:
    text = _REF.sub("", text).strip(" -·")
    cited = [r for r in dict.fromkeys(f"S{m}" for r in refs for m in _REF.findall(str(r))) if r in by_id]
    missing = unsupported_facts(text, [by_id[r].text for r in cited]) if cited else []
    return {"text": text, "citations": [_cite(r, by_id[r], doc) for r in cited],
            "flags": (["unverified"] if missing else []) + ([] if cited else ["uncited"]), "missing": missing}


def summarize_document(db: Session, doc: Document, profile: str | None = None) -> dict:
    """문서 하나를 요약해 doc.meta['summary'] 에 저장하고 돌려준다."""
    segs = _segments(db, doc)
    if not segs:
        raise ValueError("추출한 내용이 없는 문서입니다.")
    key = profile or llm.task_key("summary")
    prof = get_settings().llm.profiles.get(key)
    lines = prof is not None and prof.draft_format == "lines"
    chars, _count = evidence_budget(key, 900)
    ev = _evidence(segs, min(chars, 9000))
    by_id = {sid: seg for sid, seg in ev}
    block = "\n".join(f"[{sid}] ({seg.label}) {seg.text}" for sid, seg in ev)
    prompt = f"[문서] {doc.filename}\n[원문]\n{block}"
    res = llm.generate(prompt, system=SYSTEM_SUMMARY_LINES if lines else SYSTEM_SUMMARY,
                       schema=None if lines else SUMMARY_SCHEMA, profile=key, task="문서 요약",
                       project_id=doc.project_id, max_tokens=900)
    if lines:
        rows = [r.strip() for r in res.text.splitlines() if r.strip()]
        one = _REF.sub("", rows[0]).strip(" -") if rows else ""
        points = [_point(r, _REF.findall(r), by_id, doc) for r in rows[1:] if r.startswith(("-", "•", "·"))]
        actions: list[dict] = []
    else:
        data = res.data or {}
        one = str(data.get("one_line") or "").strip()
        points = [_point(str(p.get("text", "")), list(p.get("refs") or []), by_id, doc)
                  for p in data.get("points") or [] if isinstance(p, dict) and str(p.get("text", "")).strip()]
        actions = [_point(str(a), _REF.findall(str(a)), by_id, doc) for a in data.get("actions") or [] if str(a).strip()]
    out = {"one_line": one, "points": points, "actions": actions, "model": res.model, "profile": res.profile,
           "elapsed_ms": res.elapsed_ms, "read_segments": len(ev), "total_segments": len(segs),
           "at": dt.datetime.now(dt.timezone.utc).isoformat(), "notice": res.notice}
    doc.meta = {**(doc.meta or {}), "summary": out}
    db.commit()
    return out


def classify_with_ai(db: Session, project_id: int, profile: str | None = None, progress=None, only_uncertain: bool = True) -> dict:
    """규칙이 애매한 문서의 성격을 AI 로 다시 판정한다. 사람·문서시스템이 정한 분류는 그대로 둔다."""
    progress = progress or (lambda p, m: None)
    key = profile or llm.task_key("classify")
    docs = [d for d in db.scalars(select(Document).where(Document.project_id == project_id, Document.status == "done")
                                  .order_by(Document.rel_path))
            if (d.meta or {}).get("kind_by") not in ("user", "source")]
    if only_uncertain:
        docs = [d for d in docs if (d.meta or {}).get("kind", "unknown") == "unknown"
                or float((d.meta or {}).get("kind_conf") or 1) < LOW_CONFIDENCE]  # 확신도를 재기 전에 올린 문서는 애매한 것으로 치지 않는다(전부 AI 로 보내게 된다)
    changed, checked, failed = [], 0, []
    for i, doc in enumerate(docs):
        progress(0.05 + 0.9 * i / max(len(docs), 1), f"AI 분류 중 ({i + 1}/{len(docs)}): {doc.filename}")
        head = "\n".join(t for t in db.scalars(select(Segment.text).where(Segment.document_id == doc.id)
                                               .order_by(Segment.ord).limit(30)))[:1500]
        try:
            res = llm.generate(f"[경로] {doc.rel_path}\n[앞부분]\n{head}", system=SYSTEM_CLASSIFY, schema=CLASSIFY_SCHEMA,
                               profile=key, task="자료 분류", project_id=project_id, max_tokens=200)
        except llm.LLMError as e:
            failed.append({"filename": doc.filename, "error": str(e)[:200]})
            continue
        checked += 1
        kind = str((res.data or {}).get("kind") or "")
        if kind not in KIND_LABELS or kind == "unknown":
            continue
        meta = dict(doc.meta or {})
        before = meta.get("kind", "unknown")
        reason = str((res.data or {}).get("reason") or "").strip()[:200]
        meta.update(kind=kind, kind_by="ai", kind_reason=f"AI({res.model}): {reason}", kind_conf=0.8, kind_rule=before)
        doc.meta = meta
        if kind != before:
            changed.append({"document_id": doc.id, "filename": doc.filename, "before": KIND_LABELS.get(before, before),
                            "after": KIND_LABELS[kind], "reason": reason})
    db.commit()
    progress(1.0, "완료")
    return {"targets": len(docs), "checked": checked, "changed": changed, "failed": failed}
