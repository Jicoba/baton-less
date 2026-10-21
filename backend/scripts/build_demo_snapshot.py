"""데모 스냅샷 생성: 모의데이터 처리 → 초안 생성 → 전임자 검토(수정) → 승인 → 게시 → 질의응답 예시 → 업무매뉴얼.

결과는 demo/snapshot/demo_project.json 으로 저장되고, 앱 첫 기동 시 데모 프로젝트로 불러온다.

사용법(backend 폴더에서):
  python scripts/build_demo_snapshot.py                 # AI 미사용(규칙) 초안
  python scripts/build_demo_snapshot.py --profile claude  # Claude 로 초안·답변 생성(.env 의 API 키 필요)
  python scripts/build_demo_snapshot.py --profile ollama-gemma
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.handover.generate import generate_draft  # noqa: E402
from app.handover.qa import answer_question, build_manual  # noqa: E402
from app.handover.store import apply_edit, save_generated, set_status, snapshot  # noqa: E402
from app.models import AppSetting, Chunk, Document, Project  # noqa: E402
from app.services.demo import _import_folder, export_demo  # noqa: E402

SOURCE_DIR = "가온시_디지털교육_업무폴더"
QUESTIONS = [
    "11월에 꼭 해야 할 일은 무엇인가요?",
    "대강당 대관은 누구에게 연락하고 언제까지 확정해야 하나요?",
    "강사료 단가는 얼마인가요?",
]


def find_chunk(db, pid: int, file_part: str, text_part: str) -> dict:
    row = db.execute(select(Chunk, Document).join(Document, Document.id == Chunk.document_id)
                     .where(Chunk.project_id == pid, Document.filename.contains(file_part), Chunk.text.contains(text_part))
                     .limit(1)).first()
    if not row:
        return {}
    c, d = row
    line = next((ln for ln in c.text.split("\n") if text_part in ln), c.text[:200])
    return {"chunk_id": c.id, "document_id": d.id, "label": f"{d.filename} · {c.label}", "quote": line[:220]}


def find_item(snap: dict, key: str, *parts: str) -> dict | None:
    sec = next(s for s in snap["sections"] if s["key"] == key)
    return next((it for it in sec["items"] if all(p in it["text"] for p in parts)), None)


def reviewer_edits(db, pid: int, snap: dict) -> dict:
    """전임자가 검토하며 고치는 모습을 재현한다(버전 비교 화면에서 차이가 보이도록)."""
    issues = next(s for s in snap["sections"] if s["key"] == "issues")
    c1 = find_chunk(db, pid, "대관_협조요청", "10. 31.")
    c2 = find_chunk(db, pid, "대관 일정 문의", "10월 28일")
    issues["items"].insert(0, {
        "text": "[전임자 확인] 대강당 대관 확정 기한은 공문 기준 10. 31.로 관리함. 시설관리과는 메일로 10. 28.까지 회신을 약속했으므로 10. 28.에 먼저 확인 전화 필요",
        "flags": [], "review_status": "confirmed", "citations": [c for c in (c1, c2) if c],
    })
    tips = next(s for s in snap["sections"] if s["key"] == "tips")
    for it in tips["items"]:
        if "강사료" in it["text"]:
            budget = find_chunk(db, pid, "예산_집행현황", "강사료")
            it["text"] = "강사료 단가는 시간당 200,000원임(2026 예산 집행현황 기준). 개인 메모의 '25만원'은 확인 결과 착오"
            it["flags"] = []
            it["review_status"] = "confirmed"
            if budget:
                it["citations"] = it.get("citations", []) + [budget]
    contacts = next(s for s in snap["sections"] if s["key"] == "contacts")
    for it in contacts["items"]:
        if it["text"].startswith("박지훈"):
            it["text"] = "박지훈 주무관 · 시설관리과 (031-8000-2314, park.jh@gaon.example.kr) — 본관 대강당 대관 담당. ※ 개인 메모의 031-8000-2341은 오기"
            it["flags"] = []
            it["review_status"] = "confirmed"
    for sec in snap["sections"]:
        if sec["key"] in ("overview", "issues", "contacts", "tips", "roles"):
            sec["review_status"] = "reviewed"
    return snap


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="rules", help="config.yaml 의 LLM 프로필 이름 (기본: rules)")
    ap.add_argument("--keep", action="store_true", help="스냅샷을 만든 뒤 작업 프로젝트를 지우지 않는다")
    args = ap.parse_args()

    settings = get_settings()
    init_db()
    db = SessionLocal()
    p = Project(name="가온시 공무원 디지털·AI 역량강화 교육 운영", org="가온시", dept="디지털혁신과 디지털역량팀",
                task_name="공무원 디지털·AI 역량강화 교육 운영", predecessor="김도윤 주무관", successor="이하린 주무관",
                handover_date=dt.date(2026, 11, 2),
                description="합성 모의데이터로 만든 데모 프로젝트입니다. 기관·인물·연락처는 모두 가상입니다.")
    db.add(p)
    db.commit()
    print(f"[1/6] 모의데이터 처리 (프로젝트 #{p.id})")
    _import_folder(db, p.id, SOURCE_DIR)

    mode = "rules" if args.profile == "rules" else "auto"
    print(f"[2/6] 초안 생성 (모드: {mode}, 프로필: {args.profile})")
    sections = generate_draft(db, settings, p, mode, None if args.profile == "rules" else args.profile,
                              lambda pr, m: print(f"      {int(pr * 100):3d}% {m}"))
    h = save_generated(db, p, sections, "시스템(초안 생성)")
    for s in sections:
        print(f"      {s.title}: {len(s.items)}개 ({s.generated_by}) {s.notice[:80]}")

    print("[3/6] 전임자 검토·수정 → 승인 → 게시")
    snap = reviewer_edits(db, p.id, snapshot(h))
    apply_edit(db, h, snap, "김도윤(전임자)", "현안·연락처·유의사항 확인 및 수정")
    set_status(db, h, "approve", "김도윤(전임자)", "검토 완료, 승인")
    set_status(db, h, "publish", "김도윤(전임자)", "후임자 이하린 주무관에게 게시")

    print("[4/6] 질의응답 예시")
    for q in QUESTIONS:
        r = answer_question(db, p, q, None if args.profile == "rules" else args.profile)
        print(f"      Q. {q}\n      A. ({r['mode']}) {r['answer'][:120]}")

    print("[5/6] 업무매뉴얼")
    manual = build_manual(db, p, None if args.profile == "rules" else args.profile)
    db.merge(AppSetting(key=f"manual:{p.id}", value={"v": manual}))
    db.commit()

    out = export_demo(db, p.id, SOURCE_DIR)
    print(f"[6/6] 스냅샷 저장: {out}")
    if not args.keep:
        db.delete(db.get(Project, p.id))
        db.commit()
    db.close()


if __name__ == "__main__":
    main()
