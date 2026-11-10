"""프로젝트 · 자료 투입(폴더 업로드) · 문서 · 원문 보기 · 마크다운 내보내기 · 문서 비교 API."""
from __future__ import annotations

import datetime as dt
import re
import shutil
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import extract, ocr, package, prepare, preview, workspace
from ..auth import can_change_settings
from ..db import get_db
from ..diff import compare, segment_blocks, similar_names
from ..export import markdown_file, project_markdown_zip
from ..ingest import (Registered, ZipTooLarge, converted_hwpx, embed_project, expand_zip, process_project, register_file,
                      register_skipped)
from ..jobs import JobBusy, active_job, hide, job_out, recent_jobs, start_job
from ..models import Chunk, Document, DocumentFile, Handover, HandoverQuestion, Job, PIIFinding, Project, Segment
from ..pii import TYPE_LABELS
from ..pii.service import Context, detect_project, segment_matches
from ..settings import get_settings
from .common import document_out, download, get_document_or_404, get_project_or_404

router = APIRouter()


class ProjectIn(BaseModel):
    name: str
    description: str = ""


def _stats(db: Session, pid: int) -> dict:
    by = dict(db.execute(select(Document.status, func.count()).where(Document.project_id == pid)
                         .group_by(Document.status)).all())
    chunks = db.scalar(select(func.count(Chunk.id)).where(Chunk.project_id == pid)) or 0
    vectors = db.scalar(select(func.count(Chunk.id)).where(Chunk.project_id == pid, Chunk.embedding.is_not(None))) or 0
    return {
        "documents": sum(by.values()), "done": by.get("done", 0), "failed": by.get("failed", 0),
        "skipped": by.get("skipped", 0), "pending": by.get("pending", 0), "chunks": chunks, "vectors": vectors,
        "pii": db.scalar(select(func.count(PIIFinding.id)).where(PIIFinding.project_id == pid)) or 0,
    }


def _project_out(db: Session, p: Project) -> dict:
    h = db.scalar(select(Handover).where(Handover.project_id == p.id))
    handover = {"status": h.status, "version_no": h.version_no, "published_version": h.published_version} if h else None
    open_q = db.scalar(select(func.count(HandoverQuestion.id)).where(HandoverQuestion.project_id == p.id,
                                                                     HandoverQuestion.status == "open")) or 0
    return {"id": p.id, "name": p.name, "description": p.description, "is_demo": p.is_demo,
            "created_at": p.created_at, "stats": _stats(db, p.id), "job": job_out(active_job(db, p.id)), "handover": handover,
            "questions_open": open_q}


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    stmt = select(Project).order_by(Project.is_demo.desc(), Project.id.desc())
    if workspace.enabled():  # 웹 체험판: 이 브라우저의 프로젝트만(처음이면 데모 사본을 만든다)
        workspace.remove_expired(db)
        if get_settings().app.load_demo:
            from ..demo import load_demo
            load_demo(db, owner=workspace.current())
        stmt = stmt.where(Project.owner == workspace.current())
    return [_project_out(db, p) for p in db.scalars(stmt).all()]


@router.post("/projects")
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    if not body.name.strip():
        raise HTTPException(400, "프로젝트 이름을 입력하세요.")
    limit = get_settings().app.max_projects
    if limit and (db.scalar(select(func.count(Project.id)).where(Project.is_demo.is_(False))) or 0) >= limit:
        raise HTTPException(400, f"이 서버에서는 프로젝트를 {limit}개까지 만들 수 있습니다(처리 한도). 쓰지 않는 프로젝트를 지우세요.")
    p = Project(name=body.name.strip()[:200], description=body.description.strip(), owner=workspace.current())
    db.add(p)
    db.commit()
    return _project_out(db, p)


@router.post("/projects/import-package")
def import_package(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """다른 PC 에서 내보낸 옮기기 파일(.baton.zip)를 새 프로젝트로 가져온다. 검색 모델이 다르면 벡터를 다시 계산한다."""
    limit = get_settings().app.max_projects
    if limit and (db.scalar(select(func.count(Project.id)).where(Project.is_demo.is_(False))) or 0) >= limit:
        raise HTTPException(400, f"이 서버에서는 프로젝트를 {limit}개까지 만들 수 있습니다(처리 한도). 쓰지 않는 프로젝트를 지우세요.")
    try:
        p, summary = package.import_package(db, file.file, owner=workspace.current())
    except package.PackageError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    job = None
    if summary["needs_embedding"]:
        def run(s: Session, prog):
            done, note = embed_project(s, p.id, prog)
            return {"embedded": done, "message": f"검색 준비 {done}건" + (f" · {note}" if note else "")}
        try:
            job = start_job(db, p.id, "ingest", run, "검색 준비 대기 중")
        except JobBusy:
            job = None
    return {"project": _project_out(db, p), "summary": summary, "job": job_out(job) if job else None}


@router.get("/projects/{pid}/package")
def export_package(pid: int, db: Session = Depends(get_db)):
    """옮기기 파일(.baton.zip) — 원본 · 추출 결과 · 벡터 · 인수인계서(버전 기록) · 질의응답 · 질문함을 한 파일로(다른 PC 로 옮기기)."""
    import tempfile

    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask

    p = get_project_or_404(db, pid)
    if active_job(db, pid):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 내보내세요.")
    tmp = tempfile.NamedTemporaryFile(prefix="baton_pkg_", suffix=".zip", delete=False)
    try:
        with tmp:
            package.export_package(db, p, tmp)
    except Exception:
        Path(tmp.name).unlink(missing_ok=True)
        raise
    name = re.sub(r'[\\/:*?"<>|]+', "_", p.name).strip() or "프로젝트"
    return FileResponse(tmp.name, media_type="application/zip", filename=f"{name}{package.SUFFIX}",
                        background=BackgroundTask(lambda: Path(tmp.name).unlink(missing_ok=True)))


@router.get("/projects/{pid}")
def get_project(pid: int, db: Session = Depends(get_db)):
    return _project_out(db, get_project_or_404(db, pid))


@router.patch("/projects/{pid}")
def update_project(pid: int, body: ProjectIn, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    p.name, p.description = body.name.strip()[:200] or p.name, body.description.strip()
    db.commit()
    return _project_out(db, p)


@router.delete("/projects/{pid}")
def delete_project(pid: int, request: Request, db: Session = Depends(get_db)):
    p = get_project_or_404(db, pid)
    if active_job(db, pid):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 삭제하세요.")
    if p.is_demo and not can_change_settings(request):
        raise HTTPException(403, "이 서버에서는 관리자만 데모 프로젝트를 지울 수 있습니다(관리자 화면에서 데모를 다시 불러올 수 있음).")
    db.delete(p)
    db.commit()
    return {"ok": True}


# ───────────────────────── 자료 투입 ─────────────────────────

MB = 1024 * 1024
DISK_RESERVE_MB = 1024  # 원본을 저장한 뒤에도 남겨 둘 디스크 여유(DB·처리용)


def _usage(db: Session, pid: int) -> tuple[int, int]:
    """프로젝트에 저장한 원본 수·총 바이트(목록에만 남긴 '제외' 파일은 세지 않음)."""
    n, size = db.execute(select(func.count(Document.id), func.coalesce(func.sum(Document.size), 0))
                         .where(Document.project_id == pid, Document.status != "skipped")).one()
    return int(n), int(size)


def _disk_free_mb() -> int | None:
    """내장 DB 가 있는 디스크의 여유(MB). 외부 DB(DATABASE_URL)는 이 PC 디스크와 무관하므로 None."""
    if get_settings().database.url.strip():
        return None
    path = get_settings().data_path
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free // MB


@router.get("/projects/{pid}/upload-rules")
def upload_rules(pid: int, db: Session = Depends(get_db)):
    """올리기 전 살펴보기: 화면이 서버와 같은 규칙으로 미리 걸러 지원하는 형식만 보내도록 규칙·한도·사용량을 준다."""
    get_project_or_404(db, pid)
    s = get_settings()
    files, stored = _usage(db, pid)
    exts = set(s.ingest.extensions) & extract.SUPPORTED
    if not ocr.enabled():  # 그림은 OCR 이 켜져 있을 때만 처리한다
        exts -= set(extract.IMAGE_EXTS)
    return {"extensions": sorted(exts | {"zip"}),
            "exclude_dirs": s.ingest.exclude_dirs, "exclude_files": s.ingest.exclude_files,
            "max_file_mb": s.app.max_file_mb, "max_upload_mb": s.app.max_upload_mb,
            "max_files": s.app.max_files, "max_project_mb": s.app.max_project_mb,
            "files": files, "stored_mb": round(stored / MB, 1),
            "disk_free_mb": _disk_free_mb(), "disk_reserve_mb": DISK_RESERVE_MB}


@router.post("/projects/{pid}/files")
async def upload_files(pid: int, files: list[UploadFile] = File(...), paths: list[str] = Form(default=[]),
                       db: Session = Depends(get_db)):
    """폴더 선택·끌어놓기·여러 파일·ZIP 업로드. paths 는 폴더 기준 상대 경로(files 와 같은 순서).

    화면은 큰 폴더를 여러 번에 나눠 보내고, 다 보낸 뒤 /process 로 처리를 시작한다.
    지원하지 않는 형식은 화면이 내용을 보내지 않고 /skipped 로 목록만 남긴다.
    """
    get_project_or_404(db, pid)
    if active_job(db, pid):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 올리세요.")
    settings = get_settings()
    max_file = settings.app.max_file_mb * 1024 * 1024
    have, stored = _usage(db, pid)
    if settings.app.max_files:
        if have + len(files) > settings.app.max_files:
            raise HTTPException(413, f"이 서버에서는 프로젝트 하나에 파일 {settings.app.max_files}개까지 올릴 수 있습니다"
                                     f"(지금 {have}개, 처리 한도). 내 PC 에서 실행하면 한도를 늘릴 수 있습니다.")
    summary, too_big, total = Registered(), [], 0
    for i, uf in enumerate(files):
        rel = (paths[i] if i < len(paths) and paths[i] else uf.filename) or f"file{i}"
        data = await uf.read()
        total += len(data)
        if rel.lower().endswith(".zip") and package.is_package(data):
            raise HTTPException(400, "이 파일은 전임자가 보낸 옮기기 파일입니다. [프로젝트] 화면의 [전임자에게 받은 파일 열기]로 여세요.")
        if total > settings.app.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"한 번에 올릴 수 있는 용량({settings.app.max_upload_mb}MB)을 넘었습니다.")
        if settings.app.max_project_mb and stored + total > settings.app.max_project_mb * MB:
            raise HTTPException(413, f"프로젝트 하나에 저장할 수 있는 원본 총량({settings.app.max_project_mb:,}MB)을 넘습니다"
                                     f"(지금 {stored / MB:,.0f}MB). 하위 폴더만 고르거나 .env 의 MAX_PROJECT_MB 를 늘리세요.")
        if rel.lower().endswith(".zip"):
            # 풀린 크기 한도: 프로젝트에 남은 자리(한도가 없으면 한 번에 올리는 용량의 10배)
            room = settings.app.max_project_mb * MB - stored if settings.app.max_project_mb else 10 * settings.app.max_upload_mb * MB
            try:
                entries = expand_zip(data, rel[:-4], max_total=max(room, 0) or 1, max_file=max_file)
            except ZipTooLarge as e:
                raise HTTPException(413, f"{rel}: {e}") from e
            except zipfile.BadZipFile as e:
                raise HTTPException(400, f"{rel}: ZIP 파일을 열 수 없습니다(손상·암호).") from e
        else:
            entries = [(rel, data)]
        for name, content in entries:
            if content is None or len(content) > max_file:
                too_big.append(name)
                continue
            register_file(db, pid, name, content, settings, summary)
    free = _disk_free_mb()
    if free is not None and free - total / MB < DISK_RESERVE_MB:
        db.rollback()
        raise HTTPException(507, f"디스크 여유가 부족합니다(남은 {free:,}MB, 저장 뒤에도 {DISK_RESERVE_MB:,}MB 는 남겨야 함). "
                                 "다른 파일을 정리하거나 DATA_DIR 을 여유 있는 드라이브로 옮기세요.")
    db.commit()
    return summary.as_dict() | {"too_big": too_big}


class SkippedFile(BaseModel):
    path: str = Field(max_length=2000)
    size: int = 0
    reason: str = Field(default="", max_length=100)


class SkippedIn(BaseModel):
    files: list[SkippedFile] = Field(max_length=5000)


@router.post("/projects/{pid}/skipped")
def register_skipped_files(pid: int, body: SkippedIn, db: Session = Depends(get_db)):
    """보내지 않은 파일(지원하지 않는 형식·크기 초과·읽지 못함)을 내용 없이 목록에만 '제외'로 남긴다."""
    get_project_or_404(db, pid)
    if active_job(db, pid):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 올리세요.")
    settings, summary = get_settings(), Registered()
    for f in body.files:
        register_skipped(db, pid, f.path, f.size, f.reason, settings, summary)
    db.commit()
    return summary.as_dict()


@router.get("/connectors")
def list_connectors():
    """문서시스템 연계 목록(config.yaml 의 connectors)."""
    from .. import connectors
    return connectors.available()


@router.get("/connectors/{key}/documents")
def connector_documents(key: str, q: str = ""):
    from .. import connectors
    try:
        c = connectors.get(key)
        return {"system": c.system, "documents": [d.__dict__ for d in c.list(q.strip())]}
    except connectors.ConnectorError as e:
        raise HTTPException(400, str(e))


class ImportIn(BaseModel):
    connector: str
    ids: list[str]


@router.post("/projects/{pid}/import")
def import_from_connector(pid: int, body: ImportIn, db: Session = Depends(get_db)):
    """문서시스템에서 고른 문서를 가져와 등록하고 처리를 시작한다(폴더 투입과 같은 처리)."""
    from .. import connectors

    get_project_or_404(db, pid)
    if active_job(db, pid):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 가져오세요.")
    if not body.ids:
        raise HTTPException(400, "가져올 문서를 고르세요.")
    try:
        summary = connectors.import_documents(db, pid, body.connector, body.ids[:500])
    except connectors.ConnectorError as e:
        raise HTTPException(400, str(e))
    return summary.as_dict() | _start(db, pid, reprocess=False)


def _start(db: Session, pid: int, reprocess: bool) -> dict:
    try:
        job = start_job(db, pid, "ingest", lambda s, prog: process_project(s, pid, prog, reprocess_all=reprocess),
                        "자료 처리 대기 중")
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


@router.post("/projects/{pid}/process")
def process(pid: int, db: Session = Depends(get_db)):
    """올린 파일 중 대기 상태인 것을 처리한다(추출 → 개인정보 → 청크 → 벡터)."""
    get_project_or_404(db, pid)
    return _start(db, pid, reprocess=False)


@router.post("/projects/{pid}/reprocess")
def reprocess(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    return _start(db, pid, reprocess=True)


@router.get("/jobs")
def list_jobs(project_id: int | None = None, db: Session = Depends(get_db)):
    """작업 현황(도우미): 진행 중인 작업 전부와 최근에 끝난 작업. 이 작업공간에서 보이는 프로젝트의 것만 보인다.

    결과(result)는 크므로 빼고, 화면이 결과로 이어 갈 수 있는 짧은 값(버전 번호)만 남긴다. 결과는 GET /jobs/{id}.
    """
    if project_id is not None:
        get_project_or_404(db, project_id)
    owner = workspace.current() if workspace.enabled() else None
    out = []
    for j, name in recent_jobs(db, project_id, owner):
        row = job_out(j)
        res = row.pop("result") or {}
        row["version_no"] = res.get("version_no") or (res.get("manual") or {}).get("version_no")
        out.append(row | {"project_name": name})
    return {"jobs": out, "prepare": prepare.summary()}


class HideJobsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)


@router.post("/jobs/hide")
def hide_jobs(body: HideJobsIn, db: Session = Depends(get_db)):
    """끝난 작업을 작업 현황에서 지운다(목록에서만 — 결과 화면 주소는 그대로 열리고, 오래된 기록은 앱이 켤 때 정리한다)."""
    owner = workspace.current() if workspace.enabled() else None
    return {"hidden": hide(db, body.ids, owner)}


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    if job.project_id is not None:
        get_project_or_404(db, job.project_id)
    return job_out(job)


# ───────────────────────── 문서 ─────────────────────────

@router.get("/projects/{pid}/documents")
def list_documents(pid: int, db: Session = Depends(get_db)):
    get_project_or_404(db, pid)
    docs = db.scalars(select(Document).where(Document.project_id == pid).order_by(Document.rel_path)).all()
    return [document_out(d) for d in docs]


@router.get("/documents/{did}")
def get_document(did: int, deid: bool = False, db: Session = Depends(get_db)):
    """원문 보기: 추출 단위(Segment)와 위치, 개인정보 위치. deid=true 이면 비식별 글도 함께 준다."""
    doc = get_document_or_404(db, did)
    matches = segment_matches(db, did)
    findings: dict[int, list[PIIFinding]] = {}
    for f in db.scalars(select(PIIFinding).where(PIIFinding.document_id == did).order_by(PIIFinding.start)):
        findings.setdefault(f.segment_id, []).append(f)
    ctx = Context(db, db.get(Project, doc.project_id)) if deid else None
    segs = []
    for s in db.scalars(select(Segment).where(Segment.document_id == did).order_by(Segment.ord)):
        item = {"id": s.id, "ord": s.ord, "kind": s.kind, "label": s.label, "loc": s.loc, "text": s.text,
                "pii": [{"id": f.id, "start": f.start, "end": f.end, "type": f.pii_type,
                         "label": TYPE_LABELS.get(f.pii_type, f.pii_type), "method": f.method}
                        for f in findings.get(s.id, [])]}
        if ctx:
            item["deid_text"] = ctx.deid.apply(s.text, matches.get(s.id, []))
        segs.append(item)
    return document_out(doc) | {"segments": segs}


@router.get("/documents/{did}/original")
def download_original(did: int, inline: bool = False, db: Session = Depends(get_db)):
    """원본 내려받기. inline=true 이면 PDF 를 브라우저에서 바로 연다(주소 끝 #page=3 으로 그 쪽으로 이동)."""
    doc = get_document_or_404(db, did)
    row = db.get(DocumentFile, did)
    if row is None:
        raise HTTPException(404, "보관된 원본이 없습니다(처리 제외 파일).")
    if inline and doc.ext == "pdf":
        return Response(row.data, media_type="application/pdf",
                        headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"})
    return download(row.data, doc.filename)


@router.get("/documents/{did}/hwpx")
def download_converted(did: int, db: Session = Depends(get_db)):
    """HWP 문서를 HWPX 로 바꾼 변환본 내려받기(원본 HWP 는 그대로)."""
    doc = get_document_or_404(db, did)
    if doc.ext != "hwp":
        raise HTTPException(400, "HWP 문서만 HWPX 변환본이 있습니다.")
    data = converted_hwpx(db, doc)
    if data is None:
        raise HTTPException(404, "HWPX 로 바꾸지 못한 문서입니다(배포용·암호·손상 문서 등). 원본을 내려받으세요.")
    return download(data, doc.filename[:-4] + ".hwpx")


@router.get("/documents/{did}/preview")
def preview_document(did: int, deid: bool = False, db: Session = Depends(get_db)):
    """원문 미리보기(HTML): 원본을 원래 모양에 가깝게 그린다. deid=true 면 글자의 개인정보를 프로젝트 방식으로 바꿔 보여 준다.
    올린 파일로 만든 HTML 이므로 스크립트·외부 요청을 막는 CSP 를 붙인다(화면은 sandbox iframe 으로 띄운다)."""
    doc = get_document_or_404(db, did)
    row = db.get(DocumentFile, did)
    if row is None:
        raise HTTPException(404, "보관된 원본이 없습니다(처리 제외 파일).")
    masker = preview.Masker(Context(db, db.get(Project, doc.project_id))) if deid else None

    def segments():
        return db.scalars(select(Segment).where(Segment.document_id == did).order_by(Segment.ord)).all()

    ext, name, data = doc.ext, doc.filename, row.data
    if doc.ext == "hwp" and (hwpx := converted_hwpx(db, doc)):  # HWP 는 HWPX 변환본으로 그린다(출처 위치 id 가 같다)
        ext, name, data = "hwpx", doc.filename[:-4] + ".hwpx", hwpx
    body = preview.render(ext, name, data, segments, doc.meta, masker)
    return Response(body, media_type="text/html; charset=utf-8",
                    headers={"Content-Security-Policy": preview.CSP, "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


def _done_document(db: Session, did: int) -> Document:
    doc = get_document_or_404(db, did)
    if doc.status != "done":
        raise HTTPException(400, "처리가 끝난 문서만 쓸 수 있습니다.")
    return doc


@router.get("/documents/{did}/markdown")
def document_markdown(did: int, deid: bool = False, download_file: bool = False, db: Session = Depends(get_db)):
    """표·제목을 살린 마크다운(deid=true 면 개인정보 비식별). download_file=true 면 파일로 내려받는다."""
    doc = _done_document(db, did)
    ctx = Context(db, db.get(Project, doc.project_id)) if deid else None
    name, text = markdown_file(db, doc, ctx)
    if download_file:
        return download(text.encode("utf-8"), name.rsplit("/", 1)[-1], "text/markdown; charset=utf-8")
    return {"filename": name, "markdown": text}


@router.get("/projects/{pid}/markdown")
def project_markdown(pid: int, deid: bool = True, db: Session = Depends(get_db)):
    """프로젝트 전체 마크다운 ZIP(폴더 구조 유지, 목차 포함). 기본은 비식별."""
    project = get_project_or_404(db, pid)
    data = project_markdown_zip(db, project, deid)
    suffix = "비식별" if deid else "원문"
    return download(data, f"마크다운_{suffix}_{project.name}_{dt.date.today():%Y%m%d}.zip", "application/zip")


@router.get("/documents/{a}/compare/{b}")
def compare_documents(a: int, b: int, deid: bool = False, db: Session = Depends(get_db)):
    """두 문서 비교(신구대조): 왼쪽 a(이전) ↔ 오른쪽 b(이후). 문단·표 행을 맞대고 글자·칸 단위로 차이를 보인다."""
    left, right = _done_document(db, a), _done_document(db, b)
    if left.project_id != right.project_id:
        raise HTTPException(400, "같은 프로젝트의 문서끼리 비교할 수 있습니다.")
    ctx = Context(db, db.get(Project, left.project_id)) if deid else None
    lb, lh = segment_blocks(db, left, ctx)
    rb, rh = segment_blocks(db, right, ctx)
    result = compare(lb, rb, lh, rh)
    path = ctx.path if ctx else (lambda x: x)
    return result | {"left": document_out(left) | {"rel_path": path(left.rel_path)},
                     "right": document_out(right) | {"rel_path": path(right.rel_path)}, "deid": deid}


@router.get("/documents/{did}/similar")
def similar_documents(did: int, db: Session = Depends(get_db)):
    """이름이 비슷한 문서(같은 문서의 다른 버전일 가능성) — 비교 후보."""
    doc = get_document_or_404(db, did)
    others = db.execute(select(Document.id, Document.rel_path).where(
        Document.project_id == doc.project_id, Document.id != did, Document.status == "done")).all()
    scored = similar_names(doc.rel_path, [(o.id, o.rel_path) for o in others])
    by_id = {o.id: o.rel_path for o in others}
    return [{"id": i, "rel_path": by_id[i], "score": sc} for i, sc in scored]


@router.delete("/documents/{did}")
def delete_document(did: int, db: Session = Depends(get_db)):
    doc = get_document_or_404(db, did)
    if active_job(db, doc.project_id):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 삭제하세요.")
    pid = doc.project_id
    db.delete(doc)
    db.commit()
    detect_project(db, pid)  # 이 문서에서만 찾았던 이름이 다른 문서에 남지 않도록 다시 탐지
    return {"ok": True}
