"""[1단계] 임베딩(벡터화).

provider
  onnx          이 PC의 CPU 로 계산한다(GPU 불필요). 모델 파일은 처음 쓸 때 data/models/<프로필>/ 에 내려받는다.
  openai_compat OpenAI 호환 /embeddings API (Ollama bge-m3, OpenAI, Upstage 등)
  none          벡터화하지 않는다(키워드 검색만)

쓸 모델은 config.yaml 의 embedding.active(.env 의 EMBED_ACTIVE)가 기본이고, 관리자 화면에서 고르면
그 선택(DB app_settings)이 우선한다. 모델마다 이 PC 에서 잰 메모리·속도를 남겨 화면의 추천에 쓴다.
"""
from __future__ import annotations

import gc
import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Callable

import httpx

from . import state
from .settings import EmbeddingProfile, get_settings

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]
ACTIVE_KEY = "embedding.active"      # app_settings: 화면에서 고른 프로필
MEASURE_PREFIX = "embedding.measure:"  # app_settings: 프로필별 이 PC 실측(메모리·속도)


class EmbeddingError(Exception):
    pass


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def process_rss_mb() -> float:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 2**20
    except Exception:  # noqa: BLE001 — 잴 수 없는 환경
        return 0.0


class Embedder:
    def __init__(self, key: str, profile: EmbeddingProfile, batch_size: int = 16):
        self.key = key
        self.profile = profile
        self.batch_size = profile.batch_size or batch_size
        self.measure: dict = {}
        self._timing = [0, 0.0]  # 최근 계산한 글 수, 걸린 초(속도 실측)

    @property
    def enabled(self) -> bool:
        return True

    @property
    def model_id(self) -> str:
        """DB 에 함께 저장하는 모델 식별자. 같은 모델로 만든 벡터끼리만 비교한다."""
        base = f"{self.profile.provider}:{self.profile.repo or self.profile.model}"
        return f"{base}@{self.profile.variant}" if self.profile.variant else base

    @property
    def loaded(self) -> bool:
        return False

    def status(self) -> dict:
        return {"state": "ready", "message": "사용 가능"}

    def ensure_ready(self, progress: Progress | None = None) -> None:
        """모델이 준비될 때까지 기다린다(onnx 는 필요하면 내려받는다)."""

    def unload(self) -> None:
        """불러 둔 모델을 메모리에서 내린다(다른 모델로 바꿀 때)."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        t0 = time.perf_counter()
        out = self._embed([self.profile.passage_prefix + t for t in texts])
        self._record_speed(len(texts), time.perf_counter() - t0)
        return out

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self.profile.query_prefix + text], query=True)[0]

    def _embed(self, texts: list[str], query: bool = False) -> list[list[float]]:
        raise NotImplementedError

    def _record_speed(self, n: int, seconds: float) -> None:
        """여러 번 나눠 계산한 시간을 모아 '초당 몇 청크'를 남긴다(64개 이상 모이면 저장)."""
        self._timing[0] += n
        self._timing[1] += seconds
        if self._timing[0] >= 64 and self._timing[1] > 0:
            self.measure["rate"] = round(self._timing[0] / self._timing[1], 1)
            self.measure["measured_at"] = time.strftime("%Y-%m-%d %H:%M")
            self._timing = [0, 0.0]
            state.safe_set(MEASURE_PREFIX + self.key, self.measure)


class NoneEmbedder(Embedder):
    @property
    def enabled(self) -> bool:
        return False

    @property
    def model_id(self) -> str:
        return ""

    def status(self) -> dict:
        return {"state": "off", "message": "임베딩 미사용(키워드 검색만)"}

    def _embed(self, texts, query=False):
        raise EmbeddingError("임베딩 미사용 설정입니다.")


class OpenAICompatEmbedder(Embedder):
    def status(self) -> dict:
        if self.profile.external and get_settings().app.offline:
            return {"state": "error", "message": "오프라인 모드에서는 외부 API 를 쓰지 않습니다."}
        if self.profile.api_key_env and not self.profile.api_key:
            return {"state": "error", "message": f".env 에 {self.profile.api_key_env} 가 없습니다."}
        return {"state": "ready", "message": "사용 가능(서버 연결은 계산할 때 확인)"}

    def _embed(self, texts, query=False):
        st = self.status()
        if st["state"] == "error":
            raise EmbeddingError(st["message"])
        url = self.profile.base_url.rstrip("/") + "/embeddings"
        model = (self.profile.query_model if query else "") or self.profile.model
        headers = {"Authorization": f"Bearer {self.profile.api_key}"} if self.profile.api_key else {}
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i:i + self.batch_size]
            try:
                resp = httpx.post(url, json={"model": model, "input": batch}, headers=headers, timeout=120)
            except httpx.HTTPError as e:
                raise EmbeddingError(f"임베딩 서버({url})에 연결할 수 없습니다: {e}") from e
            if resp.status_code >= 400:
                raise EmbeddingError(f"임베딩 서버 오류({resp.status_code}): {resp.text[:200]}")
            data = sorted(resp.json()["data"], key=lambda d: d.get("index", 0))
            out.extend(_normalize(d["embedding"]) for d in data)
        return out


class OnnxEmbedder(Embedder):
    """ONNX Runtime + tokenizers 로 CPU 에서 문장 임베딩을 계산한다(PyTorch 불필요)."""

    def __init__(self, key: str, profile: EmbeddingProfile, batch_size: int = 16):
        super().__init__(key, profile, batch_size)
        self.dir = get_settings().data_path / "models" / key
        self._lock = threading.Lock()
        self._session = None
        self._tokenizer = None
        self._input_names: set[str] = set()
        self._output_name: str | None = None
        self._download = {"state": "", "progress": 0.0, "message": ""}

    # ── 모델 파일 ──
    @property
    def files(self) -> dict[str, Path]:
        """저장소 안 경로 → 이 PC 경로. 외부 가중치(.onnx_data)는 모델 파일과 같은 폴더에 같은 이름으로 둔다."""
        names = [self.profile.tokenizer_file, self.profile.file, *self.profile.extra_files]
        return {name: self.dir / Path(name).name for name in names}

    @property
    def model_path(self) -> Path:
        return self.files[self.profile.file]

    def is_downloaded(self) -> bool:
        return all(p.exists() and p.stat().st_size > 0 for p in self.files.values())

    def downloaded_mb(self) -> float:
        return sum(p.stat().st_size for p in self.files.values() if p.exists()) / 2**20

    @property
    def loaded(self) -> bool:
        return self._session is not None

    def status(self) -> dict:
        if self._session is not None:
            return {"state": "ready", "message": "사용 가능(불러옴)"}
        if self._download["state"] == "downloading":
            return {"state": "downloading", "progress": self._download["progress"], "message": self._download["message"]}
        if self._download["state"] == "error":
            return {"state": "error", "message": self._download["message"]}
        if self.is_downloaded():
            return {"state": "ready", "message": "모델 파일 있음(첫 사용 때 불러옴)"}
        if get_settings().app.offline:
            return {"state": "error", "message": f"오프라인 모드: 모델 파일을 {self.dir} 에 넣어야 합니다."}
        return {"state": "missing", "message": "모델 파일 없음(처음 쓸 때 자동으로 내려받음)"}

    def download(self, progress: Progress | None = None) -> None:
        """Hugging Face 에서 모델 파일을 내려받는다. HF_ENDPOINT 로 미러 주소를 바꿀 수 있다."""
        if get_settings().app.offline:
            raise EmbeddingError(f"오프라인 모드라 모델을 내려받지 않습니다. 모델 파일을 {self.dir} 에 넣으세요.")
        endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
        self.dir.mkdir(parents=True, exist_ok=True)
        todo = [(name, path) for name, path in self.files.items() if not (path.exists() and path.stat().st_size > 0)]
        self._download.update(state="downloading", progress=0.0, message="임베딩 모델 내려받는 중")
        try:
            for i, (name, path) in enumerate(todo):
                url = f"{endpoint}/{self.profile.repo}/resolve/{self.profile.revision or 'main'}/{name}"
                tmp = path.with_suffix(path.suffix + ".part")
                with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(30, read=120)) as resp:
                    if resp.status_code >= 400:
                        raise EmbeddingError(f"모델 파일을 내려받지 못했습니다({resp.status_code}): {url}")
                    total = int(resp.headers.get("content-length") or 0)
                    done = 0
                    with tmp.open("wb") as f:
                        for block in resp.iter_bytes(1 << 20):
                            f.write(block)
                            done += len(block)
                            frac = (i + (done / total if total else 0)) / len(todo)
                            msg = f"임베딩 모델 내려받는 중: {Path(name).name} {done / 1e6:.0f}/{total / 1e6:.0f}MB"
                            self._download.update(progress=round(frac, 3), message=msg)
                            if progress:
                                progress(frac, msg)
                tmp.replace(path)
            self._download.update(state="", progress=1.0, message="")
        except (httpx.HTTPError, OSError, EmbeddingError) as e:
            self._download.update(state="error", message=f"모델 내려받기 실패: {e}")
            raise EmbeddingError(self._download["message"]) from e

    def ensure_ready(self, progress: Progress | None = None) -> None:
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            if not self.is_downloaded():
                self.download(progress)
            import onnxruntime as ort
            from tokenizers import Tokenizer

            gc.collect()
            rss0, t0 = process_rss_mb(), time.perf_counter()
            tok = Tokenizer.from_file(str(self.files[self.profile.tokenizer_file]))
            tok.enable_truncation(max_length=self.profile.max_tokens)
            pad = "<pad>" if tok.token_to_id("<pad>") is not None else "[PAD]"
            tok.enable_padding(pad_id=tok.token_to_id(pad) or 0, pad_token=pad)
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            # 계산이 끝난 뒤에도 큰 메모리 덩어리를 쥐고 있지 않도록 한다(8GB PC 배려, 속도 차이는 작다).
            opts.enable_cpu_mem_arena = False
            session = ort.InferenceSession(str(self.model_path), opts, providers=["CPUExecutionProvider"])
            self._input_names = {i.name for i in session.get_inputs()}
            outputs = [o.name for o in session.get_outputs()]
            if self.profile.output and self.profile.output not in outputs:
                raise EmbeddingError(f"모델에 '{self.profile.output}' 출력이 없습니다(있는 출력: {', '.join(outputs)}).")
            self._output_name = self.profile.output or outputs[0]
            self._tokenizer, self._session = tok, session
            self.measure.update(load_mb=round(max(process_rss_mb() - rss0, 0)), load_s=round(time.perf_counter() - t0, 1))
            state.safe_set(MEASURE_PREFIX + self.key, self.measure)
            log.info("임베딩 모델 불러옴: %s (+%sMB, %.1f초)", self.key, self.measure["load_mb"], self.measure["load_s"])

    def unload(self) -> None:
        with self._lock:
            self._session = self._tokenizer = None
        gc.collect()

    def _embed(self, texts, query=False):
        import numpy as np

        self.ensure_ready()
        session, tokenizer = self._session, self._tokenizer  # 다른 스레드가 모델을 내려도 이번 계산은 끝낸다
        # 길이가 비슷한 문장끼리 묶으면 패딩이 줄어 빨라진다.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        result: list[list[float] | None] = [None] * len(texts)
        for start in range(0, len(order), self.batch_size):
            idx = order[start:start + self.batch_size]
            enc = tokenizer.encode_batch([texts[i] for i in idx])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._input_names:
                feeds["token_type_ids"] = np.zeros_like(ids)
            out = session.run([self._output_name], feeds)[0]
            if out.ndim == 2:  # 이미 문장 벡터(sentence_embedding)
                vecs = out
            elif self.profile.pooling == "cls":
                vecs = out[:, 0]

            else:
                m = mask[..., None].astype(np.float32)
                vecs = (out * m).sum(1) / np.clip(m.sum(1), 1e-9, None)
            vecs = vecs / np.clip(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-12, None)
            for i, v in zip(idx, vecs):
                result[i] = v.astype(float).tolist()
        return result  # type: ignore[return-value]


_PROVIDERS = {"none": NoneEmbedder, "onnx": OnnxEmbedder, "openai_compat": OpenAICompatEmbedder}
_cache: dict[str, Embedder] = {}
_cache_lock = threading.Lock()
_override: dict[str, str | None] = {"key": None}


def active_key() -> str:
    """지금 쓰는 프로필: 관리자 화면에서 고른 값이 있으면 그것, 없으면 config.yaml(EMBED_ACTIVE)."""
    profiles = get_settings().embedding.profiles
    chosen = _override["key"]
    return chosen if chosen in profiles else get_settings().embedding.active


def load_override() -> None:
    """앱 시작 때 DB 에 저장된 화면 선택을 읽는다."""
    try:
        _override["key"] = state.get_value(ACTIVE_KEY)
    except Exception as e:  # noqa: BLE001 — DB 를 아직 쓸 수 없으면 설정 파일 값을 쓴다
        log.warning("임베딩 모델 선택을 읽지 못했습니다: %s", e)


def set_active(key: str | None) -> Embedder:
    """화면에서 모델을 바꾼다(None 이면 설정 파일 기본값으로). 다른 로컬 모델은 메모리에서 내린다."""
    if key is not None and key not in get_settings().embedding.profiles:
        raise EmbeddingError(f"config.yaml 에 없는 임베딩 프로필입니다: {key}")
    state.set_value(ACTIVE_KEY, key)
    _override["key"] = key
    new_key = active_key()
    with _cache_lock:
        for k in [k for k in _cache if k != new_key]:
            _cache.pop(k).unload()
    return get_embedder(new_key)


def get_embedder(key: str | None = None) -> Embedder:
    """활성 프로필(또는 지정한 프로필)로 임베더를 만든다. 모델은 프로세스 안에서 한 번만 불러온다."""
    settings = get_settings()
    key = key or active_key()
    with _cache_lock:
        if key not in _cache:
            profile = settings.embedding.profiles.get(key)
            if profile is None:
                raise EmbeddingError(f"config.yaml 에 없는 임베딩 프로필입니다: {key}")
            cls = _PROVIDERS.get(profile.provider)
            if cls is None:
                raise EmbeddingError(f"알 수 없는 임베딩 provider: {profile.provider}")
            _cache[key] = cls(key, profile, settings.embedding.batch_size)
            try:
                _cache[key].measure = dict(state.get_value(MEASURE_PREFIX + key) or {})
            except Exception:  # noqa: BLE001 — DB 없이 쓰는 경우
                pass
        return _cache[key]


def prepare_in_background(on_ready: Callable[[], None] | None = None) -> None:
    """앱 시작 때 활성 모델을 미리 내려받아 불러 둔다(실패해도 키워드 검색은 동작)."""
    def run():
        try:
            emb = get_embedder()
            emb.ensure_ready()
            if on_ready and emb.enabled:
                on_ready()
        except Exception as e:  # 네트워크가 막힌 환경 등
            log.warning("임베딩 모델 준비 실패(키워드 검색만 사용): %s", e)
    threading.Thread(target=run, name="embed-prepare", daemon=True).start()
