"""인수인계서 초안·질의응답 측정: 모델(규칙 · 이 PC 모델 · 상용 API)별 정확도·품질·속도를 잰다.

데모 모의데이터로 임시 프로젝트를 만들어(스냅샷이 있으면 그대로 복원) 프로필마다
  · 초안: 정답셋 재현율(app/handover/evaluate.py), 출처 문서 일치, 검증 필요·출처 없는 항목 비율, 금지 값(민감정보·초안 문서 값),
          걸린 시간, AI 호출(입력·출력 토큰, 초당 토큰)
  · 질의응답: 정답 적중, 근거 문서 일치, AI 답 비율(규칙 발췌로 떨어지지 않은 비율), '입력이 너무 깁니다' 건수, 응답 시간
  · (--manual) 업무매뉴얼: AI 로 만들었는지, 시간
을 재고 data/bench/ 에 JSON 으로 남긴다. 이 PC 모델은 지금 런타임 그대로 돈다(CPU 판 onnxruntime 이면 CPU).

  --folder 폴더: 정답셋 대신 그 폴더로 시간·구조 지표만 잰다. 실제 업무자료는 이 PC 에서만 — 외부(상용) 모델은 막고,
                 결과에는 통계만 남긴다(본문·항목 글을 출력하지 않는다).

사용법(앱 DB 와 섞이지 않게 임시 DATA_DIR 권장, 모델 파일은 함께 씀):
  DATA_DIR=<임시 폴더> MODELS_DIR=data/models uv run python scripts/bench_handover.py
  ... scripts/bench_handover.py --profiles none,gemma3-1b,exaone3.5-2.4b --manual
  ... scripts/bench_handover.py --profiles none,exaone3.5-2.4b --no-qa --folder <폴더>
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app import llm  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.demo import DEMO_INFO, fill_from_mock  # noqa: E402
from app.embed import get_embedder, process_rss_mb  # noqa: E402
from app.handover import draft, evaluate, qa, store  # noqa: E402
from app.ingest import Registered, embed_project, process_project, register_file  # noqa: E402
from app.models import Document, LLMCall, Project  # noqa: E402
from app.settings import get_settings  # noqa: E402


def _bar(p: float, msg: str) -> None:
    print(f"\r  {int(p * 100):3d}% {msg[:70]:<70}", end="", flush=True)


def build_project(db, folder: Path | None) -> Project:
    project = Project(name="(품질 측정용 임시 프로젝트)")
    db.add(project)
    db.commit()
    if folder is None:
        summary, restored = fill_from_mock(db, project)
        print(f"모의데이터: 문서 {summary.added}개(스냅샷으로 채움 {restored}개)")
    else:
        summary = Registered()
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                register_file(db, project.id, path.relative_to(folder).as_posix(), path.read_bytes(), get_settings(), summary)
        db.commit()
        print(f"폴더: 파일 {summary.added}개 등록")
    if db.scalar(select(Document.id).where(Document.project_id == project.id, Document.status == "pending").limit(1)):
        print(" ", process_project(db, project.id, _bar)["message"])
    done, _ = embed_project(db, project.id, _bar)
    if done:
        print(f"\n  벡터 {done}개 계산")
    return project


def _calls(db, project_id: int, after_id: int) -> list[LLMCall]:
    return list(db.scalars(select(LLMCall).where(LLMCall.project_id == project_id, LLMCall.id > after_id)
                           .order_by(LLMCall.id)))


def _call_stats(rows: list[LLMCall]) -> dict:
    ok = [r for r in rows if r.ok]
    out_tok = sum(r.output_tokens or 0 for r in ok)
    gen_ms = sum(r.elapsed_ms for r in ok)
    costs = [r.cost_usd for r in ok if r.cost_usd is not None]
    facts = [r for r in ok if r.task.startswith("사실표")]  # 경량 모델 몫(사실표) — 나머지가 작성 모델 몫
    return {"facts_calls": len(facts), "facts_input": sum(r.input_tokens or 0 for r in facts), "facts_output": sum(r.output_tokens or 0 for r in facts),
            "calls": len(rows), "failed": len(rows) - len(ok), "input_tokens": sum(r.input_tokens or 0 for r in ok),
            "cached_tokens": sum(r.cached_tokens or 0 for r in ok), "cache_write_tokens": sum(r.cache_write_tokens or 0 for r in ok),
            "cost_usd": round(sum(costs), 4) if costs else None, "output_tokens": out_tok, "llm_s": round(gen_ms / 1000, 1),
            "out_tok_per_s": round(out_tok / (gen_ms / 1000), 1) if gen_ms else None,
            "errors": sorted({(r.error or "")[:80] for r in rows if not r.ok})}


def run_profile(db, project: Project, profile: str, args, gold: bool) -> dict:
    res: dict = {"profile": profile}
    prof = get_settings().llm.profiles.get(profile)
    if profile != "none":
        m = llm.get_llm(profile)
        if prof.provider == "local":
            if not m.is_downloaded():
                return res | {"skipped": "모델 파일 없음(uv run baton download-llm " + profile + ")"}
            t = time.perf_counter()
            m.ensure_ready()
            res["load_s"] = round(time.perf_counter() - t, 1)
            res["device"] = m.device
            res["context"] = m.context_limit
    last = db.scalar(select(LLMCall.id).order_by(LLMCall.id.desc()).limit(1)) or 0

    # ── 초안 ──
    t = time.perf_counter()
    results = draft.generate(db, project, DEMO_INFO, profile, progress=_bar)
    res["draft_s"] = round(time.perf_counter() - t, 1)
    h = store.save_generated(db, project, results, DEMO_INFO, author="측정")
    res["ai_sections"] = sum(r.generated_by != "rules" for r in results)
    res["sections"] = len(results)
    res["notices"] = sorted({r.notice[:80] for r in results if r.notice})
    draft_calls = _calls(db, project.id, last)
    res["draft_llm"] = _call_stats(draft_calls)
    res["section_s"] = {c.task.removeprefix("초안·"): round(c.elapsed_ms / 1000, 1) for c in draft_calls if c.ok}
    if gold:
        res["draft"] = evaluate.score_draft(h.content)
        if args.dump:  # 합성 모의데이터일 때만 초안 내용을 남긴다(빠뜨린 정답 살펴보기)
            res["content"] = h.content
    else:  # 실제 업무자료: 구조 지표만(항목 글·AI 안내·오류 문구는 본문이 섞일 수 있어 건수만 남긴다)
        full = evaluate.score_draft(h.content)
        res["draft"] = {k: full[k] for k in ("items", "uncited", "unverified", "missing_sections", "ai_items")}
        res["notices"] = len(res["notices"])
        res["draft_llm"]["errors"] = len(res["draft_llm"]["errors"])
    print()

    # ── 질의응답 ──
    if gold and not args.no_qa:
        last = db.scalar(select(LLMCall.id).order_by(LLMCall.id.desc()).limit(1)) or 0
        rows, times = [], []
        for i, g in enumerate(evaluate.QA_GOLD):
            _bar(i / len(evaluate.QA_GOLD), f"질의응답: {g.question}")
            t = time.perf_counter()
            r = qa.answer(db, project, g.question, profile)
            times.append(time.perf_counter() - t)
            rows.append(evaluate.score_answer(g, r) | {"s": round(times[-1], 1)}
                        | ({"answer": r["answer"][:600], "notice": r.get("notice", "")} if args.dump else {}))
        n = len(rows)
        res["qa"] = {"correct": round(sum(r["ok"] for r in rows) / n, 3),
                     "cite_ok": round(sum(r["cited"] for r in rows) / max(1, sum(r["ok"] for r in rows)), 3),
                     "ai_rate": round(sum(r["mode"] == "llm" for r in rows) / n, 3),
                     "too_long": sum(r["too_long"] for r in rows),
                     "unverified": sum(r["unverified"] for r in rows),  # 답에 근거에 없는 값이 있다고 표시한 수
                     "avg_s": round(sum(times) / n, 1), "max_s": round(max(times), 1), "rows": rows,
                     "llm": _call_stats(_calls(db, project.id, last))}
        print()

    # ── 업무매뉴얼 ──
    if args.manual:
        t = time.perf_counter()
        man = qa.manual(db, project, "new", "", profile)
        res["manual"] = {"mode": man["mode"], "s": round(time.perf_counter() - t, 1), "notice": (man.get("notice") or "")[:120],
                         "first_week": len(man["first_week"]), "months": len(man["monthly"])}
    res["rss_mb"] = round(process_rss_mb())
    return res


def summary_line(r: dict) -> str:
    if r.get("skipped"):
        return f"{r['profile']:<16} 건너뜀: {r['skipped']}"
    d, q = r.get("draft", {}), r.get("qa")
    parts = [f"{r['profile']:<16}", f"초안 {r['draft_s']:>6.1f}초", f"AI 섹션 {r['ai_sections']}/{r['sections']}"]
    if "recall" in d:
        parts += [f"재현율 {d['recall']:.0%}", f"출처일치 {d['cite_ok']:.0%}"]
    parts += [f"항목 {d['items']}", f"검증필요 {d['unverified']:.0%}", f"출처없음 {d['uncited']:.0%}"]
    if d.get("leaked") or d.get("stale"):
        parts.append(f"금지값 {len(d.get('leaked', []))}·초안값 {len(d.get('stale', []))}")
    if r["draft_llm"]["calls"]:
        parts.append(f"입력 {r['draft_llm']['input_tokens']}(캐시 {r['draft_llm']['cached_tokens']})토큰 · "
                     f"출력 {r['draft_llm']['output_tokens']}토큰·{r['draft_llm']['out_tok_per_s']}/초")
        if r["draft_llm"]["cost_usd"] is not None:
            parts.append(f"사용료 ${r['draft_llm']['cost_usd']:.4f}")
    if q:
        parts.append(f"| 질의응답 정답 {q['correct']:.0%} AI {q['ai_rate']:.0%} 너무김 {q['too_long']} 검증필요 {q.get('unverified', 0)}"
                     f" 평균 {q['avg_s']}초")
    if r.get("manual"):
        parts.append(f"| 매뉴얼 {r['manual']['mode']} {r['manual']['s']}초")
    return " · ".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles", default="none,gemma3-1b,exaone3.5-2.4b", help="쉼표로 구분한 LLM 프로필")
    ap.add_argument("--no-qa", action="store_true", help="질의응답은 재지 않음")
    ap.add_argument("--manual", action="store_true", help="업무매뉴얼도 잼")
    ap.add_argument("--folder", type=Path, default=None, help="정답셋 대신 이 폴더로(시간·구조 지표만)")
    ap.add_argument("--out", type=Path, default=None, help="결과 JSON(기본 data/bench/handover_<시각>.json)")
    ap.add_argument("--label", default="", help="결과에 남길 설명(예: 기준선 · 규칙 변경 후)")
    ap.add_argument("--dump", action="store_true", help="초안 내용과 질의응답 답도 결과에 남김(모의데이터만)")
    ap.add_argument("--factsheet", choices=["auto", "on", "off"], default="",
                    help="사실표(경량 모델 1차 정리)를 이번 측정에서만 바꿈. 상용 API 비교: --profiles claude --factsheet on|off")
    ap.add_argument("--sheet-whole", action="store_true", help="사실표 전체를 시스템 지시에 넣는다(비교용)")
    ap.add_argument("--draft-format", choices=["json", "lines"], default="",
                    help="이 PC 모델의 초안 응답 형식을 이번 측정에서만 바꿈(config.yaml 의 draft_format 비교)")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING)
    profiles = [p.strip() for p in args.profiles.split(",") if p.strip()]
    for p in profiles:
        if p != "none" and p not in get_settings().llm.profiles:
            sys.exit(f"config.yaml 에 없는 프로필: {p}")
        if args.folder and p != "none" and get_settings().llm.profiles[p].external:
            sys.exit(f"--folder(실제 업무자료일 수 있음)로는 외부 모델({p})을 쓰지 않습니다.")

    get_settings().llm.response_cache_hours = 0  # 측정은 실제 호출을 잰다
    if args.factsheet:
        get_settings().handover.factsheet = args.factsheet
    if args.sheet_whole:
        get_settings().handover.sheet_scope = "whole"
    if args.draft_format:
        for p in profiles:
            prof = get_settings().llm.profiles.get(p)
            if prof is not None and prof.provider == "local":
                prof.draft_format = args.draft_format
    init_db()
    db = SessionLocal()
    print(f"임베딩: {get_embedder().key}")
    project = build_project(db, args.folder)
    results = []
    try:
        for p in profiles:
            print(f"\n▶ {p}")
            r = run_profile(db, project, p, args, gold=args.folder is None)
            results.append(r)
            print(" ", summary_line(r))
    finally:
        db.delete(project)
        db.commit()
        db.close()

    print("\n── 요약 ──")
    for r in results:
        print(summary_line(r))
    for r in results:
        if r.get("draft", {}).get("rows"):
            missed = [x["id"] for x in r["draft"]["rows"] if not x["found"]]
            print(f"\n[{r['profile']}] 못 찾은 정답 {len(missed)}개: {', '.join(missed)}")
            print(f"  묶음별: {r['draft']['by_group']}")
            if r.get("qa"):
                wrong = [x["id"] for x in r["qa"]["rows"] if not x["ok"]]
                print(f"  질의응답 틀림 {len(wrong)}개: {', '.join(wrong)}")
    out = args.out or ROOT / "data" / "bench" / f"handover_{dt.datetime.now():%Y%m%d_%H%M}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"label": args.label, "at": dt.datetime.now().isoformat(timespec="seconds"), "embedding": get_embedder().key,
            "draft_format": args.draft_format or "config",
            "machine": f"{platform.processor() or platform.machine()} · {platform.system()} {platform.release()}",
            "folder": "custom" if args.folder else "demo"}
    out.write_text(json.dumps({"meta": meta, "results": results}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
