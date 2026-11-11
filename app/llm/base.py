"""LLM 공통 인터페이스. 모든 모델 어댑터(Claude · ChatGPT · 이 PC 모델)는 같은 generate() 를 제공한다.

업무 코드는 어댑터를 직접 부르지 않고 app.llm.generate() 를 거친다(모델 선택·폴백·개인정보 가명처리·호출 기록).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..settings import LLMProfile

# 대화 메시지: {"role": "user" | "assistant", "content": "..."}
Message = dict
KEY_LABEL = {"ANTHROPIC_API_KEY": "Claude", "OPENAI_API_KEY": "ChatGPT", "GEMINI_API_KEY": "Gemini"}


def key_status(profile: LLMProfile) -> dict:
    """외부 API 프로필의 키 상태: 내 키 · 제공 키(app/keybox.py) · 없음."""
    from .. import keybox

    if not profile.api_key_env:
        return {"state": "ready", "message": "API 키 없이 연결"}
    if keybox.in_use(profile.api_key_env):
        info = keybox.info()
        if profile.api_key_env in info["no_credit"]:
            usable = " · ".join(KEY_LABEL.get(n, n) for n in info["usable"]) or "없음"
            return {"state": "error", "provided": True,
                    "message": f"운영자 제공 키의 크레딧이 없어 지금은 쓸 수 없습니다 — 제공 키로는 {usable} 만 됩니다(내 API 키를 넣으면 이 API 도 씀)."}
        return {"state": "ready", "message": f"제공 키 사용 중({info['until']} 까지)", "provided": True}
    if profile.api_key:
        return {"state": "ready", "message": "API 키 있음(연결은 호출할 때 확인)"}
    return {"state": "error", "message": f"API 키가 없습니다 — 키를 넣거나 제공 키 코드(제공키_코드.txt)를 넣으세요({profile.api_key_env})."}


class LLMError(Exception):
    """호출 실패(키·네트워크·모델 파일·응답 형식 등). 폴백 모델이 있으면 다음 모델로 넘어간다."""


class LLMUnavailable(LLMError):
    """AI 를 쓰지 않는 설정이거나 쓸 수 있는 모델이 없다 — 호출한 쪽에서 규칙 기반 결과를 쓴다."""


@dataclass
class LLMResponse:
    text: str
    model: str
    data: dict | list | None = None   # schema 를 주었을 때 해석한 JSON
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int = 0            # input_tokens 중 프롬프트 캐시에서 읽은 토큰(input_tokens 는 늘 입력 전체)
    cache_write_tokens: int = 0       # input_tokens 중 프롬프트 캐시에 쓴 토큰
    stop_reason: str | None = None
    elapsed_ms: int = 0
    extra: dict = field(default_factory=dict)


def parse_json(text: str):
    """모델 응답에서 JSON 을 꺼낸다(코드 블록 · 앞뒤 설명 허용)."""
    text = (text or "").strip()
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
    if (salvaged := _salvage(text)) is not None:
        return salvaged
    raise LLMError("모델 응답을 JSON 으로 해석하지 못했습니다.")


def _salvage(text: str):
    """출력 한도에서 잘린 JSON 에서 끝까지 쓴 항목만 살린다(예: {"items":[{…},{…},{… 에서 앞의 두 항목)."""
    start = text.find("{")
    if start == -1:
        return None
    body = text[start:]
    ends = [i for i, ch in enumerate(body) if ch == "}"][::-1][:60]
    for end in ends:
        head = body[:end + 1]
        for tail in ("]}", "}]}", "]", "}", ""):
            try:
                data = json.loads(head + tail)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                data.setdefault("missing", "")
                data["_truncated"] = True
                return data
    return None


def schema_example(schema: dict):
    """JSON 스키마로 채워 넣을 본보기를 만든다(작은 모델은 스키마를 보여 주면 스키마를 그대로 베끼는 일이 있다)."""
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        return {k: schema_example(v) for k, v in schema.get("properties", {}).items()}
    if kind == "array":
        return [schema_example(schema.get("items", {}))]
    if "enum" in schema:
        return "|".join(map(str, schema["enum"]))
    return {"integer": 0, "number": 0, "boolean": False}.get(kind, schema.get("description") or "...")


def schema_instruction(schema: dict) -> str:
    """JSON 출력을 강제할 수 없는 모델(이 PC 모델 등)에 붙이는 지시."""
    return ("\n\n아래 형식의 JSON 하나만 출력하세요. 값은 자료에 맞게 채우고, 설명이나 코드 블록 표시는 쓰지 마세요.\n"
            + json.dumps(schema_example(schema), ensure_ascii=False))


def check_shape(data, schema: dict):
    """응답 JSON 의 맨 바깥 형태(객체·배열)가 스키마와 맞는지 확인한다."""
    want = {"object": dict, "array": list}.get(schema.get("type", ""))
    if want is dict and isinstance(data, list):
        # 작은 모델이 {"items": [...]} 대신 목록만 내놓는 경우: 스키마의 배열 칸이 하나면 그 칸에 넣는다
        arrays = [k for k, v in schema.get("properties", {}).items() if v.get("type") == "array"]
        if len(arrays) == 1:
            data = {arrays[0]: data}
    if want and not isinstance(data, want):
        raise LLMError("모델 응답이 요청한 JSON 형식과 다릅니다.")
    return data


class LLM:
    """어댑터 기본형. key 는 config.yaml 의 llm.profiles 이름."""

    def __init__(self, key: str, profile: LLMProfile, timeout: int = 300):
        self.key = key
        self.profile = profile
        self.timeout = timeout
        self.measure: dict = {}  # 이 PC 실측(불러오기 시간·메모리·생성 속도) — 이 PC 모델만

    @property
    def model_name(self) -> str:
        return self.profile.model or self.profile.repo or self.key

    @property
    def loaded(self) -> bool:
        return False

    def status(self) -> dict:
        """{"state": ready | missing | downloading | error | off, "message": ...}"""
        return {"state": "ready", "message": "사용 가능"}

    def ensure_ready(self, progress=None) -> None:
        """호출 전 준비(이 PC 모델은 내려받고 불러온다)."""

    def unload(self) -> None:
        """불러 둔 모델을 메모리에서 내린다."""

    def generate(self, messages: list[Message], system: str = "", schema: dict | None = None,
                 max_tokens: int | None = None) -> LLMResponse:
        raise NotImplementedError


class NoneLLM(LLM):
    """AI 미사용 — 호출하면 LLMUnavailable."""

    @property
    def model_name(self) -> str:
        return "none"

    def status(self) -> dict:
        return {"state": "off", "message": "AI 미사용(규칙 기반으로 동작)"}

    def generate(self, messages, system="", schema=None, max_tokens=None) -> LLMResponse:
        raise LLMUnavailable("AI 미사용 설정입니다.")
