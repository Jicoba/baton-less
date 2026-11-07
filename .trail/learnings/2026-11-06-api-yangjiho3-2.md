---
title: "상용 API 초안은 경량 모델 사실표를 거치되 그 섹션 사실만 주고, 비용 절감은 요약·분류 경량화와 응답 저장에서 나온다"
author: Yangjiho3
date: 2026-11-06
branch: brain-knowledge-graph
cost: { minutes: 1, tokens: 0 }
id: l-0e366e12
scope: repo
status: active
src: agent
touches:
  - app/handover/draft.py
  - app/llm/__init__.py
  - app/llm/claude.py
  - scripts/bench_handover.py
---

## Decided
- 상용 API 로 초안을 쓸 때만 사실표를 켠다(HANDOVER_FACTSHEET=auto): 경량 짝이 섹션마다 40청크를 읽어 사실을 뽑고 → 원문 대조로 거르고 → 플래그십이 그 섹션 사실표만 읽고 쓴다 → 최종 문장을 원문 청크로 다시 대조한다. 측정(EXAONE 7.8B 3회 평균): 검증 필요 11.9% → 0.8%, 재현율 93.5% → 90.2%(흔들림 범위, 상용 모델로 다시 재야 함).
- 프롬프트 캐싱은 섹션마다 같은 앞부분(작성 규칙 · 문체 본보기 · 인계 정보)에만 건다. cache_control 만 붙이는 것으로는 소용없었다: 시스템 지시가 최소 길이(512토큰)에 못 미치고 섹션마다 근거가 다르다. 그래서 문체 본보기를 시스템 지시에 넣어 길이를 넘겼고, 앞부분에 섹션마다 달라지는 내용을 넣지 않는다.
- 비용을 크게 줄이는 것은 사실표가 아니라 문서 요약·분류를 경량 짝에 맡기는 것(문서 100개 약 $3 → $0.08)과 응답 저장(다시 만들기 $0)이다. 초안 한 번은 수십 센트이고 출력이 절반 이상이라 사실표로는 약 21% 준다. 사실표의 값은 더 넓게 읽고 근거 없는 값을 거르는 데 있다.
- 시스템 지시에 넣는 PII 안내는 개인정보 유무와 상관없이 늘 붙인다 — 유무로 달라지면 프리픽스가 달라져 캐시가 맞지 않는다.
- 응답 저장은 가명처리한 요청을 키로, 가명처리된 응답을 값으로 둔다(저장소에 원래 값이 없다). '새로 받기'는 읽기만 건너뛰고 저장은 한다 — 안 그러면 다음 번에 옛 답으로 돌아간다. 시험실·측정은 실제 호출을 재야 하므로 쓰지 않는다.

## Tried and ruled out
- 사실표 전체를 시스템 지시에 넣어 모든 섹션이 캐시로 나눠 읽기(처음 계획): 측정해 보니 다른 묶음의 사실이 섞여 출처 일치 100% → 97.8%, 검증 필요 5.8% 이고, 캐시 쓰기 값(1.25배)과 읽기 합이 그 섹션 사실만 보내는 것보다 비싸 첫 실행 비용도 줄지 않는다. 비교 측정용으로 sheet_scope: whole 만 남겼다.
- Message Batches(50% 할인): 결과가 언제 올지 몰라 화면에서 기다리는 초안 흐름에 맞지 않고 fallbacks 도 쓸 수 없다.

## Watch out
- Opus 5.5 는 생각을 끌 수 없고 생각도 max_tokens 에 든다. 어댑터가 바닥값 4000 을 둔다 — 낮은 값(분류 200 · 요약 900)을 줘도 잘리지 않게. 쓴 만큼만 값을 낸다.
- 캐시는 첫 응답이 시작돼야 읽힌다. 첫 AI 섹션을 끝낸 뒤 나머지를 함께 보낸다.
- 스레드 풀로 나눌 때는 llm.pool_map 을 쓴다. 그냥 ThreadPoolExecutor 면 capture · no_cache 맥락이 일꾼 스레드로 이어지지 않아 시험실에 상용 API 호출이 잡히지 않았다.
- 상용 API 실제 호출로 잰 적이 없다(개발 PC 에 키 없음). 키를 받으면 docs/11 의 명령으로 재고 cached_tokens 가 0 이 아닌지 본다.

In the code: app/handover/factsheet.py, app/handover/draft.py, app/llm/__init__.py, app/llm/claude.py, app/llm/cache.py, scripts/bench_handover.py, docs/11_상용API_파이프라인_및_실행.md
