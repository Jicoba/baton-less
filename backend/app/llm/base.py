"""LLM 어댑터 공통 인터페이스.

업무 코드는 provider 를 직접 부르지 않고 gateway 를 거친다(모델 교체·폴백·개인정보 처리·캐시·감사 로그를 한 곳에서).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

from ..config import LLMProfile


class LLMError(Exception):
    """호출 실패(인증·네트워크·응답 형식 등). gateway 가 다음 프로필로 넘어간다."""


class LLMUnavailable(LLMError):
    """AI 미사용 프로필(rules) — 호출하는 쪽에서 규칙 기반 결과를 쓴다."""


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    data: dict | list | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    stop_reason: str | None = None
    elapsed_ms: int = 0
    extra: dict = field(default_factory=dict)


def parse_json_loose(text: str):
    """모델 응답에서 JSON 을 꺼낸다(코드 블록·앞뒤 설명 허용)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start, end = text.find(open_ch), text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError("모델 응답을 JSON 으로 해석하지 못했습니다.")


class LLMProvider:
    provider_name = "base"

    def __init__(self, key: str, profile: LLMProfile, timeout: int = 300):
        self.key = key
        self.profile = profile
        self.timeout = timeout

    @property
    def model(self) -> str:
        return self.profile.model

    def generate(self, system: str, user: str, json_schema: dict | None = None,
                 max_tokens: int | None = None) -> LLMResponse:
        raise NotImplementedError

    def ping(self) -> str:
        """연결 시험: 짧은 요청을 보내고 응답 일부를 돌려준다."""
        started = time.time()
        r = self.generate("짧게 답하세요.", "연결 확인입니다. '정상'이라고만 답하세요.", max_tokens=200)
        return f"{r.text.strip()[:40]} ({int((time.time() - started) * 1000)}ms, {r.model})"


class NoneProvider(LLMProvider):
    provider_name = "none"

    @property
    def model(self) -> str:
        return "rules"

    def generate(self, system, user, json_schema=None, max_tokens=None) -> LLMResponse:
        raise LLMUnavailable("AI 미사용 모드입니다.")

    def ping(self) -> str:
        return "AI 미사용(규칙 기반) 모드 — 호출할 모델이 없습니다."
