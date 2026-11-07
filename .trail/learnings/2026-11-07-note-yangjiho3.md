---
title: "관리자 화면은 운영자 전용으로 메뉴에서 빼고 주소로만 들어가며, 내장 코드는 저장소에 해시만 둔다"
author: Yangjiho3
date: 2026-11-07
branch: brain-knowledge-graph
cost: { minutes: 11, tokens: 178525 }
id: l-e28815ea
scope: repo
status: active
replaces: l-09426ae1
src: agent
touches:
  - ".dockerignore"
  - ".env.example"
  - CLAUDE.md
  - README.md
  - app/__main__.py
  - app/api/__init__.py
  - app/api/admin.py
  - app/api/ai.py
  - app/api/handover.py
  - app/api/llm.py
---

## Decided
사용자 지시(2026-11-07): 관리자 화면은 심사위원·일반 사용자에게 보이지 않게 하고, 주소 /admin 을 직접 넣었을 때만 인증 화면이 나온다. 코드는 운영자만 알고 공유하지 않는다.
저장소는 심사위원도 받으므로 코드를 글자로 두지 않고 scrypt 해시만 둔다. APP_ADMIN_CODE 를 정하면 그 값이 우선이고, 비우면 내장 코드다.
앞선 결정 중 나머지는 그대로다: 일반 코드(APP_ACCESS_CODE)는 정했을 때만 묻고, 새로 받은 PC 는 묻지 않으며, run.bat lan 은 코드를 만들어 창에 보여 준다. AI 설정 변경은 관리자 또는 이 PC 브라우저.

## Tried and ruled out
config.yaml·.env.example 에 코드를 글자로 기본값으로 두기: 심사위원이 받는 저장소에 그대로 보인다. .env 에만 두기: 새 clone 에는 .env 가 없어 코드가 비고, 예전 is_admin 은 빈 코드면 누구나 관리자로 봤다 → 비어 있어도 열리지 않게 바꿨다.

## Watch out
코드 원문을 저장소·문서·커밋 메시지·기록에 적지 않는다. 메뉴·안내·일반 화면에 관리자 링크나 문구를 다시 넣지 않는다(tests/test_auth.py 가 막는다). 해시는 약한 코드면 소스를 가진 사람이 대입해 볼 수 있고, 자기 PC 에서 돌리는 사람은 .env 로 코드를 바꿀 수 있다 — 심사 PC 에서의 강한 보안이 아니라 숨김 수준이다.
Docker 로 켜거나 다른 PC 에서 열면 AI 설정을 화면에서 못 바꾼다. 안내서대로 .env 에 키와 LLM_ACTIVE 를 적는다.

In the code: app/auth.py(ADMIN_DIGEST · admin_code_ok · admin_token), app/main.py(/admin → /#/admin), web/js/app.js.
