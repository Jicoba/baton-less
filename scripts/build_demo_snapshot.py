"""데모 스냅샷 만들기: 모의데이터를 처리(추출·청크·벡터)한 결과(demo/snapshot.json.gz)와, 고르면 AI 인수인계서 초안
(demo/handover_ai.json.gz)을 저장한다.

앱은 첫 실행 때 이 스냅샷을 불러와, 임베딩 모델·AI 모델이 없어도 데모 화면과 검색·AI 초안을 바로 보여 준다.
모의데이터나 추출·청크 규칙을 바꾸면 다시 만든다(AI 초안도 함께 — 자료의 SHA-256 이 다르면 앱이 쓰지 않는다).

사용법:  uv run python scripts/build_demo_snapshot.py                      (활성 임베딩 프로필, 기본 e5-small)
        uv run python scripts/build_demo_snapshot.py --handover exaone3.5-2.4b   (+ 이 PC 모델로 AI 초안)
        LLM_DEVICE=cpu uv run python scripts/build_demo_snapshot.py --handover exaone3.5-2.4b   (일반 업무 PC 와 같은 CPU 기준 — 권장)
        EMBED_ACTIVE=bge-m3 uv run python scripts/build_demo_snapshot.py
모의데이터는 합성 자료라 다른 PC 의 LLM 서버(--handover mypc)로 만들어도 된다(실제 업무자료로는 하지 않는다).
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import llm  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.demo import DEMO_INFO, MOCK_DIR, export_handover_snapshot, export_snapshot  # noqa: E402
from app.embed import get_embedder  # noqa: E402
from app.ingest import Registered, process_project, register_file  # noqa: E402
from app.models import Project  # noqa: E402
from app.settings import get_settings  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--handover", default="", help="AI 인수인계서 초안을 만들 LLM 프로필(config.yaml llm.profiles)")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):  # 윈도 콘솔(CP949)에서 '—' 같은 글자로 멈추지 않게
        stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING)
    init_db()
    db = SessionLocal()
    project = Project(name="(스냅샷 생성용 임시 프로젝트)")
    db.add(project)
    db.commit()
    try:
        summary = Registered()
        for path in sorted(MOCK_DIR.rglob("*")):
            if path.is_file():
                register_file(db, project.id, path.relative_to(MOCK_DIR).as_posix(), path.read_bytes(), get_settings(), summary)
        db.commit()
        print(f"임베딩: {get_embedder().key} ({get_embedder().model_id or '사용 안 함'})")
        result = process_project(db, project.id, lambda p, m: print(f"\r  {int(p * 100):3d}% {m[:60]:<60}", end="", flush=True))
        print("\n ", result["message"])
        info = export_snapshot(db, project.id)
        print(f"저장: demo/snapshot.json.gz · 문서 {info['documents']}개 · {info['bytes'] / 1024:.0f}KB · {info['embed_model']}")
        if args.handover:
            from app.handover import draft, store

            prof = get_settings().llm.profiles[args.handover]
            t0 = time.perf_counter()
            results = draft.generate(db, project, DEMO_INFO, args.handover,
                                     progress=lambda p, m: print(f"\r  {int(p * 100):3d}% {m[:60]:<60}", end="", flush=True))
            store.save_generated(db, project, results, DEMO_INFO, author="데모")
            m = llm.get_llm(args.handover)
            where = f"이 PC {'GPU' if getattr(m, 'device', '') == 'cuda' else 'CPU'}" if prof.provider == "local" else "API"
            label = f"{prof.label or args.handover} · {where} · {(time.perf_counter() - t0) / 60:.1f}분"
            out = export_handover_snapshot(db, project.id, label)
            ai = sum(r.generated_by != "rules" for r in results)
            print(f"\n저장: demo/handover_ai.json.gz · 항목 {out['items']}개 · AI 섹션 {ai}/{len(results)} · "
                  f"{time.perf_counter() - t0:.0f}초 · {label}")
    finally:
        db.delete(project)
        db.commit()
        db.close()


if __name__ == "__main__":
    main()
