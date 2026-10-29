---
title: "실행 파일은 run.bat 하나(GPU 자동·lan·cpu)로 합치고, 다른 PC 의 LLM 서버로는 상용 API 처럼 가명처리해 보낸다"
author: Yangjiho3
date: 2026-10-29
branch: main
id: l-5bbf6fd2
scope: repo
status: active
src: agent
touches:
  - run.bat
  - run.sh
  - app/settings.py
  - app/llm/openai_compat.py
  - config.yaml
  - web/js/pages/settings.js
---

## Decided
- 사용자가 AI 를 쓰는 방식을 셋으로 정했다(2026-10-29): ① 상용 API(키, 비식별해 보냄) ② 이 PC 의 LLM 서버(GPU·RAM 넉넉한 PC 가 llm-server 와 웹을 따로 켜고 직접 설정) ③ 다른 PC(개발 PC)를 LLM 서버로(사양 모자란 PC 가 상용 API 처럼 연결).
- ③ 은 자료가 그 PC 밖으로 나가므로 상용 API 처럼 가명처리한다. LLM 서버 프로필은 external: auto — 주소가 127.0.0.1·localhost·host.docker.internal 이면 원문, 아니면 가명처리. 기관 내부망 서버라 필요 없으면 BATON_LLM_EXTERNAL=false.
- 화면 묶음(kind)은 external 과 떼어 server: true 로 정한다. 예전처럼 kind 를 external 에서 끌어내면 다른 PC 서버가 '상용 API' 칸으로 옮겨 가고 ping 도 건너뛴다.
- 서버(kind server)는 OFFLINE=true 에서도 쓴다(폐쇄망의 기관 GPU 서버가 바로 그 경우). OFFLINE 은 상용 API·모델 내려받기만 막는다.
- run.bat · run-gpu.bat · run-lan.bat 를 run.bat 하나로 합쳤다: nvidia-smi -L 이 되면 onnxruntime-gpu 를 덧씌우고(사전 점검 import 0.5초, 실패하면 CPU), lan = --host 0.0.0.0, cpu = GPU 판을 받지 않음. GPU 판은 이 PC 내장 ONNX 모델만 빨라지므로 상용 API·LLM 서버만 쓰는 사람은 run.bat cpu 로 2GB 를 아낄 수 있다.
- llm-server 에 baton-llm lan(run.bat lan)을 더했다: 키가 없으면 만들어 바로 쓰고 다른 PC 가 넣을 주소를 보여 준다.

## Watch out
- tests/test_ai_providers.py 의 mypc 시험은 개발 PC .env 의 BATON_LLM_MODEL(qwen3.5:9b 등)에 걸려 실패했었다 — 시험 처음에 update_profile 로 주소·모델을 고정한다.
- Baton-less [서버 모델 불러오기] 목록(/v1/models)은 '서버에 받아 두었고 서버 PC 사양으로 도는 모델'만이라 llm-server 상태 화면(카탈로그 전체)보다 짧다. 판정은 서버 PC 기준이다.

In the code: app/settings.py(is_same_pc_url, LLMProfile.external_mode·server·external·kind), app/llm/openai_compat.py(status), app/llm/capabilities.py(model_state ping), config.yaml(mypc·local-server server: true, external: auto), llm-server/server/__main__.py(lan, print_lan), run.bat · run.sh
