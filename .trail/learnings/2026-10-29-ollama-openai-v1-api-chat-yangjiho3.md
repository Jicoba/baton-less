---
title: Ollama 는 OpenAI 호환 /v1 대신 네이티브 /api/chat 으로 불러야 문맥 길이와 사고 모델 답이 맞다
author: Yangjiho3
date: 2026-10-29
branch: main
id: l-c87f5b7a
scope: repo
status: active
src: agent
touches:
  - app/handover/draft.py
  - config.yaml
---

## Tried and ruled out
- Ollama 의 OpenAI 호환 엔드포인트(/v1/chat/completions)를 그대로 넘기는 방식: 요청마다 문맥 길이(num_ctx)를 정할 수 없어 Ollama 기본 문맥(4K)에서 인수인계 근거(섹션당 최대 12,000자)의 앞부분(지시문)이 잘린다.
- Gemma 4(gemma4:12b-it-qat)를 think 없이 부르면 Ollama 가 사고 모드를 기본으로 켜서 출력 토큰을 모두 사고에 쓰고 본문(content)이 빈 채로 온다(2026-10-29 실측: max_tokens 200 이 전부 사고).

## Decided
- Baton LLM 서버(llm-server)는 Ollama 네이티브 /api/chat 으로 바꿔 보낸다: options.num_ctx(카탈로그 ctx, 기본 16K), format(JSON 스키마), think.
- think 는 카탈로그에 적지 않았으면 /api/show 의 capabilities 에 "thinking" 이 있을 때 false 로 보낸다(GPT-OSS 처럼 끌 수 없는 모델은 카탈로그에 think: level).
- Baton-less 쪽은 서버 프로필(kind server)도 max_context 로 근거 양을 줄인다(mypc 16384, Ollama 를 바로 쓰는 local-server 4096).

## Watch out
- 새 모델을 카탈로그에 더하면 사고 모델인지 확인하고, 응답 본문이 비면 think 를 먼저 의심한다.
- 서버 문맥을 바꾸면 Baton-less 의 BATON_LLM_CONTEXT 도 함께 맞춘다.

In the code: llm-server/server/engines.py(openai_to_ollama, OllamaEngine.think_mode), app/handover/draft.py(evidence_budget, output_tokens), config.yaml(mypc.max_context)
