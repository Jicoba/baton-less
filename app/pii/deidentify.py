"""비식별화: 탐지 결과를 유형별 방식(부분 가림·가명·삭제·유지)으로 바꾼다."""
from __future__ import annotations

import re
from typing import Any, Iterable

from .detector import TOKEN_NAMES, TYPE_LABELS, PIIDetector, PIIMatch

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
    if m.type == "BIRTH":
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


_TOKEN_RE = re.compile(r"\[\s*(" + "|".join(sorted(map(re.escape, TOKEN_NAMES.values()), key=len, reverse=True))
                       + r")\s*(\d+)\s*\]")


class Pseudonymizer(Deidentifier):
    """외부(다른 PC 의 LLM 서버)로 보낼 글의 개인정보를 가명 토큰([인물1]·[휴대전화1] 등)으로 바꾸고, 응답에서 되돌린다.

    호출 한 번(시스템 지시·대화 전체)에 객체 하나를 쓰면 같은 값은 어디서나 같은 토큰이 된다.
    응답에서는 restore_types 유형만 원래 값으로 되돌리고, 나머지(주민번호·카드 등)는 부분 가림 값으로 둔다.
    """

    def __init__(self, detector: PIIDetector, restore_types: Iterable[str] = (),
                 include: Iterable[tuple[str, str]] = (), exclude: Iterable[tuple[str, str]] = (),
                 known_names: Iterable[str] = ()):
        super().__init__({t: "pseudonym" for t in TYPE_LABELS})
        self.detector = detector
        self.restore_types = set(restore_types)
        self.include, self.exclude = list(include), set(exclude)
        self.known_names = set(known_names)  # 이 프로젝트 어디선가 이름으로 확인된 값
        self.count = 0  # 바꾼 개인정보 수

    def apply_all(self, texts: list[str]) -> list[str]:
        """여러 글을 함께 가명처리한다. 한 글에서 문맥으로 찾은 이름은 다른 글에서 문맥 없이 나와도 바꾼다."""
        known: set[str] = set(self.known_names)
        for t in texts:
            known.update(m.value for m in self.detector.detect(t, include=self.include, exclude=self.exclude)
                         if m.type == "PERSON")
        known |= {name.replace(" ", "") for name in known}  # '홍 길 동' 으로 찾았어도 '홍길동' 을 가린다
        known -= {v for t, v in self.exclude if t == "PERSON"}
        out = []
        for t in texts:
            matches = self.detector.detect(t, known, self.include, self.exclude)
            self.count += len(matches)
            out.append(self.apply(t, matches))
        return out

    def restore(self, text: str) -> str:
        if not self._pseudonyms or not text:
            return text
        back = {}
        for (pii_type, value), token in self._pseudonyms.items():
            keep = pii_type in self.restore_types
            back[token[1:-1]] = value if keep else mask_value(PIIMatch(pii_type, 0, len(value), value))
        # 모델이 '[인물 1]'처럼 띄어 써도 되돌린다.
        return _TOKEN_RE.sub(lambda m: back.get(m.group(1) + m.group(2), m.group(0)), text)

    def restore_obj(self, data: Any) -> Any:
        """JSON 응답(사전·목록) 안의 글을 모두 되돌린다."""
        if isinstance(data, str):
            return self.restore(data)
        if isinstance(data, list):
            return [self.restore_obj(v) for v in data]
        if isinstance(data, dict):
            return {k: self.restore_obj(v) for k, v in data.items()}
        return data
