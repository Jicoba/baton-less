"""개인정보 DB 연동: 프로젝트 단위 탐지, 검토 규칙(제외·추가) 반영, 비식별본 만들기."""
from __future__ import annotations

import csv
import datetime as dt
import io
import threading
import zipfile
from collections import defaultdict
from pathlib import PurePosixPath

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..extract.text import decode_bytes
from ..models import Document, DocumentFile, PIIFinding, PIIRule, Project, Segment
from ..settings import get_settings
from .deidentify import METHODS, Deidentifier, mask_value
from .detector import PIIDetector, PIIMatch, TYPE_LABELS


def detector(broad: bool = False) -> PIIDetector:
    return PIIDetector(get_settings().pii.enabled_types or None, broad=broad)


_names_cache: dict[int, tuple[tuple, frozenset[str]]] = {}
_names_lock = threading.Lock()


def project_names(db: Session, project_id: int) -> frozenset[str]:
    """이 프로젝트 어디선가 문맥으로 이름임을 확인한 값. 외부 AI 로 보낼 때 문맥 없이 나온 곳까지 가리는 데 쓴다.

    요청 하나만 보면 같은 사람이 어느 글에서는 가려지고 어느 글에서는 그대로 나간다. 문서가 바뀔 때만 다시 센다."""
    where = (Document.project_id == project_id, Document.status == "done")
    sign = tuple(db.execute(select(func.count(Segment.id), func.max(Segment.id)).join(Document, Document.id == Segment.document_id).where(*where)).one())
    with _names_lock:
        hit = _names_cache.get(project_id)
        if hit and hit[0] == sign:
            return hit[1]
        det = detector()
        names = {m.value.replace(" ", "") for text in db.scalars(select(Segment.text).join(Document, Document.id == Segment.document_id).where(*where))
                 for m in det.detect(text) if m.type == "PERSON"}
        _names_cache[project_id] = (sign, frozenset(names))
        return _names_cache[project_id][1]


def project_policy(project: Project) -> dict[str, str]:
    """유형별 비식별 방식: config 기본값 위에 프로젝트에서 바꾼 값을 덮는다."""
    policy = dict(get_settings().pii.default_policy)
    policy.update({k: v for k, v in (project.pii_policy or {}).items() if v in METHODS})
    return policy


def load_rules(db: Session, project_id: int) -> tuple[list[tuple[str, str]], set[tuple[str, str]]]:
    rows = db.execute(select(PIIRule.pii_type, PIIRule.value, PIIRule.action).where(PIIRule.project_id == project_id)).all()
    include = [(t, v) for t, v, a in rows if a == "include"]
    exclude = {(t, v) for t, v, a in rows if a == "exclude"}
    return include, exclude


def detect_project(db: Session, project_id: int) -> int:
    """프로젝트 전체를 다시 탐지한다(정규식 기반이라 빠르다).

    1차: 모든 문장에서 문맥(성명:, ○○ 주무관 등)으로 이름을 찾는다.
    2차: 찾은 이름을 문맥 없이 나온 곳에서도 찾는다(예: 표 셀의 '박지훈').
    사람이 검토한 규칙(제외·추가)을 두 단계 모두에 반영한다.
    """
    det = detector()
    include, exclude = load_rules(db, project_id)
    rows = db.execute(
        select(Segment.id, Segment.document_id, Segment.text)
        .join(Document, Document.id == Segment.document_id)
        .where(Document.project_id == project_id, Document.status == "done")
        .order_by(Document.rel_path, Segment.ord)
    ).all()
    known: set[str] = set()
    for _, _, text in rows:
        known.update(m.value for m in det.detect(text, exclude=exclude) if m.type == "PERSON")
    known |= {v for t, v in include if t == "PERSON"}
    known -= {v for t, v in exclude if t == "PERSON"}

    db.execute(delete(PIIFinding).where(PIIFinding.project_id == project_id))
    counts: dict[int, int] = defaultdict(int)
    findings = []
    for seg_id, doc_id, text in rows:
        for m in det.detect(text, known, include, exclude):
            findings.append(PIIFinding(
                project_id=project_id, document_id=doc_id, segment_id=seg_id, pii_type=m.type, start=m.start,
                end=m.end, value_masked=mask_value(m)[:300], confidence=m.confidence, method=m.method,
            ))
            counts[doc_id] += 1
    db.add_all(findings)
    for doc in db.scalars(select(Document).where(Document.project_id == project_id)):
        doc.pii_count = counts.get(doc.id, 0)
    db.commit()
    return len(findings)


def segment_matches(db: Session, document_id: int) -> dict[int, list[PIIMatch]]:
    """저장된 탐지 결과를 Segment 별 PIIMatch 목록으로 되돌린다(값은 원문 위치에서 읽는다)."""
    rows = db.execute(
        select(PIIFinding, Segment.text).join(Segment, Segment.id == PIIFinding.segment_id)
        .where(PIIFinding.document_id == document_id).order_by(PIIFinding.segment_id, PIIFinding.start)
    ).all()
    out: dict[int, list[PIIMatch]] = defaultdict(list)
    for f, text in rows:
        out[f.segment_id].append(PIIMatch(f.pii_type, f.start, f.end, text[f.start:f.end], f.confidence, f.method))
    return out


def masked_chunk_texts(db: Session, chunks: list) -> list[str]:
    """외부 임베딩 서비스로 보낼 청크 글: 탐지한 개인정보를 모두 부분 가림으로 바꾼다."""
    deid = Deidentifier({t: "mask" for t in TYPE_LABELS})
    cache: dict[int, dict[int, list[PIIMatch]]] = {}
    out = []
    for c in chunks:
        if c.document_id not in cache:
            cache[c.document_id] = segment_matches(db, c.document_id)
        segs = db.scalars(select(Segment).where(Segment.document_id == c.document_id, Segment.ord >= c.seg_start,
                                                Segment.ord <= c.seg_end).order_by(Segment.ord))
        out.append("\n".join(deid.apply(s.text, cache[c.document_id].get(s.id, [])) for s in segs))
    return out


def grouped_values(db: Session, project_id: int) -> list[dict]:
    """검토 화면용: (유형, 값)별 건수·문서 수."""
    value = func.substr(Segment.text, PIIFinding.start + 1, PIIFinding.end - PIIFinding.start)
    rows = db.execute(
        select(PIIFinding.pii_type, value.label("value"), func.count().label("n"),
               func.count(func.distinct(PIIFinding.document_id)).label("docs"), func.min(PIIFinding.id).label("sample"),
               func.max(PIIFinding.confidence).label("conf"), func.array_agg(func.distinct(PIIFinding.method)).label("methods"))
        .join(Segment, Segment.id == PIIFinding.segment_id)
        .where(PIIFinding.project_id == project_id)
        .group_by(PIIFinding.pii_type, value)
        .order_by(func.count().desc())
    ).all()
    return [{
        "type": r.pii_type, "label": TYPE_LABELS.get(r.pii_type, r.pii_type), "value": r.value,
        "masked": mask_value(PIIMatch(r.pii_type, 0, len(r.value), r.value)), "count": r.n, "documents": r.docs,
        "sample_id": r.sample, "confidence": round(r.conf, 2), "methods": sorted(r.methods or []),
    } for r in rows]


# ───────────────────────── 비식별본 만들기 ─────────────────────────

class Context:
    """비식별 작업 한 번에 쓰는 탐지기·검토 규칙·프로젝트 전체 탐지 값.

    같은 Context 로 여러 문서를 처리하면 문서가 달라도 같은 사람은 같은 가명이 된다.
    """

    def __init__(self, db: Session, project: Project):
        self.deid = Deidentifier(project_policy(project))
        self.det = detector()
        _, self.exclude = load_rules(db, project.id)
        value = func.substr(Segment.text, PIIFinding.start + 1, PIIFinding.end - PIIFinding.start)
        rows = db.execute(select(PIIFinding.pii_type, value).join(Segment, Segment.id == PIIFinding.segment_id)
                          .where(PIIFinding.project_id == project.id)
                          .group_by(PIIFinding.pii_type, value).order_by(func.min(PIIFinding.id))).all()
        values = {(t, v) for t, v in rows if v}
        # 가명 번호를 처음 나온 순서로 미리 정해 두면 검색·원문 보기·내려받기에서 같은 사람이 같은 가명이 된다.
        for t, v in rows:
            if v and self.deid.method_for(t) == "pseudonym":
                self.deid.replacement(PIIMatch(t, 0, len(v), v))
        self.names = sorted({v for t, v in values if t == "PERSON"}, key=len, reverse=True)
        self.others = sorted(((t, v) for t, v in values if t != "PERSON"), key=lambda tv: -len(tv[1]))
        self.warnings: list[str] = []  # 사람이 확인해야 할 점(예: PDF 에서 찾지 못한 값)

    def free_text(self, text: str) -> str:
        """원문 위치 정보가 없는 글(셀 값·제목·파일 이름)을 비식별화한다."""
        if not text or not text.strip():
            return text
        return self.deid.apply(text, self.det.detect(text, self.names, self.others, self.exclude))

    def path(self, rel_path: str) -> str:
        return "/".join(self.free_text(part) for part in rel_path.split("/"))


def _group_key(seg: Segment) -> str:
    loc = seg.loc or {}
    if "page" in loc:
        return f"{loc['page']}쪽"
    if "sheet" in loc:
        return f"시트: {loc['sheet']}"
    if "attachment" in loc:
        return f"첨부: {loc['attachment']}"
    return ""


def deidentified_text(db: Session, doc: Document, ctx: Context) -> str:
    """문서를 비식별 텍스트로 만든다. 쪽·시트가 바뀌는 곳에 소제목을 넣어 원문 위치를 알 수 있게 한다."""
    matches = segment_matches(db, doc.id)
    lines = [f"# {ctx.free_text(doc.title or doc.filename)}",
             f"(원본: {ctx.path(doc.rel_path)} · 비식별 처리: {dt.date.today().isoformat()})", ""]
    current = None
    for seg in db.scalars(select(Segment).where(Segment.document_id == doc.id).order_by(Segment.ord)):
        key = _group_key(seg)
        if key and key != current:
            lines += ["", f"## {ctx.free_text(key)}"]
            current = key
        text = ctx.deid.apply(seg.text, matches.get(seg.id, []))
        lines.append(f"### {text}" if seg.kind == "heading" else text)
    return "\n".join(lines).strip() + "\n"


def deidentify_xlsx(data: bytes, ctx: Context) -> bytes:
    """엑셀 서식을 유지한 채 글자 셀과 시트 이름만 비식별화한다."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data))
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and not cell.value.startswith("="):
                    cell.value = ctx.free_text(cell.value)
        ws.title = ctx.free_text(ws.title)[:31]
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def deidentify_csv(data: bytes, ctx: Context) -> bytes:
    text = decode_bytes(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
    out = io.StringIO()
    writer = csv.writer(out, dialect)
    for row in csv.reader(io.StringIO(text), dialect):
        writer.writerow([ctx.free_text(c) for c in row])
    return ("﻿" + out.getvalue()).encode("utf-8")  # 엑셀에서 한글이 깨지지 않도록 BOM


def pdf_targets(db: Session, doc: Document, ctx: Context) -> dict[int, set[str]]:
    """PDF 쪽별로 가릴 원래 값('유지'로 정한 유형은 뺀다)."""
    out: dict[int, set[str]] = defaultdict(set)
    rows = db.execute(select(PIIFinding.pii_type, PIIFinding.start, PIIFinding.end, Segment.text, Segment.loc)
                      .join(Segment, Segment.id == PIIFinding.segment_id).where(PIIFinding.document_id == doc.id)).all()
    for pii_type, start, end, text, loc in rows:
        page = (loc or {}).get("page")
        if page and ctx.deid.method_for(pii_type) != "keep":
            out[int(page)].add(text[start:end])
    return out


def deidentified_file(db: Session, doc: Document, ctx: Context) -> tuple[str, bytes, str]:
    """(파일 이름, 내용, MIME). 파일 이름도 비식별화한다.

    엑셀·CSV 는 같은 형식, PDF 는 개인정보를 검게 칠한 그림 PDF, 한글·워드·ODT·PPTX 는 한글(HWPX) 문서(문단·표 유지),
    그 밖(텍스트·메일)은 텍스트로 만든다. 확인할 점은 ctx.warnings 에 남긴다.
    """
    from ..export import document_blocks, to_hwpx
    from .pdf import redact_pdf

    stem = ctx.path(str(PurePosixPath(doc.rel_path).with_suffix("")))
    if doc.ext in ("xlsx", "xlsm", "csv"):
        data = db.get(DocumentFile, doc.id).data
        if doc.ext == "csv":
            return f"{stem}_비식별.csv", deidentify_csv(data, ctx), "text/csv"
        return (f"{stem}_비식별.xlsx", deidentify_xlsx(data, ctx),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if doc.ext == "pdf":
        pdf, info = redact_pdf(db.get(DocumentFile, doc.id).data, pdf_targets(db, doc, ctx))
        for page, value in info["missing"]:
            hint = value[:1] + "*" * (len(value) - 1)
            ctx.warnings.append(f"{ctx.path(doc.rel_path)} {page}쪽: '{hint}' 자리를 PDF 에서 찾지 못해 가리지 못했습니다. "
                                "직접 확인하세요.")
        return f"{stem}_비식별.pdf", pdf, "application/pdf"
    if doc.ext in ("hwp", "hwpx", "docx", "odt", "pptx"):
        title = ctx.free_text(doc.title or doc.filename)
        sub = f"원본: {ctx.path(doc.rel_path)} · 비식별 처리 {dt.date.today().isoformat()}"
        return f"{stem}_비식별.hwpx", to_hwpx(document_blocks(db, doc, ctx), title, sub), "application/hwp+zip"
    return f"{stem}_비식별.txt", deidentified_text(db, doc, ctx).encode("utf-8"), "text/plain"


def _csv_bytes(rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return ("﻿" + buf.getvalue()).encode("utf-8")


def export_project_zip(db: Session, project: Project) -> bytes:
    """프로젝트 전체 비식별본 + 처리 보고서·가명 대응표(CSV)를 ZIP 하나로 만든다. 원래 값은 넣지 않는다."""
    ctx = Context(db, project)
    report = [["문서", "위치", "유형", "처리 방식", "가린 값", "탐지 방법"]]
    method_names = {"rule": "규칙", "name_pass": "이름 재탐지", "manual": "사람 지정"}
    docs = db.scalars(select(Document).where(Document.project_id == project.id, Document.status == "done")
                      .order_by(Document.rel_path)).all()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc in docs:
            name, content, _ = deidentified_file(db, doc, ctx)
            zf.writestr(name, content)
            labels = dict(db.execute(select(Segment.id, Segment.label).where(Segment.document_id == doc.id)).all())
            for seg_id, ms in segment_matches(db, doc.id).items():
                for m in ms:
                    report.append([ctx.path(doc.rel_path), labels.get(seg_id, ""), TYPE_LABELS.get(m.type, m.type),
                                   METHODS.get(ctx.deid.method_for(m.type), ""), mask_value(m),
                                   method_names.get(m.method, m.method)])
        zf.writestr("비식별_처리보고서.csv", _csv_bytes(report))
        zf.writestr("가명_대응표.csv", _csv_bytes(
            [["유형", "가명", "원래 값(부분 가림)"]]
            + [[r["label"], r["pseudonym"], r["masked"]] for r in ctx.deid.pseudonym_table]))
        zf.writestr("처리방식.txt", "\n".join(
            f"{TYPE_LABELS.get(t, t)}: {METHODS.get(m, m)}" for t, m in ctx.deid.policy.items()) + "\n"
            + "\n※ PDF 는 개인정보 자리를 검게 칠하고 글자 층을 없앤 그림 PDF, 한글·워드는 한글(HWPX) 문서로 만듭니다.\n")
        if ctx.warnings:
            zf.writestr("확인필요.txt", "\n".join(ctx.warnings) + "\n")
    return buf.getvalue()
