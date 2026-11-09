"""검색 순위 다시 매기기(재정렬, cross-encoder).

하이브리드 검색(의미 + 키워드, RRF)은 질문과 청크를 따로 계산해 순위를 합친다. 재정렬 모델은 질문과 후보 청크를
한 번에 함께 읽고 관련도를 매기므로, 표현이 달라도 답이 든 청크를 위로 올린다. 넓게 찾은 후보(config.yaml
search.rerank.candidates, 기본 20개)만 다시 매기므로 GPU 없이 CPU 로도 1초 안팎이다(측정 PC int8 기준 0.9초).

  · 모델: KURE-Reranker-nano(한국어·영어, 1.5억 매개변수, Apache-2.0)의 ONNX 변환본 — 커밋 고정(app/hf.py)
  · 받은 뒤 이 PC 에서 한 번 int8 로 줄인다(570MB → 150MB, 계산 2배 빠르고 메모리 절반, 데모 순위는 같음)
  · 모델이 없으면(받는 중 · 오프라인 · 메모리가 작은 PC · use: off) 원래 순위를 그대로 쓴다 — 검색은 늘 된다.
    처음 쓸 때 모델이 없으면 뒤에서 받기 시작한다(run.bat 으로 켜면 모델 준비가 미리 받는다, app/prepare.py).
"""
from __future__ import annotations

import gc
import logging
import threading
import time
from pathlib import Path
from typing import Callable, Sequence, TypeVar

from . import hf
from .settings import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T")
Progress = Callable[[float, str], None]

INT8 = "model_int8.onnx"
FP32 = "model.onnx"
TOKENIZER = "tokenizer.json"


class Reranker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._dl_lock = threading.Lock()
        self._session = None
        self._tok = None
        self._inputs: set[str] = set()
        self._pad = 0
        self._fetching = False
        self.note = ""          # 쓰지 못하는 까닭(화면·기록용)
        self.measure: dict = {}

    # ── 설정 · 파일 ──
    @property
    def cfg(self):
        return get_settings().search.rerank

    @property
    def dir(self) -> Path:
        return get_settings().models_path / "rerank"

    def model_file(self) -> Path | None:
        """쓸 모델 파일: int8 이 있으면 그것, 없으면 받은 원본(fp32)."""
        for name in (INT8, FP32):
            p = self.dir / name
            if p.exists() and p.stat().st_size > 0:
                return p
        return None

    def is_downloaded(self) -> bool:
        tok = self.dir / TOKENIZER
        return self.model_file() is not None and tok.exists() and tok.stat().st_size > 0

    def allowed(self) -> bool:
        """설정과 PC 메모리로 쓸 수 있는가(모델 파일 유무와 별개)."""
        if self.cfg.use == "off" or not self.cfg.repo:
            self.note = "끔(config.yaml search.rerank.use)"
            return False
        from .embed_catalog import memory

        if memory()["pc_class"] < self.cfg.min_ram_gb:
            self.note = f"PC 메모리가 {self.cfg.min_ram_gb}GB 보다 작아 쓰지 않음"
            return False
        return True

    def status(self) -> dict:
        if not self.allowed():
            return {"state": "off", "message": self.note}
        if self._session is not None:
            return {"state": "ready", "message": "사용 중"}
        if self._fetching:
            return {"state": "downloading", "message": "모델 받는 중"}
        if self.is_downloaded():
            return {"state": "ready", "message": "모델 있음(처음 쓸 때 불러옴)"}
        return {"state": "missing", "message": self.note or "모델 없음(처음 쓸 때 뒤에서 받음)"}

    # ── 받기 · 줄이기 ──
    def download(self, progress: Progress | None = None) -> None:
        """원본을 받고 int8 로 줄인 뒤 원본은 지운다(줄이지 못하면 원본을 그대로 쓴다).
        모델 준비(app/prepare.py)와 처음 쓸 때 받기가 겹쳐도 한 번만 한다."""
        c = self.cfg
        with self._dl_lock:
            self._fetching = True
            try:
                if not (self.dir / INT8).exists() or not (self.dir / TOKENIZER).exists():
                    hf.download(c.repo, c.revision, {c.tokenizer_file: self.dir / TOKENIZER, c.file: self.dir / FP32},
                                progress, "검색 순위 모델")
                if c.quantize and not (self.dir / INT8).exists():
                    if progress:
                        progress(1.0, "검색 순위 모델을 줄이는 중(int8)")
                    self._quantize()
                self.note = ""
            finally:
                self._fetching = False

    def _quantize(self) -> None:
        src, dst = self.dir / FP32, self.dir / INT8
        part = dst.with_suffix(".part")
        try:
            from onnxruntime.quantization import QuantType, quantize_dynamic

            t0 = time.perf_counter()
            quantize_dynamic(str(src), str(part), weight_type=QuantType.QInt8)
            part.replace(dst)
            src.unlink(missing_ok=True)
            log.info("검색 순위 모델을 int8 로 줄임(%.0f초)", time.perf_counter() - t0)
        except Exception as e:  # noqa: BLE001 — 줄이지 못해도 원본으로 돈다
            part.unlink(missing_ok=True)
            log.warning("검색 순위 모델을 줄이지 못해 원본을 씀: %s", e)

    def _fetch_in_background(self) -> None:
        if self._fetching or get_settings().app.offline:
            if get_settings().app.offline:
                self.note = f"오프라인 모드: 모델 파일을 {self.dir} 에 넣어야 씀"
            return
        self._fetching = True  # 스레드가 잡기 전에 다시 불려도 하나만 띄운다

        def run():
            try:
                self.download()
            except Exception as e:  # noqa: BLE001
                self.note = f"모델을 받지 못함: {str(e)[:120]}"
                log.warning("검색 순위 모델을 받지 못함: %s", e)

        threading.Thread(target=run, name="rerank-download", daemon=True).start()

    # ── 계산 ──
    def ready(self) -> bool:
        """지금 바로 쓸 수 있는가. 모델이 없으면 뒤에서 받기 시작하고 False."""
        if not self.allowed():
            return False
        if self._session is not None:
            return True
        if not self.is_downloaded() or self._fetching:
            self._fetch_in_background()
            return False
        try:
            self._load()
        except Exception as e:  # noqa: BLE001 — 파일이 깨졌으면 원래 순위로
            self.note = f"모델을 불러오지 못함: {str(e)[:120]}"
            log.warning("검색 순위 모델을 불러오지 못함: %s", e)
            return False
        return True

    def _load(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            import onnxruntime as ort
            from tokenizers import Tokenizer

            from .embed import process_rss_mb

            rss0, t0 = process_rss_mb(), time.perf_counter()
            tok = Tokenizer.from_file(str(self.dir / TOKENIZER))
            tok.no_padding()
            tok.enable_truncation(max_length=self.cfg.max_tokens, strategy="only_second")
            self._pad = next((tok.token_to_id(t) for t in ("<pad>", "[PAD]") if tok.token_to_id(t) is not None), 0)
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            opts.enable_cpu_mem_arena = False  # 계산이 끝난 뒤 큰 메모리 덩어리를 쥐고 있지 않게(8GB PC)
            session = ort.InferenceSession(str(self.model_file()), opts, providers=["CPUExecutionProvider"])
            self._inputs = {i.name for i in session.get_inputs()}
            self._tok, self._session = tok, session
            self.measure.update(load_mb=round(max(process_rss_mb() - rss0, 0)), load_s=round(time.perf_counter() - t0, 1),
                                file=self.model_file().name)
            log.info("검색 순위 모델 불러옴: %s (+%sMB, %.1f초)", self.measure["file"], self.measure["load_mb"], self.measure["load_s"])

    def unload(self) -> None:
        with self._lock:
            self._session = self._tok = None
        gc.collect()

    def scores(self, query: str, passages: Sequence[str], batch: int = 8) -> list[float]:
        import numpy as np

        session, tok = self._session, self._tok
        encs = [tok.encode(query, p) for p in passages]
        order = sorted(range(len(encs)), key=lambda i: len(encs[i].ids))  # 길이가 비슷한 것끼리 묶어 패딩을 줄인다
        out = [0.0] * len(encs)
        for b in range(0, len(order), batch):
            idx = order[b:b + batch]
            width = max(len(encs[i].ids) for i in idx)
            ids = np.full((len(idx), width), self._pad, dtype=np.int64)
            mask = np.zeros((len(idx), width), dtype=np.int64)
            types = np.zeros((len(idx), width), dtype=np.int64)
            for r, i in enumerate(idx):
                e = encs[i]
                ids[r, :len(e.ids)] = e.ids
                mask[r, :len(e.ids)] = 1
                types[r, :len(e.ids)] = e.type_ids
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                feed["token_type_ids"] = types
            logits = session.run(None, feed)[0]
            for r, i in enumerate(idx):
                out[i] = float(logits[r, 0])
        return out


_reranker = Reranker()


def get_reranker() -> Reranker:
    return _reranker


def passage_of(hit) -> str:
    """재정렬 모델에 줄 글: 문서 제목 · 소제목 + 청크 본문(검색 색인과 같은 재료)."""
    head = " · ".join(x for x in (getattr(hit, "title", "") or getattr(hit, "filename", ""), getattr(hit, "heading", "")) if x)
    return f"{head}\n{hit.text}" if head else hit.text


def rerank(query: str, hits: list[T], text: Callable[[T], str] = passage_of) -> tuple[list[T], dict]:
    """hits 를 질문과의 관련도 순으로 다시 놓는다. 반환: (순서, 기록 {used, n, ms | why}).

    모델을 쓸 수 없으면 원래 순서를 그대로 돌려준다(검색 결과는 늘 나온다)."""
    rr = get_reranker()
    if len(hits) < 2 or not query.strip():
        return hits, {"used": False}
    if not rr.ready():
        return hits, {"used": False, "why": rr.note or "모델 준비 중"}
    t0 = time.perf_counter()
    try:
        sc = rr.scores(query, [text(h) for h in hits])
    except Exception as e:  # noqa: BLE001 — 계산이 실패해도 검색은 원래 순위로
        log.warning("검색 순위 다시 매기기 실패: %s", e)
        return hits, {"used": False, "why": "계산 실패"}
    order = sorted(range(len(hits)), key=lambda i: -sc[i])  # 같은 점수면 원래 순위(안정 정렬)
    return [hits[i] for i in order], {"used": True, "n": len(hits), "ms": round((time.perf_counter() - t0) * 1000)}
