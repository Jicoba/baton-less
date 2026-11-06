---
title: "지식 그래프는 기존 API 를 읽기만 하는 프런트엔드로 만들고, 인수인계서 출처처럼 데이터로 확인되는 관계만 선으로 긋는다"
author: Yangjiho3
date: 2026-11-06
branch: main
cost: { minutes: 39, tokens: 456413 }
id: l-aaf0ab63
scope: repo
status: active
src: agent
touches:
  - docs/09_지식그래프_구현기록.md
  - docs/roadmap.yaml
  - web/js/pages/brain_model.js
  - web/js/pages/brain_layout.js
  - web/js/pages/brain_canvas.js
  - web/js/pages/brain_inspector.js
  - web/js/pages/brain.js
  - tests/brain_check.mjs
  - tests/test_brain.py
  - app/models.py
---

## Decided
지시서(docs/08)가 새 API·테이블·패키지를 금지하므로 Brain 화면은 기존 API 읽기만 하는 프런트엔드 + 직접 만든 SVG 로 구현했다(저장소에 그래프 라이브러리가 없다).
선의 근거는 인수인계서 항목의 citations(mentions), 메일 meta.attachments 와 파일명 정확히 일치(references), rel_path(contains), 같은 항목의 근거로 2번 이상 함께 쓰임·이름+크기 일치(related_to) 뿐이다.
폴더는 점이 아니라 문서를 담는 컨테이너로 그린다. 폴더→문서 선을 없애 화면이 크게 깨끗해진다. 접힌 폴더·장으로 가는 선은 그 폴더·장으로 묶어 잇는다.
기본 범위(핵심)는 프로젝트·주제·폴더·문서만, 업무는 장을 펼쳐야 보인다. 항목이 12개를 넘는 장(연간 일정 33개)은 전체 범위에서도 접어 둔다.

## Tried and ruled out
폴더를 한 고리에 모두 놓기: 폴더 240개면 반지름이 6,000을 넘어 최소 배율로도 화면에 안 들어온다 → 한 고리가 차면 바깥 고리로 넘긴다. 폴더가 24개를 넘으면 프로젝트에서 뻗는 선도 그리지 않는다.
/documents/{id}/similar(이름 유사도)를 관계선으로 쓰기: 이름이 비슷하다고 관계가 아니다(지시서 7-2) → 상세 패널에 비교 후보로만 보인다.
출처 제목(heading)이 같은 문서를 shares_topic 으로 잇기는 유지하되, 데모에서는 제목이 문서마다 달라 0건이다. 일반 낱말(개요·유의사항 등)과 프로젝트 문서의 40% 넘게 쓰는 낱말은 제외한다.

## Watch out
처리 시간을 '최근 수정'에 섞으면 방금 올린 파일이 모두 맨 위에 온다 → 문서 속성의 수정일이 있는 문서를 먼저 보인다.
좁은 화면에서 왼쪽 패널이 토글 버튼을 덮으므로 패널 안 닫기 버튼과 캔버스 누르기 닫기가 필요하다.
API 응답 필드(citations · meta)를 바꾸면 tests/test_brain.py 가 실패로 알려 준다. 모델·배치 시험은 node 22 이상이 있어야 돌고 없으면 건너뛴다.

In the code: web/js/pages/brain_model.js(computeView 의 rep) · brain_layout.js(layoutProject 의 고리) · docs/09_지식그래프_구현기록.md
