---
title: "AI 연결 방식은 외부 LLM API · LLM 서버 둘로 보이고, 이 PC 바로 실행도 LLM 서버의 한 갈래로 묶는다"
author: Yangjiho3
date: 2026-10-29
branch: main
id: l-71ec7928
scope: repo
status: active
src: agent
touches:
  - ".env.example"
  - CLAUDE.md
  - README.md
  - app/api/admin.py
  - app/api/ai.py
  - app/api/handover.py
  - app/api/lab.py
  - app/api/projects.py
  - app/catalog.py
  - app/db.py
---

## Decided
- 사용자 지적(2026-10-29): '상용 API · LLM 서버 · 이 PC 내장 모델' 구분이 와닿지 않는다. 내장 모델도 결국 이 PC 에서 도는 LLM 서버다.
  → 화면의 연결 방식은 AI 없이 · 외부 LLM API · LLM 서버 셋 카드. LLM 서버 안에서 '도는 곳'을 고른다: 이 PC 바로 실행(kind local, ONNX) · 이 PC LLM 서버 · 다른 PC LLM 서버.
- 내부 kind(api·server·local)는 그대로 두고 화면 묶음만 바꿨다 — 개인정보 가명처리(external)·문맥 길이 등 동작은 kind 를 계속 쓴다.
- 답·화면의 모델 표시는 프로필 키(mypc)가 아니라 '모델 · 도는 곳'(qwen3.5:9b · 이 PC LLM 서버). 예전 질의응답 배지는 'mypc:qwen3.5:9b' 를 ':' 로 잘라 'mypc' 만 보였다.
- 질의응답 mode 에 skip(자료에 핵심 낱말이 없어 AI 를 부르지 않음)·fallback(AI 실패 → 근거 발췌)을 더했다. 예전엔 둘 다 rules 로 남아 AI 를 골랐는데도 'AI 없이'로 보여 헷갈렸다.

## Watch out
- 연결 방식 카드를 누르는 것만으로는 바뀌지 않는다(모델의 [이 AI 쓰기]). 화면에 그 안내를 적어 두었다 — 사용자가 '이 PC 내장 모델만 선택된다'고 느낀 원인.
- 화면별 AI 고르기(질의응답 등)는 AI 설정과 따로 고를 수 있어 '지금 사용'과 실제 답한 모델이 다를 수 있다 — 그래서 답마다 모델을 붙인다.

In the code: app/llm/__init__.py(place, model_name, model_label, options), app/handover/qa.py(mode skip·fallback, model_label), app/llm/capabilities.py(model.name), web/js/pages/settings.js(MODES, WHERE, llmServerBody), web/js/ai.js(aiSelect 묶음 둘·aiName), web/js/pages/qa.js(배지)
