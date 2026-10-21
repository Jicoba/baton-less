"""비식별화: 탐지 결과를 유형별 방식(부분 가림·가명·삭제·유지)으로 바꾼다."""
from __future__ import annotations

import re
from typing import Iterable

from .detector import TOKEN_NAMES, TYPE_LABELS, PIIMatch

METHODS = {"mask": "부분 가림", "pseudonym": "가명", "redact": "삭제(유형 표시)", "keep": "유지"}


def mask_value(m: PIIMatch) -> str:
    """부분 가림(예: 010-****-5678, 홍*동). 화면 목록에도 이 값을 쓴다."""
    v = m.value
    if m.type in ("RRN", "FRN"):
        digits = re.sub(r"\D", "", v)
        return f"{digits[:6]}-{digits[6]}******"
    if m.type in ("MOBILE", "PHONE"):
        nums = [p for p in re.split(r"[-.\s)(]", v) if p.isdigit()]
        if len(nums) >= 3:
            return v.replace(nums[1], "*" * len(nums[1]), 1)
        return v[:3] + "*" * max(len(v) - 7, 1) + v[-4:]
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


class Deidentifier:
    """유형별 방식(policy)에 따라 글을 비식별화한다.

    가명은 같은 값에 같은 이름을 붙인다(예: 박지훈 → [인물1]). 한 프로젝트를 내보낼 때 하나의 객체를 계속 쓰면
    문서가 달라도 같은 사람은 같은 가명이 된다.
    """

    def __init__(self, policy: dict[str, str]):
        self.policy = policy
        self._pseudonyms: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}

    def method_for(self, pii_type: str) -> str:
        return self.policy.get(pii_type, "mask")

    def replacement(self, m: PIIMatch) -> str:
        method = self.method_for(m.type)
        if method == "keep":
            return m.value
        if method == "redact":
            return f"[{TYPE_LABELS.get(m.type, m.type)}]"
        if method == "pseudonym":
            key = (m.type, m.value)
            if key not in self._pseudonyms:
                n = self._counters.get(m.type, 0) + 1
                self._counters[m.type] = n
                self._pseudonyms[key] = f"[{TOKEN_NAMES.get(m.type, m.type)}{n}]"
            return self._pseudonyms[key]
        return mask_value(m)

    def apply(self, text: str, matches: Iterable[PIIMatch]) -> str:
        out, pos = [], 0
        for m in sorted(matches, key=lambda x: x.start):
            if m.start < pos:
                continue
            out.append(text[pos:m.start])
            out.append(self.replacement(m))
            pos = m.end
        out.append(text[pos:])
        return "".join(out)

    @property
    def pseudonym_table(self) -> list[dict]:
        """가명 대응표(내보내기 보고서용). 원래 값은 넣지 않고 부분 가림 값만 남긴다."""
        return [
            {"type": t, "label": TYPE_LABELS.get(t, t), "pseudonym": p, "masked": mask_value(PIIMatch(t, 0, len(v), v))}
            for (t, v), p in self._pseudonyms.items()
        ]
