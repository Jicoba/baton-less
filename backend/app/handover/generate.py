"""인수인계서 초안 생성: 섹션별 근거 선별 → (AI | 규칙) 항목 작성 → 인용 검증 → 플래그.

- 규칙 모드: 추출된 일정·연락처·현안·역할과 원문 문장을 그대로 항목으로 만든다(AI 호출 없음).
- AI 모드: 섹션마다 근거(E1…En)를 붙여 LLM 에 보내고 JSON 으로 받는다. 연락처·주요 문서는 정확성을 위해 항상 규칙으로 만든다.
- 모든 항목에는 출처(문서·위치·인용문)가 붙고, 숫자·날짜가 원문과 다르면 'unverified' 로 표시한다.
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analyze.classify import KIND_LABELS
from ..analyze.contacts import Contact, merge_contacts
from ..analyze.issues import CATEGORY_LABELS
from ..config import SectionTemplate, Settings
from ..db import SessionLocal
from ..index.search import Hit, hybrid_search
from ..index.tokenize import tokens
from ..llm.gateway import call_llm
from ..models import Chunk, Document, Fact, Project, Segment
from ..services.runtime import get_embedder
from .prompts import SECTION_HINTS, SYSTEM_DRAFT, build_draft_user, draft_schema
from .verify import best_quote, certainty_from, overlap_score, unsupported_facts

log = logging.getLogger(__name__)

RULE_ONLY_SECTIONS = {"contacts", "documents"}
KIND_WEIGHTS = {
    "overview": {"official": 1.3, "reference": 1.1, "memo": 0.8},
    "schedule": {"official": 1.2, "memo": 1.0, "email": 1.0},
    "issues": {"official": 1.1, "memo": 1.1, "email": 1.3},
    "roles": {"official": 1.2},
    "tips": {"memo": 1.6, "official": 0.9},
}
_TIP_CUE = re.compile(r"(주의|유의|꼭|반드시|팁|노하우|실수|잊지|챙길|챙겨|중요|권장|요령|조심|미리)")
_OVERVIEW_CUE = re.compile(r"(목적|개요|근거|배경|사업명|사업\s*기간|예산|추진\s*방향|교육\s*대상|대상|규모|담당\s*업무|운영\s*방식|과정)")
_SCHEDULE_ROW = re.compile(r"^(시기|월|일자|날짜|일정)\s*:")
RECURRENCE_LABEL = {"yearly": "매년", "monthly": "매월", "quarterly": "분기", "half": "반기", "weekly": "매주", "once": ""}


@dataclass
class Evidence:
    eid: str
    chunk_id: int
    document_id: int
    filename: str
    label: str
    doc_kind: str
    text: str
    doc_title: str = ""

    def header(self) -> str:
        return f"[{self.eid}] ({KIND_LABELS.get(self.doc_kind, '미분류')}) {self.filename} · {self.label}"


@dataclass
class DraftItem:
    text: str
    origin: str = "rule"
    certainty: str = "medium"
    flags: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    citations: list[dict] = field(default_factory=list)


@dataclass
class DraftSection:
    key: str
    title: str
    items: list[DraftItem]
    generated_by: str = "rules"
    notice: str = ""


# ───────────────────────────── 근거 수집 ─────────────────────────────

def _project_info(p: Project) -> str:
    rows = [("기관", p.org), ("부서", p.dept), ("담당 업무", p.task_name or p.name), ("전임자", p.predecessor),
            ("후임자", p.successor), ("인수인계 기준일", p.handover_date.isoformat() if p.handover_date else "")]
    return "\n".join(f"- {k}: {v}" for k, v in rows if v)


def _chunk_rows(db: Session, chunk_ids: list[int]) -> dict[int, tuple[Chunk, Document]]:
    if not chunk_ids:
        return {}
    rows = db.execute(select(Chunk, Document).join(Document, Document.id == Chunk.document_id).where(Chunk.id.in_(chunk_ids))).all()
    return {c.id: (c, d) for c, d in rows}


def gather_evidence(db: Session, settings: Settings, project: Project, tmpl: SectionTemplate,
                    facts: dict[str, list[Fact]], embedder) -> list[Evidence]:
    limit = settings.index.evidence_per_section
    query = " ".join(tmpl.queries) + " " + (project.task_name or "")
    hits: list[Hit] = hybrid_search(db, project.id, query, embedder, limit=limit, kind_weight=KIND_WEIGHTS.get(tmpl.key))
    chunk_ids = [h.chunk_id for h in hits]
    # 섹션에 맞는 규칙 추출 결과의 청크를 앞쪽에 둔다.
    fact_kind = {"schedule": "event", "issues": "issue", "roles": "role", "contacts": "contact"}.get(tmpl.key)
    if fact_kind:
        fs = facts.get(fact_kind, [])
        if fact_kind == "issue":
            fs = sorted(fs, key=lambda f: -f.data.get("score", 0))
        extra = [f.chunk_id for f in fs if f.chunk_id]
        chunk_ids = list(dict.fromkeys(extra[: limit * 2] + chunk_ids))
    rows = _chunk_rows(db, chunk_ids)
    out: list[Evidence] = []
    total = 0
    for cid in chunk_ids:
        if cid not in rows:
            continue
        c, d = rows[cid]
        text = c.text[:1200]
        if total + len(text) > settings.index.max_evidence_chars:
            break
        total += len(text)
        out.append(Evidence(f"E{len(out) + 1}", c.id, d.id, d.filename, c.label, d.doc_kind, text, d.title))
    return out


def _cite(ev: Evidence, statement: str) -> dict:
    return {"chunk_id": ev.chunk_id, "document_id": ev.document_id, "label": f"{ev.filename} · {ev.label}",
            "quote": best_quote(statement, ev.text), "verified": True, "doc_kind": ev.doc_kind}


def _cite_fact(f: Fact, filename: str, doc_kind: str) -> dict:
    return {"chunk_id": f.chunk_id, "document_id": f.document_id, "label": f"{filename} · {f.label}",
            "quote": f.quote[:220], "verified": True, "doc_kind": doc_kind}


# ───────────────────────────── 규칙 기반 항목 ─────────────────────────────

def _similar(a: str, b: str) -> float:
    return max(overlap_score(a, b), overlap_score(b, a))


def rules_schedule(facts: list[Fact], docs: dict[int, Document]) -> list[DraftItem]:
    items: list[DraftItem] = []
    events = sorted(facts, key=lambda f: (f.data.get("month") or 13, f.data.get("day") or 15))
    for f in events:
        d = f.data
        if not d.get("month") and d.get("recurrence") not in ("weekly", "monthly", "quarterly"):
            continue
        doc = docs.get(f.document_id)
        if doc and doc.doc_kind == "reference" and not d.get("deadline"):
            continue  # 참고자료(법령·지침)의 날짜는 마감 규정만 일정으로 쓴다.
        title = clean_row(d.get("title", ""))
        if not title:
            continue
        if doc and re.match(r"^(일시|일자)\s*:", title):
            # 회의록 머리의 '일시: 2026. 8. 25.(화) 14:00 / 장소: …' 는 문서 제목으로 보여 준다.
            title = f"{doc.title} ({title.split('/')[0].strip()})"
        cite = _cite_fact(f, doc.filename, doc.doc_kind) if doc else None
        same = lambda it: (it.data.get("month"), it.data.get("day"), it.data.get("end_day")) == (d.get("month"), d.get("day"), d.get("end_day"))
        if d.get("day"):
            # 같은 날짜(기간)면서 비슷한 일, 또는 같은 기간이 명시된 일은 하나로 합친다.
            dup = next((it for it in items if same(it) and (d.get("end_day") or _similar(it.text, title) >= 0.45)), None)
        else:
            # 월만 있는 같은 문장(예: 분기 보고 3·6·9·12월)은 달 목록으로 묶는다.
            dup = next((it for it in items if not it.data.get("day") and (it.text == title or _similar(it.text, title) >= 0.8)), None)
            if dup is not None:
                months = dup.data.setdefault("months", [dup.data.get("month")])
                if d.get("month") not in months:
                    months.append(d.get("month"))
                dup.data["display"] = _months_display(months, dup.data.get("recurrence", "once"), dup.data.get("part", ""))
        if dup is not None:
            if cite and all(c["label"] != cite["label"] for c in dup.citations):
                dup.citations.append(cite)
            continue
        items.append(DraftItem(
            text=title, certainty="high" if d.get("day") else "medium",
            data={**{k: d.get(k) for k in ("month", "day", "year", "part", "recurrence", "deadline", "end_month", "end_day", "display")},
                  "title": title, "doc_title": doc.title if doc else ""},
            citations=[cite] if cite else [],
        ))
    flag_date_conflicts(items)
    return items[:60]


_ROW_KEY = re.compile(r"^\s*([^:|]{1,12}?)\s*:\s*")
_MONTH_ONLY = re.compile(r"^\s*(\d{1,2}\s*월|매년|매월|분기|상반기|하반기)\s*$")


def clean_row(title: str) -> str:
    """표 행 '시기: 1월 | 주요 내용: … | 담당: …' 을 '… · 담당' 형태로 줄인다(시기는 따로 표시)."""
    title = re.sub(r"\s+", " ", title).strip()
    title = re.sub(r"^\s*(?:\d{1,2}\.\s+)?[-*]?\s*\[\s\]\s*", "", title)
    title = re.sub(r"^\s*(?:\d{1,2}\.\s+)?[-*]?\s*\[[xX]\]\s*", "(완료) ", title)
    title = re.sub(r"\s*끝\.?\s*$", "", title)
    if "|" not in title:
        return re.sub(r"^(?:\d{1,2}\.\s+|[○•·\-□※]\s*)", "", title).strip()
    parts = []
    for cell in title.split("|"):
        cell = cell.strip()
        key = _ROW_KEY.match(cell)
        value = cell[key.end():].strip() if key else cell
        if not value or value == "-" or _MONTH_ONLY.match(value):
            continue
        if key and key.group(1) in ("월", "시기", "구분", "일자", "날짜", "기간") and re.search(r"\d", value) and len(value) <= 14:
            continue
        parts.append(value)
    return " · ".join(parts)


def _months_display(months: list[int], rec: str, part: str) -> str:
    ms = "·".join(str(m) for m in sorted(m for m in months if m))
    label = {"quarterly": " (분기)", "half": " (반기)", "yearly": " (매년)"}.get(rec, "")
    return f"{ms}월{(' ' + part) if part else ''}{label}"


# 충돌 판정에서 빼는 일반 낱말(행정 문서에 흔해 같은 일을 가리키는 단서가 못 됨)
_ANCHOR_STOP = {
    "교육", "하반기", "상반기", "운영", "추진", "계획", "담당", "확인", "회신", "까지", "예정", "필요", "주요", "내용", "시기",
    "업무", "결과", "보고", "공무원", "역량강화", "제출", "협조", "요청", "일정", "완료", "조치", "점검", "따라", "바랍", "주시",
    "하여", "여부", "가능", "경우", "대체", "시작", "이후", "이전", "기간", "부터", "관련", "사항", "문의", "안내", "공문",
    "검토", "작성", "준비", "실시", "진행", "처리", "기한", "마감", "주시기", "바랍니다", "드리겠습니다", "합니다",
    "문서번호", "문서", "시행일자", "시행", "수신", "붙임", "양식", "제목", "기안자", "기안",
}


_PARTICLE = re.compile(r"(에서|으로|까지|부터|을|를|은|는|이|가|의|에|로|와|과|도|만)$")


def _anchor_tokens(it: DraftItem) -> set[str]:
    """충돌 판정용 핵심 낱말: 조사를 떼고, 긴 낱말은 앞 두 글자(예: '대관일정'→'대관')도 함께 쓴다."""
    out: set[str] = set()
    for w in re.findall(r"[가-힣]{2,}", f"{it.text} {it.data.get('doc_title', '')}"):
        w = _PARTICLE.sub("", w) if len(w) > 2 else w
        if len(w) >= 2 and w not in _ANCHOR_STOP:
            out.add(w)
        if len(w) >= 3 and w[:2] not in _ANCHOR_STOP:
            out.add(w[:2])
    return out


def flag_date_conflicts(items: list[DraftItem]) -> None:
    """같은 달의 같은 일(드문 핵심 낱말 공유)인데 문서마다 날짜가 다르면 서로에게 충돌 표시를 한다.

    예) 대관 확정 기한: 공문 10월 31일 ↔ 메일·메모 10월 28일
    """
    dated = [it for it in items if it.data.get("month") and it.data.get("day")]
    anchors = {id(it): _anchor_tokens(it) for it in dated}
    df: dict[str, int] = {}
    for toks in anchors.values():
        for t in toks:
            df[t] = df.get(t, 0) + 1
    rare_limit = max(5, len(dated) // 5)
    docs_of = {id(it): {c.get("document_id") for c in it.citations} for it in dated}
    for i, a in enumerate(dated):
        for b in dated[i + 1:]:
            if a.data["month"] != b.data["month"] or a.data["day"] == b.data["day"]:
                continue
            if a.data.get("year") and b.data.get("year") and a.data["year"] != b.data["year"]:
                continue
            if docs_of[id(a)] & docs_of[id(b)]:
                continue  # 같은 문서 안의 서로 다른 일정
            # 실제 날짜(예: 1. 15. 수립)와 마감(1. 31.까지)은 충돌이 아니다. 둘 다 기한일 때만 비교한다.
            if not (a.data.get("deadline") and b.data.get("deadline")):
                continue
            shared = {t for t in anchors[id(a)] & anchors[id(b)] if df.get(t, 0) <= rare_limit}
            if len(shared) < 2:  # 핵심 낱말이 둘 이상 겹쳐야 같은 일로 본다(예: '대강당'+'대관')
                continue
            for x, y in ((a, b), (b, a)):
                if "conflict" not in x.flags:
                    x.flags.append("conflict")
                src = y.citations[0]["label"] if y.citations else "다른 문서"
                note = f"{src}에는 {y.data['month']}월 {y.data['day']}일로 되어 있음"
                if note not in x.data.setdefault("conflicts", []):
                    x.data["conflicts"].append(note)


def rules_issues(facts: list[Fact], docs: dict[int, Document]) -> list[DraftItem]:
    items: list[DraftItem] = []
    for f in sorted(facts, key=lambda x: -x.data.get("score", 0)):
        doc = docs.get(f.document_id)
        quote = re.sub(r"\s+", " ", f.quote).strip()
        quote = re.sub(r"^(?:[-*•○□※]|\d{1,2}[.)])\s*", "", quote)
        quote = re.sub(r"^\[\s\]\s*", "할 일(미완료): ", quote)
        quote = re.sub(r"\s*끝\.?\s*$", "", quote)
        if any(_similar(quote, it.data.get("quote", "")) >= 0.7 for it in items):
            continue
        cat = f.data.get("category", "")
        if "|" in quote:  # 표 행은 빈 칸('-')을 빼고 줄인다.
            quote = " | ".join(c.strip() for c in quote.split("|") if c.strip() and not c.strip().endswith((": -", ":")))
        text = quote if len(quote) <= 200 else quote[:200] + "…"
        due_text = f.data.get("deadline_text", "")
        if f.data.get("deadline") and f.data["deadline"] not in text and (not due_text or due_text not in text):
            text += f" (기한: {f.data['deadline']})"
        items.append(DraftItem(text=text, certainty="medium", data={"category": cat, "category_label": CATEGORY_LABELS.get(cat, ""),
                                                                    "deadline": f.data.get("deadline", ""), "quote": quote},
                               citations=[_cite_fact(f, doc.filename, doc.doc_kind)] if doc else []))
        if len(items) >= 15:
            break
    return items


def rules_roles(facts: list[Fact], docs: dict[int, Document]) -> list[DraftItem]:
    items: list[DraftItem] = []
    seen: set[tuple[str, str]] = set()
    # 역할 분담표(표 행)를 문장보다 먼저 쓴다.
    for f in sorted(facts, key=lambda x: -x.confidence):
        org, duty = f.data.get("org", ""), f.data.get("duty", "")
        duty = re.sub(rf"^\s*{re.escape(org)}\s*[:：]\s*", "", duty).strip()
        key = (org, duty[:20])
        if key in seen or any(o == org and _similar(duty, d) >= 0.5 for o, d in seen):
            continue
        seen.add(key)
        doc = docs.get(f.document_id)
        items.append(DraftItem(text=f"{org}: {duty}", data={"org": org},
                               citations=[_cite_fact(f, doc.filename, doc.doc_kind)] if doc else []))
        if len(items) >= 15:
            break
    return items


def rules_contacts(facts: list[Fact], docs: dict[int, Document], predecessor: str = "") -> list[DraftItem]:
    pairs = []
    for f in facts:
        d = f.data
        c = Contact(name=d.get("name", ""), title=d.get("title", ""), org=d.get("org", ""),
                    phones=d.get("phones", []), emails=d.get("emails", []), role=d.get("role", ""))
        pairs.append((c, {"fact_id": f.id, "document_id": f.document_id, "chunk_id": f.chunk_id, "label": f.label, "quote": f.quote}))
    items: list[DraftItem] = []
    for rec in merge_contacts(pairs):
        if predecessor and rec["name"] and rec["name"] in predecessor:
            continue  # 전임자 본인은 연락망에서 뺀다
        head = " ".join(x for x in (rec["name"], rec["title"]) if x)
        if rec["org"]:
            head += f" · {rec['org']}"
        contact = ", ".join(rec["phones"] + rec["emails"])
        text = head + (f" ({contact})" if contact else "")
        if rec["roles"]:
            role = re.sub(r"\(담당[^)]*\)?", "", rec["roles"][0]).strip(" ,")
            text += f" — {role[:110]}"
        cites = []
        for src in rec["sources"][:4]:
            doc = docs.get(src["document_id"])
            if doc:
                cites.append({"chunk_id": src["chunk_id"], "document_id": src["document_id"], "label": f"{doc.filename} · {src['label']}",
                              "quote": src["quote"][:220], "verified": True, "doc_kind": doc.doc_kind})
        flags = ["conflict"] if rec["conflicts"] else []
        items.append(DraftItem(text=text, certainty="high" if contact else "medium", flags=flags,
                               data={**{k: rec[k] for k in ("name", "title", "org", "phones", "emails", "roles")}, "conflicts": rec["conflicts"]},
                               citations=cites))
    return items[:40]


def rules_documents(db: Session, project_id: int) -> list[DraftItem]:
    order = {"official": 0, "reference": 1, "email": 2, "memo": 3, "external": 4, "unknown": 5}
    docs = list(db.scalars(select(Document).where(Document.project_id == project_id, Document.extract_status == "done")))
    docs.sort(key=lambda d: (order.get(d.doc_kind, 9), -(d.doc_date.toordinal() if d.doc_date else 0)))
    items = []
    for d in docs[:40]:
        first = db.scalar(select(Chunk).where(Chunk.document_id == d.id).order_by(Chunk.ord).limit(1))
        source = (d.meta or {}).get("date_source", "")
        date = "" if not d.doc_date else (f", 수정일 {d.doc_date.isoformat()}" if source == "mtime" else f", {d.doc_date.isoformat()}")
        text = f"{d.title} — {d.rel_path} ({KIND_LABELS.get(d.doc_kind, '미분류')}{date})"
        cites = [{"chunk_id": first.id if first else None, "document_id": d.id, "label": f"{d.filename} · {first.label if first else ''}",
                  "quote": (first.text[:200] if first else ""), "verified": True, "doc_kind": d.doc_kind}]
        items.append(DraftItem(text=text, certainty="high", data={"document_id": d.id, "rel_path": d.rel_path, "doc_kind": d.doc_kind}, citations=cites))
    return items


# 문장 경계: '…다.', 글자 뒤 마침표. '2026. 1. 15.' 같은 날짜의 마침표에서는 자르지 않는다.
_SENT_BOUNDARY = re.compile(r"(?<=다\.)\s+|(?<=[가-힣a-zA-Z)][.!?])\s+")
_HEADER_ROW = re.compile(r"^[^:]*\|[^:]*$")  # 'a | b | c' 처럼 값 없이 이름만 있는 표 머리행


_ITEM_PREFIX = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•·○□※]|\[[ xX]\])\s*")


def _candidate_lines(text: str, split_sentences: bool = True) -> list[tuple[str, str, bool]]:
    """(줄, 바로 위 소제목, 목록 항목 여부) 목록. 표 머리행·일정표 행·너무 짧은 줄은 뺀다."""
    out, heading = [], ""
    for raw in text.split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        if raw.startswith(("□", "■", "#")) or (len(raw) <= 20 and not raw.endswith((".", "다"))):
            heading = raw.strip("□■# ")
            continue
        if _HEADER_ROW.match(raw) or _SCHEDULE_ROW.match(raw):
            continue
        is_item = bool(_ITEM_PREFIX.match(raw))
        parts = _SENT_BOUNDARY.split(raw) if split_sentences and "|" not in raw else [raw]
        for p in parts:
            p = _ITEM_PREFIX.sub("", p).strip()
            if 8 <= len(p) <= 260:
                out.append((p, heading, is_item))
    return out


def rules_from_evidence(evidence: list[Evidence], cue: re.Pattern | None, max_items: int = 6,
                        prefer_kind: str | None = None, split_sentences: bool = True,
                        min_cue_items: int = 2) -> list[DraftItem]:
    """근거 청크에서 단서가 있는 문장을 골라 항목으로 만든다(개요·유의사항·사용자 정의 섹션)."""
    cands: list[tuple[float, str, Evidence, bool]] = []
    for ev in evidence:
        for line, heading, is_item in _candidate_lines(ev.text, split_sentences and ev.doc_kind != "memo"):
            score = 1.0
            line_cue = bool(cue and cue.search(line))
            if line_cue:
                score += 2
            elif cue and heading and cue.search(heading):  # '□ 추진 목적' 아래 문장
                score += 1.5
                line_cue = True
            if prefer_kind and ev.doc_kind == prefer_kind:
                score += 1
                # 메모는 번호·글머리 목록 항목만 쓴다(제목·인사말 제외).
                if ev.doc_kind == "memo" and is_item:
                    line_cue = True
            score -= int(ev.eid[1:]) * 0.05  # 검색 순위
            cands.append((score, line, ev, line_cue))
    cands.sort(key=lambda x: -x[0])
    items: list[DraftItem] = []
    for score, line, ev, line_cue in cands:
        if cue and not line_cue and len(items) >= min_cue_items:
            continue
        if any(_similar(line, it.text) >= 0.6 for it in items):
            continue
        items.append(DraftItem(text=line, citations=[_cite(ev, line)]))
        if len(items) >= max_items:
            break
    return items


# ───────────────────────────── AI 항목 ─────────────────────────────

def _evidence_block(evidence: list[Evidence]) -> str:
    return "\n\n".join(f"{ev.header()}\n{ev.text}" for ev in evidence)


def _schedule_hints(items: list[DraftItem]) -> str:
    lines = []
    for it in items[:40]:
        d = it.data
        lines.append(f"- {d.get('display') or ''}: {it.text[:80]}")
    return "\n".join(lines)


def llm_items(data: dict, evidence: list[Evidence], section_key: str) -> list[DraftItem]:
    by_id = {ev.eid: ev for ev in evidence}
    items: list[DraftItem] = []
    for raw in (data or {}).get("items", []) or []:
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        ids = [str(e).strip().strip("[]") for e in raw.get("evidence", []) or []]
        cited = [by_id[i] for i in ids if i in by_id]
        flags: list[str] = []
        detail: dict = {}
        if not cited:
            flags.append("unverified")
            detail["unverified"] = "근거 번호가 없거나 잘못되었습니다."
        else:
            missing = unsupported_facts(text, [c.text for c in cited])
            if missing:
                flags.append("unverified")
                detail["unverified"] = "근거에서 확인되지 않는 값: " + ", ".join(missing[:5])
        if cited and all(c.doc_kind == "memo" for c in cited):
            flags.append("memo_only")
        certainty, cues = certainty_from(text, [c.text for c in cited], raw.get("certainty", "medium"))
        if certainty == "low" or cues:
            flags.append("uncertain")
            if cues:
                detail["uncertain"] = "불확실 표현: " + ", ".join(cues)
        item_data = {**detail}
        if section_key == "schedule":
            month, day = int(raw.get("month") or 0), int(raw.get("day") or 0)
            rec = raw.get("recurrence", "once")
            item_data.update({"month": month or None, "day": day or None, "recurrence": "once" if rec == "none" else rec,
                              "display": _display(month, day, rec), "title": text,
                              "deadline": "까지" in text or "마감" in text,
                              "doc_title": " ".join(dict.fromkeys(c.doc_title for c in cited))})
        items.append(DraftItem(text=text, origin="llm", certainty=certainty, flags=flags, data=item_data,
                               citations=[_cite(c, text) for c in cited]))
    if section_key == "schedule":
        items.sort(key=lambda it: (it.data.get("month") or 13, it.data.get("day") or 15))
        flag_date_conflicts(items)
    return items


def _display(month: int, day: int, rec: str) -> str:
    if not month:
        return RECURRENCE_LABEL.get(rec, "")
    s = f"{RECURRENCE_LABEL.get(rec, '')} {month}월".strip()
    return f"{s} {day}일" if day else s


# ───────────────────────────── 전체 생성 ─────────────────────────────

def _memo_flags(items: list[DraftItem], check_uncertain: bool = True) -> None:
    for it in items:
        if it.citations and all(c.get("doc_kind") == "memo" for c in it.citations) and "memo_only" not in it.flags:
            it.flags.append("memo_only")
        if not check_uncertain:
            continue
        texts = [c.get("quote", "") for c in it.citations]
        certainty, cues = certainty_from(it.text, texts, it.certainty)
        if cues and "uncertain" not in it.flags:
            it.flags.append("uncertain")
            it.data["uncertain"] = "불확실 표현: " + ", ".join(cues)
            it.certainty = "low"


def build_rules_section(db: Session, tmpl: SectionTemplate, project: Project, facts: dict[str, list[Fact]],
                        docs: dict[int, Document], evidence: list[Evidence]) -> list[DraftItem]:
    key = tmpl.key
    if key == "schedule":
        items = rules_schedule(facts.get("event", []), docs)
    elif key == "issues":
        items = rules_issues(facts.get("issue", []), docs)
    elif key == "roles":
        items = rules_roles(facts.get("role", []), docs)
    elif key == "contacts":
        items = rules_contacts(facts.get("contact", []), docs, project.predecessor)
    elif key == "documents":
        items = rules_documents(db, project.id)
    elif key == "overview":
        official = [e for e in evidence if e.doc_kind in ("official", "reference")] or evidence
        items = rules_from_evidence(official, _OVERVIEW_CUE, 6, prefer_kind="official", min_cue_items=6)
    elif key == "tips":
        memos = [e for e in evidence if e.doc_kind == "memo"] or evidence
        items = rules_from_evidence(memos, _TIP_CUE, 8, prefer_kind="memo", split_sentences=False, min_cue_items=0)
    else:
        cue = re.compile("|".join(map(re.escape, tmpl.queries))) if tmpl.queries else None
        items = rules_from_evidence(evidence, cue, 6)
    if key != "documents":
        _memo_flags(items, check_uncertain=key != "contacts")
    return items


def generate_draft(db: Session, settings: Settings, project: Project, mode: str = "auto", profile: str | None = None,
                   progress=None) -> list[DraftSection]:
    progress = progress or (lambda p, m: None)
    embedder = get_embedder(db)
    facts: dict[str, list[Fact]] = {}
    for f in db.scalars(select(Fact).where(Fact.project_id == project.id)):
        facts.setdefault(f.kind, []).append(f)
    docs = {d.id: d for d in db.scalars(select(Document).where(Document.project_id == project.id))}
    names = sorted({f.data.get("name") for f in facts.get("contact", []) if f.data.get("name")})
    info = _project_info(project)

    prepared = []
    for i, tmpl in enumerate(settings.handover.sections):
        progress(0.05 + 0.3 * i / len(settings.handover.sections), f"근거 수집: {tmpl.title}")
        evidence = gather_evidence(db, settings, project, tmpl, facts, embedder)
        rule_items = build_rules_section(db, tmpl, project, facts, docs, evidence)
        prepared.append((tmpl, evidence, rule_items))

    def run_llm(entry):
        tmpl, evidence, rule_items = entry
        if mode == "rules" or tmpl.key in RULE_ONLY_SECTIONS or not evidence:
            return DraftSection(tmpl.key, tmpl.title, rule_items, "rules")
        hints = _schedule_hints(rule_items) if tmpl.key == "schedule" else ""
        user = build_draft_user(info, tmpl.title, tmpl.guide, SECTION_HINTS.get(tmpl.key, ""), _evidence_block(evidence), hints)
        local_db = SessionLocal()
        try:
            res = call_llm(local_db, f"draft:{tmpl.key}", SYSTEM_DRAFT, user, draft_schema(), project.id, profile, known_names=names)
        except Exception as e:  # 한도 초과 등: 규칙 결과로 대체
            log.warning("섹션 %s AI 생성 실패: %s", tmpl.key, e)
            return DraftSection(tmpl.key, tmpl.title, rule_items, "rules", notice=str(e))
        finally:
            local_db.close()
        if res.is_rules or not isinstance(res.data, dict):
            return DraftSection(tmpl.key, tmpl.title, rule_items, "rules", notice=res.notice)
        items = llm_items(res.data, evidence, tmpl.key)
        notice = res.data.get("missing", "") if not items else ""
        if not items:
            items = rule_items
        _memo_flags(items)
        return DraftSection(tmpl.key, tmpl.title, items, f"{res.profile}:{res.model}", notice=notice)

    progress(0.4, "초안 작성 중" + ("" if mode == "rules" else " (AI)"))
    with ThreadPoolExecutor(max_workers=3) as pool:
        sections = list(pool.map(run_llm, prepared))

    for sec in sections:
        if not sec.items:
            sec.items = [DraftItem(text="자료에서 이 항목의 근거를 찾지 못했습니다. 전임자가 직접 작성해 주세요.",
                                   flags=["missing"], certainty="low", data={"missing": sec.notice or "근거 없음"})]
    progress(0.95, "저장 중")
    return sections
