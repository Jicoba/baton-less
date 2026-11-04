---
title: "다른 PC 로 옮기는 프로젝트 꾸러미는 출처를 DB 번호 대신 파일 경로·청크 순번으로 담고, 개인정보 탐지 위치는 옮기지 않고 다시 탐지한다"
author: Yangjiho3
date: 2026-11-03
branch: main
cost: { minutes: 9, tokens: 98539 }
id: l-fac210e3
scope: repo
status: active
src: agent
touches:
  - CLAUDE.md
  - README.md
  - app/catalog.py
  - app/handover/export.py
  - app/handover/hwpx_doc.py
  - docs/06_사용자_점검_반영_계획.md
  - docs/roadmap.yaml
  - tests/test_handover.py
  - web/css/style.css
  - web/js/pages/admin.js
---

## Decided
- 사용자 점검 7(2026-11-03): 전임자 PC 와 후임자 PC 가 떨어진 경우를 위해 .baton.zip 하나로 원본·추출 결과·검색 벡터·인수인계서(판 기록·인수 확인)·질의응답·질문함을 옮긴다. 가져오기는 늘 새 프로젝트('… (가져옴)').
- DB 번호는 PC 마다 달라 출처의 document_id 는 _doc(파일 경로), chunk_id 는 _chunk([파일 경로, 청크 순번])로 바꿔 담고 가져올 때 되돌린다 — 데모 AI 초안 스냅샷과 같은 생각. 문서별 추출·벡터는 demo.snapshot_document/_restore_document 를 같이 쓴다.
- 개인정보 탐지 위치(pii_findings)는 문장 번호에 묶여 있어 옮기지 않고 detect_project 로 다시 찾는다(사람이 정한 규칙 pii_rules 는 옮김). 검색 모델이 다르면 벡터를 버리고 가져온 뒤 작업으로 다시 계산.

## Tried and ruled out
- _chunk 를 순번만 담고 _doc 안에서만 되돌리기: document_id 없이 chunk_id 만 가진 dict 는 연결을 잃는다(코드 리뷰 지적) → _chunk 에 파일 경로를 함께 담아 따로 되돌림.
- 가져오기 엔드포인트를 async def 로: zip 읽기·해시·DB 쓰기·탐지가 동기라 큰 꾸러미 동안 다른 요청이 모두 멈춤 → 일반 def(스레드풀).

## Watch out
- 새 테이블이나 JSON 에 DB 번호(문서·청크·질의응답 id)를 담으면 package.export_package·import_package 도 함께 고친다. 질문함의 qa_log_id 는 가져올 때 새 번호로 다시 잇는다.
- 압축 폭탄: 풀었을 때 크기를 MAX_PROJECT_MB + 200MB 로 막고, 원본은 SHA-256 을 다시 잰다. ZIP 안 이름은 originals/n · converted/n 만 읽는다(풀어 쓰지 않음).

In the code: app/package.py(_portable, _local, export_package, import_package), app/demo.py(snapshot_document), app/api/projects.py(/projects/import-package, /projects/{pid}/package), app/roadmap.py(check_package), web/js/pages/projects.js(import-pkg), web/js/pages/documents.js(다른 PC 로 옮기기), tests/test_package.py
