"""자료 투입 파이프라인: 폴더 업로드 → 원본 보관 → 추출 → 개인정보 탐지 → 청크 → 벡터화.

원본 파일은 DB(document_files)에 한 번 저장한 뒤 수정하지 않는다. 사용자의 PC 폴더는 읽기만 한다.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import io
import logging
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from . import extract, ocr
from .convert import Conversion, ConvertError, hwp_to_hwpx
from .embed import EmbeddingError, get_embedder
from .handover.classify import classify_into
from .models import Chunk, Document, DocumentFile, PIIFinding, Segment
from .pii.service import detect_project, masked_chunk_texts
from .search import build_search_text
from .settings import Settings, get_settings

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]


# ───────────────────────── 업로드 등록 ─────────────────────────

def safe_rel_path(name: str) -> str:
    """업로드 경로 정리: 절대 경로·상위 폴더 이동(..)을 막는다."""
    parts = [p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", ".", "..", "/")]
    return ("/".join(parts) or "unnamed")[-1000:]  # documents.rel_path 길이(외장 디스크의 깊은 경로)


def excluded_reason(rel_path: str, settings: Settings) -> str:
    """처리하지 않을 파일이면 사유를, 아니면 빈 문자열을 돌려준다."""
    parts = rel_path.split("/")
    skip_dirs = {d.lower() for d in settings.ingest.exclude_dirs}
    for d in parts[:-1]:
        if d.lower() in skip_dirs:
            return f"제외 폴더({d})"
    name = parts[-1]
    if any(fnmatch.fnmatch(name, pat) for pat in settings.ingest.exclude_files):
        return "임시·시스템 파일"
    ext = extract.file_ext(name)
    if ext not in extract.SUPPORTED or ext not in settings.ingest.extensions:
        return f"지원하지 않는 형식(.{ext})" if ext else "확장자 없음"
    if ext in extract.IMAGE_EXTS and not ocr.enabled():
        return "그림 파일(OCR 꺼짐)"
    return ""


MB = 1024 * 1024


class ZipTooLarge(ValueError):
    """풀었을 때 크기가 한도를 넘는 ZIP(압축 폭탄 — 몇 MB 가 수 GB 로 풀려 메모리·디스크가 찬다)."""


def expand_zip(data: bytes, prefix: str = "", max_total: int = 0, max_file: int = 0) -> list[tuple[str, bytes | None]]:
    """ZIP 을 (상대 경로, 내용) 목록으로 푼다. 한글 파일 이름(CP949)을 바로잡는다.

    max_file 을 넘는 파일은 읽지 않고 내용 None 으로 돌려준다. 읽을 파일의 풀린 크기 합이 max_total 을 넘으면 ZipTooLarge.
    zipfile 은 머리글의 크기(file_size)까지만 풀므로 머리글로 미리 재면 된다."""
    out: list[tuple[str, bytes | None]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        fits = [i for i in infos if not max_file or i.file_size <= max_file]
        if max_total and sum(i.file_size for i in fits) > max_total:
            raise ZipTooLarge(f"ZIP 을 풀면 {sum(i.file_size for i in fits) / MB:,.0f}MB 로 한도({max_total / MB:,.0f}MB)를 넘습니다.")
        for info in infos:
            name = info.filename
            if not info.flag_bits & 0x800:  # UTF-8 표시가 없으면 CP949 로 다시 해석
                try:
                    name = info.filename.encode("cp437").decode("cp949")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            big = bool(max_file) and info.file_size > max_file
            out.append((safe_rel_path(f"{prefix}/{name}" if prefix else name), None if big else zf.read(info)))
    return out


@dataclass
class Registered:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _name_ext(rel_path: str) -> tuple[str, str]:
    """파일 이름·확장자(열 길이에 맞춤 — '.backup_20240101' 같은 긴 확장자도 등록되게)."""
    name = rel_path.rsplit("/", 1)[-1]
    return name[-300:], extract.file_ext(name)[:10]


def register_file(db: Session, project_id: int, rel_path: str, data: bytes, settings: Settings,
                  summary: Registered) -> Document | None:
    """파일 하나를 문서로 등록한다. 같은 경로·같은 내용이면 건너뛰고, 내용이 바뀌면 다시 처리한다."""
    rel_path = safe_rel_path(rel_path)
    digest = hashlib.sha256(data).hexdigest()
    reason = excluded_reason(rel_path, settings)
    doc = db.scalar(select(Document).where(Document.project_id == project_id, Document.rel_path == rel_path))
    if doc and doc.sha256 == digest:
        summary.unchanged += 1
        return doc
    if doc is None:
        doc = Document(project_id=project_id, rel_path=rel_path)
        db.add(doc)
        summary.added += 1
    else:
        clear_derived(db, doc.id)
        summary.updated += 1
    doc.filename, doc.ext = _name_ext(rel_path)
    doc.size, doc.sha256 = len(data), digest
    doc.title, doc.meta, doc.warnings, doc.segment_count, doc.char_count, doc.pii_count = "", {}, [], 0, 0, 0
    doc.status, doc.error = ("skipped", reason) if reason else ("pending", "")
    if reason:
        summary.skipped += 1
    db.flush()
    if not reason:
        file_row = db.get(DocumentFile, doc.id)
        if file_row is None:
            db.add(DocumentFile(document_id=doc.id, data=data))
        else:
            file_row.data = data  # 같은 경로에 새 내용이 올라온 경우(이전 원본은 대체)
    return doc


def register_skipped(db: Session, project_id: int, rel_path: str, size: int, reason: str, settings: Settings,
                     summary: Registered) -> Document:
    """내용을 보내지 않은 파일(지원하지 않는 형식·크기 초과·읽지 못함)을 목록에만 '제외'로 남긴다.

    이미 처리한 같은 경로의 문서가 있으면 그대로 둔다(이번에 못 읽었다고 저장한 원본을 지우지 않는다).
    """
    rel_path = safe_rel_path(rel_path)
    doc = db.scalar(select(Document).where(Document.project_id == project_id, Document.rel_path == rel_path))
    if doc is not None and doc.status != "skipped":
        summary.unchanged += 1
        return doc
    if doc is None:
        doc = Document(project_id=project_id, rel_path=rel_path)
        db.add(doc)
    doc.filename, doc.ext = _name_ext(rel_path)
    doc.size, doc.status = max(size, 0), "skipped"
    doc.error = excluded_reason(rel_path, settings) or reason or "올리지 않음"
    summary.skipped += 1
    return doc


def clear_derived(db: Session, document_id: int) -> None:
    for model in (PIIFinding, Chunk, Segment):
        db.execute(delete(model).where(model.document_id == document_id))


# ───────────────────────── 청크 ─────────────────────────

def _page_key(seg: Segment):
    loc = seg.loc or {}
    return (loc.get("page"), loc.get("sheet"), loc.get("attachment"), loc.get("table"))


def _label_range(first: str, last: str) -> str:
    if not last or first == last:
        return first
    return f"{first} ~ {last}"


# 공문서 개조식 소제목(짧은 줄만 — 긴 문장·'관련: …' 처럼 내용이 붙은 줄은 본문): 단계가 낮을수록 큰 제목
_OUTLINE = [
    (1, re.compile(r"^\s*(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+|[IVX]{1,4})\.\s*(\S.*)$")),  # Ⅰ. 추진 배경
    (2, re.compile(r"^\s*[□■]\s*(\S.*)$")),                             # □ 추진 목적
    (3, re.compile(r"^\s*\d{1,2}\.\s+(\S.*)$")),                         # 1. 추진 개요
    (4, re.compile(r"^\s*[가-하]\.\s+(\S.*)$")),                          # 가. 교육 대상
]
OUTLINE_MAX = 40  # 이보다 긴 줄은 소제목이 아니라 본문


def outline_level(seg: Segment) -> tuple[int, str] | None:
    """Segment 가 제목이면 (단계, 제목 글). 문서 제목(heading)은 0단계. 표 행·긴 문장은 None."""
    if seg.kind == "heading":
        return 0, seg.text.strip()[:120]
    text = seg.text.strip()
    if seg.kind != "paragraph" or len(text) > OUTLINE_MAX or text.endswith((".", "다", "함", "음")) or ":" in text:
        return None
    for level, pattern in _OUTLINE:
        if m := pattern.match(text):
            return level, m.group(1).strip()
    return None


def make_chunks(segments: list[Segment], chunk_chars: int) -> list[tuple[list[Segment], str]]:
    """연속된 Segment 를 chunk_chars 이내로 묶는다. 쪽·시트·표가 바뀌거나 큰 제목(문서 제목·Ⅰ.·□)이 나오면 새 청크를 시작한다.

    돌려주는 값: [(묶인 Segment 들, 제목 경로)] — 제목 경로는 공문서 항목 기호(Ⅰ. □ 1. 가.)로 쌓은
    '추진계획 > 추진 일정' 같은 글(청크 첫 Segment 기준). 검색 색인과 출처 표시에 쓴다.
    """
    chunks: list[tuple[list[Segment], str]] = []
    buf: list[Segment] = []
    stack: list[tuple[int, str]] = []
    path = ""
    buf_path = ""
    size = 0
    for seg in segments:
        head = outline_level(seg)
        if head is not None:
            level, title = head
            stack = [h for h in stack if h[0] < level] + [(level, title)]
            path = " > ".join(t for _, t in stack)[:300]
        major = head is not None and head[0] <= 2
        if major or (buf and _page_key(buf[-1]) != _page_key(seg)) or (buf and size + len(seg.text) > chunk_chars):
            # 표 바로 앞의 짧은 소제목(예: '□ 추진 일정')은 혼자 두지 않고 뒤따르는 표와 묶는다(같은 쪽·시트일 때만).
            caption = (len(buf) == 1 and len(buf[0].text) <= 40 and not major
                       and _page_key(buf[0])[:3] == _page_key(seg)[:3])
            if buf and not caption:
                chunks.append((buf, buf_path))
                buf, size = [], 0
        if not buf:
            buf_path = path
        buf.append(seg)
        size += len(seg.text) + 1
    if buf:
        chunks.append((buf, buf_path))
    return chunks


# ───────────────────────── 처리 ─────────────────────────

def _convert_hwp(row: DocumentFile, doc: Document, method: str) -> tuple[Conversion | None, str]:
    """HWP 를 HWPX 로 바꿔 row.converted 에 둔다. (변환 결과 | None, 실패 사유)."""
    try:
        conv = hwp_to_hwpx(row.data, method)
    except ConvertError as e:
        row.converted = None
        return None, str(e)
    except Exception as e:  # noqa: BLE001 — 변환기가 처음 보는 문서 구조 등: HWP 직접 추출로 넘어간다
        log.exception("HWP → HWPX 변환 실패: %s", doc.filename)
        row.converted = None
        return None, f"{type(e).__name__}: {e}"
    row.converted = conv.data
    return conv, ""


def converted_hwpx(db: Session, doc: Document) -> bytes | None:
    """HWP 문서의 HWPX 변환본. 없으면(데모 스냅샷·예전 자료) 내장 변환기로 만들어 저장한다. 변환할 수 없으면 None."""
    if doc.ext != "hwp" or get_settings().ingest.hwp_convert == "off":
        return None
    row = db.get(DocumentFile, doc.id)
    if row is None:
        return None
    if row.converted is None:
        method = get_settings().ingest.hwp_convert
        conv, _err = _convert_hwp(row, doc, "builtin" if method == "auto" else method)
        if conv is None:
            return None
        doc.meta = {**(doc.meta or {}), "converted": "hwpx", "convert_method": conv.method}
        db.commit()
    return row.converted


def _extract_document(db: Session, doc: Document, settings: Settings) -> list[Segment]:
    row = db.get(DocumentFile, doc.id)
    data, name, conv_meta, conv_warn = row.data, doc.filename, {}, []
    if doc.ext == "hwp" and settings.ingest.hwp_convert != "off":
        # HWP 는 HWPX 로 바꿔 처리한다(추출·미리보기·내려받기를 HWPX 한 경로로). 실패하면 HWP 를 바로 읽는다.
        conv, err = _convert_hwp(row, doc, settings.ingest.hwp_convert)
        if conv is not None:
            data, name = conv.data, PurePosixPath(doc.filename).stem + ".hwpx"
            conv_meta = {k: v for k, v in conv.meta.items() if isinstance(v, (str, int, float)) and v != ""}  # 원본 HWP 메타가 우선
            conv_meta |= {"converted": "hwpx", "convert_method": conv.method}
            conv_warn = conv.warnings
        else:
            conv_warn = [f"HWPX 로 바꾸지 못해 HWP 를 바로 읽었습니다: {err}"]
    ex = extract.extract(data, name, settings.ingest.max_chars_per_file,
                         ocr=ocr.reader() if doc.ext in extract.OCR_FORMATS else None)
    if conv_meta and ex.error:  # 변환본을 읽지 못하면 원본 HWP 로 한 번 더
        conv_warn = [f"HWPX 변환본을 읽지 못해 HWP 를 바로 읽었습니다: {ex.error}"]
        conv_meta, row.converted = {}, None
        ex = extract.extract(row.data, doc.filename, settings.ingest.max_chars_per_file)
    doc.warnings = conv_warn + ex.result.warnings
    old = doc.meta or {}
    # 사람이 정했거나 문서시스템이 알려 준 성격, 문서시스템 정보(문서번호 등)는 다시 처리해도 남긴다.
    kept = {k: v for k, v in old.items() if k.startswith("source") or (k.startswith("kind") and old.get("kind_by") in ("user", "source"))}
    meta = {k: v for k, v in ex.result.meta.items() if isinstance(v, (str, int, float, list))}
    doc.meta = meta | conv_meta | {"format": "hwp" if conv_meta else ex.format} | kept
    doc.processed_at = dt.datetime.now(dt.timezone.utc)
    if ex.error:
        doc.status, doc.error = ("skipped" if ex.needs_ocr else "failed"), ex.error
        return []
    segs = [Segment(document_id=doc.id, ord=k, kind=s.kind, text=s.text, loc=s.loc, label=s.label)
            for k, s in enumerate(ex.result.segments)]
    db.add_all(segs)
    db.flush()
    doc.title = (str(ex.result.meta.get("title") or "")[:500]) or PurePosixPath(doc.filename).stem
    classify_into(doc, [s.text for s in segs[:40]])  # 공식문서 · 개인메모 · 참고자료 · 메일 · 외부자료
    doc.segment_count = len(segs)
    doc.char_count = sum(len(s.text) for s in segs)
    doc.status, doc.error = "done", ""
    for segs_in_chunk, heading in make_chunks(segs, settings.search.chunk_chars):
        text = "\n".join(s.text for s in segs_in_chunk)
        db.add(Chunk(
            project_id=doc.project_id, document_id=doc.id, ord=segs_in_chunk[0].ord,
            seg_start=segs_in_chunk[0].ord, seg_end=segs_in_chunk[-1].ord, text=text,
            label=_label_range(segs_in_chunk[0].label, segs_in_chunk[-1].label), heading=heading,
            search_text=build_search_text(doc.title, doc.filename, heading, text),
        ))
    return segs


def process_project(db: Session, project_id: int, progress: Progress | None = None, reprocess_all: bool = False) -> dict:
    """대기 중인 문서를 추출·색인하고, 프로젝트 전체 개인정보를 다시 탐지한 뒤 벡터를 만든다."""
    settings = get_settings()
    progress = progress or (lambda p, m: None)
    stmt = select(Document).where(Document.project_id == project_id)
    # 다시 처리: 원본을 저장해 둔 문서는 모두(OCR 이 꺼져 '제외'였던 스캔 PDF 도 — OCR 을 켠 뒤 다시 읽게)
    stored = Document.id.in_(select(DocumentFile.document_id))
    stmt = stmt.where(or_(Document.status != "skipped", stored)) if reprocess_all else stmt.where(Document.status == "pending")
    docs = list(db.scalars(stmt.order_by(Document.rel_path)))
    failed = 0
    for i, doc in enumerate(docs):
        progress(0.02 + 0.5 * i / max(len(docs), 1), f"본문 추출 중 ({i + 1}/{len(docs)}): {doc.filename}")
        if reprocess_all:
            clear_derived(db, doc.id)
        _extract_document(db, doc, settings)
        failed += doc.status == "failed"
        db.commit()

    progress(0.55, "개인정보 탐지 중")
    pii = detect_project(db, project_id)

    embedded, embed_note = embed_project(db, project_id, lambda p, m: progress(0.6 + 0.4 * p, m))
    progress(1.0, "완료")
    msg = f"{len(docs)}개 처리(실패 {failed}) · 개인정보 {pii}건 · 검색 준비 {embedded}건"
    return {"processed": len(docs) - failed, "failed": failed, "pii": pii, "embedded": embedded,
            "message": msg + (f" · {embed_note}" if embed_note else "")}


def embed_project(db: Session, project_id: int | None, progress: Progress | None = None) -> tuple[int, str]:
    """활성 임베딩 모델로 아직 벡터가 없는(또는 다른 모델로 만든) 청크를 계산한다.

    project_id 가 None 이면 모든 프로젝트를 대상으로 한다(모델을 바꾼 뒤 다시 만들 때).
    """
    progress = progress or (lambda p, m: None)
    embedder = get_embedder()
    if not embedder.enabled:
        return 0, "임베딩 미사용 설정"
    stmt = select(Chunk.id).where((Chunk.embedding.is_(None)) | (Chunk.embed_model != embedder.model_id))
    if project_id is not None:
        stmt = stmt.where(Chunk.project_id == project_id)
    ids = list(db.scalars(stmt.order_by(Chunk.id)))
    if not ids:
        return 0, ""
    try:
        embedder.ensure_ready(lambda p, m: progress(0.3 * p, m))
    except EmbeddingError as e:
        log.warning("임베딩 모델을 준비하지 못했습니다: %s", e)
        return 0, f"검색 준비 건너뜀({e})"
    titles = dict(db.execute(select(Document.id, Document.title)).all())
    done = 0
    batch = max(embedder.batch_size * 2, 16)
    try:
        for i in range(0, len(ids), batch):
            part = list(db.scalars(select(Chunk).where(Chunk.id.in_(ids[i:i + batch]))))
            progress(0.3 + 0.7 * i / len(ids), f"검색 준비 중 ({i}/{len(ids)})")
            # 외부 서비스로 보낼 때는 개인정보를 가린 글을 보낸다.
            bodies = masked_chunk_texts(db, part) if embedder.profile.external else [c.text for c in part]
            texts = [f"{titles.get(c.document_id, '')} | {c.heading}\n{body}".strip() for c, body in zip(part, bodies)]
            for c, v in zip(part, embedder.embed_documents(texts)):
                c.embedding, c.embed_model = v, embedder.model_id
            done += len(part)
            db.commit()
    except EmbeddingError as e:
        db.rollback()
        log.warning("벡터 계산 중단: %s", e)
        return done, f"검색 준비 중단({e})"
    return done, ""


def reset_embeddings(db: Session) -> None:
    """모든 벡터를 지운다(모델을 바꾼 뒤 처음부터 다시 만들 때)."""
    db.execute(update(Chunk).values(embedding=None, embed_model=""))
    db.commit()
