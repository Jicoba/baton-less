---
title: "배치 파일 본문은 ASCII 로 두고 한글 안내는 메시지 파일에서 읽으며, 실행 준비는 판별로 답이 안 날 때만 묻는다"
author: Yangjiho3
date: 2026-11-06
branch: brain-knowledge-graph
cost: { minutes: 82, tokens: 1076506 }
id: l-28e39c32
scope: repo
status: active
src: agent
touches:
  - app/auth.py
  - app/llm/cache.py
  - app/handover/factsheet.py
  - tests/test_auth.py
  - app/envfile.py
  - web/js/pages/admin.js
  - run-llm.bat
  - scripts/make_offline_bundle.py
  - tests/test_launch.py
  - scripts/launcher_messages.txt
---

## Decided
- run.bat · stop.bat · run-llm.bat · llm-server/run.bat 본문은 ASCII 만 쓴다. 한글 안내는 scripts/launcher_messages.txt 에 '키|글' 로 적고 `call :say 키` 로 찍는다. cmd 가 UTF-8 배치를 읽다가 여러 바이트 글자 중간에서 줄을 잘라 나머지를 명령으로 실행한다(파일이 9KB 로 커지자 rem 줄에서 '시·다시 is not recognized' 가 났다, 2026-11-06 실측). 위치에 따라 나타나 어느 줄이 터질지 모른다.
- 예외는 run.bat 맨 앞의 '압축을 먼저 풀어 주세요' 뿐이다: ZIP 안에서 열면 메시지 파일이 없고, 파일 앞 512바이트 안이라 잘리지 않는다.
- 실행 준비는 묻지 않아도 되면 묻지 않는다: 꾸러미 → 이미 설치 → 인터넷 → 셋 다 아닐 때만 프록시·다시 확인·꾸러미 안내를 묻는다. 비개발자에게 먼저 묻지 않는 까닭은 대부분 판별로 답이 나오기 때문이다.
- 앱의 오프라인 모드는 pypi 만 보지 않는다: 패키지 저장소가 막혀도 AI API 가 열린 기관이 있어 api.anthropic.com · huggingface.co 까지 보고 정한다.

## Tried and ruled out
- 꾸러미에 .venv 를 그대로 담기: 경로가 박혀 옮기면 깨진다. uv 캐시 + 파이썬 + uv.exe 를 담고 받는 쪽에서 `uv sync` (UV_OFFLINE·UV_FROZEN)로 다시 만든다. 공백·괄호 경로, uv·파이썬 없는 PATH, 죽은 프록시로 시험해 21초.
- shutil.rmtree(ignore_errors=True) 한 번으로 .venv 지우기: 윈도에서 방금 끝난 프로세스가 잡고 있어 Lib 만 남았고, 받는 쪽 uv 가 'not a valid Python environment' 로 거부했다. 재시도하고, run.bat 도 반쯤 남은 .venv 를 지운다(첫 설치가 끊긴 경우에도 필요).

## Watch out
- 인터넷 차단을 시험할 때는 HTTPS_PROXY=http://127.0.0.1:9 로 막고 PATH 를 C:\Windows 만 남기면 uv·curl·httpx 가 모두 막힌다. 브라우저는 BROWSER=whoami 로 막는다.
- Git Bash 의 heredoc 은 파이썬 코드의 백슬래시를 망가뜨린다 — 패치 스크립트는 파일로 쓴다.

In the code: run.bat, scripts/launcher_messages.txt, scripts/make_offline_bundle.py, tests/test_launch.py
