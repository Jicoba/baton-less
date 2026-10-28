---
title: "Baton-less 개발 환경·구성(uv·내장 PostgreSQL pgserver·CPU 임베딩·빌드 없는 화면), 명령, 함정"
author: Yangjiho3
date: 2026-10-28
id: l-17fdd7ae
scope: repo
status: active
touches:
  - app/__main__.py
  - app/db.py
  - ".venv/Lib/site-packages/pgserver/pginstall/bin/pg_ctl.exe"
  - scripts/bench_embeddings.py
  - app/pii/deidentify.py
  - config.yaml
  - app/envfile.py
  - demo/handover_ai.json.gz
  - app/roadmap.py
  - tests/conftest.py
---

## Decided
2026-10-21 재구성 후 구성(시제품 React/LLM 버전은 커밋 06f8e18·로컬 태그 prototype-v0 로 보존):

- Python 3.12 + **uv**(pyproject.toml·uv.lock, `[tool.uv] link-mode=copy`, `exclude-newer` 절대 날짜로 동결). uv 는 `C:\Users\yangj\.local\bin`(PATH 에 없을 수 있어 `export PATH="$HOME/.local/bin:$PATH"`).
- 실행 `uv run baton`(app/__main__.py) → 127.0.0.1:8000. DB 는 DATABASE_URL 이 비면 **pgserver 내장 PostgreSQL 16.2 + pgvector 0.6.2**(data/pg). Docker 는 pgvector/pgvector:pg16(0.8.2).
- pgserver 함정: initdb·postmaster.pid 출력 인코딩(한글 경로) → app/db.py 에서 패치함. 앱을 강제 종료(TaskStop·taskkill)하면 postgres 가 고아로 남고, 다음 실행이 그걸 재사용하다 0xC0000142 로 죽은 뒤 복구(fsync 30초+)가 pg_ctl 10초 제한을 넘겨 시작 실패. → 강제 종료 뒤에는 `.venv/Lib/site-packages/pgserver/pginstall/bin/pg_ctl.exe -D data/pg stop -m fast` 로 먼저 정리.
- 이 PC 의 다른 postgres.exe(부모 5852, 명령줄 안 보임)는 별도 설치본 — 건드리지 않는다.
- 임베딩: onnxruntime+tokenizers, 기본 e5-small. 관리자 [임베딩 모델]에서 PC 메모리 맞춤으로 전환(선택·실측은 DB app_settings). 카탈로그 CPU 6종(e5-small·kosimcse·e5-small-ko·gemma-embed·bge-m3·kure-v1)+Ollama 2+API 2, revision 커밋 고정. 측정 `scripts/bench_embeddings.py [--corpus 폴더]` — 사례5 Docufinder 회귀셋(공공문서 50·질의 44)은 저장소에 넣지 않고 측정에만(BSL). KURE-v1 이 최고(데모 1위 89%·공공 98%), fp32·Qwen3(ONNX)·e5-base 등은 CPU 에서 이득 없어 제외.
…

## Watch out
구조·명령을 바꾸면 README·CLAUDE.md·docs/02 구동안내서를 함께 고친다. 관련: baton-less-challenge, baton-less-git-rules, baton-less-work-style

_From Claude Code's memory of this repo, last updated Oct 25._
