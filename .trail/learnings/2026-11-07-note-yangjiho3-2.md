---
title: "일정 판별은 강한 근거부터 보고, 날짜가 아닌 숫자와 할 일이 아닌 날짜를 나누며, 합성 자료만으로 회귀를 판단하지 않는다"
author: Yangjiho3
date: 2026-11-07
branch: brain-knowledge-graph
cost: { minutes: 1, tokens: 0 }
id: l-24082f28
scope: repo
status: active
replaces: l-2c0999d7
src: agent
---

## Decided
사용자 점검(2026-11-07): `2/2`→2월 2일, `개인정보보호법(시행 2024. 3. 15)`, `Kanana (2.1~8B)` 가 일정으로 잡혔다. 판별을 두 단계로 나눴다. 날짜가 아닌 숫자는 잡지 않고, 날짜지만 할 일이 아니면 is_doc_date 와 까닭(extra["skip"])을 남긴다. 판별 순서는 늘 강한 근거(요일·까지·부터·물결표) → 행사 낱말(회의·교육…) → 분수·소수 모양 추정이다. AI 가 준 날짜도 원문과 대조한다(근거는 cited 만 — AI 문장은 근거가 아니다).

## Tried and ruled out
약한 규칙을 먼저 돌렸더니 합성 자료는 74 → 74 로 멀쩡한데 `회의장 3. 15.(월)`, `5/10 회의`, `개최일자 5월 20일`, `현충일 추념식 6월 6일` 을 놓쳤다. 코드 검토 에이전트가 찾았다. 짧은 앞말(장·조·번·약)은 다른 낱말의 끝 글자에도 걸리니 앞이 한글이면 보지 않는다. 뒤 단위도 띈 낱말의 첫 글자로 판단하면 `11/5 인천 출장` 을 놓친다. `일자:` 규칙을 '칸 맨 앞만'으로 좁혔더니 표의 `승인일자:`·`신청일자:` 158건이 일정으로 넘어왔다 → 행사를 뜻하는 일자만 일정으로 본다. 물결표를 끝 점 없는 숫자의 근거로 쓰면 `3.5~4.5%` 의 앞이 날짜가 된다.

## Watch out
규칙을 고치면 합성 자료만 보지 말고 tests/test_dates.py 와 실제 자료의 형식별 통계를 함께 본다(본문은 찍지 않는다 — 통계만으로 위 158건을 찾았다). 연도 범위의 아래쪽은 min(최근 해, 올해) 기준이다: `2028년 준공 예정` 한 줄이 올해 일정을 지우면 안 된다. 합성 자료 일정 수는 지금 74개, 인수인계서 일정 33개.

In the code: app/handover/dates.py(find_dates · _dot_is_date · _slash_is_date · _skip_reason · supports), draft.py(_year_window · ai_items), tests/test_dates.py, 훅 .claude/hooks/check_rules.mjs.
