"""투입 파이프라인: 추출 → 개인정보 → 분류 → 청크·색인 → 사실 추출 → 임베딩."""
from __future__ import annotations

import datetime as dt
import logging
import re
from pathlib import Path
from typing import Callable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..analyze.classify import classify_document
from ..analyze.contacts import extract_contacts
from ..analyze.dates import find_dates, sentence_around
from ..analyze.issues import issue_signal
from ..config import Settings
from ..embed.providers import EmbeddingError
from ..extract.registry import SUPPORTED, extract_path
from ..index.chunker import make_chunks
from ..index.tokenize import build_search_text
from ..models import Chunk, Document, Fact, PIIFinding, Segment
from ..pii import PIIDetector, mask_text, mask_value
from .runtime import get_embedder
from .storage import IncomingFile, is_excluded

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]

_FILENAME_DATE = re.compile(r"(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])")
_KV = re.compile(r"\s*([^:|]{1,12}?)\s*:\s*([^|]+)")
_ROLE_ORG_KEYS = ("기관·부서", "기관", "부서", "주체", "소속", "기관명", "부서명", "담당 부서", "담당부서")
_ROLE_DUTY_KEYS = ("역할", "담당 업무", "담당업무", "기능", "임무", "역할 분담")
_ROLE_VERB = re.compile(r"(주관|협조|소관|전담|총괄|위탁\s*운영|지원\s*담당|담당함|담당한다|담당하며)")
_ROLE_DUTY_VERB = re.compile(r"(주관|협조|소관|전담|총괄|운영|지원|담당|관리|배정|대관|연동|협의|점검)")
_ORG_TOKEN = re.compile(r"((?:\(주\)|㈜)?[가-힣A-Za-z0-9]{2,20}(?:팀|과|실|국|센터|청|처|단|위원회|사무국|재단|공단|공사|에듀|인재개발원|교육원))")
_ORG_STOP = {"담당과", "주관과", "해당과", "각과", "소관과"}


def extract_role(text: str) -> tuple[str, str] | None:
    """R&R: 역할 분담표의 행('기관·부서: … | 역할: …') 또는 '○○과: … 협조' 같은 문장에서 (주체, 역할)을 뽑는다."""
    pairs = [(m.group(1).strip(), m.group(2).strip()) for m in _KV.finditer(text)] if "|" in text else []
    if pairs:
        org = next((v for k, v in pairs if any(k == x or k.endswith(x) for x in _ROLE_ORG_KEYS)), "")
        duty = next((v for k, v in pairs if any(k == x or k.endswith(x) for x in _ROLE_DUTY_KEYS)), "")
        return (org, duty) if org and duty else None
    # 2열 역할 분담표의 행: '정보통신과: 계정 연동·장애 대응 지원'
    kv = re.match(r"^\s*[○·-]?\s*([^:：]{2,30})\s*[:：]\s*(.+)$", text)
    if kv and _ORG_TOKEN.search(kv.group(1)) and not re.search(r"\d", kv.group(1)) and _ROLE_DUTY_VERB.search(kv.group(2)):
        return kv.group(1).strip(), kv.group(2).strip()[:160]
    verb = _ROLE_VERB.search(text)
    if not verb or "담당자" in text[max(0, verb.start() - 3):verb.end() + 1]:
        return None
    org = next((m.group(1) for m in _ORG_TOKEN.finditer(text[:verb.start()]) if m.group(1) not in _ORG_STOP), "")
    if not org:
        return None
    return org, text.strip(" ○·-")[:160]


def register_files(db: Session, settings: Settings, project_id: int, files: list[IncomingFile], source: str) -> dict:
    """보관소에 들어온 파일을 문서로 등록한다. 같은 경로의 같은 내용은 건너뛰고, 내용이 바뀌면 다시 처리한다."""
    added = skipped = updated = 0
    unsupported: list[str] = []
    for f in files:
        reason = is_excluded(f.rel_path, settings)
        ext = Path(f.rel_path).suffix.lower().lstrip(".")
        if reason:
            skipped += 1
            continue
        doc = db.scalar(select(Document).where(Document.project_id == project_id, Document.rel_path == f.rel_path))
        if doc and doc.sha256 == f.sha256:
            skipped += 1
            continue
        if doc is None:
            doc = Document(project_id=project_id, rel_path=f.rel_path)
            db.add(doc)
            added += 1
        else:
            _clear_derived(db, doc.id)
            updated += 1
        doc.filename = f.rel_path.rsplit("/", 1)[-1]
        doc.ext = ext
        doc.size = f.size
        doc.sha256 = f.sha256
        doc.mtime = dt.datetime.fromtimestamp(f.mtime, dt.timezone.utc) if f.mtime else None
        doc.source = source
        doc.storage_path = str(f.stored_path)
        doc.kind_manual = False
        if ext not in SUPPORTED or ext not in settings.ingest.extensions:
            doc.extract_status = "skipped"
            doc.extract_error = f"지원하지 않는 형식(.{ext})"
            unsupported.append(f.rel_path)
        else:
            doc.extract_status = "pending"
            doc.extract_error = ""
    db.commit()
    return {"added": added, "updated": updated, "skipped": skipped, "unsupported": unsupported}


def _clear_derived(db: Session, document_id: int) -> None:
    for model in (Fact, PIIFinding, Chunk, Segment):
        db.execute(delete(model).where(model.document_id == document_id))


def process_project(db: Session, settings: Settings, project_id: int, progress: Progress | None = None,
                    reprocess_all: bool = False) -> dict:
    progress = progress or (lambda p, m: None)
    stmt = select(Document).where(Document.project_id == project_id)
    if not reprocess_all:
        stmt = stmt.where(Document.extract_status == "pending")
    docs = list(db.scalars(stmt.order_by(Document.rel_path)))
    if reprocess_all:
        docs = [d for d in docs if d.extract_status != "skipped"]
        for d in docs:
            _clear_derived(db, d.id)
    if not docs:
        return {"processed": 0, "failed": 0}

    detector = PIIDetector(settings.pii.enabled_types)
    n = len(docs)
    failed = 0
    seg_cache: dict[int, list[Segment]] = {}

    # 1) 추출
    for i, doc in enumerate(docs):
        progress(0.05 + 0.45 * i / n, f"본문 추출 중: {doc.filename}")
        ex = extract_path(Path(doc.storage_path), settings.ingest.max_chars_per_file)
        doc.warnings = ex.result.warnings
        doc.meta = {k: v for k, v in ex.result.meta.items() if isinstance(v, (str, int, float, list))}
        if ex.error:
            doc.extract_status, doc.extract_error = "failed", ex.error
            failed += 1
            continue
        segs = []
        for k, s in enumerate(ex.result.segments):
            seg = Segment(document_id=doc.id, ord=k, kind=s.kind, text=s.text, loc=s.loc, label=s.label)
            db.add(seg)
            segs.append(seg)
        db.flush()
        seg_cache[doc.id] = segs
        doc.title = (ex.result.meta.get("title") or "")[:500] or Path(doc.filename).stem
        doc.segment_count = len(segs)
        doc.char_count = sum(len(s.text) for s in segs)
        doc.extract_status = "done"
    db.commit()

    # 2) 개인정보: 1차로 찾은 이름을 프로젝트 전체에 다시 적용(2차)한다.
    progress(0.55, "개인정보 탐지 중")
    known_names = _known_names(db, project_id)
    for segs in seg_cache.values():
        for seg in segs:
            known_names.update(m.value for m in detector.detect(seg.text) if m.type == "PERSON")
    for doc in docs:
        segs = seg_cache.get(doc.id, [])
        count = 0
        for seg in segs:
            matches = detector.detect(seg.text, known_names)
            seg.text_masked = mask_text(seg.text, matches) if matches else seg.text
            for m in matches:
                db.add(PIIFinding(project_id=project_id, document_id=doc.id, segment_id=seg.id, pii_type=m.type,
                                  start=m.start, end=m.end, value_masked=mask_value(m)[:300],
                                  confidence=m.confidence, method=m.method))
            count += len(matches)
        doc.pii_count = count
    db.commit()

    # 3) 분류·청크·사실
    for i, doc in enumerate(docs):
        segs = seg_cache.get(doc.id)
        if not segs:
            continue
        progress(0.6 + 0.25 * i / n, f"분석·색인 중: {doc.filename}")
        if not doc.kind_manual:
            c = classify_document(doc.rel_path, doc.ext, [s.text for s in segs[:40]], doc.meta)
            doc.doc_kind, doc.kind_reason = c.kind, c.reason
        _index_document(db, settings, project_id, doc, segs)
        _extract_facts(db, project_id, doc, segs, detector)
    db.commit()

    # 4) 임베딩 (설정된 경우)
    embedded = _embed_pending(db, settings, project_id, progress)
    progress(1.0, "완료")
    return {"processed": n - failed, "failed": failed, "embedded": embedded}


def _known_names(db: Session, project_id: int) -> set[str]:
    rows = db.execute(
        select(Segment.text, PIIFinding.start, PIIFinding.end)
        .join(PIIFinding, PIIFinding.segment_id == Segment.id)
        .where(PIIFinding.project_id == project_id, PIIFinding.pii_type == "PERSON")
    ).all()
    return {t[s:e] for t, s, e in rows if 2 <= e - s <= 4}


def _index_document(db: Session, settings: Settings, project_id: int, doc: Document, segs: list[Segment]) -> None:
    drafts = make_chunks(
        [{"ord": s.ord, "kind": s.kind, "text": s.text, "text_masked": s.text_masked, "label": s.label, "loc": s.loc} for s in segs],
        settings.index.chunk_chars,
    )
    for d in drafts:
        db.add(Chunk(
            project_id=project_id, document_id=doc.id, ord=d.ord, text=d.text, text_masked=d.text_masked,
            label=d.label, seg_start=d.seg_start, seg_end=d.seg_end, heading=d.heading,
            search_text=build_search_text(doc.title, doc.filename, d.heading, d.text),
        ))
    db.flush()


def _chunk_for(db: Session, doc_id: int, seg_ord: int) -> int | None:
    return db.scalar(select(Chunk.id).where(Chunk.document_id == doc_id, Chunk.seg_start <= seg_ord, Chunk.seg_end >= seg_ord))


def _extract_facts(db: Session, project_id: int, doc: Document, segs: list[Segment], detector: PIIDetector) -> None:
    doc_date = None
    for seg in segs:
        text = seg.text
        dates = find_dates(text)
        chunk_id = None
        for dm in dates:
            if dm.is_doc_date:
                if doc_date is None and dm.year and dm.day:
                    doc_date = dt.date(dm.year, dm.month, dm.day)
                continue
            if seg.kind == "heading":  # '## 11월 전에' 같은 소제목은 일정이 아니다.
                continue
            chunk_id = chunk_id or _chunk_for(db, doc.id, seg.ord)
            sentence = sentence_around(text, dm.start, dm.end)
            db.add(Fact(project_id=project_id, document_id=doc.id, segment_id=seg.id, chunk_id=chunk_id, kind="event",
                        data={"month": dm.month, "day": dm.day, "year": dm.year, "part": dm.part,
                              "recurrence": dm.recurrence, "deadline": dm.deadline, "end_month": dm.end_month,
                              "end_day": dm.end_day, "display": dm.display(), "date_text": dm.text, "title": sentence,
                              "extra": dm.extra},
                        quote=sentence, label=seg.label, confidence=0.8 if dm.day else 0.6))
        for c in extract_contacts(text, detector):
            if not (c.phones or c.emails or c.title or c.org or c.role):
                continue
            chunk_id = chunk_id or _chunk_for(db, doc.id, seg.ord)
            db.add(Fact(project_id=project_id, document_id=doc.id, segment_id=seg.id, chunk_id=chunk_id, kind="contact",
                        data=c.to_dict(), quote=text[:300], label=seg.label, confidence=0.8))
        sig = issue_signal(text, has_deadline=any(d.deadline for d in dates))
        if sig and seg.kind != "heading":
            chunk_id = chunk_id or _chunk_for(db, doc.id, seg.ord)
            due = next((d for d in dates if d.deadline and not d.is_doc_date), None)
            db.add(Fact(project_id=project_id, document_id=doc.id, segment_id=seg.id, chunk_id=chunk_id, kind="issue",
                        data={"category": sig.category, "score": sig.score, "cues": sig.cues,
                              "deadline": due.display() if due else "", "deadline_text": due.text if due else ""},
                        quote=text[:400], label=seg.label, confidence=min(0.9, 0.4 + sig.score / 10)))
        if doc.doc_kind != "reference" and (role := extract_role(text)):
            chunk_id = chunk_id or _chunk_for(db, doc.id, seg.ord)
            db.add(Fact(project_id=project_id, document_id=doc.id, segment_id=seg.id, chunk_id=chunk_id, kind="role",
                        data={"org": role[0], "duty": role[1], "sentence": text[:200]},
                        quote=text[:300], label=seg.label, confidence=0.7 if "|" in text else 0.6))
    date_source = "content" if doc_date else ""
    if doc_date is None:
        if m := _FILENAME_DATE.search(doc.filename):
            try:
                doc_date, date_source = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))), "filename"
            except ValueError:
                pass
    if doc_date is None and doc.ext == "eml" and (sent := (doc.meta or {}).get("date")):
        try:
            from email.utils import parsedate_to_datetime
            doc_date, date_source = parsedate_to_datetime(sent).date(), "content"
        except (TypeError, ValueError):
            pass
    if doc_date is None and doc.mtime:
        doc_date, date_source = doc.mtime.date(), "mtime"
    doc.doc_date = doc_date
    doc.meta = {**(doc.meta or {}), "date_source": date_source}


def _embed_pending(db: Session, settings: Settings, project_id: int, progress: Progress) -> int:
    embedder = get_embedder(db)
    if not embedder.enabled:
        return 0
    chunks = list(db.scalars(select(Chunk).where(
        Chunk.project_id == project_id, (Chunk.embedding.is_(None)) | (Chunk.embed_model != embedder.model_id))))
    if not chunks:
        return 0
    titles = dict(db.execute(select(Document.id, Document.title).where(Document.project_id == project_id)).all())
    done = 0
    batch = settings.embedding.batch_size
    try:
        for i in range(0, len(chunks), batch):
            part = chunks[i:i + batch]
            progress(0.86 + 0.13 * i / len(chunks), f"임베딩 계산 중 ({i}/{len(chunks)})")
            # 외부 임베딩 서버에는 마스킹본을 보낸다.
            texts = [f"{titles.get(c.document_id, '')} | {c.heading}\n{c.text_masked or c.text}" for c in part]
            vecs = embedder.embed_documents(texts)
            for c, v in zip(part, vecs):
                c.embedding = v
                c.embed_model = embedder.model_id
            done += len(part)
            db.commit()
    except EmbeddingError as e:
        log.warning("임베딩을 건너뜁니다(키워드 검색은 정상 동작): %s", e)
        db.rollback()
    return done
