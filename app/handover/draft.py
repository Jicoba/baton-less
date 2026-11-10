"""인수인계서 초안: 섹션마다 근거 고르기 → (AI | 규칙) 항목 쓰기 → 출처 대조 → 표시(누락·충돌·불확실).

- 규칙: 자료에서 찾은 일정·현안·연락처·역할과 원문 문장을 그대로 항목으로 만든다(AI 없이, 모델·키 없이 동작).
- AI  : 섹션마다 근거(E1…En)를 붙여 app.llm.generate() 로 보내고 JSON 으로 받는다. 항목마다 근거 번호를 받아 출처로 잇고,
        문장의 숫자·날짜가 그 근거에 없으면 '검증 필요'로 표시한다. AI 를 쓸 수 없거나 실패하면 그 섹션은 규칙 결과를 쓴다.
- 연락처·문서 목록·폴더처럼 정확성이 중요한 섹션은 늘 규칙으로 만든다(config.yaml handover.sections 의 mode: rules).
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import secrets
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import llm, skills
from ..embed import get_embedder
from ..models import Chunk, Document, Project
from ..search import search
from ..settings import HandoverSectionCfg, get_settings
from . import factsheet, plan
from .classify import KIND_LABELS, ensure_kinds
from .dates import RECURRENCE_LABEL, display_of, find_dates
from .dates import supports as date_supports
from .dates import year_of as date_year
from .facts import ISSUE_LABELS, Fact, collect, merge_contacts
from .verify import best_quote, certainty_from, overlap, similar, unsupported_facts, unsupported_terms

log = logging.getLogger(__name__)

FLAG_LABELS = {"unverified": "검증 필요", "memo_only": "개인메모 근거", "conflict": "충돌", "uncertain": "불확실", "missing": "누락"}
MISSING_TEXT = "자료에서 이 항목의 근거를 찾지 못했습니다. 해당 없으면 '해당사항 없음'으로 고치고, 있으면 직접 적어 주세요."


def new_id() -> str:
    return secrets.token_hex(4)


SENSITIVE = ("RRN", "FRN", "PASSPORT", "DRIVER", "CARD", "ACCOUNT")
_MASKED = re.compile(r"\[(주민등록번호|외국인등록번호|여권번호|운전면허번호|카드번호|계좌번호)\]")
# 계정·접속 정보를 정리할 때 비밀번호는 옮기지 않는다. '비밀번호 변경', '비밀번호는 담당자에게 문의' 같은 설명은 둔다.
_SECRET_FIELD = re.compile(r"((?<![A-Za-z])(?:비밀\s*번호|비번|패스워드|암호|password|passwd|pw)\s*[:=：]\s*)[^\n|]+", re.I)
_SECRET_VALUE = re.compile(r"((?<![A-Za-z])(?:비밀\s*번호|비번|패스워드|암호|password|passwd|pw)\s*(?:는|은|이|가|\(|\s)\s*)[^\s가-힣,()]{3,}", re.I)


def mask_sensitive(text: str) -> str:
    """주민번호·계좌 같은 민감한 고유식별·금융 정보를 [유형]으로 바꾼다."""
    from ..pii import Deidentifier
    from ..pii.service import detector

    text = _SECRET_FIELD.sub(lambda m: f"{m.group(1)}[가림]", text or "")
    text = _SECRET_VALUE.sub(lambda m: f"{m.group(1)}[가림]", text)
    found = [m for m in detector().detect(text) if m.type in SENSITIVE]
    return Deidentifier({t: "redact" for t in SENSITIVE}).apply(text, found) if found else text


def has_sensitive(text: str) -> bool:
    from ..pii.service import detector

    return any(m.type in SENSITIVE for m in detector().detect(text or ""))


def item(text: str, citations: list[dict], *, origin: str = "rule", certainty: str = "medium",
         flags: list[str] | None = None, data: dict | None = None) -> dict:
    return {"id": new_id(), "text": text, "origin": origin, "certainty": certainty, "flags": flags or [],
            "review": "draft", "data": data or {}, "citations": citations}


@dataclass
class Evidence:
    eid: str
    chunk_id: int
    document_id: int
    seg: int
    rel_path: str
    label: str
    kind: str
    text: str
    title: str = ""
    sha: str = ""  # 문서 SHA-256 앞 12자(나중에 원문이 바뀌었는지 알아보는 데 쓴다)
    heading: str = ""  # 청크의 제목 경로(예: '추진 일정' · '안건 2. 학습관리시스템 계정 연동 오류')

    def header(self) -> str:
        return f"[{self.eid}] ({KIND_LABELS.get(self.kind, '미분류')}) {self.rel_path} · {self.label}"


@dataclass
class Context:
    """초안 한 번 만드는 동안 함께 쓰는 자료."""
    db: Session
    project: Project
    info: dict
    kinds: dict[int, str]
    docs: dict[int, Document]
    facts: dict[str, list[Fact]]
    embedder: object = None
    drafts: set[int] = field(default_factory=set)  # 최종본이 따로 있는 초안 문서(예: '…(초안).hwpx')


def cite(doc: Document | None, kind: str, chunk_id: int | None, seg: int, label: str, quote: str) -> dict:
    return {"document_id": doc.id if doc else None, "chunk_id": chunk_id, "seg": seg, "label": label or "",
            "rel_path": doc.rel_path if doc else "", "quote": (quote or "")[:240], "kind": kind,
            "sha": (doc.sha256 or "")[:12] if doc else ""}


def cite_fact(ctx: Context, f: Fact) -> dict:
    return cite(ctx.docs.get(f.document_id), ctx.kinds.get(f.document_id, "unknown"), f.chunk_id, f.seg, f.label, f.quote)


def cite_evidence(ev: Evidence, statement: str) -> dict:
    return {"document_id": ev.document_id, "chunk_id": ev.chunk_id, "seg": ev.seg, "label": ev.label,
            "rel_path": ev.rel_path, "quote": best_quote(statement, ev.text), "kind": ev.kind, "sha": ev.sha,
            "heading": ev.heading}


# ───────────────────────── 근거 고르기 ─────────────────────────

def gather(ctx: Context, sec: HandoverSectionCfg, max_chars: int, max_count: int) -> list[Evidence]:
    """섹션 검색어로 하이브리드 검색하고, 규칙으로 찾은 단서가 있는 청크를 앞에 둔다. 선호하는 문서 성격을 먼저 쓴다."""
    query = " ".join(sec.queries) or sec.title  # 업무 이름은 넣지 않는다(모든 문서에 흔해 키워드 순위를 흐린다)
    try:
        hits = search(ctx.db, ctx.project.id, query, ctx.embedder, mode="hybrid", limit=max_count * 2).hits
    except ValueError:
        hits = []
    order = [h.chunk_id for h in hits]
    fact_kind = {"schedule": "event", "issues": "issue", "roles": "role"}.get(sec.builder)
    if fact_kind:
        fs = ctx.facts.get(fact_kind, [])
        if fact_kind == "issue":
            fs = sorted(fs, key=lambda f: -f.data.get("score", 0))
        order = list(dict.fromkeys([f.chunk_id for f in fs if f.chunk_id][:max_count * 2] + order))
    if not order:
        return []
    rank = {cid: i for i, cid in enumerate(order)}
    doc_of = dict(ctx.db.execute(select(Chunk.id, Chunk.document_id).where(Chunk.id.in_(order))).all())
    pref = {k: i for i, k in enumerate(sec.prefer)}  # 앞에 적은 성격일수록 먼저

    def key(cid: int):
        doc = ctx.docs.get(doc_of.get(cid))
        return (pref.get(ctx.kinds.get(doc_of.get(cid), "unknown"), len(pref)) if pref else 0, rank[cid])
    order.sort(key=key)
    rows = {c.id: c for c in ctx.db.scalars(select(Chunk).where(Chunk.id.in_(order)))}
    out: list[Evidence] = []
    total = 0
    for cid in order:
        c = rows.get(cid)
        if c is None or c.document_id in ctx.drafts:  # 최종본이 있는 초안 문서는 근거로 쓰지 않는다
            continue
        text = mask_sensitive(c.text[:1200])  # 주민번호·계좌 등은 AI 에도 초안에도 넣지 않는다
        if out and total + len(text) > max_chars:
            continue
        doc = ctx.docs.get(c.document_id)
        total += len(text)
        out.append(Evidence(f"E{len(out) + 1}", c.id, c.document_id, c.seg_start, doc.rel_path if doc else "", c.label,
                            ctx.kinds.get(c.document_id, "unknown"), text, doc.title if doc else "",
                            (doc.sha256 or "")[:12] if doc else "", c.heading or ""))
        if len(out) >= max_count:
            break
    return out


# ───────────────────────── 규칙으로 쓰기 ─────────────────────────

_CONTACT_IN_ROW = re.compile(r"0\d{1,2}-\d{3,4}-\d{4}|[\w.+-]+@[\w-]+\.[\w.]+")  # 표 행 속 전화·이메일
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


YEARS_BACK, YEARS_AHEAD = 1, 2  # 일정으로 볼 해의 범위(_year_window)


def _months_display(months: list[int], rec: str, part: str) -> str:
    ms = "·".join(str(m) for m in sorted(m for m in months if m))
    label = {"quarterly": " (분기)", "half": " (반기)", "yearly": " (매년)"}.get(rec, "")
    return f"{ms}월{(' ' + part) if part else ''}{label}"


def _year_window(events: list[Fact], today: dt.date) -> tuple[int, int]:
    """일정으로 볼 해: 자료에서 가장 최근 해와 그 전해 ~ 내후년. 몇 해 전의 일(이력)과 2035년 목표 같은 먼 해는 연간 일정이 아니다.
    오늘이 아니라 자료를 기준으로 삼아 예전 자료만 올린 프로젝트도 일정이 사라지지 않는다."""
    last = today.year + YEARS_AHEAD
    years = [f.data["year"] for f in events if f.data.get("year") and f.data["year"] <= last]
    # 자료의 최근 해가 올해보다 뒤여도(2028년 준공 예정 한 줄) 올해 일정을 지우지 않는다
    return min(max(years) if years else today.year, today.year) - YEARS_BACK, last


def rules_schedule(ctx: Context, sec: HandoverSectionCfg) -> list[dict]:
    items: list[dict] = []
    events = sorted(ctx.facts.get("event", []), key=lambda f: (f.data.get("month") or 13, f.data.get("day") or 15))
    first_year, last_year = _year_window(events, dt.date.today())
    for f in events:
        d = f.data
        if not d.get("month") and d.get("recurrence") not in ("weekly", "monthly", "quarterly"):
            continue
        if d.get("year") and d.get("recurrence", "once") == "once" and not first_year <= d["year"] <= last_year:
            continue
        doc = ctx.docs.get(f.document_id)
        if ctx.kinds.get(f.document_id) in ("reference", "external") and not d.get("deadline"):
            continue  # 참고자료(법령·지침)·외부 자료의 날짜는 마감 규정만 일정으로 쓴다
        if "|" in f.quote and _CONTACT_IN_ROW.search(f.quote):
            continue  # 연락망 표 행의 비고('11월 인사이동 예정')는 할 일이 아니다
        title = clean_row(f.quote)
        if not title:
            continue
        if doc and re.match(r"^(일시|일자)\s*:", title):  # 회의록 머리 '일시: … / 장소: …' 는 문서 제목으로
            title = f"{doc.title} ({title.split('/')[0].strip()})"
        c = cite_fact(ctx, f)
        if d.get("day"):  # 같은 날짜(기간)면서 비슷한 일은 하나로
            dup = next((it for it in items if (it["data"].get("month"), it["data"].get("day"), it["data"].get("end_day"))
                        == (d.get("month"), d.get("day"), d.get("end_day"))
                        and (d.get("end_day") or similar(it["text"], title) >= 0.45)), None)
        else:  # 월만 있는 같은 문장(예: 분기 보고 3·6·9·12월)은 달 목록으로 묶는다
            if any(it["data"].get("day") and it["text"] == title for it in items):
                continue  # 같은 행에 날짜가 따로 있으면(예: '2월 | 공고 1. 26.') 날짜 쪽만 둔다
            dup = next((it for it in items if not it["data"].get("day")
                        and (it["text"] == title or similar(it["text"], title) >= 0.8)), None)
            if dup is not None:
                months = dup["data"].setdefault("months", [dup["data"].get("month")])
                if d.get("month") not in months:
                    months.append(d.get("month"))
                dup["data"]["display"] = _months_display(months, dup["data"].get("recurrence", "once"), dup["data"].get("part", ""))
        if dup is not None:
            if all(x["label"] != c["label"] or x["document_id"] != c["document_id"] for x in dup["citations"]):
                dup["citations"].append(c)
            continue
        data = {k: d.get(k) for k in ("month", "day", "year", "part", "recurrence", "deadline", "end_month", "end_day", "display")}
        items.append(item(title, [c], certainty="high" if d.get("day") else "medium",
                          data=data | {"doc_title": doc.title if doc else ""}))
    flag_date_conflicts(items)
    return items[:sec.max_items]


# 충돌 판정에서 빼는 흔한 낱말(행정 문서에 흔해 같은 일을 가리키는 단서가 못 됨)
_ANCHOR_STOP = {
    "교육", "하반기", "상반기", "운영", "추진", "계획", "담당", "확인", "회신", "까지", "예정", "필요", "주요", "내용", "시기",
    "업무", "결과", "보고", "공무원", "역량강화", "제출", "협조", "요청", "일정", "완료", "조치", "점검", "따라", "바랍", "주시",
    "하여", "여부", "가능", "경우", "대체", "시작", "이후", "이전", "기간", "부터", "관련", "사항", "문의", "안내", "공문",
    "검토", "작성", "준비", "실시", "진행", "처리", "기한", "마감", "주시기", "바랍니다", "드리겠습니다", "합니다",
    "문서번호", "문서", "시행일자", "시행", "수신", "붙임", "양식", "제목", "기안자", "기안",
}


def item_flag_text(it: dict, labels: dict[str, str] | None = None) -> str:
    """문서에 적을 표시 글. 전임자가 확인한 검증 필요·충돌·불확실은 [전임자 확인]으로 적는다."""
    labels = labels or FLAG_LABELS
    flags, checked = it.get("flags") or [], {"unverified", "conflict", "uncertain"}
    done = it.get("review") == "confirmed" and bool(checked & set(flags))
    text = " ".join(f"[{labels[f]}]" for f in flags if f in labels and not (done and f in checked))
    return f"{text} [전임자 확인]".strip() if done else text
_PARTICLE = re.compile(r"(에서|으로|까지|부터|을|를|은|는|이|가|의|에|로|와|과|도|만)$")


def _anchor_tokens(it: dict) -> set[str]:
    out: set[str] = set()
    for w in re.findall(r"[가-힣]{2,}", f"{it['text']} {it['data'].get('doc_title', '')}"):
        w = _PARTICLE.sub("", w) if len(w) > 2 else w
        if len(w) >= 2 and w not in _ANCHOR_STOP:
            out.add(w)
        if len(w) >= 3 and w[:2] not in _ANCHOR_STOP:
            out.add(w[:2])
    return out


def flag_date_conflicts(items: list[dict]) -> None:
    """같은 달의 같은 일(드문 핵심 낱말 둘 이상 공유)인데 문서마다 기한이 다르면 서로에게 충돌 표시를 한다.

    예) 대관 확정 기한: 공문 10월 31일 ↔ 메일·메모 10월 28일
    """
    dated = [it for it in items if it["data"].get("month") and it["data"].get("day")]
    anchors = {id(it): _anchor_tokens(it) for it in dated}
    df: Counter = Counter(t for toks in anchors.values() for t in toks)
    rare_limit = max(5, len(dated) // 5)
    docs_of = {id(it): {c.get("document_id") for c in it["citations"]} for it in dated}
    for i, a in enumerate(dated):
        for b in dated[i + 1:]:
            da, db_ = a["data"], b["data"]
            if da["month"] != db_["month"] or da["day"] == db_["day"]:
                continue
            if da.get("year") and db_.get("year") and da["year"] != db_["year"]:
                continue
            if docs_of[id(a)] & docs_of[id(b)]:
                continue  # 같은 문서 안의 서로 다른 일정
            if not (da.get("deadline") and db_.get("deadline")):
                continue  # 실제 날짜와 마감은 충돌이 아니다. 둘 다 기한일 때만 비교한다
            shared = {t for t in anchors[id(a)] & anchors[id(b)] if df[t] <= rare_limit}
            if len(shared) < 2:
                continue
            for x, y in ((a, b), (b, a)):
                if "conflict" not in x["flags"]:
                    x["flags"].append("conflict")
                src = y["citations"][0]["rel_path"].rsplit("/", 1)[-1] if y["citations"] else "다른 문서"
                note = f"{src}에는 {y['data']['month']}월 {y['data']['day']}일로 되어 있음"
                if note not in x["data"].setdefault("conflicts", []):
                    x["data"]["conflicts"].append(note)


def rules_issues(ctx: Context, sec: HandoverSectionCfg) -> list[dict]:
    items: list[dict] = []
    for f in sorted(ctx.facts.get("issue", []), key=lambda x: -x.data.get("score", 0)):
        quote = re.sub(r"\s+", " ", f.quote).strip()
        quote = re.sub(r"^(?:[-*•○□※]|\d{1,2}[.)])\s*", "", quote)
        quote = re.sub(r"^\[\s\]\s*", "할 일(미완료): ", quote)
        quote = re.sub(r"\s*끝\.?\s*$", "", quote)
        if any(similar(quote, it["data"].get("quote", "")) >= 0.7 for it in items):
            continue
        if "|" in quote:  # 표 행은 빈 칸('-')을 빼고 줄인다
            quote = " | ".join(c.strip() for c in quote.split("|") if c.strip() and not c.strip().endswith((": -", ":")))
        text = quote if len(quote) <= 200 else quote[:200] + "…"
        due = f.data.get("deadline", "")
        if due and due not in text and f.data.get("deadline_text", "") not in text:
            text += f" (기한: {due})"
        cat = f.data.get("category", "")
        items.append(item(text, [cite_fact(ctx, f)], data={"category": cat, "category_label": ISSUE_LABELS.get(cat, ""),
                                                          "deadline": due, "quote": quote}))
        if len(items) >= sec.max_items:
            break
    return items


def rules_roles(ctx: Context, sec: HandoverSectionCfg) -> list[dict]:
    items: list[dict] = []
    seen: list[tuple[str, str]] = []
    # 역할 분담표(표 행)를 문장보다 먼저 쓴다.
    for f in sorted(ctx.facts.get("role", []), key=lambda x: "|" not in x.quote):
        org, duty = f.data.get("org", ""), f.data.get("duty", "")
        duty = re.sub(rf"^\s*{re.escape(org)}\s*[:：]\s*", "", duty).strip()
        if any(o == org and similar(duty, d) >= 0.5 for o, d in seen):
            continue
        seen.append((org, duty))
        items.append(item(f"{org}: {duty}", [cite_fact(ctx, f)], data={"org": org}))
        if len(items) >= sec.max_items:
            break
    return items


def rules_contacts(ctx: Context, sec: HandoverSectionCfg) -> list[dict]:
    pairs = [(f.data, f) for f in ctx.facts.get("contact", [])]
    predecessor = ctx.info.get("predecessor", "")
    items: list[dict] = []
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
        cites = [cite_fact(ctx, f) for f in rec["sources"][:4]]
        items.append(item(text, cites, certainty="high" if contact else "medium",
                          flags=["conflict"] if rec["conflicts"] else [],
                          data={k: rec[k] for k in ("name", "title", "org", "phones", "emails", "roles")}
                          | {"conflicts": rec["conflicts"]}))
        if len(items) >= sec.max_items:
            break
    return items


_KIND_ORDER = {"official": 0, "reference": 1, "email": 2, "memo": 3, "external": 4, "unknown": 5}


def _first_chunk(ctx: Context, doc_id: int) -> Chunk | None:
    return ctx.db.scalar(select(Chunk).where(Chunk.document_id == doc_id).order_by(Chunk.ord).limit(1))


def rules_documents(ctx: Context, sec: HandoverSectionCfg) -> list[dict]:
    docs = sorted(ctx.docs.values(), key=lambda d: (_KIND_ORDER.get(ctx.kinds.get(d.id, "unknown"), 9), d.rel_path))
    items = []
    for d in docs[:sec.max_items]:
        kind = ctx.kinds.get(d.id, "unknown")
        first = _first_chunk(ctx, d.id)
        text = f"{d.title or d.filename} — {d.rel_path} ({KIND_LABELS.get(kind, '미분류')})"
        c = cite(d, kind, first.id if first else None, first.seg_start if first else 0, first.label if first else "",
                 first.text[:200] if first else "")
        items.append(item(text, [c], certainty="high", data={"document_id": d.id, "rel_path": d.rel_path, "kind": kind}))
    return items


def rules_folders(ctx: Context, sec: HandoverSectionCfg) -> list[dict]:
    """폴더마다 파일 수·형식·주요 파일. 처리하지 않은(제외) 파일도 위치 안내를 위해 센다."""
    all_docs = ctx.db.scalars(select(Document).where(Document.project_id == ctx.project.id).order_by(Document.rel_path)).all()
    folders: dict[str, list[Document]] = {}
    for d in all_docs:
        folders.setdefault(str(PurePosixPath(d.rel_path).parent).replace(".", "") or "(최상위)", []).append(d)
    items = []
    for path, docs in list(folders.items())[:sec.max_items]:
        exts = Counter(d.ext or "?" for d in docs)
        done = [d for d in docs if d.status == "done"]
        names = ", ".join(d.filename for d in done[:3]) + (" 외" if len(done) > 3 else "")
        text = f"{path} — 파일 {len(docs)}개 ({', '.join(f'{e} {n}' for e, n in exts.most_common())})"
        if names:
            text += f" · 주요 파일: {names}"
        first = done[0] if done else None
        ch = _first_chunk(ctx, first.id) if first else None
        cites = [cite(first, ctx.kinds.get(first.id, "unknown"), ch.id if ch else None, ch.seg_start if ch else 0,
                      ch.label if ch else "", first.title)] if first else []
        items.append(item(text, cites, certainty="high", data={"folder": path, "files": len(docs)}))
    return items


_BUDGET_KW = re.compile(r"(예산|집행|잔액|배정|단가|사업비|소요|정산|강사료|운영비|금액)")
_MONEY = re.compile(r"\d{1,3}(?:,\d{3})+|\d{4,}\s*원|\d+(?:\.\d+)?\s*(?:천원|만원|백만원|억원)")
_KV_CELL = re.compile(r"^\s*([^:|]{1,14}?)\s*:\s*(.+)$")


def _money(v: str) -> str:
    return f"{int(v):,}" if v.isdigit() and len(v) >= 4 else v


def table_row_text(line: str) -> str:
    """'항목: 강사료 | 예산액: 18000000 | 집행액: 7200000' → '강사료 — 예산액 18,000,000 · 집행액 7,200,000'."""
    cells = [c.strip() for c in line.split("|") if c.strip()]
    if len(cells) < 2:
        return line
    name, rest = "", []
    for i, cell in enumerate(cells):
        m = _KV_CELL.match(cell)
        key, val = (m.group(1).strip(), m.group(2).strip()) if m else ("", cell)
        if val in ("-", ""):
            continue
        if i == 0 and not _MONEY.search(val) and not val.replace(",", "").isdigit():
            name = val
        else:
            rest.append(f"{key} {_money(val.replace(',', '')) if val.replace(',', '').isdigit() else val}".strip())
    return f"{name} — {' · '.join(rest)}" if name else " · ".join(rest)


def rules_budget(ctx: Context, sec: HandoverSectionCfg, evidence: list[Evidence]) -> list[dict]:
    """예산·집행·잔액 같은 금액이 든 문장·표 행(엑셀·한글 표)을 옮긴다."""
    items: list[dict] = []
    for ev in sorted(evidence, key=lambda e: "|" not in e.text):  # 표(엑셀) 먼저
        if ev.kind in ("memo", "email"):  # 예산·집행액은 공식 자료의 숫자만(메모의 '~것 같음(25만원?)'은 노하우로)
            continue
        for line in ev.text.splitlines():
            line = line.strip()
            table = "|" in line
            if len(line) < 8 or (table and ":" not in line):  # 머리행은 건너뛴다
                continue
            if not (_MONEY.search(line) or (table and re.search(r"\d{5,}", line))):
                continue
            if not (_BUDGET_KW.search(line) or table) or has_sensitive(line) or _MASKED.search(line):  # 강사 지급정보 행은 뺀다
                continue
            text = (table_row_text(line) if table else _ITEM_PREFIX.sub("", line))[:220]
            if not text or any(similar(text, it["text"]) >= 0.8 for it in items):
                continue
            items.append(item(text, [cite_evidence(ev, line)]))
            if len(items) >= sec.max_items:
                return items
    return items


_SENT_BOUNDARY = re.compile(r"(?<=다\.)\s+|(?<=[가-힣a-zA-Z)][.!?])\s+")
_HEADER_ROW = re.compile(r"^[^:]*\|[^:]*$")  # 'a | b | c' 처럼 값 없이 이름만 있는 표 머리행
_SCHEDULE_ROW = re.compile(r"^(시기|월|일자|날짜|일정)\s*:")
_ITEM_PREFIX = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•·○□※])\s*")
_PERSON_ROW = re.compile(r"(?:^|\|)\s*(?:성명|이름|강사명|담당자명)\s*:")
_META_LINE = re.compile(r"^(?:문서번호|시행일자|수신\s*[:：]|발신|관련\s*[:：]|기안자|검토\s*[:：]|결재|작성\s*[:：]|작성일|기준일|붙임|"
                        r"담당\s*[:：]|일시\s*[:：]|참석자?\s*[:：])")
_NUMBER_CELL = re.compile(r"^[\d,.]+\s*(?:원|명|%)?$")
_TITLE_LINE = re.compile(r"\(\s*(?:20\d{2}\.\s*)?\d{1,2}\.\s*\d{1,2}\.?\s*기준\s*\)\s*$")  # '집행 현황 (2026. 10. 15. 기준)'
_DUTY_KEY = re.compile(r"(?:업무|역할|담당)\s*:")


def _candidate_lines(text: str, split_sentences: bool = True, heading: str = "") -> list[tuple[str, str, bool]]:
    """(줄, 바로 위 소제목, 목록 항목 여부). 표 머리행·일정표 행·너무 짧은 줄은 뺀다. heading: 청크가 이어받은 소제목."""
    out = []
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


def _numeric_cells(line: str) -> int:
    """표 행에서 값이 숫자뿐인 칸의 수(예산 표 행 '강사료 | 18000000 | 7200000 | …')."""
    return sum(bool(_NUMBER_CELL.match(_ROW_KEY.sub("", cell.strip()))) for cell in line.split("|")) if "|" in line else 0


def rules_cue(ctx: Context, sec: HandoverSectionCfg, evidence: list[Evidence]) -> list[dict]:
    """근거 청크에서 단서 낱말이 든 문장을 골라 항목으로 만든다(개요·업무 현황·유의사항 등)."""
    cue = re.compile("|".join(re.escape(c).replace(r"\ ", r"\s*") for c in sec.cues)) if sec.cues else None
    prefer_memo = "memo" in sec.prefer
    owner = (ctx.info.get("predecessor") or "").split()[0] if sec.focus == "predecessor" and ctx.info.get("predecessor") else ""
    cands: list[tuple[float, str, Evidence, bool]] = []
    for ev in evidence:
        for line, heading, is_item in _candidate_lines(ev.text, not (prefer_memo and ev.kind == "memo"),
                                                       ev.heading.split(" > ")[-1]):
            if _META_LINE.match(line) or _TITLE_LINE.search(line) or _numeric_cells(line) >= 2:  # 공문 머리 · 표 제목 · 숫자 행
                continue
            score = 1.0
            # 전임자 본인의 업무: 업무분장 표에서 첫 칸(성명)이 전임자이고 업무·역할 칸이 있는 행(연락처 행은 아님)
            mine = bool(owner) and "|" in line and owner in line.split("|")[0] and bool(_DUTY_KEY.search(line))
            if mine:
                score += 3
            matched = mine or bool(cue and cue.search(line))
            if matched:
                score += 2
            if cue and heading and cue.search(heading):  # '□ 추진 목적' 아래 문장은 그 소제목의 내용이다
                score += 2.5
                matched = True
            if ev.kind in sec.prefer:
                score += 1 - 0.5 * min(sec.prefer.index(ev.kind), 1)  # 앞에 적은 성격일수록 더
                if ev.kind == "memo" and is_item:  # 메모는 번호·글머리 목록 항목을 쓴다
                    matched = True
            score -= int(ev.eid[1:]) * 0.05  # 검색 순위
            if line.strip() == (ev.title or "").strip() or (_PERSON_ROW.search(line) and not mine):  # 문서 제목 · 사람 명단 행은 빼고
                continue
            cands.append((score, line, ev, matched))
    cands.sort(key=lambda x: -x[0])
    items: list[dict] = []
    for _score, line, ev, matched in cands:
        if cue and not matched:  # 단서 낱말이 없는 문장은 쓰지 않는다(없으면 '누락'으로 남겨 사람이 채운다)
            continue
        if any(similar(line, it["text"]) >= 0.6 for it in items):
            continue
        text = table_row_text(line) if "|" in line else re.sub(r"^\[\s\]\s*", "", re.sub(r"^\[[xX]\]\s*", "(완료) ", line))
        items.append(item(text, [cite_evidence(ev, line)]))
        if len(items) >= sec.max_items:
            break
    return items


def rule_items(ctx: Context, sec: HandoverSectionCfg, evidence: list[Evidence]) -> list[dict]:
    b = sec.builder
    if b == "schedule":
        items = rules_schedule(ctx, sec)
    elif b == "issues":
        items = rules_issues(ctx, sec)
    elif b == "roles":
        items = rules_roles(ctx, sec)
    elif b == "contacts":
        items = rules_contacts(ctx, sec)
    elif b == "documents":
        return rules_documents(ctx, sec)
    elif b == "folders":
        return rules_folders(ctx, sec)
    elif b == "budget":
        items = rules_budget(ctx, sec, evidence)
    else:
        items = rules_cue(ctx, sec, evidence)
    mark_flags(items, check_uncertain=b != "contacts")
    return items


def mark_flags(items: list[dict], check_uncertain: bool = True) -> None:
    """개인메모에서만 나온 내용, 불확실 표현('~것 같음', '미정', '확인 필요')을 표시한다."""
    for it in items:
        if it["citations"] and all(c.get("kind") == "memo" for c in it["citations"]) and "memo_only" not in it["flags"]:
            it["flags"].append("memo_only")
        if not check_uncertain:
            continue
        certainty, cues = certainty_from(it["text"], [c.get("quote", "") for c in it["citations"]], it["certainty"])
        if cues and "uncertain" not in it["flags"]:
            it["flags"].append("uncertain")
            it["data"]["uncertain"] = "불확실 표현: " + ", ".join(cues)
            it["certainty"] = "low"


# ───────────────────────── AI 로 쓰기 ─────────────────────────

SYSTEM_DRAFT = """당신은 공공기관 인수인계서 초안을 쓰는 보조자입니다. 다음 규칙을 지킵니다.
1. [근거] 목록에 있는 내용만 씁니다. 근거에 없는 사실·숫자·날짜·이름을 만들지 않습니다.
2. 항목마다 근거 번호(E1, E2 …)를 evidence 배열에 하나 이상 넣습니다. 여러 근거를 합친 항목은 모두 넣습니다.
3. 후임자가 바로 일을 이어갈 수 있게 '무엇을, 언제까지, 누구와' 중심의 짧은 개조식 문장으로 씁니다.
   문장은 '~함', '~임', '~필요', '~예정'처럼 끝냅니다. 한 항목은 한두 문장입니다.
4. 근거 종류가 '개인메모'인 근거에서만 나온 내용은 문장 끝에 '(개인 메모)'를 붙이고 certainty 를 low 로 둡니다.
5. 근거끼리 날짜·숫자·담당자가 서로 다르면 두 값을 모두 적고 certainty 를 low 로 둡니다.
6. 같은 내용은 하나로 합칩니다. 근거가 부족하면 items 를 비우고 missing 에 무엇이 부족한지 한 문장으로 적습니다.
7. 형식에 month·day·recurrence 칸이 있으면(일정) 시기를 그 칸에 숫자로 씁니다(모르면 0).
출력은 지정한 JSON 하나만 씁니다."""

# 이 PC 모델용 줄 형식(draft_format: lines) — JSON 보다 출력 토큰이 적고 작은 모델이 형식을 잘 지킨다. 일정 섹션은 JSON(시기 칸).
SYSTEM_DRAFT_LINES = """당신은 공공기관 인수인계서 초안을 쓰는 보조자입니다. 다음 규칙을 지킵니다.
1. [근거] 목록에 있는 내용만 씁니다. 근거에 없는 사실·숫자·날짜·이름을 만들지 않습니다.
2. 항목 하나를 한 줄에 '- 문장 [E1]' 형식으로 씁니다. 여러 근거를 합친 항목은 [E1,E3] 처럼 모두 적습니다.
3. 후임자가 바로 일을 이어갈 수 있게 '무엇을, 언제까지, 누구와' 중심의 짧은 개조식 문장으로 씁니다.
   문장은 '~함', '~임', '~필요', '~예정'처럼 끝냅니다. 한 항목은 한두 문장입니다.
4. 근거 종류가 '개인메모'인 근거에서만 나온 내용은 문장 끝에 '(개인 메모)'를 붙입니다.
5. 근거끼리 날짜·숫자·담당자가 서로 다르면 두 값을 모두 적습니다.
6. 같은 내용은 하나로 합칩니다. 근거가 부족하면 '- 없음: 부족한 점' 한 줄만 씁니다.
목록 말고 다른 말은 쓰지 않습니다."""

_ITEM_PROPS = {
    "text": {"type": "string"},
    "evidence": {"type": "array", "items": {"type": "string"}},
    "certainty": {"type": "string", "enum": ["high", "medium", "low"]},
}
_WHEN_PROPS = {
    "month": {"type": "integer"},
    "day": {"type": "integer"},
    "recurrence": {"type": "string", "enum": ["once", "yearly", "monthly", "quarterly", "half", "weekly", "none"]},
}


def draft_schema(sec: HandoverSectionCfg) -> dict:
    """섹션의 응답 형식. 시기 칸(month·day·recurrence)은 일정 섹션에만 둔다(다른 섹션은 출력 토큰만 늘린다)."""
    props = _ITEM_PROPS | (_WHEN_PROPS if sec.builder == "schedule" else {})
    return {
        "type": "object",
        "properties": {
            "items": {"type": "array", "items": {"type": "object", "properties": props, "required": list(props),
                                                 "additionalProperties": False}},
            "missing": {"type": "string"},
        },
        "required": ["items", "missing"],
        "additionalProperties": False,
    }


def info_text(info: dict) -> str:
    rows = [("기관", info.get("org")), ("부서", info.get("dept")), ("담당 업무", info.get("task")),
            ("전임자", info.get("predecessor")), ("후임자", info.get("successor")), ("인계일", info.get("date"))]
    return "\n".join(f"- {k}: {v}" for k, v in rows if v) or "- (정보 없음)"


def build_prompt(ctx: Context, sec: HandoverSectionCfg, evidence: list[Evidence], hints: list[dict],
                 lines: bool = False) -> str:
    parts = [f"[인수인계 정보]\n{info_text(ctx.info)}", f"[작성할 항목] {sec.title}\n{sec.guide}".strip()]
    if hints:
        found = [f"- {(h['data'].get('display') or '')}: {h['text'][:80]}" for h in hints]
        parts.append("[자동 추출 참고(규칙 기반 — 근거 번호와 함께 확인할 것)]\n" + "\n".join(found))
    parts.append("[근거]\n" + "\n\n".join(f"{ev.header()}\n{ev.text}" for ev in evidence))
    # 형식 본보기는 시스템 지시(또는 API 의 JSON 스키마)에 있다
    parts.append("위 [근거]만으로, '- 문장 [E1]' 목록으로 답하세요." if lines else "위 [근거]만으로, 지정한 JSON 형식 하나로 답하세요.")
    return "\n\n".join(parts)


_EVID_REF = re.compile(r"\s*[\[(]\s*(E\d+(?:\s*,\s*E\d+)*)\s*[\])]")


_LIST_LINE = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.)])\s*(.+?)\s*$")


_MD_BOLD = re.compile(r"\*\*|__")
_REF_NOTE = re.compile(r"\s*\((?:[^()]*\s)?E\d+(?:\s*,\s*E\d+)*\s*(?:참조|참고)?\)")  # '(공식문서 E4 참조)'
_HEADER_ONLY = re.compile(r"^[^.。]{1,20}[:：]$")


def clean_ai_text(text: str) -> str:
    """AI 문장 다듬기: 마크다운 굵은 글씨·근거 참조 찌꺼기를 지운다."""
    text = _REF_NOTE.sub("", _MD_BOLD.sub("", text or ""))
    return re.sub(r"\s{2,}", " ", text).strip(" -·")


def parse_lines(text: str) -> dict:
    """줄 형식 응답('- 문장 [E1,E3]')을 JSON 형식과 같은 {"items", "missing"} 으로 바꾼다."""
    items, missing = [], ""
    for raw in (text or "").splitlines():
        m = _LIST_LINE.match(raw)
        if m:
            body = m.group(1)
        elif _EVID_REF.search(raw):  # 작은 모델은 '[E1] 문장'처럼 근거 번호를 줄 앞에 쓰기도 한다
            body = raw.strip()
        else:
            continue
        if body.startswith("없음"):
            missing = body.split(":", 1)[-1].strip()
            continue
        ids = [x.strip() for g in _EVID_REF.finditer(body) for x in g.group(1).split(",")]
        sentence = _EVID_REF.sub("", body).strip()
        if sentence:
            items.append({"text": sentence, "evidence": ids, "certainty": "low" if "(개인 메모)" in sentence else "medium"})
    return {"items": items, "missing": missing}


def draft_format(sec: HandoverSectionCfg, profile: str | None) -> str:
    """이 섹션의 AI 응답 형식: 프로필이 lines 여도 일정 섹션은 시기 칸 때문에 json."""
    prof = get_settings().llm.profiles.get(profile or "")
    return "lines" if prof is not None and prof.draft_format == "lines" and sec.builder != "schedule" else "json"


def repair_citations(text: str, cited: list[Evidence], evidence: list[Evidence]) -> tuple[list[Evidence], bool]:
    """AI 가 붙인 근거 번호가 문장과 맞지 않으면(작은 모델에서 흔함) 문장과 가장 많이 겹치는 근거로 바로잡는다.

    돌려주는 값: (근거 목록, 바로잡았는지)
    """
    scores = {ev.eid: overlap(text, ev.text) for ev in evidence}
    best = max(evidence, key=lambda ev: scores[ev.eid]) if evidence else None
    kept = [ev for ev in cited if scores.get(ev.eid, 0) >= 0.2]
    if best is None or scores[best.eid] < 0.25:
        return (kept or cited), False
    if not kept:
        return [best], bool(cited)
    if best not in kept and scores[best.eid] >= max(scores[ev.eid] for ev in kept) + 0.2:
        kept.append(best)
    return kept, len(kept) != len(cited) or any(ev not in cited for ev in kept)


def ai_items(data: dict, evidence: list[Evidence], sec: HandoverSectionCfg) -> list[dict]:
    """AI 응답을 항목으로: 근거 번호 → 출처(맞지 않으면 바로잡음), 숫자·날짜·이름 대조, 불확실 표현 표시."""
    by_id = {ev.eid: ev for ev in evidence}
    out: list[dict] = []
    for raw in (data or {}).get("items") or []:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        ids = [str(e).strip().strip("[]()") for e in raw.get("evidence") or []]
        for m in _EVID_REF.finditer(text):  # 문장 안에 쓴 '(E1)' · '[E2, E3]'
            ids += [x.strip() for x in m.group(1).split(",")]
        text = clean_ai_text(_EVID_REF.sub("", text))
        if not text or _HEADER_ONLY.match(text):  # '실수하기 쉬운 점:' 처럼 제목만 있는 줄
            continue
        cited, repaired = repair_citations(text, [by_id[i] for i in dict.fromkeys(ids) if i in by_id], evidence)
        flags: list[str] = []
        detail: dict = {"citation_repaired": True} if repaired else {}
        if not cited:
            flags.append("unverified")
            detail["unverified"] = "근거 번호가 없거나 잘못되었습니다."
        elif missing := unsupported_facts(text, [c.text for c in cited]) + unsupported_terms(text, [c.text for c in cited]):
            flags.append("unverified")
            detail["unverified"] = "근거에서 확인되지 않는 값: " + ", ".join(missing[:5])
        # 불확실: 문장과 그 근거 인용문에 '~것 같음'·'미정' 같은 표현이 있을 때(근거 청크의 다른 줄은 보지 않는다).
        # AI 가 개인메모라서 low 로 둔 것은 '개인메모 근거' 표시로 충분하다.
        certainty, cues = certainty_from(text, [best_quote(text, c.text) for c in cited], str(raw.get("certainty", "medium")))
        memo_only = bool(cited) and all(c.kind == "memo" for c in cited)
        if cues or (certainty == "low" and not memo_only):
            flags.append("uncertain")
            if cues:
                detail["uncertain"] = "불확실 표현: " + ", ".join(cues)
        if sec.builder == "schedule":
            try:
                month, day = int(raw.get("month") or 0), int(raw.get("day") or 0)
            except (TypeError, ValueError):
                month, day = 0, 0
            month = month if 1 <= month <= 12 else 0
            day = day if 1 <= day <= 31 else 0
            if not month:  # AI 가 월을 비웠으면 문장 속 날짜로 채운다
                dm = next((d for d in find_dates(text) if d.month and not d.is_doc_date), None)
                month, day = (dm.month, dm.day or 0) if dm else (0, 0)
            # 법령 시행일·문서 작성일·버전 숫자를 일정으로 옮긴 것을 원문과 대조해 거른다
            rec = raw.get("recurrence") or "once"
            rec = "once" if rec == "none" or rec not in RECURRENCE_LABEL else rec
            if month:
                sources = [c.text for c in cited] or [text]  # AI 가 쓴 문장은 근거가 아니다
                basis = date_supports(sources, month, day or None)
                if basis == "doc":
                    continue
                year = date_year(sources, month, day or None)
                this_year = dt.date.today().year
                if rec == "once" and year and not this_year - YEARS_BACK - 1 <= year <= this_year + YEARS_AHEAD:
                    continue  # 몇 해 전의 일 · 2035년 목표는 연간 일정이 아니다
                if not basis and (day or rec == "once"):  # 반복하는 일의 달은 AI 가 고른 대표 달일 수 있다
                    if "unverified" not in flags:
                        flags.append("unverified")
                    note = f"근거 원문에서 {display_of(month, day)} 일정을 찾지 못했습니다. 원문과 대조하세요."
                    detail["unverified"] = f"{detail['unverified']} · {note}" if detail.get("unverified") else note
            detail.update(month=month or None, day=day or None, recurrence=rec, display=display_of(month, day, rec),
                          deadline=bool(re.search(r"까지|마감|기한|제출", text)),
                          doc_title=" ".join(dict.fromkeys(c.title for c in cited)))
        out.append(item(text, [cite_evidence(c, text) for c in cited], origin="llm", certainty=certainty, flags=flags,
                        data=detail))
    mark_flags(out)
    return out


def merge_rules(ai: list[dict], rules: list[dict], sec: HandoverSectionCfg) -> list[dict]:
    """AI 가 빠뜨린 규칙 항목(출처가 있는 것)을 덧붙인다. 같은 내용(비슷한 문장 · 같은 날짜)이면 AI 항목만 둔다."""
    def covered(r: dict) -> bool:
        rd = r["data"]
        for a in ai:
            ad = a["data"]
            if similar(a["text"], r["text"]) >= 0.45:
                return True
            same_day = rd.get("month") and (ad.get("month"), ad.get("day")) == (rd.get("month"), rd.get("day"))
            if sec.builder == "schedule" and same_day and similar(a["text"], r["text"]) >= 0.25:
                return True
        return False

    merged = ai + [r for r in rules if r["citations"] and "missing" not in r["flags"] and not covered(r)]
    if sec.builder == "schedule":
        merged.sort(key=lambda it: (it["data"].get("month") or 13, it["data"].get("day") or 15))
        for it in merged:
            it["flags"] = [f for f in it["flags"] if f != "conflict"]
            it["data"].pop("conflicts", None)
        flag_date_conflicts(merged)
    return merged[:sec.max_items]


def output_tokens(sec: HandoverSectionCfg, profile_key: str | None = None) -> int | None:
    """이 PC 모델의 섹션별 출력 토큰: 일정처럼 항목이 많은 섹션은 길게(잘리면 JSON 이 깨진다).
    상용 API 는 None(프로필의 max_tokens) — 넉넉히 둔다."""
    prof = get_settings().llm.profiles.get(profile_key or "")
    if prof is not None and prof.provider != "local" and prof.kind != "server":
        return None
    return 3000 if sec.max_items > 15 else 1500  # 이 PC 모델·로컬 서버: 출력 몫만큼 근거를 더 읽는다


def evidence_budget(profile_key: str, out: int = 1500) -> tuple[int, int]:
    """(근거 글자 수, 근거 개수). 이 PC 모델·로컬 서버(내 PC LLM 서버·Ollama)는 문맥 길이(max_context)에 맞춰 줄인다
    — 서버는 문맥을 넘는 입력의 앞부분(지시문)을 잘라 버리므로 미리 맞춘다."""
    s = get_settings()
    prof = s.llm.profiles.get(profile_key)
    chars, count = s.handover.evidence_chars, s.handover.evidence_count
    if prof is not None and (prof.provider == "local" or prof.kind == "server"):
        # 이 PC 모델은 GPU 로 돌면 더 길다(max_context_gpu). 서버는 프로필의 max_context(서버가 정한 num_ctx)
        limit = llm.get_llm(profile_key).context_limit if prof.provider == "local" else prof.max_context
        out_tokens = min(out, limit // 2)
        room = max(limit - out_tokens - 900, 400)             # 지시·형식 안내 몫을 뺀다
        chars = min(chars, int(room * 1.1))                   # 한국어는 대략 1토큰 ≈ 1~1.5글자
        count = min(count, max(4, chars // 450))
    return chars, count


@dataclass
class SectionResult:
    key: str
    title: str
    items: list[dict]
    generated_by: str = "rules"
    notice: str = ""


def focus_evidence(evidence: list[Evidence], rules: list[dict], max_chars: int, max_count: int) -> list[Evidence]:
    """AI 에 줄 근거: 규칙 항목이 인용한 청크를 먼저(규칙이 고른 곳이 그 섹션의 핵심일 가능성이 크다), 그다음 검색 순위.
    글자 수·개수 한도 안에서 고르고 근거 번호(E1…)를 다시 매긴다."""
    cited = dict.fromkeys(c.get("chunk_id") for it in rules for c in it.get("citations") or [] if c.get("chunk_id"))
    rank = {cid: i for i, cid in enumerate(cited)}
    ordered = sorted(evidence, key=lambda ev: (rank.get(ev.chunk_id, len(rank)), int(ev.eid[1:])))
    out, total = [], 0
    for ev in ordered:
        if out and total + len(ev.text) > max_chars:
            continue
        out.append(ev)
        total += len(ev.text)
        if len(out) >= max_count:
            break
    return [replace(ev, eid=f"E{i + 1}") for i, ev in enumerate(out)]


def profile_is_small(profile: str | None) -> bool:
    """문맥이 짧은 모델(이 PC 바로 실행 · LLM 서버) — 근거 몫을 문맥에 맞춰 줄이는 모델."""
    prof = get_settings().llm.profiles.get(profile or "")
    return prof is not None and (prof.provider == "local" or prof.kind == "server")


def uses_ai(sec: HandoverSectionCfg, profile: str | None) -> bool:
    """이 섹션을 AI 로 쓸지. 이 PC 모델이 CPU 로 돌 때는 cpu: rules 섹션(일정처럼 규칙이 정확하고 AI 출력이 긴 것)을 뺀다."""
    if profile in (None, "none") or sec.mode != "ai":
        return False
    prof = get_settings().llm.profiles.get(profile)
    return not (sec.cpu == "rules" and prof is not None and prof.provider == "local" and not llm.get_llm(profile).on_gpu)


def _write_from_sheet(ctx: Context, sec: HandoverSectionCfg, profile: str, sheet: factsheet.FactSheet, rules: list[dict]) -> SectionResult:
    """사실표를 읽고 섹션을 쓴다. 문장은 사실표가 아니라 원문 청크로 다시 대조한다(ai_items)."""
    hints = rules[:30] if sec.builder == "schedule" else []
    limit = output_tokens(sec, profile)
    if limit:  # 사실이 많은 섹션은 항목도 많다 — 측정: LLM 서버에서 1500토큰이면 JSON 이 잘렸다
        limit = max(limit, 3000)
    try:
        res = llm.generate(factsheet.write_prompt(sheet, sec, hints), system=skills.system(sheet.system(), "draft", profile)[0],
                           schema=draft_schema(sec), profile=profile,
                           task=f"초안·{sec.title}", project_id=ctx.project.id, max_tokens=limit)
    except llm.LLMUnavailable as e:
        return SectionResult(sec.key, sec.title, rules, notice=str(e))
    except llm.LLMError as e:
        log.warning("섹션 %s AI 작성 실패: %s", sec.key, e)
        return SectionResult(sec.key, sec.title, rules, notice=f"AI 작성 실패로 규칙 결과를 씁니다: {e}")
    data = res.data if isinstance(res.data, dict) else {}
    items = ai_items(data, sheet.evidence, sec)
    if not items:
        missing = data.get("missing", "")
        return SectionResult(sec.key, sec.title, rules,
                             notice=f"AI 가 사실표에서 항목을 찾지 못했습니다{(': ' + missing) if missing else ''}. 규칙 결과를 보여 줍니다.")
    return SectionResult(sec.key, sec.title, merge_rules(items, rules, sec), generated_by=f"{res.profile}:{res.model}", notice=res.notice)


def build_section(ctx: Context, sec: HandoverSectionCfg, profile: str | None, sheet: factsheet.FactSheet | None = None) -> SectionResult:
    """섹션 하나: 근거 고르기 → 규칙 항목 → (AI 를 쓰면) AI 항목. AI 가 실패하면 규칙 항목을 쓴다.
    sheet 가 있으면 원문 대신 사실표로 쓴다. 경량 모델이 실패한 섹션은 원문을 바로 보내고, 쓸 사실이 없으면 플래그십을 부르지 않는다."""
    use_ai = uses_ai(sec, profile)
    cfg = get_settings().handover
    # 규칙은 넉넉한 근거로 만들고, AI 에는 문맥에 맞게 고른 근거만 준다(규칙이 인용한 청크를 먼저 — 이 PC 모델은 근거를 4~5개만 읽는다)
    evidence = gather(ctx, sec, cfg.evidence_chars, cfg.evidence_count) if sec.builder not in ("documents", "folders", "contacts") else []
    rules = rule_items(ctx, sec, evidence)
    if not use_ai:
        return SectionResult(sec.key, sec.title, rules)
    part = sheet.sections.get(sec.key) if sheet else None
    if part is not None and not part.failed:
        if part.facts:
            return _write_from_sheet(ctx, sec, profile, sheet, rules)
        return SectionResult(sec.key, sec.title, rules, notice="경량 모델이 자료에서 이 항목의 사실을 찾지 못해 규칙 결과를 보여 줍니다.")
    chars, count = evidence_budget(profile, output_tokens(sec, profile) or 1500)
    system, _used = skills.system(SYSTEM_DRAFT_LINES if draft_format(sec, profile) == "lines" else SYSTEM_DRAFT, "draft", profile)
    if _used and profile_is_small(profile):  # 작성 규칙도 문맥을 쓴다 — 짧은 문맥이면 근거 몫에서 뺀다
        chars = max(chars - skills.extra_chars("draft", profile), 800)
    if sec.builder == "cue" and sec.cues:
        # 단서 낱말(예: '지시')이 든 근거만 AI 에 준다. 하나도 없으면 AI 가 지어내지 않게 부르지 않는다('누락'으로 남김).
        cue = re.compile("|".join(re.escape(c).replace(r"\ ", r"\s*") for c in sec.cues))
        evidence = [e for e in evidence if cue.search(e.text)]
    evidence = focus_evidence(evidence, rules, chars, count)
    if not evidence:
        return SectionResult(sec.key, sec.title, rules)
    hints = rules if sec.builder == "schedule" else []
    if hints:  # 규칙 힌트도 입력 길이에 든다 — 근거 글자 수의 1/3 안에서만(줄마다 약 90글자)
        hints = hints[:max(5, min(30, chars // 270))]
    notice = ""
    lines = draft_format(sec, profile) == "lines"
    for attempt in range(3):
        try:
            res = llm.generate(build_prompt(ctx, sec, evidence, hints, lines), system=system,
                               schema=None if lines else draft_schema(sec), profile=profile, task=f"초안·{sec.title}",
                               project_id=ctx.project.id, max_tokens=output_tokens(sec, profile))
        except llm.LLMUnavailable as e:
            return SectionResult(sec.key, sec.title, rules, notice=str(e))
        except llm.LLMError as e:
            if attempt < 2 and "너무 깁니다" in str(e) and (len(evidence) > 2 or hints):
                # 이 PC 모델 문맥을 넘으면 힌트와 근거를 반으로 줄여 다시
                hints = hints[:len(hints) // 2]
                evidence = evidence[:max(2, len(evidence) // 2)]
                continue
            log.warning("섹션 %s AI 작성 실패: %s", sec.key, e)
            return SectionResult(sec.key, sec.title, rules, notice=f"AI 작성 실패로 규칙 결과를 씁니다: {e}")
        data = parse_lines(res.text) if lines else (res.data if isinstance(res.data, dict) else {})
        items = ai_items(data, evidence, sec)
        if not items:
            missing = data.get("missing", "")
            notice = f"AI 가 근거에서 항목을 찾지 못했습니다{(': ' + missing) if missing else ''}. 규칙 결과를 보여 줍니다."
            return SectionResult(sec.key, sec.title, rules, notice=notice)
        return SectionResult(sec.key, sec.title, merge_rules(items, rules, sec), generated_by=f"{res.profile}:{res.model}",
                             notice=res.notice)
    return SectionResult(sec.key, sec.title, rules, notice=notice)


def dedupe_across(results: list[SectionResult], sections: list[HandoverSectionCfg]) -> None:
    """같은 문서의 같은 줄을 개조식(cue) 섹션 두 곳에 쓰지 않는다(규칙 항목만 — 앞 섹션이 먼저 갖는다).
    예: 추진 목적이 '담당 사무'와 '업무 현황'에 겹침. 노하우는 일정·연락망과 겹쳐도 그 섹션의 뜻이 달라 남긴다."""
    builder = {s.key: s.builder for s in sections}
    core = {s.key for s in sections if s.core}
    seen: list[tuple[str, set]] = []  # (문장, 출처 문서)

    def docs(it: dict) -> set:
        return {c.get("document_id") for c in it.get("citations") or []}

    # 표준 서식이 먼저 갖는다 — 업무별 섹션이 끼어도 표준 섹션의 내용이 줄지 않는다
    for r in sorted(results, key=lambda x: x.key not in core):
        if builder.get(r.key) != "cue":
            continue
        r.items = [it for it in r.items if it.get("origin") != "rule"
                   or not any(docs(it) & d and similar(it["text"], t) >= 0.8 for t, d in seen)]
        seen += [(it["text"], docs(it)) for it in r.items]


_DRAFT_NAME = re.compile(r"\s*[(_\[]?\s*(초안|가안|draft|안)\s*[)\]]?\s*$", re.I)


def superseded_drafts(docs) -> set[int]:
    """최종본이 따로 있는 초안 문서(예: '계획(초안).hwpx' 와 '계획.hwpx')의 id."""
    docs = list(docs)
    stems = {PurePosixPath(d.rel_path).stem for d in docs}
    return {d.id for d in docs if (m := _DRAFT_NAME.search(PurePosixPath(d.rel_path).stem))
            and PurePosixPath(d.rel_path).stem[:m.start()].strip() in stems}


def make_context(db: Session, project: Project, info: dict) -> Context:
    kinds = ensure_kinds(db, project.id)
    docs = {d.id: d for d in db.scalars(select(Document).where(Document.project_id == project.id, Document.status == "done"))}
    drafts = superseded_drafts(docs.values())
    # 최종본이 있는 초안(결재 전 문서)의 일정·현안·연락처는 쓰지 않는다 — 예산·일정이 최종본과 달라 틀린 값이 섞인다
    facts = {k: [f for f in v if f.document_id not in drafts] for k, v in collect(db, project.id, kinds).items()}
    return Context(db, project, info, kinds, docs, facts, get_embedder(), drafts)


def generate(db: Session, project: Project, info: dict, profile: str | None = None, keys: list[str] | None = None,
             progress=None, fresh: bool = False) -> list[SectionResult]:
    """초안을 만든다. profile: 쓸 LLM(None 이면 기능별 설정 — llm.task_key('draft'), 'none' 이면 규칙만). keys 를 주면 그 섹션만.
    fresh: 같은 요청이어도 저장한 응답을 쓰지 않고 AI 를 새로 부른다."""
    if fresh:
        with llm.no_cache():
            return generate(db, project, info, profile, keys, progress)
    progress = progress or (lambda p, m: None)
    profile = llm.task_key("draft") if profile is None else profile
    if profile != "none" and get_settings().llm.profiles.get(profile) is None:
        raise ValueError(f"config.yaml 에 없는 LLM 프로필입니다: {profile}")
    if profile != "none" and get_settings().llm.profiles[profile].provider == "none":
        profile = "none"
    progress(0.03, "문서 분류·단서 찾는 중")
    ctx = make_context(db, project, info)
    # 섹션을 고르면 지금 꺼져 있어도 만든다(내용에 남아 있는 섹션만 다시 만들기)
    sections = [s for s in plan.all_sections(project) if s.key in keys] if keys else plan.resolve(db, project)
    keep_empty = {s.key for s in sections if s.core} | plan.explicitly_on(project) | set(keys or [])
    kind = get_settings().llm.profiles[profile].kind if profile != "none" else "none"
    results: list[SectionResult | None] = [None] * len(sections)
    done = [0]
    sheet = None
    ai_sections = [s for s in sections if uses_ai(s, profile)]
    if ai_sections and factsheet.enabled(profile):
        progress(0.08, "경량 모델로 사실 뽑는 중")
        sheet = factsheet.build(ctx, ai_sections, profile, info_text(info), progress)
    start = 0.28 if sheet else 0.08

    def run(i: int) -> None:
        sec = sections[i]
        # 섹션마다 DB 세션을 따로 쓴다(여러 섹션을 함께 돌릴 때 세션을 나눠 쓰지 않게).
        from ..db import SessionLocal
        local = SessionLocal()
        try:
            sub = replace(ctx, db=local)
            results[i] = build_section(sub, sec, profile, sheet)
        finally:
            local.close()
        done[0] += 1
        progress(start + (0.96 - start) * done[0] / len(sections), f"초안 작성 중 ({done[0]}/{len(sections)}): {sec.title}"
                 + (" — AI" if uses_ai(sec, profile) else ""))

    progress(start, f"초안 작성 중: {sections[0].title}" if sections else "초안 작성 중")
    if kind == "api":  # 외부 API 는 섹션을 함께 보낸다(이 PC 모델은 한 번에 하나씩)
        order = list(range(len(sections)))
        if sheet and ai_sections:  # 캐시는 첫 응답이 시작돼야 읽힌다 — 첫 AI 섹션을 먼저 끝내야 나머지가 앞부분을 다시 쓰지 않고 읽는다
            first = sections.index(ai_sections[0])
            run(first)
            order.remove(first)
        llm.pool_map(run, order, 3)
    else:
        for i in range(len(sections)):
            run(i)
    out = [r for r in results if r is not None]
    dedupe_across(out, sections)
    out = [r for r in out if r.items or r.key in keep_empty]  # 추천으로 켠 섹션은 항목이 없으면 뺀다
    for r in out:
        for it in r.items:  # 주민번호·외국인번호·여권·면허·카드·계좌는 초안에 남기지 않는다(이름·연락처는 인수인계에 필요해 둔다)
            it["text"] = mask_sensitive(it["text"])
            for c in it["citations"]:
                c["quote"] = mask_sensitive(c.get("quote", ""))
        if not r.items:
            r.items = [item(MISSING_TEXT, [], certainty="low", flags=["missing"],
                            data={"missing": r.notice or "자료에서 근거를 찾지 못함"})]
    return out
