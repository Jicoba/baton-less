---
title: "일정 판별은 날짜가 아닌 숫자를 먼저 거르고, 날짜지만 할 일이 아니면 까닭과 함께 표시하며, AI 날짜도 원문과 대조한다"
author: Yangjiho3
date: 2026-11-07
branch: brain-knowledge-graph
cost: { minutes: 49, tokens: 618289 }
id: l-2c0999d7
scope: repo
status: active
src: agent
touches:
  - tests/test_dates.py
  - app/handover/dates.py
  - app/handover/draft.py
  - app/handover/plan.py
  - app/package.py
  - config.yaml
  - web/js/pages/handover_model.js
  - docs/12_화면_섹션_일정_개선.md
  - web/css/style.css
  - web/js/pages/handover.js
---

## Decided
사용자 점검(2026-11-07): `2/2`→2월 2일, `개인정보보호법(시행 2024. 3. 15)`, `Kanana (2.1~8B)` 가 일정으로 잡혔다. 판별을 두 단계로 나눴다. 날짜가 아닌 숫자는 잡지 않고, 날짜지만 할 일이 아니면 is_doc_date 와 까닭(extra["skip"])을 남긴다. 슬래시는 '까지·요일·일시:' 같은 강한 근거가 있거나 분수처럼 생기지 않았을 때만 날짜로 본다. AI 가 준 날짜도 원문과 대조한다(법령 날짜로만 적혀 있으면 항목을 뺀다, 원문에 없으면 검증 필요). 연도 범위는 오늘이 아니라 자료의 가장 최근 해를 기준으로 한다.

## Tried and ruled out
슬래시 날짜를 '뒤에 까지·회의 같은 말이 있을 때만'으로 좁혔더니 모의데이터의 진짜 일정 `- [ ] 11/5 3차 교육운영위원회 자료 준비` 와 `납품 확인 (11/6)` 을 놓쳤다. 줄 맨 앞 날짜와 분자가 큰 값(11/5)은 날짜로 본다. '확인·진행·완료' 를 분수 앞말로 막는 것도 같은 까닭으로 뺐다(`확인 (11/6)`).

## Watch out
규칙을 고치면 모의데이터 일정 수를 이전과 비교한다(지금 74개, 인수인계서 일정 33개). 줄어들면 진짜 일정을 놓친 것이다. `3월부터` 는 옛 코드가 '3월부'로 잘못 빼던 표현이다. 앞으로 바뀌는 법령('시행 예정')과 기한('개정 3월 15일까지')은 할 일이라 남긴다.

In the code: app/handover/dates.py(find_dates · _skip_reason · supports), draft.py(_year_window · ai_items), tests/test_dates.py, 훅 .claude/hooks/check_rules.mjs.
