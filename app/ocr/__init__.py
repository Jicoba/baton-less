"""스캔 PDF·사진의 글자 읽기(OCR) — PP-OCRv5(검출 + 한국어 인식)를 ONNX Runtime 으로 이 PC 에서 돌린다.

임베딩과 같은 실행기(onnxruntime)를 쓰고 OpenCV 없이 numpy·Pillow 로 앞뒤 처리를 한다(engine.py).
엔진(화면 [AI 설정 → 이 PC 진단] > config.yaml ingest.ocr · .env OCR_ENGINE):
  auto      fast 와 같고, 모델이 없으면 처음 필요할 때 받는다(약 18MB)
  fast      모바일 검출(5MB) + 한국어 인식(13MB) — GPU 없는 8GB PC 기본
  accurate  서버 검출(88MB) + 한국어 인식 — 작은 글씨·복잡한 배치에 강함. GPU·16GB 이상 권장(GPU 판 런타임이면 CUDA)
  off       쓰지 않음(그림 파일은 '제외', 스캔 쪽은 경고만)
모델은 PaddlePaddle 공식 ONNX 변환본(Apache-2.0)을 커밋 고정으로 받는다. 참고: kordoc(MIT)의 같은 구성.
"""
from __future__ import annotations

import logging
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image

from .. import hf, state
from ..settings import get_settings
from .engine import Line, OcrEngine, reading_lines

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]


@dataclass(frozen=True)
class ModelFiles:
    repo: str
    revision: str
    files: tuple[str, ...]
    mb: int


MODELS = {
    "det-mobile": ModelFiles("PaddlePaddle/PP-OCRv5_mobile_det_onnx", "e6f4fa85f00e168c862bc462aebca69eef9b3d3d",
                             ("inference.onnx",), 5),
    "det-server": ModelFiles("PaddlePaddle/PP-OCRv5_server_det_onnx", "dcf248c4dcc064c6d030db241255f9e8fbc6733a",
                             ("inference.onnx",), 88),
    "rec-korean": ModelFiles("PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx", "5c6f574b8e2230adf4287b33e736d71b9fabd28e",
                             ("inference.onnx", "inference.yml"), 13),
}
# 엔진 → (검출 모델, 인식 모델, 검출 때 긴 변 픽셀)
ENGINES = {"fast": ("det-mobile", "rec-korean", 960), "accurate": ("det-server", "rec-korean", 1280)}
CHOICES = {"auto": "자동(빠름 · 필요할 때 받기)", "fast": "빠름(CPU)", "accurate": "정확(GPU 권장)", "off": "쓰지 않음"}
STATE_KEY = "ocr_engine"

_engines: dict[str, OcrEngine] = {}
_load_lock = threading.Lock()


class OcrUnavailable(Exception):
    pass


def model_files(key: str) -> dict[str, Path]:
    folder = get_settings().models_path / "ocr" / key
    return {name: folder / name for name in MODELS[key].files}


def downloaded(key: str) -> bool:
    return not hf.missing(model_files(key))


def setting() -> str:
    """고른 엔진: 화면에서 고른 값 > config.yaml(.env OCR_ENGINE)."""
    try:
        value = state.get_value(STATE_KEY) or get_settings().ingest.ocr
    except Exception:  # noqa: BLE001 — DB 를 아직 만들지 않은 때(명령줄·시험)는 설정 파일 값
        value = get_settings().ingest.ocr
    return value if value in CHOICES else "auto"


def engine_name() -> str:
    """실제로 쓸 엔진(fast·accurate) 또는 off. auto 는 fast, 오프라인인데 모델이 없으면 off."""
    value = setting()
    if value == "off":
        return "off"
    name = "fast" if value == "auto" else value
    if get_settings().app.offline and not all(downloaded(k) for k in ENGINES[name][:2]):
        return "off"
    return name


def enabled() -> bool:
    return engine_name() != "off"


def _cuda_ok() -> bool:
    from ..llm.local import _cuda_available

    return _cuda_available()


def status() -> dict:
    name = engine_name()
    engines = {}
    for key, (det, rec, _) in ENGINES.items():
        need = [k for k in (det, rec) if not downloaded(k)]
        engines[key] = {"label": CHOICES[key], "ready": not need, "download_mb": sum(MODELS[k].mb for k in need),
                        "total_mb": MODELS[det].mb + MODELS[rec].mb}
    loaded = _engines.get(name)
    return {"setting": setting(), "engine": name, "choices": CHOICES, "engines": engines,
            "ready": name != "off" and engines[name]["ready"], "loaded": bool(loaded),
            "device": loaded.device if loaded else ("cuda" if name == "accurate" and _cuda_ok() else "cpu"),
            "offline": get_settings().app.offline}


def set_engine(value: str) -> None:
    if value not in CHOICES:
        raise ValueError(f"알 수 없는 OCR 엔진: {value}")
    state.set_value(STATE_KEY, value)


def download(name: str, progress: Progress | None = None) -> None:
    det, rec, _ = ENGINES[name]
    keys = [k for k in (det, rec) if not downloaded(k)]
    for i, key in enumerate(keys):
        m = MODELS[key]
        sub = (lambda f, msg, i=i: progress((i + f) / len(keys), msg)) if progress else None
        hf.download(m.repo, m.revision, model_files(key), sub, what="OCR 모델")


def remove(name: str) -> int:
    """받아 둔 엔진 모델을 지운다(다른 엔진이 같이 쓰는 인식 모델은 남김). 지운 MB."""
    det, rec, _ = ENGINES[name]
    other = {k for n, v in ENGINES.items() if n != name for k in v[:2]}
    freed = 0
    _engines.pop(name, None)
    for key in (det, rec):
        if key in other:
            continue
        folder = get_settings().models_path / "ocr" / key
        if folder.exists():
            freed += sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
            shutil.rmtree(folder)
    return freed // 2**20


def get_engine(name: str | None = None) -> OcrEngine:
    """엔진을 불러온다(모델이 없으면 받는다 — 오프라인이면 OcrUnavailable)."""
    name = name or engine_name()
    if name == "off":
        raise OcrUnavailable("OCR 이 꺼져 있습니다(AI 설정 → 이 PC 진단에서 켭니다).")
    with _load_lock:
        if name in _engines:
            return _engines[name]
        try:
            download(name)
        except hf.DownloadError as e:
            raise OcrUnavailable(str(e)) from e
        det, rec, side = ENGINES[name]
        t0 = time.time()
        rec_files = model_files(rec)
        eng = OcrEngine(model_files(det)["inference.onnx"], rec_files["inference.onnx"], rec_files["inference.yml"],
                        det_side=side, cuda=name == "accurate" and _cuda_ok())
        log.info("OCR 엔진 %s 준비(%s, %.1f초)", name, eng.device, time.time() - t0)
        _engines[name] = eng
        return eng


def read_lines(img: Image.Image) -> list[str]:
    """그림 한 장의 글을 읽는 순서대로 줄 목록으로."""
    return reading_lines(get_engine().read(img))


def reader() -> Callable[[Image.Image], list[str]] | None:
    """추출기에 넘길 읽기 함수. OCR 이 꺼져 있으면 None(그림은 '제외', 스캔 쪽은 경고)."""
    return read_lines if enabled() else None


__all__ = ["CHOICES", "ENGINES", "Line", "MODELS", "OcrUnavailable", "download", "downloaded",
           "enabled", "engine_name", "get_engine", "read_lines", "reader", "remove", "set_engine", "setting", "status"]
