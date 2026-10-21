"""마스킹(화면·저장용)과 가명처리(외부 LLM 전송용)."""
from __future__ import annotations

import re
from typing import Iterable

from .detector import TOKEN_NAMES, PIIDetector, PIIMatch

TOKEN_RE = re.compile(r"⟦([^⟦⟧_]+)_(\d+)⟧")


def mask_value(m: PIIMatch) -> str:
    v = m.value
    if m.type in ("RRN", "FRN"):
        digits = re.sub(r"\D", "", v)
        return f"{digits[:6]}-{digits[6]}******"
    if m.type in ("MOBILE", "PHONE"):
        parts = re.split(r"([-.\s)])", v)
        nums = [p for p in parts if p.isdigit()]
        if len(nums) >= 3:
            return v.replace(nums[1], "*" * len(nums[1]), 1)
        return v[:3] + "*" * (len(v) - 7) + v[-4:]
    if m.type == "EMAIL":
        local, _, domain = v.partition("@")
        return (local[0] + "***" if local else "***") + "@" + domain
    if m.type in ("CARD", "ACCOUNT"):
        return re.sub(r"\d", "*", v[:-4]) + v[-4:]
    if m.type == "PERSON":
        return v[0] + "*" * (len(v) - 2) + v[-1] if len(v) >= 3 else v[0] + "*"
    if m.type == "ADDRESS":
        return re.sub(r"\d", "*", v)
    return re.sub(r"[0-9A-Za-z]", "*", v)


def mask_sensitive(text: str, detector: PIIDetector, keep_types: Iterable[str]) -> str:
    """업무 연락에 필요한 유형(이름·전화·이메일 등)은 두고, 주민번호·계좌 같은 민감 유형만 가린다."""
    keep = set(keep_types)
    return mask_text(text, [m for m in detector.detect(text) if m.type not in keep])


def mask_text(text: str, matches: Iterable[PIIMatch]) -> str:
    out, pos = [], 0
    for m in sorted(matches, key=lambda x: x.start):
        if m.start < pos:
            continue
        out.append(text[pos:m.start])
        out.append(mask_value(m))
        pos = m.end
    out.append(text[pos:])
    return "".join(out)


class Pseudonymizer:
    """같은 값에는 같은 토큰(예: ⟦인물_1⟧)을 붙이고, 응답의 토큰을 원래 값으로 되돌린다.

    토큰 ↔ 원래 값 대응표는 서버 안에만 둔다(외부로 보내지 않음).
    """

    def __init__(self, detector: PIIDetector, restorable_types: Iterable[str] = ("PERSON", "PHONE", "MOBILE", "EMAIL"),
                 known_names: Iterable[str] = ()):
        self.detector = detector
        self.restorable = set(restorable_types)
        self.known_names = list(known_names)
        self.forward: dict[tuple[str, str], str] = {}
        self.backward: dict[str, PIIMatch] = {}
        self._counters: dict[str, int] = {}

    def _token(self, m: PIIMatch) -> str:
        key = (m.type, m.value)
        if key not in self.forward:
            n = self._counters.get(m.type, 0) + 1
            self._counters[m.type] = n
            token = f"⟦{TOKEN_NAMES.get(m.type, m.type)}_{n}⟧"
            self.forward[key] = token
            self.backward[token] = m
        return self.forward[key]

    def apply(self, text: str) -> str:
        matches = self.detector.detect(text, self.known_names)
        # 한 번 찾은 이름은 문맥 없이 다시 나와도 가린다(예: 다음 근거 문단의 '박지훈').
        for m in matches:
            if m.type == "PERSON" and m.value not in self.known_names:
                self.known_names.append(m.value)
        out, pos = [], 0
        for m in matches:
            out.append(text[pos:m.start])
            out.append(self._token(m))
            pos = m.end
        out.append(text[pos:])
        return "".join(out)

    def restore(self, text: str) -> str:
        """복원 허용 유형은 원래 값으로, 나머지는 마스킹 값으로 바꾼다."""
        def repl(mt: re.Match) -> str:
            m = self.backward.get(mt.group(0))
            if m is None:
                return mt.group(0)
            return m.value if m.type in self.restorable else mask_value(m)
        return TOKEN_RE.sub(repl, text)

    def restore_obj(self, obj):
        """LLM 이 돌려준 JSON(딕셔너리·리스트) 안의 문자열을 모두 복원한다."""
        if isinstance(obj, str):
            return self.restore(obj)
        if isinstance(obj, list):
            return [self.restore_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.restore_obj(v) for k, v in obj.items()}
        return obj

    @property
    def replaced_count(self) -> int:
        return len(self.backward)
