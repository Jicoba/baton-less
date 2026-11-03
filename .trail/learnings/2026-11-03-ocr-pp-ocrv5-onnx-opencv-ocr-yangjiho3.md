---
title: "OCR 은 PP-OCRv5 공식 ONNX 를 OpenCV 없이 돌리고, 상자 점수는 덩어리 칸만의 평균으로 매긴다 · OCR 이 꺼지면 스캔·그림은 실패가 아니라 제외"
author: Yangjiho3
date: 2026-11-03
branch: main
cost: { minutes: 24, tokens: 269302 }
id: l-bf3f6ccc
scope: repo
status: active
src: agent
touches:
  - ".env.example"
  - CLAUDE.md
  - README.md
  - app/api/projects.py
  - app/db.py
  - app/handover/evaluate.py
  - app/ingest.py
  - app/main.py
  - app/models.py
  - app/roadmap.py
---

## Decided
- 사용자 점검 10(2026-11-03): kordoc 와 같은 구성(PaddlePaddle 공식 PP-OCRv5 모바일 검출 5MB + 한국어 인식 13MB, Apache-2.0)을 파이썬 onnxruntime 으로 돌린다. 새 의존성 없음(OpenCV 는 40MB·보안 검사 대상이 늘어 넣지 않음) — 검출 후처리의 윤곽선+회전 사각형을 '행 구간 + 합집합 찾기' 축 정렬 덩어리 상자로 근사.
- 엔진: auto(기본, fast 와 같고 처음 필요할 때 18MB 받기) · fast · accurate(서버 검출 88MB, GPU 런타임이면 CUDA) · off. 화면 [AI 설정 → 이 PC 진단] > config ingest.ocr(.env OCR_ENGINE).
- OCR 이 꺼져 있으면 그림은 올릴 때, 스캔 PDF 는 처리 때 NeedsOcr → status skipped(실패 아님). [전체 다시 처리]는 원본을 저장해 둔 skipped 문서도 다시 읽는다(OCR 을 켠 뒤 스캔을 읽게).
- 모의 스캔 공문은 전화번호를 넣지 않았다(공문·메모의 박지훈 번호 충돌 시험을 흔들지 않으려고). 데모 스냅샷은 OCR 결과를 담아 심사 PC 에 모델이 없어도 보인다.

## Tried and ruled out
- 상자 점수를 축 정렬 상자 전체의 평균 확률로(DB box_score 근사): 0.6° 기울인 합성 공문에서 긴 줄 2개가 0.575~0.59 로 떨어져 7줄 중 2줄을 놓쳤다 → 덩어리 칸만의 평균(행 누적합)으로 바꿔 7/7.
- OCR 줄을 PDF 용 lines_to_paragraphs 로만 묶기: 포스터의 '항목  값' 줄이 한 문단으로 합쳐졌다 → reading_lines 가 줄 간격이 벌어진 곳·칸이 떨어진 줄 앞뒤에 빈 줄을 넣는다.

## Watch out
- 시험은 OCR 꺼짐이 기본(conftest OCR_ENGINE=off — 켜면 모델을 받으러 감). 실제 인식은 TEST_MODELS_DIR=data/models 일 때만.
- 띄어쓰기는 인식 모델이 자주 빠뜨린다(kordoc 도 같음). 검색은 2글자 토큰·벡터라 영향이 작다.
- _mock_file(자가 점검)은 '스캔' 파일을 건너뛴다 — 정렬상 '[스캔]' 이 먼저 와서 PDF 추출 점검이 실패했었다.

In the code: app/ocr/__init__.py(MODELS 커밋 고정, ENGINES, setting·engine_name·reader), app/ocr/engine.py(components score_map, reading_lines, OcrEngine), app/extract/pdf.py(_ocr_pages, OCR_SCALE 3), app/extract/image.py, app/extract/__init__.py(OCR_FORMATS, needs_ocr), app/ingest.py(excluded_reason 그림, reprocess stored), app/sysinfo.py, app/api/ai.py(/settings/diagnosis · /settings/ocr), web/js/pages/settings.js(diagCard), scripts/make_mock_data.py(write_scan_pdf · write_poster_png)
