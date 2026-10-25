"""ChatGPT(OpenAI API) · OpenAI 호환 서버 어댑터 — /chat/completions (httpx).

하나의 어댑터로 OpenAI 와, 같은 형식을 제공하는 로컬 서버(Ollama · vLLM · LM Studio · llama.cpp server)를 잇는다.
base_url 만 바꾸면 되고, 로컬 서버는 API 키가 없어도 된다(external: false 면 개인정보 가명처리도 하지 않는다).
"""
from __future__ import annotations

import time

import httpx

from ..settings import get_settings
from .base import LLM, LLMError, LLMResponse, check_shape, parse_json, schema_instruction


def _raise_for(resp: httpx.Response, who: str) -> None:
    if resp.status_code < 400:
        return
    try:
        detail = resp.json().get("error", {})
        detail = detail.get("message", "") if isinstance(detail, dict) else str(detail)
    except ValueError:
        detail = resp.text[:300]
    if resp.status_code == 401:
        raise LLMError(f"{who} 인증 실패(API 키 확인).")
    if resp.status_code == 404:
        raise LLMError(f"{who}: 모델 또는 주소를 찾을 수 없습니다. {detail}")
    if resp.status_code == 429:
        raise LLMError(f"{who}: 호출 한도를 넘었습니다. 잠시 후 다시 시도하세요. {detail}")
    raise LLMError(f"{who} 오류({resp.status_code}): {detail}")


class OpenAILLM(LLM):
    @property
    def is_openai(self) -> bool:
        return "api.openai.com" in self.profile.base_url

    def status(self) -> dict:
        if self.profile.external and get_settings().app.offline:
            return {"state": "error", "message": "오프라인 모드에서는 외부 API 를 쓰지 않습니다."}
        if self.profile.api_key_env and not self.profile.api_key:
            return {"state": "error", "message": f".env 에 {self.profile.api_key_env} 가 없습니다."}
        if self.profile.external:
            return {"state": "ready", "message": "API 키 있음(연결은 호출할 때 확인)"}
        return {"state": "ready", "message": f"로컬 서버 {self.profile.base_url} (연결은 호출할 때 확인)"}

    def generate(self, messages, system="", schema=None, max_tokens=None) -> LLMResponse:
        st = self.status()
        if st["state"] != "ready":
            raise LLMError(st["message"])
        who = "OpenAI API" if self.is_openai else f"LLM 서버({self.profile.base_url})"
        mode = self.profile.json_mode if schema is not None else "none"
        sys_text = system + (schema_instruction(schema) if schema is not None and mode != "json_schema" else "")
        body: dict = {
            "model": self.profile.model,
            "messages": ([{"role": "system", "content": sys_text}] if sys_text else [])
                        + [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        # OpenAI 추론 모델은 max_completion_tokens 를, 그 밖의 호환 서버는 max_tokens 를 받는다.
        body["max_completion_tokens" if self.is_openai else "max_tokens"] = max_tokens or self.profile.max_tokens
        if self.profile.reasoning_effort:
            body["reasoning_effort"] = self.profile.reasoning_effort
        if self.profile.temperature is not None:
            body["temperature"] = self.profile.temperature
        if mode == "json_schema":
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "output", "schema": schema}}
        elif mode == "json_object":
            body["response_format"] = {"type": "json_object"}

        headers = {"Authorization": f"Bearer {self.profile.api_key}"} if self.profile.api_key else {}
        url = self.profile.base_url.rstrip("/") + "/chat/completions"
        started = time.perf_counter()
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=httpx.Timeout(self.timeout, connect=10))
        except httpx.HTTPError as e:
            raise LLMError(f"{who}에 연결할 수 없습니다: {e}") from e
        _raise_for(resp, who)
        payload = resp.json()
        try:
            choice = payload["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"응답 형식을 알 수 없습니다: {str(payload)[:200]}") from e
        if choice.get("finish_reason") == "content_filter":
            raise LLMError("모델이 요청 처리를 거절했습니다(콘텐츠 필터).")
        data = None
        if schema is not None:
            if choice.get("finish_reason") == "length":
                raise LLMError("응답이 출력 한도에서 잘렸습니다.")
            data = check_shape(parse_json(text), schema)
        usage = payload.get("usage") or {}
        return LLMResponse(
            text=text, data=data, model=payload.get("model") or self.profile.model,
            input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
            stop_reason=choice.get("finish_reason"), elapsed_ms=int((time.perf_counter() - started) * 1000),
        )
