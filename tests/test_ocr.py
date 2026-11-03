"""[S11-6] OCR: 덩어리 상자 · 읽는 순서 · OCR 꺼짐은 '제외' · (받아 둔 모델이 있으면) 스캔 공문·포스터 실제 인식."""
import os
from pathlib import Path

import numpy as np
import pytest

from app import extract
from app.ingest import excluded_reason
from app.ocr.engine import Line, components, reading_lines
from app.settings import get_settings

MOCK = Path(__file__).resolve().parents[1] / "demo" / "mock_data" / "가온시_디지털교육_업무폴더"
SCAN = MOCK / "02_추진" / "[스캔] 교육장_대관_결과_알림.pdf"
POSTER = MOCK / "99_기타" / "교육_포스터_시안.png"


def test_components_8_connected_boxes_and_scores():
    m = np.zeros((6, 10), dtype=bool)
    m[1, 1:4] = True          # 덩어리 A: 가로 줄
    m[2, 4] = True            # 대각선으로 A 에 닿음
    m[4, 7:9] = True          # 덩어리 B
    score = np.where(m, 0.9, 0.1)
    boxes = sorted(map(tuple, components(m, score)))
    assert [b[:4] for b in boxes] == [(1, 1, 4, 2), (7, 4, 8, 4)]
    assert all(abs(b[4] - 0.9) < 1e-6 for b in boxes)  # 덩어리 칸만의 평균
    assert components(np.zeros((3, 3), dtype=bool)).shape == (0, 4)


def test_reading_lines_order_columns_and_breaks():
    lines = [Line("값", (300, 10, 400, 30), 0.9), Line("항목", (10, 12, 80, 30), 0.9),
             Line("둘째 줄", (10, 36, 200, 54), 0.9), Line("멀리 떨어진 문단", (10, 120, 300, 140), 0.9)]
    out = reading_lines(lines)
    assert out[0] == "항목  값"            # 같은 높이는 왼쪽부터, 멀리 떨어진 칸은 두 칸
    assert out[1] == ""                   # 칸이 떨어진 줄 뒤에서 문단을 나눔
    assert out[2] == "둘째 줄" and out[-2:] == ["", "멀리 떨어진 문단"]


def test_ocr_off_is_skipped_not_failed():
    """OCR 이 꺼져 있으면 그림은 올릴 때 '제외', 스캔 PDF 는 처리 때 '제외'(실패 아님)."""
    assert excluded_reason("폴더/포스터.png", get_settings()) == "그림 파일(OCR 꺼짐)"
    ex = extract.extract(SCAN.read_bytes(), SCAN.name)
    assert ex.needs_ocr and "OCR" in ex.error
    assert extract.extract(POSTER.read_bytes(), POSTER.name).needs_ocr


def test_scan_reader_is_called_for_textless_pages():
    """글자 층이 없는 쪽만 읽기 함수에 그림으로 넘기고, 결과에 쪽·OCR 표시를 남긴다(모델 없이 가짜 읽기 함수)."""
    seen = []

    def fake(img):
        seen.append(img.size)
        return ["가. 사용 기간: 2026. 11. 16.", "", "다. 준비 사항: 좌석 배치도 제출"]

    ex = extract.extract(SCAN.read_bytes(), SCAN.name, ocr=fake)
    assert not ex.error and len(seen) == 1 and min(seen[0]) > 1000  # 216dpi 로 그림
    assert [s.label for s in ex.result.segments] == ["1쪽(OCR)", "1쪽(OCR)"]
    assert ex.result.segments[0].loc == {"page": 1, "ocr": True} and ex.result.meta["ocr_pages"] == [1]


needs_model = pytest.mark.skipif(
    not (Path(os.environ.get("TEST_MODELS_DIR") or "data/models") / "ocr" / "rec-korean" / "inference.onnx").exists()
    or not os.environ.get("TEST_MODELS_DIR"),
    reason="OCR 모델이 없음 — TEST_MODELS_DIR=data/models 로 받아 둔 모델을 쓰면 실제 인식까지 시험")


@needs_model
def test_real_ocr_reads_mock_scan_and_poster():
    from app import ocr

    eng = ocr.get_engine("fast")  # 시험 기본은 OCR 꺼짐이라 엔진을 직접 고른다
    read = lambda img: reading_lines(eng.read(img))  # noqa: E731
    texts = [s.text for s in extract.extract(SCAN.read_bytes(), SCAN.name, ocr=read).result.segments]
    joined = " ".join(texts)
    for want in ("대관", "2026", "17:00", "좌석 배치도", "시설관리과-2215"):
        assert want in joined, (want, texts)
    poster = " ".join(s.text for s in extract.extract(POSTER.read_bytes(), POSTER.name, ocr=read).result.segments)
    assert "가온배움" in poster and "본관 대강당" in poster
