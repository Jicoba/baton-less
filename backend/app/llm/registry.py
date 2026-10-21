"""프로필 이름 → 어댑터 생성."""
from __future__ import annotations

from ..config import LLMProfile
from .base import LLMError, LLMProvider, NoneProvider


def build_provider(key: str, profile: LLMProfile, timeout: int = 300) -> LLMProvider:
    if profile.provider == "none":
        return NoneProvider(key, profile, timeout)
    if profile.provider == "anthropic":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider(key, profile, timeout)
    if profile.provider == "openai_compat":
        from .openai_compat import OpenAICompatProvider
        return OpenAICompatProvider(key, profile, timeout)
    if profile.provider == "ollama":
        from .openai_compat import OllamaProvider
        return OllamaProvider(key, profile, timeout)
    raise LLMError(f"알 수 없는 provider: {profile.provider}")
