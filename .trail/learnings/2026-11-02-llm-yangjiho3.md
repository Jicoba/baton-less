---
title: "상단 메뉴는 두 줄(전역 · 프로젝트 한 줄)로 두고, 꺼진 LLM 서버 확인은 병렬·짧게 한다"
author: Yangjiho3
date: 2026-11-02
branch: main
cost: { minutes: 25, tokens: 415677 }
id: l-300d7eea
scope: repo
status: active
src: agent
touches:
  - DESIGN-apple.md
  - web/css/style.css
  - web/index.html
  - web/js/app.js
  - web/js/pages/projects.js
  - llm-server/.codebase-memory/.gitignore
  - llm-server/.codebase-memory/config.json
  - llm-server/web/app.js
  - llm-server/web/style.css
  - app/__main__.py
---

## Decided
- 사용자 지적(2026-11-02): 단계 띠(1 준비 › 2 전임자 › 3 후임자) + 단계별 아이콘 줄은 흔한 웹 서비스 구조가 아니고 직관적이지 않다(화면 하나에 두 번 눌러야 함).
  → 메뉴는 두 줄: 검은 전역 메뉴(프로젝트 · AI 설정 · 관리자) + 프로젝트 메뉴 한 줄에 모든 화면(준비 │ 전임자 │ 후임자 │ 도구, 묶음 사이 가는 선).
  1068px 이하는 [지금 화면 ▾] 를 누르면 묶음별 목록(펼친 판은 불투명 — 부모 .subnav 의 backdrop-filter 안에서는 자식 blur 가 먹지 않아 뒤 글자가 비침).
- 'AI 연결 안 됨' 띠는 닫을 수 있게(sessionStorage), 전역 메뉴 AI 표시와 🔒 는 그대로 — 명시적 제한 원칙은 유지.
- 검색 모델(임베딩) 알약은 준비되면 숨기고 받는 중·없음·오류일 때만 보인다.

## Tried and ruled out
- 꺼진 LLM 서버 확인을 하나씩 timeout 2초로 하던 방식: 심사 PC 처럼 mypc·local-server 가 모두 꺼져 있으면 AI 설정·[초안 만들기]가 4.8초 동안 반응 없음.
  Windows 는 닫힌 포트의 연결 거절도 약 2초 뒤에 알려 준다(127.0.0.1 도 마찬가지).

## Watch out
- 서버 확인은 capabilities.warm_pings() 로 병렬, 이 PC 주소는 connect 0.5초(SAME_PC_CONNECT). 새 서버 프로필을 더해도 이 경로를 탄다.
- route() 는 차례 번호(navSeq)로 늦게 끝난 앞 화면을 버린다 — 화면 render 가 main 을 직접 채우므로, 빠르게 메뉴를 옮기면 앞 화면이 새 화면을 덮던 문제.

In the code: web/js/app.js(GROUPS, renderNav, closeMenus, route navSeq·pending), web/css/style.css(.subnav-menu, .main.pending), app/llm/capabilities.py(warm_pings), app/llm/openai_compat.py(SAME_PC_CONNECT, ping), app/api/ai.py(remote-models 는 꺼진 서버면 200 + error)
