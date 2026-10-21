"""연락처 추출(규칙): 이름 + 직위 + 소속 + 전화·이메일 + 협의 내용을 같은 문장·표 행에서 묶는다."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..pii.detector import TITLES, PIIDetector, plausible_name

_KV = re.compile(r"\s*([^:|]{1,12}?)\s*:\s*([^|]+)")
NAME_KEYS = ("성명", "이름", "성함", "담당자", "담당자명", "강사명", "강사", "대표자", "작성자", "수신자", "담당")
TITLE_KEYS = ("직위", "직급", "직책", "호칭")
ORG_KEYS = ("기관", "소속", "부서", "기관명", "부서명", "업체", "업체명", "회사", "팀", "기관·부서")
PHONE_KEYS = ("전화", "연락처", "전화번호", "휴대폰", "핸드폰", "내선", "tel")
EMAIL_KEYS = ("이메일", "메일", "e-mail", "email")
ROLE_KEYS = ("업무", "담당업무", "역할", "비고", "협의사항", "협의내용", "주요업무", "용건", "과정", "분야")
ORG_SUFFIX = r"(?:팀|과|실|국|센터|부|청|원|처|단|위원회|사무국|재단|공단|공사|협회|학교|구청|시청|도청|에듀|연구소|대학교)"
_ORG_BEFORE = re.compile(rf"((?:\(주\)|㈜)?[가-힣A-Za-z0-9○△□]{{2,20}}{ORG_SUFFIX})\s*$")
_TITLE_AFTER = re.compile(rf"^\s*({TITLES})")
_ORG_TITLE_AFTER = re.compile(r"^\s*([가-힣A-Za-z0-9]{1,12}?(?:팀|과|국|실|센터|소|원|본부|단))(장)(?![가-힣])")
_PAREN_ORG = re.compile(rf"^\s*(?:{TITLES})?\s*\(\s*((?:\(주\)|㈜)?[가-힣A-Za-z0-9]{{2,20}}?{ORG_SUFFIX}?)\s*[,)]")
_ROLE_CUE = re.compile(r"(협의|문의|요청|협조|섭외|대관|정산|계약|회신|제출|연동|추천|배정|지원|점검|위탁|강의|운영)")
_ROLE_SKIP = re.compile(r"(기안자|결재|검토\s*:|수신\s*:)")


@dataclass
class Contact:
    name: str
    title: str = ""
    org: str = ""
    phones: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    role: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "title": self.title, "org": self.org, "phones": self.phones,
                "emails": self.emails, "role": self.role}


def _key_in(key: str, keys) -> bool:
    k = key.strip().lower()
    return any(k == x or k.endswith(x) for x in keys)


def _from_kv_row(text: str) -> Contact | None:
    """'기관: ○○교육원 | 성명: 박지훈 | 직위: 팀장 | 전화: ...' 형태(표 행)."""
    if "|" not in text and text.count(":") < 2:
        return None
    pairs = [(m.group(1).strip(), m.group(2).strip()) for m in _KV.finditer(text)]
    if len(pairs) < 2:
        return None
    c = Contact(name="")
    roles = []
    for k, v in pairs:
        if not v or v in ("-", "미정"):
            continue
        if not c.name and _key_in(k, NAME_KEYS):
            first = v.split()[0]
            if re.fullmatch(r"[가-힣]{2,4}", first) and plausible_name(first):
                c.name = first
                rest = v[len(first):].strip()
                if t := _TITLE_AFTER.match(rest):
                    c.title = t.group(1)
        elif _key_in(k, TITLE_KEYS):
            c.title = v
        elif _key_in(k, ORG_KEYS):
            c.org = v if not c.org else f"{c.org} {v}"
        elif _key_in(k, PHONE_KEYS) and re.search(r"\d{3,}", v):
            c.phones.append(v)
        elif _key_in(k, EMAIL_KEYS) and "@" in v:
            c.emails.append(v)
        elif _key_in(k, ROLE_KEYS):
            roles.append(f"{k}: {v}")
    c.role = " · ".join(roles)[:120]
    return c if c.name else None


def extract_contacts(text: str, detector: PIIDetector) -> list[Contact]:
    kv = _from_kv_row(text)
    if kv:
        return [kv]
    matches = detector.detect(text)
    persons = [m for m in matches if m.type == "PERSON"]
    if not persons:
        return []
    phones = [m for m in matches if m.type in ("PHONE", "MOBILE")]
    emails = [m for m in matches if m.type == "EMAIL"]
    out: list[Contact] = []
    for i, p in enumerate(persons):
        nxt = persons[i + 1].start if i + 1 < len(persons) else len(text)
        prev = persons[i - 1].end if i > 0 else 0
        c = Contact(name=p.value)
        after = text[p.end:p.end + 40]
        if t := _TITLE_AFTER.match(after):
            c.title = t.group(1) if t.group(1) not in ("님", "씨", "드림", "올림") else ""
        elif ot := _ORG_TITLE_AFTER.match(after):  # '서민재 디지털역량팀장'
            c.title = ot.group(1) + ot.group(2)
            c.org = ot.group(1)
        if po := _PAREN_ORG.match(after):  # '정민호 팀장((주)가온에듀, 010-…)'
            if re.search(ORG_SUFFIX, po.group(1)) or "(주)" in po.group(1):
                c.org = po.group(1)
        if not c.org and (o := _ORG_BEFORE.search(text[max(prev, p.start - 25):p.start])):
            c.org = o.group(1)
        # 이 사람과 다음 사람 사이에 있는 연락처를 이 사람 것으로 본다.
        c.phones = [m.value for m in phones if p.end <= m.start < nxt]
        # 메일 머리글 '박지훈 <park@...>' 처럼 이메일이 이름 바로 뒤 꺾쇠 안에 있는 경우도 포함된다.
        c.emails = [m.value for m in emails if p.end <= m.start < nxt]
        c.role = _role_hint(text, p.start, p.end)
        out.append(c)
    return out


def _role_hint(text: str, start: int, end: int) -> str:
    """이름 주변 문장에서 무엇을 협의하는 사람인지 짧게 뽑는다."""
    # 날짜('2026. 6. 26.')의 마침표가 아닌 문장 끝에서만 자른다.
    bounds = [m.end() for m in _SENT_END.finditer(text, 0, start)]
    left = bounds[-1] if bounds else 0
    nxt = _SENT_END.search(text, end)
    right = nxt.start() + 1 if nxt else len(text)
    sent = text[left:right].strip().lstrip("○·-•□), ").strip()
    if _ROLE_SKIP.search(sent) or not _ROLE_CUE.search(sent):
        return ""
    return sent[:120]


_SENT_END = re.compile(r"(?<=[가-힣a-zA-Z)][.!?])\s|\n")


def merge_contacts(items: list[tuple[Contact, dict]]) -> list[dict]:
    """같은 이름(또는 같은 이메일)을 하나로 합치고, 전화·이메일이 서로 다르면 충돌로 표시한다.

    items: [(Contact, 출처 정보 dict)]
    """
    merged: dict[str, dict] = {}
    email_owner: dict[str, str] = {}
    for c, src in items:
        key = c.name
        for e in c.emails:
            if e in email_owner:
                key = email_owner[e]
        rec = merged.setdefault(key, {"name": c.name, "title": "", "org": "", "phones": [], "emails": [], "roles": [],
                                      "sources": [], "phone_sources": {}})
        rec["title"] = rec["title"] or c.title
        if c.org and (not rec["org"] or len(c.org) > len(rec["org"])):
            rec["org"] = c.org
        for ph in c.phones:
            norm = re.sub(r"\D", "", ph)
            if norm and norm not in [re.sub(r"\D", "", x) for x in rec["phones"]]:
                rec["phones"].append(ph)
            rec["phone_sources"].setdefault(norm, src.get("label", ""))
        for e in c.emails:
            if e.lower() not in [x.lower() for x in rec["emails"]]:
                rec["emails"].append(e)
            email_owner[e] = key
        if c.role and c.role not in rec["roles"]:
            rec["roles"].append(c.role)
        rec["sources"].append(src)
    for rec in merged.values():
        conflicts = []
        if len(rec["phones"]) > 1:
            # 사무실·휴대전화가 함께 있는 것은 충돌이 아니다.
            mobiles = [p for p in rec["phones"] if re.sub(r"\D", "", p).startswith("01")]
            offices = [p for p in rec["phones"] if p not in mobiles]
            for group in (mobiles, offices):
                if len(group) > 1:
                    where = []
                    for p in group:
                        src_label = rec["phone_sources"].get(re.sub(r"\D", "", p), "")
                        where.append(f"{p}({src_label})" if src_label else p)
                    conflicts.append("전화번호가 문서마다 다릅니다: " + ", ".join(where))
        if len(rec["emails"]) > 1:
            conflicts.append("이메일이 문서마다 다릅니다: " + ", ".join(rec["emails"]))
        rec["conflicts"] = conflicts
        rec.pop("phone_sources", None)
    return sorted(merged.values(), key=lambda r: (-len(r["sources"]), r["name"]))
