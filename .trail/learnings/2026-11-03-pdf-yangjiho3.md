---
title: "인수인계서 한글 서식은 한컴오피스로 PDF 저장해 쪽 그림을 보고 고친다 — 표는 글자처럼 취급 끄기, 칸은 왼쪽 정렬, 장 띠 앞에 '다음과 붙이기' 금지"
author: Yangjiho3
date: 2026-11-03
branch: main
cost: { minutes: 16, tokens: 170006 }
id: l-d4daad8c
scope: repo
status: active
src: agent
touches:
  - ".env.example"
  - CLAUDE.md
  - README.md
  - app/api/ai.py
  - app/api/projects.py
  - app/catalog.py
  - app/extract/__init__.py
  - app/extract/base.py
  - app/extract/image.py
  - app/extract/pdf.py
---

## Decided
- 사용자 점검 8(2026-11-03): 인수인계서 HWPX 를 공문서 보고서 관례(kordoc 서식 실측: Ⅰ 장 → □ 항목 → ※ 참고, 요약 상자)로 만든다. 첫 쪽 제목 상자·요약 상자·인계 정보 표·목차, 본문 장 띠(Ⅰ 남색 + 제목 연한 파랑)·□ 항목·※ 출처(작은 회색)·빨간 확인 표시, 끝 서명란(행 11mm). 글꼴은 함초롬바탕(본문)·함초롬돋움(제목·표) — 설치할 것 없음.
- 점검 9: 관리자 첫 탭 [기능 지도](누구나) — 단계 정의와 기술 연결은 catalog.py 의 FLOW·STACK_STAGES 에 둔다(관리 데이터는 catalog.py 한 곳 규칙).

## Tried and ruled out
- 쪽 나눔 문단 + '다음 문단과 붙이기'를 건 빈 문단 + 장 띠 표: 한컴오피스가 띠를 한 쪽 더 밀어내 빈 쪽이 생겼다 → 장 띠 앞 문단 하나에 쪽 나눔만.
- python-hwpx 표 기본값(글자처럼 취급): 긴 일정 표가 쪽을 넘어 나뉘지 못하고 쪽 번호를 덮었다 → set_treat_as_char(False).
- 기본 문단 양쪽 맞춤 그대로: 좁은 표 칸('2026년 3월 16일')과 파일 경로가 든 항목의 앞 줄 글자가 크게 벌어졌다 → 칸은 왼쪽(머리행 가운데), 경로 항목만 왼쪽.

## Watch out
- python-hwpx 6 의 set_page_margins·set_header_text·set_page_number 는 폐기 예정 → doc.page.set_margins·set_header(text=)·set_page_number.
- 미리보기 확인은 한컴오피스 COM(HWPFrame.HwpObject → SaveAs PDF) → pypdfium2 로 쪽 그림. 구조는 npx kordoc validate.

In the code: app/handover/hwpx_doc.py(Writer.table·band·box, build), app/handover/export.py(to_hwpx_bytes), app/catalog.py(FLOW, STACK_STAGES), web/js/pages/admin_catalog.js(mapView), web/js/pages/admin.js(map 탭), web/css/style.css(.flow·.tech)
