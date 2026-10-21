"""[1단계] 임베딩(벡터화).

provider
  onnx          이 PC의 CPU 로 계산한다(GPU 불필요). 모델 파일은 처음 쓸 때 data/models/<프로필>/ 에 내려받는다.
  openai_compat OpenAI 호환 /embeddings API (Ollama bge-m3, OpenAI 등)
  none          벡터화하지 않는다(키워드 검색만)
"""
from __future__ import annotations

import logging
import math
import os
import threading
from pathlib import Path
from typing import Callable

import httpx

from .settings import EmbeddingProfile, get_settings

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]


class EmbeddingError(Exception):
    pass


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


class Embedder:
    def __init__(self, key: str, profile: EmbeddingProfile, batch_size: int = 16):
        self.key = key
        self.profile = profile
        self.batch_size = batch_size

    @property
    def enabled(self) -> bool:
        return True

    @property
    def model_id(self) -> str:
        """DB 에 함께 저장하는 모델 식별자. 같은 모델로 만든 벡터끼리만 비교한다."""
        return f"{self.profile.provider}:{self.profile.repo or self.profile.model}"

    def status(self) -> dict:
        return {"state": "ready", "message": "사용 가능"}

    def ensure_ready(self, progress: Progress | None = None) -> None:
        """모델이 준비될 때까지 기다린다(onnx 는 필요하면 내려받는다)."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([self.profile.passage_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self.profile.query_prefix + text])[0]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


class NoneEmbedder(Embedder):
    @property
    def enabled(self) -> bool:
        return False

    @property
    def model_id(self) -> str:
        return ""

    def status(self) -> dict:
        return {"state": "off", "message": "임베딩 미사용(키워드 검색만)"}

    def _embed(self, texts):
        raise EmbeddingError("임베딩 미사용 설정입니다.")


class OpenAICompatEmbedder(Embedder):
    def _embed(self, texts):
        url = self.profile.base_url.rstrip("/") + "/embeddings"
        headers = {"Authorization": f"Bearer {self.profile.api_key}"} if self.profile.api_key else {}
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i:i + self.batch_size]
            try:
                resp = httpx.post(url, json={"model": self.profile.model, "input": batch}, headers=headers, timeout=120)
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
        self._download = {"state": "", "progress": 0.0, "message": ""}

    # ── 모델 파일 ──
    @property
    def files(self) -> dict[str, Path]:
        return {"tokenizer.json": self.dir / "tokenizer.json", self.profile.file: self.dir / Path(self.profile.file).name}

    def is_downloaded(self) -> bool:
        return all(p.exists() and p.stat().st_size > 0 for p in self.files.values())

    def status(self) -> dict:
        if self._session is not None:
            return {"state": "ready", "message": "사용 가능"}
        if self._download["state"] == "downloading":
            return {"state": "downloading", "progress": self._download["progress"], "message": self._download["message"]}
        if self._download["state"] == "error":
            return {"state": "error", "message": self._download["message"]}
        if self.is_downloaded():
            return {"state": "ready", "message": "모델 파일 있음(첫 사용 때 불러옴)"}
        return {"state": "missing", "message": "모델 파일 없음(처음 쓸 때 자동으로 내려받음)"}

    def download(self, progress: Progress | None = None) -> None:
        """Hugging Face 에서 모델 파일을 내려받는다. HF_ENDPOINT 로 미러 주소를 바꿀 수 있다."""
        endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
        self.dir.mkdir(parents=True, exist_ok=True)
        todo = [(name, path) for name, path in self.files.items() if not (path.exists() and path.stat().st_size > 0)]
        self._download.update(state="downloading", progress=0.0, message="임베딩 모델 내려받는 중")
        try:
            for i, (name, path) in enumerate(todo):
                url = f"{endpoint}/{self.profile.repo}/resolve/main/{name}"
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
                            msg = f"임베딩 모델 내려받는 중: {name} {done / 1e6:.0f}/{total / 1e6:.0f}MB"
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

            tok = Tokenizer.from_file(str(self.files["tokenizer.json"]))
            tok.enable_truncation(max_length=self.profile.max_tokens)
            pad = "<pad>" if tok.token_to_id("<pad>") is not None else "[PAD]"
            tok.enable_padding(pad_id=tok.token_to_id(pad) or 0, pad_token=pad)
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            session = ort.InferenceSession(str(self.files[self.profile.file]), opts, providers=["CPUExecutionProvider"])
            self._input_names = {i.name for i in session.get_inputs()}
            self._tokenizer, self._session = tok, session
            log.info("임베딩 모델 불러옴: %s", self.key)

    def _embed(self, texts):
        import numpy as np

        self.ensure_ready()
        # 길이가 비슷한 문장끼리 묶으면 패딩이 줄어 빨라진다.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        result: list[list[float] | None] = [None] * len(texts)
        for start in range(0, len(order), self.batch_size):
            idx = order[start:start + self.batch_size]
            enc = self._tokenizer.encode_batch([texts[i] for i in idx])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._input_names:
                feeds["token_type_ids"] = np.zeros_like(ids)
            hidden = self._session.run(None, feeds)[0]
            if self.profile.pooling == "cls":
                vecs = hidden[:, 0]
            else:
                m = mask[..., None].astype(np.float32)
                vecs = (hidden * m).sum(1) / np.clip(m.sum(1), 1e-9, None)
            vecs = vecs / np.clip(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-12, None)
            for i, v in zip(idx, vecs):
                result[i] = v.astype(float).tolist()
        return result  # type: ignore[return-value]


_PROVIDERS = {"none": NoneEmbedder, "onnx": OnnxEmbedder, "openai_compat": OpenAICompatEmbedder}
_cache: dict[str, Embedder] = {}
_cache_lock = threading.Lock()


def get_embedder(key: str | None = None) -> Embedder:
    """설정의 활성 프로필(또는 지정한 프로필)로 임베더를 만든다. 모델은 프로세스 안에서 한 번만 불러온다."""
    settings = get_settings()
    key = key or settings.embedding.active
    with _cache_lock:
        if key not in _cache:
            profile = settings.embedding.profiles.get(key)
            if profile is None:
                raise EmbeddingError(f"config.yaml 에 없는 임베딩 프로필입니다: {key}")
            cls = _PROVIDERS.get(profile.provider)
            if cls is None:
                raise EmbeddingError(f"알 수 없는 임베딩 provider: {profile.provider}")
            _cache[key] = cls(key, profile, settings.embedding.batch_size)
        return _cache[key]


def prepare_in_background() -> None:
    """앱 시작 때 활성 모델을 미리 내려받아 불러 둔다(실패해도 키워드 검색은 동작)."""
    def run():
        try:
            get_embedder().ensure_ready()
        except Exception as e:  # 네트워크가 막힌 환경 등
            log.warning("임베딩 모델 준비 실패(키워드 검색만 사용): %s", e)
    threading.Thread(target=run, name="embed-prepare", daemon=True).start()
