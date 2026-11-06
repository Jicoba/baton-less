---
title: "본문 화면은 Heptabase·Capacities 의 실제 화면에서 구조만 옮기고, 출처 패널은 본문을 막지 않고 옆으로 비켜나게 한다"
author: Yangjiho3
date: 2026-11-06
branch: brain-knowledge-graph
cost: { minutes: 24, tokens: 242549 }
id: l-f85584d8
scope: repo
status: active
src: agent
touches:
  - CLAUDE.md
  - README.md
  - docs/02_구동안내서_초안.md
  - docs/10_디자인_개편_기록.md
  - docs/roadmap.yaml
  - tests/test_brain.py
  - tests/test_design.py
  - web/css/style.css
  - web/index.html
  - web/js/ai.js
---

## Decided
사용자가 일반 관례가 아니라 참고 사이트를 직접 탐색해 반영하라고 했다(2026-11-06). 브라우저로 열어 본 구조만 옮기고 브랜드는 베끼지 않는다. 근거표는 docs/10 2차.
출처 패널(drawer)은 모달을 없앴다. 전임자가 출처를 하나씩 확인하는 흐름에서 매번 닫았다 열면 번거롭고, 본문을 가리면 대조가 안 된다. 1280px 이상에서는 본문이 패널 폭만큼 비켜난다. 화면을 옮기면 app.js 의 route 가 closeDrawer 로 닫는다.
가린 PDF 미리보기는 만드는 데 시간이 걸려 검색 결과를 고를 때 자동으로 부르지 않는다. 그동안 찾은 구절을 보인다.

## Tried and ruled out
형식 색 기본값을 .badge.fmt 와 .doc-ico 에서 --f 로 직접 지정: 이 규칙이 .fmt-pdf 같은 형식 규칙을 덮어 모두 회색이 되었다. var(--f, var(--f-txt)) 대체값으로 쓴다.

## Watch out
wiki.heptabase.com/section 은 404 다. Pinterest 는 로그인 창에 가려 뒤의 썸네일만 보인다.
시험에서 브라우저 내장 PDF 뷰어의 chrome-extension:// 요청이 잡히는데 네트워크 요청이 아니다.

In the code: web/js/ui.js(drawer·pageChip·docIcon·toneOf) · web/css/style.css 끝 '본문 2차' · web/js/pages/viewer.js(objectSide) · search.js(showHit)
