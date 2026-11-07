---
title: "관리자 화면은 늘 코드, 일반 코드는 정했을 때만, 새로 받은 PC 는 묻지 않고 같은 망으로 열 때 코드를 만든다"
author: Yangjiho3
date: 2026-11-06
branch: brain-knowledge-graph
cost: { minutes: 82, tokens: 1076506 }
id: l-09426ae1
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
- 관리자 화면(/api/admin/*)은 이 PC 에서도 늘 코드를 묻는다(사용자 지시, 기본 admin). 일반 사용자 코드(APP_ACCESS_CODE)는 정했을 때만 묻고, 정하면 이 PC 브라우저도 묻는다.
- 새로 받은 PC(심사위원의 git clone)에서는 저장소에 코드가 없어 일반 코드를 묻지 않는다. 비밀값을 저장소에 둘 수 없고, 코드를 못 찾으면 심사 자체가 막히는 위험이 더 크다고 판단했다. 코드 없이 같은 망으로 여는 일은 막는다: run.bat lan 은 코드를 만들어 .env 에 적고 창에 보인다.
- AI 설정(모델·API 키) 변경은 관리자 또는 이 PC 브라우저. 심사 PC 에서 키를 넣을 때 코드를 묻지 않기 위해서다(주인은 .env 도 고칠 수 있다). 이 PC 판정은 client 주소가 loopback 이고 Host 도 loopback 이며 X-Forwarded-For 가 없을 때만 — cloudflared 터널은 127.0.0.1 에서 들어오므로 주소만 보면 뚫린다.
- 쿠키는 그냥 해시가 아니라 설치별 비밀값(app_settings auth.secret)으로 서명한다. 그냥 해시면 로그인 횟수 제한을 거치지 않고 쿠키만 바꿔 코드를 맞혀 볼 수 있다(코드 리뷰 지적).
- 틀림 횟수는 사람별(주소 + X-Forwarded-For 마지막 값) 5회와 주소별 50회를 함께 센다. Cloud Run 뒤에서는 모두의 주소가 같아, 주소로만 세면 한 사람 오타로 심사위원 전원이 막힌다.

## Tried and ruled out
- 이 PC 브라우저는 일반 코드도 면제: 터널 뒤 판정이 틀리면 그대로 공개되고, 사용자가 코드를 정해 놓고 시험할 때 안 물어 동작을 확인할 수 없다.
- 화면에서 코드를 바꿀 때 작업공간 나누기를 그대로 auto 로 두기: auto 는 코드 유무로 정해져, 공개 서버에서 코드를 비우면 다른 사람 자료가 보인다. 바꾸는 순간의 상태로 고정한다.

## Watch out
- run.bat lan 뒤 그냥 run.bat 으로 켜도 코드를 묻는다(.env 에 남음). 그래서 일반 실행 창에도 코드를 찍는다. 창은 이 PC 주인만 본다.
- Docker 로 켜면 브라우저가 컨테이너 밖이라 이 PC 로 보이지 않는다 — AI 설정 화면의 칸에 관리자 코드를 넣는다.
- 시험 클라이언트(conftest)는 관리자로 들어가 있다. 막히는지 볼 때는 TestClient 를 새로 만든다.

In the code: app/auth.py, app/main.py, app/api/admin.py, app/__main__.py, tests/test_auth.py
