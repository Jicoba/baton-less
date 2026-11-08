"""Claude (Anthropic Messages API) 어댑터 — 공식 anthropic SDK.

- 긴 입력·출력에도 HTTP 시간 초과가 나지 않도록 스트리밍으로 받고 마지막 메시지만 쓴다.
- schema 를 주면 output_config.format(json_schema)으로 JSON 응답을 보장받는다.
- server_fallback: 안전 분류기가 요청을 거절하면 서버가 권장 대체 모델로 같은 요청을 다시 처리한다
  (fallbacks="default", 베타 server-side-fallback-2026-07-01). 대체 모델이 없는 모델(Haiku 등)은 끈다.
- 최신 Claude 모델은 temperature 등 표본 추출 값을 받지 않으므로 보내지 않는다. 생각의 깊이는 effort 로 정한다.
- 프롬프트 캐싱: 시스템 지시가 길면(초안 작성 규칙 · 문체 본보기) 캐시 표시를 붙여 섹션들이 나눠 읽는다. 짧은 지시는 최소 길이(512토큰)에
  못 미쳐 캐시에 들지 않는다.
- max_tokens 는 생각까지 포함한다. 생각은 끌 수 없는 모델이 있어(Opus 5.5) 낮은 값을 주면 답이 잘린다 — 쓴 만큼만 값을 내므로 넉넉히 준다.
"""
from __future__ import annotations

import time

from ..settings import get_settings
from .base import LLM, LLMError, LLMResponse, check_shape, key_status, parse_json

FALLBACK_BETA = "server-side-fallback-2026-07-01"
CACHE_MIN_CHARS = 900  # 이보다 짧은 시스템 지시는 최소 길이(512토큰)에 못 미친다(한국어는 대략 1토큰 ≈ 1~1.5글자)
MIN_OUTPUT_TOKENS = 4000


class ClaudeLLM(LLM):
    def __init__(self, key, profile, timeout=300):
        super().__init__(key, profile, timeout)
        self._client = None

    def status(self) -> dict:
        if get_settings().app.offline:
            return {"state": "error", "message": "오프라인 모드에서는 외부 API 를 쓰지 않습니다."}
        if not self.profile.api_key_env and not self.profile.api_key:
            return {"state": "error", "message": "API 키 이름(api_key_env)이 없습니다."}
        return key_status(self.profile)

    def client(self):
        # 키가 바뀌면(내 키를 넣거나 지움 · 제공 키를 켜거나 끔) 새로 만든다
        sig = (self.profile.api_key, self.profile.base_url)
        built = getattr(self, "_built", None)
        if self._client is not None and (built is None or built[1] is not self._client):
            return self._client  # 밖에서 넣어 준 클라이언트(시험의 대역)
        if self._client is None or built[0] != sig:
            import anthropic

            kwargs = {"api_key": sig[0], "timeout": float(self.timeout), "max_retries": 2}
            if sig[1]:
                kwargs["base_url"] = sig[1]
            self._client = anthropic.Anthropic(**kwargs)
            self._built = (sig, self._client)
        return self._client

    def _status_error(self, e) -> str:
        """API 오류를 사람이 할 일로 바꾼다(크레딧 부족 · 키 오류 · 한도)."""
        import anthropic

        body = getattr(e, "body", None)
        err = body.get("error") if isinstance(body, dict) else None
        msg = str(err["message"]) if isinstance(err, dict) and err.get("message") else str(getattr(e, "message", "") or e)
        if "credit balance is too low" in msg:
            return "Anthropic 크레딧(잔액)이 부족합니다 — Claude Console 의 결제 화면에서 충전하세요."
        if isinstance(e, anthropic.AuthenticationError):
            return "Anthropic API 키가 올바르지 않습니다(.env 의 ANTHROPIC_API_KEY 확인)."
        if isinstance(e, anthropic.PermissionDeniedError):
            return f"API 키에 권한이 없습니다: {msg}"
        if isinstance(e, anthropic.NotFoundError):
            return f"모델을 찾을 수 없습니다({self.profile.model})."
        if isinstance(e, anthropic.RateLimitError):
            return "API 호출 한도를 넘었습니다. 잠시 후 다시 시도하세요."
        if isinstance(e, anthropic.BadRequestError):
            return f"요청 형식 오류: {msg}"
        return f"Anthropic API 오류({getattr(e, 'status_code', '?')}): {msg}"

    def generate(self, messages, system="", schema=None, max_tokens=None) -> LLMResponse:
        import anthropic

        st = self.status()
        if st["state"] != "ready":
            raise LLMError(st["message"])
        kwargs: dict = {
            "model": self.profile.model,
            "max_tokens": max(max_tokens or self.profile.max_tokens, MIN_OUTPUT_TOKENS),
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        if system:
            kwargs["system"] = ([{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
                                if len(system) >= CACHE_MIN_CHARS else system)
        output_config: dict = {}
        if self.profile.effort:
            output_config["effort"] = self.profile.effort
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        if output_config:
            kwargs["output_config"] = output_config

        started = time.perf_counter()
        try:
            if self.profile.server_fallback:
                with self.client().beta.messages.stream(betas=[FALLBACK_BETA], fallbacks="default", **kwargs) as stream:
                    msg = stream.get_final_message()
            else:
                with self.client().messages.stream(**kwargs) as stream:
                    msg = stream.get_final_message()
        except anthropic.APIStatusError as e:
            raise LLMError(self._status_error(e)) from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Anthropic API 에 연결할 수 없습니다(인터넷 연결 확인).") from e

        if msg.stop_reason == "refusal":
            raise LLMError("모델이 요청 처리를 거절했습니다(안전 정책).")
        text = "".join(b.text for b in msg.content if b.type == "text")
        data = None
        if schema is not None:
            if msg.stop_reason == "max_tokens":
                raise LLMError("응답이 출력 한도(max_tokens)에서 잘렸습니다.")
            data = check_shape(parse_json(text), schema)
        usage = msg.usage
        read = getattr(usage, "cache_read_input_tokens", 0) or 0
        written = getattr(usage, "cache_creation_input_tokens", 0) or 0
        plain = getattr(usage, "input_tokens", None)
        return LLMResponse(
            text=text, data=data, model=msg.model, stop_reason=msg.stop_reason,
            input_tokens=None if plain is None else plain + read + written, output_tokens=getattr(usage, "output_tokens", None),
            cached_tokens=read, cache_write_tokens=written,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            extra={"fallback": any(getattr(b, "type", "") == "fallback" for b in msg.content)},
        )
