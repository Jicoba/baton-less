"""임베딩 어댑터: openai_compat(Ollama bge-m3·OpenAI 등) | local(sentence-transformers) | none."""
from __future__ import annotations

import math

import httpx

from ..config import EmbeddingProfile


class EmbeddingError(Exception):
    pass


def _normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


class Embedder:
    def __init__(self, key: str, profile: EmbeddingProfile, batch_size: int = 32):
        self.key = key
        self.profile = profile
        self.batch_size = batch_size

    @property
    def enabled(self) -> bool:
        return self.profile.provider != "none"

    @property
    def model_id(self) -> str:
        """DB 에 저장하는 임베딩 모델 식별자(같은 모델끼리만 비교한다)."""
        return f"{self.profile.provider}:{self.profile.model}" if self.enabled else ""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([self.profile.passage_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self.profile.query_prefix + text])[0]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


class NoneEmbedder(Embedder):
    def _embed(self, texts):
        raise EmbeddingError("임베딩 미사용 모드입니다.")


class OpenAICompatEmbedder(Embedder):
    def _embed(self, texts):
        url = self.profile.base_url.rstrip("/") + "/embeddings"
        headers = {}
        if self.profile.api_key:
            headers["Authorization"] = f"Bearer {self.profile.api_key}"
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i:i + self.batch_size]
            try:
                resp = httpx.post(url, json={"model": self.profile.model, "input": batch}, headers=headers, timeout=120)
            except httpx.HTTPError as e:
                raise EmbeddingError(f"임베딩 서버({url})에 연결할 수 없습니다: {e}") from e
            if resp.status_code >= 400:
                raise EmbeddingError(f"임베딩 오류({resp.status_code}): {resp.text[:200]}")
            data = sorted(resp.json()["data"], key=lambda d: d.get("index", 0))
            out.extend(_normalize(d["embedding"]) for d in data)
        return out


class LocalEmbedder(Embedder):
    _model = None

    def _embed(self, texts):
        if LocalEmbedder._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as e:
                raise EmbeddingError("sentence-transformers 가 설치되지 않았습니다(requirements-local-embed.txt).") from e
            LocalEmbedder._model = SentenceTransformer(self.profile.model, device="cpu")
        vecs = LocalEmbedder._model.encode(texts, batch_size=self.batch_size, normalize_embeddings=True)
        return [list(map(float, v)) for v in vecs]


def build_embedder(key: str, profile: EmbeddingProfile, batch_size: int = 32) -> Embedder:
    cls = {"none": NoneEmbedder, "openai_compat": OpenAICompatEmbedder, "local": LocalEmbedder}.get(profile.provider)
    if cls is None:
        raise EmbeddingError(f"알 수 없는 임베딩 provider: {profile.provider}")
    return cls(key, profile, batch_size)
