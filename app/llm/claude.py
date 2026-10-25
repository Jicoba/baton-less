"""Claude (Anthropic Messages API) 어댑터 — 공식 anthropic SDK.

- 긴 입력·출력에도 HTTP 시간 초과가 나지 않도록 스트리밍으로 받고 마지막 메시지만 쓴다.
- schema 를 주면 output_config.format(json_schema)으로 JSON 응답을 보장받는다.
- server_fallback: 안전 분류기가 요청을 거절하면 서버가 권장 대체 모델로 같은 요청을 다시 처리한다
  (fallbacks="default", 베타 server-side-fallback-2026-07-01). 대체 모델이 없는 모델(Haiku 등)은 끈다.
- 최신 Claude 모델은 temperature 등 표본 추출 값을 받지 않으므로 보내지 않는다. 생각의 깊이는 effort 로 정한다.
"""
from __future__ import annotations

import time

from ..settings import get_settings
from .base import LLM, LLMError, LLMResponse, check_shape, parse_json

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeLLM(LLM):
    def __init__(self, key, profile, timeout=300):
        super().__init__(key, profile, timeout)
        self._client = None

    def status(self) -> dict:
        if get_settings().app.offline:
            return {"state": "error", "message": "오프라인 모드에서는 외부 API 를 쓰지 않습니다."}
        if not self.profile.api_key:
            return {"state": "error", "message": f".env 에 {self.profile.api_key_env} 가 없습니다."}
        return {"state": "ready", "message": "API 키 있음(연결은 호출할 때 확인)"}

    def client(self):
        if self._client is None:
            import anthropic

            kwargs = {"api_key": self.profile.api_key, "timeout": float(self.timeout), "max_retries": 2}
            if self.profile.base_url:
                kwargs["base_url"] = self.profile.base_url
            self._client = anthropic.Anthropic(**kwargs)
        return self._client

    def generate(self, messages, system="", schema=None, max_tokens=None) -> LLMResponse:
        import anthropic

        st = self.status()
        if st["state"] != "ready":
            raise LLMError(st["message"])
        kwargs: dict = {
            "model": self.profile.model,
            "max_tokens": max_tokens or self.profile.max_tokens,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        if system:
            kwargs["system"] = system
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
        except anthropic.AuthenticationError as e:
            raise LLMError("Anthropic API 키가 올바르지 않습니다(.env 의 ANTHROPIC_API_KEY 확인).") from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError(f"API 키에 권한이 없습니다: {e.message}") from e
        except anthropic.NotFoundError as e:
            raise LLMError(f"모델을 찾을 수 없습니다({self.profile.model}).") from e
        except anthropic.RateLimitError as e:
            raise LLMError("API 호출 한도를 넘었습니다. 잠시 후 다시 시도하세요.") from e
        except anthropic.BadRequestError as e:
            raise LLMError(f"요청 형식 오류: {e.message}") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Anthropic API 오류({e.status_code}): {e.message}") from e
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
        return LLMResponse(
            text=text, data=data, model=msg.model, stop_reason=msg.stop_reason,
            input_tokens=getattr(usage, "input_tokens", None), output_tokens=getattr(usage, "output_tokens", None),
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            extra={"fallback": any(getattr(b, "type", "") == "fallback" for b in msg.content)},
        )
