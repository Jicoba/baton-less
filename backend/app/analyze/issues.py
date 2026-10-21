"""현안·불확실 표현 판별(규칙)."""
from __future__ import annotations

import re
from dataclasses import dataclass

# (패턴, 분류, 가중치)
_STATUS = [
    (r"회신\s*(대기|기다|전)", "WAIT", 3), (r"(결정|승인|확정)\s*(대기|전|필요|예정)", "WAIT", 3), (r"대기\s*중", "WAIT", 2),
    (r"(보완|조치|수정)\s*(필요|요청|예정)", "ACTION", 3), (r"(협의|조율)\s*(필요|중|예정)", "ACTION", 2.5),
    (r"(완료|제출|확정|날인|계약|정산)\s*(필요|해야)", "ACTION", 2.5),
    (r"^\s*(?:[-*]\s*)?(?:\[\s\]|☐)", "ACTION", 3),  # 체크하지 않은 할 일 목록
    (r"미완료|미결|미처리|미제출|미정산|미확정", "ACTION", 3),
    (r"진행\s*중|추진\s*중|검토\s*중|작성\s*중|섭외\s*중|확인\s*중|준비\s*중", "ONGOING", 2.5),
    (r"(예정|계획임|할\s*계획|추진\s*예정)", "PLAN", 1.5), (r"(확인|검토)\s*필요", "CHECK", 2.5),
    (r"(회신|제출|협조)(?:하여)?\s*주시기\s*바랍니다|회신\s*바랍니다", "CHECK", 2),
    (r"(지연|차질|민원|이의|문제|리스크|우려|누락|초과|부족)", "RISK", 2), (r"현안|쟁점|이슈", "RISK", 1.5),
]
_STATUS_RE = [(re.compile(p), cat, w) for p, cat, w in _STATUS]
_DONE = re.compile(r"(완료(?!\s*(?:예정|필요|해야))|종료됨|처리함|처리\s*완료|마감됨|해결됨|지급\s*완료|정산\s*완료|^\s*(?:[-*]\s*)?\[[xX]\]|☑)")
_NOT_DONE = re.compile(r"미완료|완료\s*(?:예정|필요|해야)|완료되지|미처리|\[\s\]|☐")
_UNCERTAIN = re.compile(r"(것\s*같[음다]|듯(?:함|하다|\s)|추정|아마|미정|불확실|확인\s*필요|확인\s*요망|\?\s*$|\(\?\)|모르겠|일\s*수도|예상됨|가능성)")

CATEGORY_LABELS = {"WAIT": "회신·결정 대기", "ACTION": "조치 필요", "ONGOING": "진행 중", "PLAN": "예정", "CHECK": "확인 필요", "RISK": "쟁점·위험"}


@dataclass
class IssueSignal:
    category: str
    score: float
    cues: list[str]


def issue_signal(text: str, has_deadline: bool = False) -> IssueSignal | None:
    score, cats, cues = 0.0, {}, []
    for rx, cat, w in _STATUS_RE:
        m = rx.search(text)
        if m:
            score += w
            cats[cat] = cats.get(cat, 0) + w
            cues.append(m.group(0))
    if not cats:
        return None
    if _DONE.search(text) and not _NOT_DONE.search(text):
        score -= 3
    if has_deadline:
        score += 1
    if score < 2:
        return None
    category = max(cats, key=lambda k: cats[k])
    return IssueSignal(category, round(score, 1), cues)


def uncertainty_cues(text: str) -> list[str]:
    return [m.group(0).strip() for m in _UNCERTAIN.finditer(text)]
