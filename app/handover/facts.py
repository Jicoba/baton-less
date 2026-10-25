"""자료에서 인수인계 단서 찾기(규칙): 일정 · 현안 · 연락처 · 역할(R&R).

AI 없이도 초안을 만들 수 있게 하는 바탕이다. AI 를 쓸 때도 이 결과를 근거 고르기와 확인용 힌트로 쓴다.
모든 단서는 원문 위치(문서 · 추출 단위 · 청크)를 함께 가진다 — 초안의 출처가 된다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Chunk, Document, PIIFinding, Segment
from ..pii.detector import TITLES, PIIDetector, plausible_name
from .dates import find_dates, sentence_around


@dataclass
class Fact:
    kind: str           # event | issue | contact | role
    document_id: int
    seg: int            # Segment.ord
    chunk_id: int | None
    label: str          # 원문 위치(쪽 · 표 행 · 셀)
    quote: str
    data: dict = field(default_factory=dict)


# ───────────────────────── 현안 · 불확실 표현 ─────────────────────────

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
_UNCERTAIN = re.compile(r"(것\s*같[음다]|듯(?:함|하다|\s)|추정|아마|미정|불확실|확인\s*필요|확인\s*요망|\?\s*$|\(\?\)|모르겠|일\s*수도|"
                        r"예상됨|가능성)")

ISSUE_LABELS = {"WAIT": "회신·결정 대기", "ACTION": "조치 필요", "ONGOING": "진행 중", "PLAN": "예정", "CHECK": "확인 필요",
                "RISK": "쟁점·위험"}


def issue_signal(text: str, has_deadline: bool = False) -> tuple[str, float, list[str]] | None:
    """(분류, 점수, 단서) — 현안으로 볼 만한 문장이 아니면 None."""
    score, cats, cues = 0.0, {}, []
    for rx, cat, w in _STATUS_RE:
        if m := rx.search(text):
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
    return max(cats, key=lambda k: cats[k]), round(score, 1), cues


def uncertainty_cues(text: str) -> list[str]:
    return [m.group(0).strip() for m in _UNCERTAIN.finditer(text)]


# ───────────────────────── 연락처 ─────────────────────────

_KV = re.compile(r"\s*([^:|]{1,12}?)\s*:\s*([^|]+)")
NAME_KEYS = ("성명", "이름", "성함", "담당자", "담당자명", "강사명", "강사", "대표자", "작성자", "수신자", "담당")
TITLE_KEYS = ("직위", "직급", "직책", "호칭", "직")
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
_SENT_END = re.compile(r"(?<=[가-힣a-zA-Z)][.!?])\s|\n")


def _key_in(key: str, keys) -> bool:
    k = key.strip().lower()
    return any(k == x or k.endswith(x) for x in keys)


def _contact_from_row(text: str) -> dict | None:
    """'기관: ○○교육원 | 성명: 박지훈 | 직위: 팀장 | 전화: ...' 형태(표 행)."""
    if "|" not in text and text.count(":") < 2:
        return None
    pairs = [(m.group(1).strip(), m.group(2).strip()) for m in _KV.finditer(text)]
    if len(pairs) < 2:
        return None
    c = {"name": "", "title": "", "org": "", "phones": [], "emails": [], "role": ""}
    roles = []
    for k, v in pairs:
        if not v or v in ("-", "미정"):
            continue
        if not c["name"] and _key_in(k, NAME_KEYS):
            first = v.split()[0]
            if re.fullmatch(r"[가-힣]{2,4}", first) and plausible_name(first):
                c["name"] = first
                if t := _TITLE_AFTER.match(v[len(first):].strip()):
                    c["title"] = t.group(1)
        elif _key_in(k, TITLE_KEYS) and len(v) <= 15:
            c["title"] = v
        elif _key_in(k, ORG_KEYS):
            c["org"] = v if not c["org"] else f"{c['org']} {v}"
        elif _key_in(k, PHONE_KEYS) and re.search(r"\d{3,}", v):
            c["phones"].append(v)
        elif _key_in(k, EMAIL_KEYS) and "@" in v:
            c["emails"].append(v)
        elif _key_in(k, ROLE_KEYS):
            roles.append(f"{k}: {v}")
    c["role"] = " · ".join(roles)[:120]
    return c if c["name"] else None


def _role_hint(text: str, start: int, end: int) -> str:
    """이름 주변 문장에서 무엇을 협의하는 사람인지 짧게 뽑는다(날짜의 마침표에서는 자르지 않는다)."""
    bounds = [m.end() for m in _SENT_END.finditer(text, 0, start)]
    left = bounds[-1] if bounds else 0
    nxt = _SENT_END.search(text, end)
    right = nxt.start() + 1 if nxt else len(text)
    sent = text[left:right].strip().lstrip("○·-•□), ").strip()
    if _ROLE_SKIP.search(sent) or not _ROLE_CUE.search(sent):
        return ""
    return sent[:120]


def extract_contacts(text: str, detector: PIIDetector, known: set[str]) -> list[dict]:
    if row := _contact_from_row(text):
        return [row]
    matches = detector.detect(text, known)
    persons = [m for m in matches if m.type == "PERSON"]
    if not persons:
        return []
    phones = [m for m in matches if m.type in ("PHONE", "MOBILE")]
    emails = [m for m in matches if m.type == "EMAIL"]
    out = []
    for i, p in enumerate(persons):
        nxt = persons[i + 1].start if i + 1 < len(persons) else len(text)
        prev = persons[i - 1].end if i > 0 else 0
        c = {"name": p.value, "title": "", "org": "", "phones": [], "emails": [], "role": ""}
        after = text[p.end:p.end + 40]
        if t := _TITLE_AFTER.match(after):
            c["title"] = t.group(1) if t.group(1) not in ("님", "씨", "드림", "올림") else ""
        elif ot := _ORG_TITLE_AFTER.match(after):  # '서민재 디지털역량팀장'
            c["title"], c["org"] = ot.group(1) + ot.group(2), ot.group(1)
        if (po := _PAREN_ORG.match(after)) and (re.search(ORG_SUFFIX, po.group(1)) or "(주)" in po.group(1)):
            c["org"] = po.group(1)
        if not c["org"] and (o := _ORG_BEFORE.search(text[max(prev, p.start - 25):p.start])):
            c["org"] = o.group(1)
        # 이 사람과 다음 사람 사이에 있는 연락처를 이 사람 것으로 본다(메일 머리글 '이름 <주소>' 포함).
        c["phones"] = [m.value for m in phones if p.end <= m.start < nxt]
        c["emails"] = [m.value for m in emails if p.end <= m.start < nxt]
        c["role"] = _role_hint(text, p.start, p.end)
        out.append(c)
    return out


def merge_contacts(items: list[tuple[dict, Fact]]) -> list[dict]:
    """같은 이름(또는 같은 이메일)을 하나로 합치고, 전화·이메일이 문서마다 다르면 충돌로 표시한다."""
    merged: dict[str, dict] = {}
    email_owner: dict[str, str] = {}
    for c, src in items:
        key = c["name"]
        for e in c["emails"]:
            key = email_owner.get(e, key)
        rec = merged.setdefault(key, {"name": c["name"], "title": "", "org": "", "phones": [], "emails": [], "roles": [],
                                      "sources": [], "phone_src": {}})
        rec["title"] = rec["title"] or c["title"]
        if c["org"] and (not rec["org"] or len(c["org"]) > len(rec["org"])):
            rec["org"] = c["org"]
        for ph in c["phones"]:
            norm = re.sub(r"\D", "", ph)
            if norm and norm not in [re.sub(r"\D", "", x) for x in rec["phones"]]:
                rec["phones"].append(ph)
            rec["phone_src"].setdefault(norm, src.label)
        for e in c["emails"]:
            if e.lower() not in [x.lower() for x in rec["emails"]]:
                rec["emails"].append(e)
            email_owner[e] = key
        if c["role"] and c["role"] not in rec["roles"]:
            rec["roles"].append(c["role"])
        rec["sources"].append(src)
    for rec in merged.values():
        conflicts = []
        # 사무실·휴대전화가 함께 있는 것은 충돌이 아니다.
        mobiles = [p for p in rec["phones"] if re.sub(r"\D", "", p).startswith("01")]
        offices = [p for p in rec["phones"] if p not in mobiles]
        for group in (mobiles, offices):
            if len(group) > 1:
                conflicts.append("전화번호가 문서마다 다릅니다: " + ", ".join(group))
        if len(rec["emails"]) > 1:
            conflicts.append("이메일이 문서마다 다릅니다: " + ", ".join(rec["emails"]))
        rec["conflicts"] = conflicts
        rec.pop("phone_src", None)
    return sorted(merged.values(), key=lambda r: (-len(r["sources"]), r["name"]))


# ───────────────────────── 역할(R&R) ─────────────────────────

_ROLE_ORG_KEYS = ("기관·부서", "기관", "부서", "주체", "소속", "기관명", "부서명", "담당 부서", "담당부서")
_ROLE_DUTY_KEYS = ("역할", "담당 업무", "담당업무", "기능", "임무", "역할 분담", "업무내용", "업무 내용")
_ROLE_VERB = re.compile(r"(주관|협조|소관|전담|총괄|위탁\s*운영|지원\s*담당|담당함|담당한다|담당하며)")
_ROLE_DUTY_VERB = re.compile(r"(주관|협조|소관|전담|총괄|운영|지원|담당|관리|배정|대관|연동|협의|점검)")
_ORG_TOKEN = re.compile(r"((?:\(주\)|㈜)?[가-힣A-Za-z0-9]{2,20}(?:팀|과|실|국|센터|청|처|단|위원회|사무국|재단|공단|공사|에듀|"
                        r"인재개발원|교육원))")
_ORG_STOP = {"담당과", "주관과", "해당과", "각과", "소관과"}


def extract_role(text: str) -> tuple[str, str] | None:
    """역할 분담표의 행('기관·부서: … | 역할: …') 또는 '○○과: … 협조' 같은 문장에서 (주체, 역할)을 뽑는다."""
    pairs = [(m.group(1).strip(), m.group(2).strip()) for m in _KV.finditer(text)] if "|" in text else []
    if pairs:
        org = next((v for k, v in pairs if _key_in(k, _ROLE_ORG_KEYS)), "")
        duty = next((v for k, v in pairs if _key_in(k, _ROLE_DUTY_KEYS)), "")
        return (org, duty) if org and duty else None
    kv = re.match(r"^\s*[○·-]?\s*([^:：]{2,30})\s*[:：]\s*(.+)$", text)
    if kv and _ORG_TOKEN.search(kv.group(1)) and not re.search(r"\d", kv.group(1)) and _ROLE_DUTY_VERB.search(kv.group(2)):
        return kv.group(1).strip(), kv.group(2).strip()[:160]
    verb = _ROLE_VERB.search(text)
    if not verb or "담당자" in text[max(0, verb.start() - 3):verb.end() + 1]:
        return None
    org = next((m.group(1) for m in _ORG_TOKEN.finditer(text[:verb.start()]) if m.group(1) not in _ORG_STOP), "")
    return (org, text.strip(" ○·-")[:160]) if org else None


# ───────────────────────── 프로젝트 전체 ─────────────────────────

def known_names(db: Session, project_id: int) -> set[str]:
    """개인정보 탐지에서 이름으로 확인된 값(연락처 묶기에 쓴다)."""
    rows = db.execute(select(Segment.text, PIIFinding.start, PIIFinding.end)
                      .join(PIIFinding, PIIFinding.segment_id == Segment.id)
                      .where(PIIFinding.project_id == project_id, PIIFinding.pii_type == "PERSON")).all()
    return {t[s:e] for t, s, e in rows if 2 <= e - s <= 4}


def collect(db: Session, project_id: int, kinds: dict[int, str]) -> dict[str, list[Fact]]:
    """프로젝트의 모든 추출 단위를 훑어 단서를 모은다(정규식이라 문서 수백 개도 몇 초)."""
    from ..pii.service import detector

    det = detector()
    names = known_names(db, project_id)
    ranges: dict[int, list[tuple[int, int, int]]] = {}
    for cid, did, a, b in db.execute(select(Chunk.id, Chunk.document_id, Chunk.seg_start, Chunk.seg_end)
                                     .where(Chunk.project_id == project_id)):
        ranges.setdefault(did, []).append((a, b, cid))

    def chunk_of(did: int, ord_: int) -> int | None:
        return next((cid for a, b, cid in ranges.get(did, []) if a <= ord_ <= b), None)

    out: dict[str, list[Fact]] = {"event": [], "issue": [], "contact": [], "role": []}
    rows = db.execute(select(Segment.document_id, Segment.ord, Segment.kind, Segment.text, Segment.label)
                      .join(Document, Document.id == Segment.document_id)
                      .where(Document.project_id == project_id, Document.status == "done")
                      .order_by(Document.rel_path, Segment.ord))
    for did, ord_, kind, text, label in rows:
        if not text or len(text) < 4:
            continue

        def fact(k: str, quote: str, data: dict) -> None:
            out[k].append(Fact(k, did, ord_, chunk_of(did, ord_), label, quote, data))

        dates = find_dates(text)
        if kind != "heading":  # '## 11월 전에' 같은 소제목은 일정이 아니다
            for dm in dates:
                if dm.is_doc_date:
                    continue
                fact("event", sentence_around(text, dm.start, dm.end), {
                    "month": dm.month or None, "day": dm.day, "year": dm.year, "part": dm.part,
                    "recurrence": dm.recurrence, "deadline": dm.deadline, "end_month": dm.end_month,
                    "end_day": dm.end_day, "display": dm.display(), "date_text": dm.text})
        for c in extract_contacts(text, det, names):
            if c["phones"] or c["emails"] or c["title"] or c["org"] or c["role"]:
                fact("contact", text[:300], c)
        if kind != "heading" and (sig := issue_signal(text, any(d.deadline for d in dates))):
            due = next((d for d in dates if d.deadline and not d.is_doc_date), None)
            fact("issue", text[:400], {"category": sig[0], "score": sig[1], "cues": sig[2],
                                       "deadline": due.display() if due else "", "deadline_text": due.text if due else ""})
        if kinds.get(did) != "reference" and (role := extract_role(text)):
            fact("role", text[:300], {"org": role[0], "duty": role[1]})
    return out
