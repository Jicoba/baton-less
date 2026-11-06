---
title: "화면 틀은 왼쪽 사이드바·위쪽 바·오른쪽 인수인계 현황으로 바꾸고, 인디고 면과 글자 색을 분리해 다크 테마를 지킨다"
author: Yangjiho3
date: 2026-11-06
branch: brain-knowledge-graph
cost: { minutes: 26, tokens: 271909 }
id: l-22bbedf7
scope: repo
status: active
src: agent
touches:
  - CLAUDE.md
  - README.md
  - app/catalog.py
  - app/roadmap.py
  - docs/02_구동안내서_초안.md
  - docs/08_Offline Second Brain – Interactive Knowledge Graph Visualization Plan.md
  - docs/09_지식그래프_구현기록.md
  - docs/roadmap.yaml
  - tests/brain_check.mjs
  - tests/test_brain.py
---

## Decided
사용자 지시(2026-11-06)로 DESIGN-apple(단일 파랑·상단 2줄 메뉴·그림자 없음)을 Modern Knowledge Workspace 로 바꿨다. 메뉴 이름·버튼 이름·흐름은 그대로 둔다(초점은 인수인계).
오른쪽 정보 패널은 범용 빈 칸이 아니라 '인수인계 현황'(단계·다음 할 일)이다. 프로젝트 정보만 읽고 새 API 를 만들지 않는다. 넓은 작업 면이 필요한 화면(인수인계서·달력·시험실·Brain·원문·비교)에서는 뺀다.
다크 테마: 흰 글자를 올리는 면(--primary·--accent·--solid)과 글자·링크 색(--link·--accent-ink)을 나눴다. 같은 값으로 두면 다크에서 인디고 글자 대비가 모자라거나 흰 글자가 안 보인다.
사이드바는 두 테마 모두 차콜. Brain 은 자체 왼쪽 패널이 있어 사이드바를 아이콘 폭으로 줄인다(사용자가 펼치면 기억).

## Tried and ruled out
자료 화면의 큰 업로드 칸을 그대로 둠: 문서 카드가 첫 화면 밖으로 밀려 핵심 UI 가 안 보인다 → 자료가 있으면 한 줄로 줄인다.

## Watch out
인라인 색(style="color:#...")은 다크에서 깨진다. tests/test_design.py 가 막는다.
파이썬 read_text·write_text 로 파일을 고치면 Windows 에서 CRLF 가 된다. bytes 로 읽고 쓴다.

In the code: web/js/app.js(GROUPS·NO_RAIL) · web/js/rail.js · web/css/style.css 맨 위 토큰 · docs/10_디자인_개편_기록.md
