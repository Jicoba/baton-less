"""데모 스냅샷(demo/snapshot.json.gz) 만들기: 모의데이터를 처리(추출·청크·벡터)한 결과를 저장한다.

앱은 첫 실행 때 이 스냅샷을 불러와, 임베딩 모델을 내려받기 전에도 데모 화면과 키워드 검색을 바로 보여 준다.
모의데이터나 추출·청크 규칙을 바꾸면 다시 만든다.

사용법:  uv run python scripts/build_demo_snapshot.py            (활성 임베딩 프로필, 기본 e5-small)
        EMBED_ACTIVE=bge-m3 uv run python scripts/build_demo_snapshot.py
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal, init_db  # noqa: E402
from app.demo import MOCK_DIR, export_snapshot  # noqa: E402
from app.embed import get_embedder  # noqa: E402
from app.ingest import Registered, process_project, register_file  # noqa: E402
from app.models import Project  # noqa: E402
from app.settings import get_settings  # noqa: E402


def main() -> None:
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
    finally:
        db.delete(project)
        db.commit()
        db.close()


if __name__ == "__main__":
    main()
