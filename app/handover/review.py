"""초안 AI 검토: 인수인계서 초안 항목을 출처 원문과 대조해 전임자 검토를 돕는다(제안만 — 저장하지 않음).

항목마다
  · 규칙(늘): 출처가 있는지, 문장의 숫자·날짜·금액·이름이 출처 원문에 있는지(verify.unsupported_facts·unsupported_terms)
  · AI(고르면): 문장 뜻이 출처와 맞는지 — ok(맞음) · partial(일부만) · unsupported(근거 없음), 이유, 고칠 문장
AI 가 낸 '고칠 문장'에 근거에 없는 숫자·이름이 있으면 표시한다(그대로 믿지 않게). AI 를 쓸 수 없으면 규칙 판정만 돌려준다.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import llm
from ..models import Chunk, Project
from . import store
from .draft import evidence_budget, mask_sensitive
from .verify import unsupported_facts, unsupported_terms

log = logging.getLogger(__name__)

VERDICTS = {"ok": "맞음", "partial": "일부만 맞음", "unsupported": "근거 없음", "uncited": "출처 없음"}
MAX_ITEMS = 40
EV_CHARS = 700   # 항목 하나에 붙이는 근거 글자 수(LLM 서버)

SYSTEM_REVIEW = (
    "당신은 공공기관 업무 인수인계서를 검토하는 감사관입니다. [항목]마다 그 항목에 적힌 근거 번호(R1 …)의 원문만 보고, 항목 문장이 근거로 "
    "뒷받침되는지 판정합니다. verdict: ok(근거와 맞음) · partial(일부 맞지만 근거에 없는 숫자·날짜·이름·사실이 섞임) · "
    "unsupported(근거와 다르거나 근거에 없음). reason 은 한 문장으로, 무엇이 맞지 않는지 구체적으로. "
    "fix 는 근거에 맞게 고친 문장(맞으면 빈 글). 근거에 없는 내용을 지어내지 마세요.")
SYSTEM_REVIEW_LINES = (  # 작은 모델은 형식 틀을 그대로 베끼므로 틀 대신 채운 예를 보여 준다
    "당신은 인수인계서 검토자입니다. [항목]마다 [근거]만 보고 판정을 한 줄씩 씁니다. 항목 문장은 다시 쓰지 마세요.\n"
    "예)\nI1 | 맞음 | 날짜와 장소가 근거와 같음 |\nI2 | 일부 | 근거의 기한은 10월 31일임 | 대관은 10월 31일까지 확정한다\n"
    "I3 | 없음 | 근거에 이 내용이 없음 |")
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "verdict": {"type": "string", "enum": ["ok", "partial", "unsupported"]},
                       "reason": {"type": "string"}, "fix": {"type": "string"}},
        "required": ["id", "verdict", "reason", "fix"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False,
}
_LINE = re.compile(r"^\s*\[?(I\d+)\]?\s*[|:]\s*(맞음|일부|없음|근거\s*없음|ok|partial|unsupported)\s*(?:\|\s*([^|]*))?(?:\|\s*(.*))?$",
                   re.I)
_WORD = {"맞음": "ok", "일부": "partial", "없음": "unsupported", "ok": "ok", "partial": "partial", "unsupported": "unsupported"}


def _evidence(db: Session, citations: list[dict], limit: int) -> list[str]:
    """출처의 원문(청크 전체, 없으면 인용문). 주민번호·계좌 같은 민감정보는 가린다."""
    ids = [c.get("chunk_id") for c in citations if c.get("chunk_id")]
    chunks = {c.id: c.text for c in db.scalars(select(Chunk).where(Chunk.id.in_(ids)))} if ids else {}
    out = []
    for c in citations:
        text = chunks.get(c.get("chunk_id")) or c.get("quote") or ""
        if text:
            out.append(mask_sensitive(text[:limit]))
    return out


def _rule(text: str, evidence: list[str]) -> dict:
    if not evidence:
        return {"verdict": "uncited", "missing": []}
    missing = list(dict.fromkeys(unsupported_facts(text, evidence) + unsupported_terms(text, evidence)))[:6]
    return {"verdict": "partial" if missing else "ok", "missing": missing}


def _parse_lines(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        m = _LINE.match(line.strip())
        if m:
            out.append({"id": m.group(1).upper(), "verdict": _WORD.get(re.sub(r"\s+", "", m.group(2)).lower(), "unsupported"),
                        "reason": (m.group(3) or "").strip(), "fix": (m.group(4) or "").strip()})
    return out


def _batches(rows: list[dict], budget: int) -> list[list[dict]]:
    """이 PC 모델은 문맥이 짧다 — 근거 글자 수 한도 안에서 항목을 나눠 보낸다."""
    out, cur, size = [], [], 0
    for r in rows:
        n = len(r["text"]) + sum(len(e) for e in r["_ev"]) + 40
        if cur and size + n > budget:
            out.append(cur)
            cur, size = [], 0
        cur.append(r)
        size += n
    if cur:
        out.append(cur)
    return out


def _prompt(rows: list[dict], shared: bool = True) -> str:
    """shared: 근거를 한 번씩만 [R번호]로 싣고 항목이 번호로 가리킨다 — 여러 항목이 같은 원문을 출처로 삼는 일이 많아
    (측정: 데모 초안 근거의 62%가 중복) 보내는 양이 절반 가까이 준다. 작은 이 PC 모델은 항목 바로 밑에 근거를 둔다."""
    if not shared:
        parts = []
        for r in rows:
            ev = "\n".join(f"  - {e}" for e in r["_ev"]) or "  (근거 없음)"
            parts.append(f"[항목 {r['id']}] ({r['section_title']}) {r['text']}\n[근거]\n{ev}")
        return "\n\n".join(parts) + "\n\n위 항목마다 판정하세요."
    ids: dict[str, str] = {}
    items = []
    for r in rows:
        refs = [ids.setdefault(e, f"R{len(ids) + 1}") for e in r["_ev"]]
        items.append(f"[항목 {r['id']}] ({r['section_title']}) {r['text']}\n  근거: {', '.join(dict.fromkeys(refs)) or '없음'}")
    pool = "\n".join(f"[{rid}] {text}" for text, rid in ids.items())
    return f"[근거]\n{pool}\n\n" + "\n\n".join(items) + "\n\n위 항목마다 그 항목의 근거 번호가 가리키는 원문만 보고 판정하세요."


def _priority(r: dict) -> int:
    """항목이 많아 일부만 AI 로 볼 때의 순서: 값·출처 확인이 필요한 항목 → AI 가 쓴 항목 → 나머지(규칙으로 원문에서 뽑은 항목)."""
    if r["rule"]["verdict"] != "ok" or r["flags"] & {"unverified", "uncited", "conflict"}:
        return 0
    return 1 if r["origin"] != "rule" else 2


def review(db: Session, project: Project, section_key: str | None = None, profile: str | None = None,
           progress=None) -> dict:
    """지금 초안(검토 중인 버전)의 항목을 검토한다. section_key 를 주면 그 섹션만. profile: None 이면 기능별 설정(review)."""
    progress = progress or (lambda p, m: None)
    h = store.get(db, project.id)
    if h is None or not (h.content or {}).get("sections"):
        raise ValueError("인수인계서 초안을 먼저 만들어 주세요.")
    profile = llm.task_key("review") if profile is None else profile
    if profile != "none" and llm.get_llm(profile).profile.provider == "none":
        profile = "none"
    local = profile != "none" and llm.get_llm(profile).profile.provider == "local"
    ev_chars = 350 if local else EV_CHARS
    rows: list[dict] = []
    for sec in h.content["sections"]:
        if section_key and sec["key"] != section_key:
            continue
        for it in sec.get("items", []):
            if "missing" in (it.get("flags") or []):
                continue
            ev = _evidence(db, it.get("citations") or [], ev_chars)
            rows.append({"id": f"I{len(rows) + 1}", "item_id": it.get("id"), "section": sec["key"], "section_title": sec["title"],
                         "text": it["text"], "citations": len(it.get("citations") or []), "review": it.get("review", ""),
                         "rule": _rule(it["text"], ev), "ai": None, "_ev": ev,
                         "flags": set(it.get("flags") or []), "origin": it.get("origin") or "rule"})
    progress(0.1, f"규칙 대조 {len(rows)}개 항목")
    notice, model, calls = "", "", 0
    if profile != "none" and rows:
        lines = llm.get_llm(profile).profile.draft_format == "lines"  # 작은 모델은 JSON 대신 줄 형식
        budget = evidence_budget(profile, 1200)[0] if local else 60_000
        # 규칙 대조는 모든 항목, AI 는 확인이 필요한 항목부터 MAX_ITEMS 개(보이는 순서는 섹션 순서 그대로)
        picked = {id(r) for r in sorted((r for r in rows if r["_ev"]), key=_priority)[:MAX_ITEMS]}
        targets = [r for r in rows if id(r) in picked]
        if len(targets) < sum(bool(r["_ev"]) for r in rows):
            notice = (f"항목이 많아 확인이 필요한 항목(값·출처 불일치 · AI 가 쓴 항목)부터 {len(targets)}개를 AI 로 검토했습니다. "
                      "나머지는 규칙 판정입니다 — 섹션을 골라 검토하면 그 섹션을 AI 로 봅니다.")
        batches = _batches(targets, budget)
        by_id = {r["id"]: r for r in rows}
        for i, batch in enumerate(batches):
            progress(0.1 + 0.85 * i / max(len(batches), 1), f"AI 검토 중 ({i + 1}/{len(batches)})")
            try:
                res = llm.generate(_prompt(batch, shared=not lines), system=SYSTEM_REVIEW_LINES if lines else SYSTEM_REVIEW,
                                   schema=None if lines else REVIEW_SCHEMA, profile=profile, task="초안 검토",
                                   project_id=project.id, max_tokens=1200 if local else None)
            except llm.LLMUnavailable as e:
                notice = str(e)
                break
            except llm.LLMError as e:
                notice = f"AI 검토에 실패해 규칙 판정만 보여 줍니다: {e}"
                log.warning("초안 검토 실패: %s", e)
                break
            calls += 1
            model = f"{res.profile}:{res.model}"
            data = _parse_lines(res.text) if lines else (res.data or {}).get("items", []) if isinstance(res.data, dict) else []
            if not data:
                notice = "AI 응답을 판정으로 읽지 못해 규칙 판정을 보여 줍니다(작은 모델은 형식을 자주 지키지 못합니다)."
            for d in data:
                r = by_id.get(str(d.get("id", "")).strip("[] ").upper())
                if r is None or r not in batch:
                    continue
                fix = mask_sensitive(str(d.get("fix") or "").strip())
                if fix and re.sub(r"\s+", "", fix) == re.sub(r"\s+", "", r["text"]):
                    fix = ""
                verdict = d.get("verdict") if d.get("verdict") in ("ok", "partial", "unsupported") else "unsupported"
                r["ai"] = {"verdict": verdict, "reason": str(d.get("reason") or "").strip()[:400], "fix": fix[:600],
                           "fix_unverified": unsupported_facts(fix, r["_ev"]) if fix else []}
    for r in rows:
        for k in ("_ev", "flags", "origin"):
            r.pop(k, None)
        final = (r["ai"] or {}).get("verdict") or r["rule"]["verdict"]
        r["verdict"] = final
        # 규칙(값 대조)과 AI(뜻 대조)가 엇갈리면 사람이 원문을 보게 표시한다
        r["disagree"] = bool(r["ai"]) and (r["rule"]["verdict"] == "ok") != (final == "ok")
        r["label"] = VERDICTS.get(final, final)
    counts = {k: sum(r["verdict"] == k for r in rows) for k in VERDICTS}
    progress(1.0, "검토 끝")
    return {"version_no": h.version_no, "section": section_key or "", "profile": profile, "model": model,
            "mode": "llm" if model else "rules", "calls": calls, "notice": notice, "items": rows, "counts": counts}
