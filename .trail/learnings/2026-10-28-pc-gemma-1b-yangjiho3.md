---
title: "작은 이 PC 모델(Gemma 1B)에 줄 형식 답을 받을 때는 형식 틀 대신 채운 예를 준다"
author: Yangjiho3
date: 2026-10-28
branch: main
cost: { minutes: 31, tokens: 535672 }
id: l-e2fcb69b
scope: repo
status: active
src: agent
touches:
  - ".env.example"
  - CLAUDE.md
  - README.md
  - app/api/common.py
  - app/api/handover.py
  - app/api/projects.py
  - app/catalog.py
  - app/db.py
  - app/demo.py
  - app/handover/dates.py
---

## Tried and ruled out
- 초안 AI 검토의 줄 형식 지시를 "형식: I번호 | 맞음 또는 일부 또는 없음 | 이유 | 고친 문장" 같은 틀로 주었더니 Gemma 3 1B(CPU)가 틀 문장을 항목마다 그대로 베껴 써서 판정을 하나도 읽지 못했다(2026-10-28 기능 시험실 실측).

## Decided
- 틀 대신 채운 예(I1 | 맞음 | 날짜와 장소가 근거와 같음 |) 를 보여 주고, 항목 문장을 다시 쓰지 말라고 적는다. 판정을 못 읽으면 notice 로 알리고 규칙 판정을 쓴다.
- EXAONE 2.4B 는 JSON 스키마로 받으면 형식은 지키지만 판정이 이유와 엇갈리기도 한다 → 규칙(숫자·날짜·이름 대조)과 AI 판정이 다르면 'disagree' 로 표시해 사람이 원문을 보게 한다.

## Watch out
- 새 AI 기능의 프롬프트를 바꾸면 기능 시험실(#/p/{데모}/lab)에서 규칙·Gemma·EXAONE 을 나란히 돌려 확인한다.

In the code: app/handover/review.py (SYSTEM_REVIEW_LINES, _parse_lines, disagree), draft_format: lines 프로필(config.yaml gemma3-1b)
