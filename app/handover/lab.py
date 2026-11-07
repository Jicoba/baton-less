"""기능 시험실: 기능 하나(초안 섹션 · 초안 검토 · 질의응답 · 업무매뉴얼)를 고른 모델 여러 개로 같은 입력에 돌려
결과 · 걸린 시간 · 토큰 · 실행 장치를 나란히 비교한다. 저장된 인수인계서·질문 기록은 바꾸지 않는다(시험 전용).

데모(합성 모의데이터) 프로젝트면 정답셋(evaluate.py)으로 채점한다 — 초안은 그 섹션에 들어가야 할 정답 수, 질의응답은 정답 적중.
AI 호출은 모두 llm.generate 를 거치므로 외부 모델에는 가명처리한 글만 간다. 호출 정보는 llm.capture() 로 모은다.
"""
from __future__ import annotations

import time

from sqlalchemy.orm import Session

from .. import llm
from ..models import Project
from ..settings import get_settings
from . import draft, evaluate, qa, review, store

FEATURES = {"draft": "초안 섹션", "review": "초안 AI 검토", "qa": "질의응답", "manual": "업무매뉴얼"}
MAX_PROFILES = 6
SENT_CHARS = 8000  # 기록에 남기는 보낸 글 길이(호출 하나, 글 하나마다)


def device_of(profile: str) -> str:
    """실행 장치 표시: 규칙 · CPU · GPU · LLM 서버 · 외부 API"""
    if profile == "none":
        return "규칙"
    prof = get_settings().llm.profiles.get(profile)
    if prof is None:
        return "?"
    kind = prof.kind
    if kind == "local":
        return "GPU" if llm.get_llm(profile).on_gpu else "CPU"
    return {"api": "외부 API", "server": "LLM 서버", "none": "규칙"}.get(kind, kind)


def label_of(profile: str) -> str:
    if profile == "none":
        return "AI 없이(규칙)"
    prof = get_settings().llm.profiles.get(profile)
    return (prof.label or profile) if prof else profile


def gold_questions() -> list[dict]:
    return [{"id": g.id, "question": g.question} for g in evaluate.QA_GOLD]


def section_golds(key: str) -> list[evaluate.Gold]:
    return [g for g in evaluate.DRAFT_GOLD if not g.sections or key in g.sections]


def _score_section(key: str, items: list[dict]) -> dict:
    """그 섹션에 들어갈 수 있는 정답 가운데 이 결과가 맞힌 수(다른 섹션 정답도 함께 노리는 항목은 이 섹션에서 찾음)."""
    golds = [g for g in evaluate.DRAFT_GOLD if key in g.sections]
    live = [(it, evaluate.facts_of(it["text"], it.get("data"), it.get("flags"))) for it in items
            if "missing" not in (it.get("flags") or [])]
    rows = []
    for g in golds:
        hit = next((it for it, f in live if evaluate.matches(g, f)), None)
        rows.append({"id": g.id, "found": hit is not None, "cited": hit is not None and evaluate._cited(g, hit.get("citations") or [])})
    leaked = sorted({v for it in items for v in evaluate.FORBIDDEN_TEXT if v in it["text"]})
    return {"total": len(rows), "found": sum(r["found"] for r in rows), "cited": sum(r["cited"] for r in rows),
            "rows": rows, "leaked": leaked}


def _run_one(db: Session, project: Project, feature: str, profile: str, params: dict) -> tuple[dict, dict | None]:
    """(출력, 채점 또는 None)"""
    demo = bool(project.is_demo)
    if feature == "draft":
        key = params.get("section") or ""
        sec = next((s for s in get_settings().handover.sections if s.key == key), None)
        if sec is None:
            raise ValueError("섹션을 고르세요.")
        h = store.get(db, project.id)
        info = store.clean_info(h.info if h else store.default_info(project))
        ctx = draft.make_context(db, project, info)
        res = draft.build_section(ctx, sec, profile)
        for it in res.items:  # draft.generate 와 같이 민감정보를 남기지 않는다
            it["text"] = draft.mask_sensitive(it["text"])
            for c in it["citations"]:
                c["quote"] = draft.mask_sensitive(c.get("quote", ""))
        out = {"section": key, "title": sec.title, "items": res.items, "generated_by": res.generated_by,
               "notice": res.notice, "ai_used": draft.uses_ai(sec, profile)}
        return out, (_score_section(key, res.items) if demo else None)
    if feature == "review":
        return review.review(db, project, params.get("section") or None, profile), None
    if feature == "qa":
        question = (params.get("question") or "").strip()
        if len(question) < 2:
            raise ValueError("질문을 넣으세요.")
        out = qa.answer(db, project, question, profile, log=False)
        g = next((g for g in evaluate.QA_GOLD if g.question == question), None)
        return out, (evaluate.score_answer(g, out) if demo and g else None)
    if feature == "manual":
        return qa.manual(db, project, params.get("level") or "new", params.get("note") or "", profile), None
    raise ValueError(f"알 수 없는 기능입니다: {feature}")


def _trim_calls(calls: list[dict]) -> list[dict]:
    out = []
    for c in calls:
        c = dict(c)
        c["sent"] = [s[:SENT_CHARS] + ("…(줄임)" if len(s) > SENT_CHARS else "") for s in c.get("sent") or []]
        c["text"] = (c.get("text") or "")[:SENT_CHARS]
        out.append(c)
    return out


def run(db: Session, project: Project, feature: str, profiles: list[str], params: dict, progress=None) -> dict:
    """기능 하나를 모델마다 돌린다. 이 PC 모델은 한 번에 하나씩(메모리) — 차례로 돈다."""
    progress = progress or (lambda p, m: None)
    if feature not in FEATURES:
        raise ValueError(f"알 수 없는 기능입니다: {feature}")
    known = get_settings().llm.profiles
    profiles = [p for p in dict.fromkeys(profiles) if p == "none" or p in known][:MAX_PROFILES]
    if not profiles:
        raise ValueError("시험할 모델을 하나 이상 고르세요.")
    runs = []
    for i, prof in enumerate(profiles):
        progress(0.02 + 0.96 * i / len(profiles), f"{FEATURES[feature]} · {label_of(prof)} 실행 중 ({i + 1}/{len(profiles)})")
        t0 = time.perf_counter()
        output, score, error = None, None, ""
        with llm.capture() as calls:
            try:
                output, score = _run_one(db, project, feature, prof, params)
            except (ValueError, llm.LLMError) as e:
                error = str(e)
            db.rollback()  # 시험은 아무것도 저장하지 않는다(읽기만)
        ok_calls = [c for c in calls if c.get("ok")]
        in_tok = sum(c.get("input_tokens") or 0 for c in ok_calls)
        out_tok = sum(c.get("output_tokens") or 0 for c in ok_calls)
        costs = [c["cost_usd"] for c in ok_calls if c.get("cost_usd") is not None]
        ai_ms = sum(c.get("elapsed_ms") or 0 for c in ok_calls)
        runs.append({
            "profile": prof, "label": label_of(prof), "device": device_of(prof),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000), "error": error, "output": output, "score": score,
            "ai": {"calls": len(ok_calls), "failed": len(calls) - len(ok_calls), "input_tokens": in_tok, "output_tokens": out_tok,
                   "elapsed_ms": ai_ms, "tokens_per_s": round(out_tok / (ai_ms / 1000), 1) if ai_ms and out_tok else None,
                   "pii_replaced": sum(c.get("pii_replaced") or 0 for c in ok_calls),
                   "cached_tokens": sum(c.get("cached_tokens") or 0 for c in ok_calls),
                   "cost_usd": round(sum(costs), 4) if costs else None,
                   "external": any(c.get("external") for c in ok_calls)},
            "calls": _trim_calls(calls),
        })
    best = min((r for r in runs if not r["error"]), key=lambda r: r["elapsed_ms"], default=None)
    msg = f"기능 시험 — {FEATURES[feature]} · 모델 {len(runs)}개" + (f" · 가장 빠름 {best['label']}" if best else "")
    return {"message": msg, "feature": feature, "feature_label": FEATURES[feature], "params": params, "runs": runs,
            "demo": bool(project.is_demo)}
