"""문서 역할 분류(규칙): 공식문서 / 개인메모 / 참고자료 / 외부자료 / 업무메일.

판단 근거 문구를 함께 남겨 화면에서 사람이 확인·변경할 수 있게 한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

KIND_LABELS = {
    "official": "공식문서", "memo": "개인메모", "reference": "참고자료", "external": "외부자료",
    "email": "업무메일", "unknown": "미분류",
}

_OFFICIAL_TEXT = re.compile(r"(문서번호|시행일자|시행\s*\d|수신자?\s*[:：]|발신|결재|기안자|협조자|공개구분|붙임\s*\d|\(경유\)|접수\s*\d|담당관|추진계획|결과보고|회의록|보고서)")
_OFFICIAL_NAME = re.compile(r"(계획|결과|보고|회의록|공문|시행|통보|요청|회신|협조|알림|안내|추진|현황|대장|명단|예산|정산|협약|계약|공고|모집|공모|고시문)")
_MEMO_PATH = re.compile(r"(메모|노트|개인|memo|note|todo|할\s*일|정리|생각|인수인계\s*메모|업무\s*팁|꿀팁|참고사항)", re.I)
_MEMO_TEXT = re.compile(r"(- \[[ xX]\]|☐|☑|ㅇㅇ|ㅎㅎ|것\s*같음|듯함|~함|할 것|잊지 말|꼭 챙|주의할 것|팁:)")
_REF_NAME = re.compile(r"(법률|법\b|시행령|시행규칙|지침|가이드|매뉴얼|안내서|해설|편람|규정|고시|훈령|예규|FAQ|업무처리요령|기준)", re.I)
_REF_TEXT = re.compile(r"(제\s*1\s*조\s*\(목적\)|제\s*2\s*조\s*\(정의\)|부\s*칙|이 법은|이 영은|이 규칙은|이 지침은)")
_EXT_PATH = re.compile(r"(타기관|타\s*기관|외부|외부자료|타부서|협조기관|받은\s*자료)")


@dataclass
class Classification:
    kind: str
    reason: str
    confidence: float


def classify_document(rel_path: str, ext: str, texts: list[str], meta: dict | None = None) -> Classification:
    path = rel_path.replace("\\", "/")
    name = path.rsplit("/", 1)[-1]
    head = "\n".join(texts[:40])[:6000]
    scores = {"official": 0.0, "memo": 0.0, "reference": 0.0, "external": 0.0, "email": 0.0}
    reasons: dict[str, list[str]] = {k: [] for k in scores}

    def hit(kind: str, pts: float, why: str) -> None:
        scores[kind] += pts
        reasons[kind].append(why)

    if ext == "eml":
        hit("email", 5, "메일 파일(EML)")
    if m := _MEMO_PATH.search(path):
        hit("memo", 3, f"경로·파일명에 '{m.group(1)}'")
    if ext in ("txt", "md"):
        hit("memo", 2, f"{ext.upper()} 형식")
    if m := _MEMO_TEXT.search(head):
        hit("memo", 1.5, f"메모체 표현 '{m.group(1)}'")
    if m := _REF_NAME.search(name):
        hit("reference", 3, f"파일명에 '{m.group(1)}'")
    if m := _REF_TEXT.search(head):
        hit("reference", 2.5, f"조문 구조 '{m.group(1)}'")
    if m := _EXT_PATH.search(path):
        hit("external", 3, f"경로에 '{m.group(1)}'")
    found_official = set(_OFFICIAL_TEXT.findall(head))
    if found_official:
        hit("official", min(3.0, 1.0 * len(found_official)), "공문 요소 " + ", ".join(sorted(found_official)[:3]))
    if m := _OFFICIAL_NAME.search(name):
        hit("official", 2, f"파일명에 '{m.group(1)}'")
    if ext in ("hwp", "hwpx", "pdf", "docx") and scores["memo"] < 3:
        hit("official", 1, f"{ext.upper()} 문서")
    if ext in ("xlsx", "xls", "xlsm", "csv") and scores["memo"] < 3:
        hit("official", 0.5, "업무 표 자료")

    kind = max(scores, key=lambda k: scores[k])
    best = scores[kind]
    if best < 1.5:
        return Classification("unknown", "판단 근거가 부족합니다.", 0.3)
    total = sum(scores.values()) or 1.0
    return Classification(kind, "; ".join(reasons[kind]), round(min(0.95, best / total + 0.2), 2))
