"""Claude (Anthropic Messages API) 어댑터 — 공식 anthropic SDK 사용."""
from __future__ import annotations

import json
import time

import anthropic

from .base import LLMError, LLMProvider, LLMResponse, parse_json_loose

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(LLMProvider):
    provider_name = "anthropic"

    def __init__(self, key, profile, timeout=300):
        super().__init__(key, profile, timeout)
        if not profile.api_key:
            raise LLMError(f"{profile.api_key_env} 환경변수(API 키)가 설정되지 않았습니다.")
        self.client = anthropic.Anthropic(api_key=profile.api_key, timeout=float(timeout), max_retries=2)

    def generate(self, system, user, json_schema=None, max_tokens=None) -> LLMResponse:
        output_config: dict = {"effort": self.profile.effort}
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        kwargs = dict(
            model=self.profile.model,
            max_tokens=max_tokens or self.profile.max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config=output_config,
        )
        if self.profile.server_fallback:
            # 안전 분류기가 거절하면 서버가 대체 모델로 같은 요청을 다시 처리한다.
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"

        started = time.time()
        try:
            # 입력이 길 수 있어 스트리밍으로 받고 최종 메시지만 사용한다(HTTP 시간 초과 방지).
            with self.client.beta.messages.stream(**kwargs) as stream:
                msg = stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise LLMError("Anthropic API 키가 올바르지 않습니다.") from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError(f"API 키 권한이 없습니다: {e.message}") from e
        except anthropic.NotFoundError as e:
            raise LLMError(f"모델을 찾을 수 없습니다({self.profile.model}).") from e
        except anthropic.RateLimitError as e:
            raise LLMError("API 호출 한도를 초과했습니다. 잠시 후 다시 시도하세요.") from e
        except anthropic.BadRequestError as e:
            raise LLMError(f"요청 형식 오류: {e.message}") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Anthropic API 오류({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Anthropic API 에 연결할 수 없습니다(네트워크 확인).") from e

        if msg.stop_reason == "refusal":
            raise LLMError("모델이 요청 처리를 거절했습니다.")
        text = "".join(b.text for b in msg.content if b.type == "text")
        data = None
        if json_schema is not None:
            if msg.stop_reason == "max_tokens":
                raise LLMError("응답이 출력 한도에서 잘렸습니다.")
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = parse_json_loose(text)
        usage = msg.usage
        return LLMResponse(
            text=text, data=data, model=msg.model, provider=self.provider_name,
            input_tokens=getattr(usage, "input_tokens", None), output_tokens=getattr(usage, "output_tokens", None),
            stop_reason=msg.stop_reason, elapsed_ms=int((time.time() - started) * 1000),
        )
