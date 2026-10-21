"""OpenAI 호환(Chat Completions) 어댑터와 Ollama 네이티브 어댑터.

- openai_compat: OpenAI, vLLM, LM Studio, 공통기반(OpenAI 호환) 등 /v1/chat/completions 를 제공하는 모든 엔드포인트
- ollama: Ollama /api/chat (컨텍스트 길이 num_ctx 와 JSON 스키마 출력을 지정할 수 있다)
"""
from __future__ import annotations

import time

import httpx

from .base import LLMError, LLMProvider, LLMResponse, parse_json_loose


def _raise_for(resp: httpx.Response, who: str) -> None:
    if resp.status_code == 401:
        raise LLMError(f"{who} 인증 실패(API 키 확인).")
    if resp.status_code == 404:
        raise LLMError(f"{who}: 모델 또는 주소를 찾을 수 없습니다. ({resp.text[:200]})")
    if resp.status_code == 429:
        raise LLMError(f"{who}: 호출 한도 초과.")
    if resp.status_code >= 400:
        raise LLMError(f"{who} 오류({resp.status_code}): {resp.text[:300]}")


class OpenAICompatProvider(LLMProvider):
    provider_name = "openai_compat"

    def generate(self, system, user, json_schema=None, max_tokens=None) -> LLMResponse:
        url = self.profile.base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.profile.api_key:
            headers["Authorization"] = f"Bearer {self.profile.api_key}"
        elif self.profile.api_key_env:
            raise LLMError(f"{self.profile.api_key_env} 환경변수(API 키)가 설정되지 않았습니다.")
        body: dict = {
            "model": self.profile.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        # 최신 OpenAI 추론 모델은 max_completion_tokens 를, 그 밖의 호환 서버는 max_tokens 를 받는다.
        token_param = "max_completion_tokens" if "api.openai.com" in url else "max_tokens"
        body[token_param] = max_tokens or self.profile.max_tokens
        if json_schema is not None:
            if self.profile.json_mode == "json_schema":
                body["response_format"] = {"type": "json_schema", "json_schema": {"name": "output", "schema": json_schema, "strict": True}}
            elif self.profile.json_mode == "json_object":
                body["response_format"] = {"type": "json_object"}
        started = time.time()
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise LLMError(f"{url} 에 연결할 수 없습니다: {e}") from e
        _raise_for(resp, "LLM 서버")
        payload = resp.json()
        try:
            choice = payload["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError) as e:
            raise LLMError(f"응답 형식을 알 수 없습니다: {str(payload)[:200]}") from e
        data = parse_json_loose(text) if json_schema is not None else None
        usage = payload.get("usage") or {}
        return LLMResponse(
            text=text, data=data, model=payload.get("model", self.profile.model), provider=self.provider_name,
            input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
            stop_reason=choice.get("finish_reason"), elapsed_ms=int((time.time() - started) * 1000),
        )


class OllamaProvider(LLMProvider):
    provider_name = "ollama"

    def generate(self, system, user, json_schema=None, max_tokens=None) -> LLMResponse:
        base = self.profile.base_url.rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        body: dict = {
            "model": self.profile.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "think": False,
            "options": {"temperature": 0.2, "num_predict": max_tokens or min(self.profile.max_tokens, 4096)},
        }
        if self.profile.num_ctx:
            body["options"]["num_ctx"] = self.profile.num_ctx
        if json_schema is not None:
            body["format"] = json_schema if self.profile.json_mode == "json_schema" else "json"
        started = time.time()
        try:
            resp = httpx.post(f"{base}/api/chat", json=body, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama({base})에 연결할 수 없습니다. Ollama 실행 여부를 확인하세요: {e}") from e
        if resp.status_code == 400 and "think" in resp.text:
            # 추론 모드를 지원하지 않는 모델
            body.pop("think", None)
            resp = httpx.post(f"{base}/api/chat", json=body, timeout=self.timeout)
        _raise_for(resp, "Ollama")
        payload = resp.json()
        text = (payload.get("message") or {}).get("content", "")
        data = parse_json_loose(text) if json_schema is not None else None
        return LLMResponse(
            text=text, data=data, model=payload.get("model", self.profile.model), provider=self.provider_name,
            input_tokens=payload.get("prompt_eval_count"), output_tokens=payload.get("eval_count"),
            stop_reason=payload.get("done_reason"), elapsed_ms=int((time.time() - started) * 1000),
        )
