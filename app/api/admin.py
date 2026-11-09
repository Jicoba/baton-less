"""관리자 API: 구현 단계 · 자가 점검 · 시스템 상태 · 벡터 다시 만들기 · 데모 다시 불러오기
· 기술 스택·참고 자료·기능 적용 현황(DB) · 임베딩 모델 고르기(PC 메모리 맞춤). LLM 모델은 app/api/llm.py."""
from __future__ import annotations

import platform
import shutil
import sys

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__, auth, catalog, envfile, llm, prepare, workspace
from ..db import db_info, get_db
from ..demo import demo_project, load_demo
from ..embed import EmbeddingError, OnnxEmbedder, active_key, get_embedder, set_active
from ..embed_catalog import catalog as embed_catalog
from ..embed_eval import run_eval
from ..ingest import embed_project, reset_embeddings
from ..jobs import JobBusy, active_job, job_out, running_exclusive, start_job
from ..models import CatalogItem, Chunk, Document, Job, PIIFinding, Project
from ..roadmap import CHECKS, load_roadmap, run_checks
from ..settings import get_settings

router = APIRouter(prefix="/admin")
public = APIRouter()  # 관리자가 아니어도 쓰는 것(모든 화면 위쪽의 상태 표시)


@public.get("/status")
def status(db: Session = Depends(get_db)):
    """위쪽 바 상태 표시: 시스템 정보 없이 검색 모델 · AI · 진행 중인 작업 · 오프라인 여부만."""
    emb = get_embedder()
    key = llm.active_key()
    prof = get_settings().llm.profiles[key]
    # 기능별 AI 로 지금 쓰는 AI 와 다른 모델을 쓰는 기능(경량 짝이 자동으로 맡는 요약·분류·사실표는 빼고) — 화면마다 다른 AI 가 보여도 헷갈리지 않게
    others = [{"task": t, "label": label, "name": llm.model_label(f"{k}:{llm.model_name(k)}")}
              for t, label in llm.TASKS.items() if (k := llm.task_key(t)) not in (key, prof.light)]
    return {"embedding": {"active": emb.key, "status": emb.status()},
            "llm": {"active": key, "label": prof.label or key, "kind": prof.kind, "place": llm.place(prof),
                    "name": llm.model_label(f"{key}:{llm.model_name(key)}"), "tasks": others},
            "offline": get_settings().app.offline, "job": job_out(active_job(db, None)), "prepare": prepare.summary()}


class AccessIn(BaseModel):
    access_code: str | None = None  # 일반 사용자 코드(빈 글이면 코드 없이)
    admin_code: str | None = None   # 관리자 코드


@router.get("/access")
def access_codes():
    """운영자가 사람들에게 알려 줄 일반 사용자 코드. 관리자 코드는 내보내지 않는다."""
    return {"access_code": get_settings().app.access_code}


@router.put("/access")
def set_access_codes(body: AccessIn, request: Request):
    """코드를 바꾸면 .env 에 저장하고 바로 적용한다(전에 들어온 사람은 코드를 다시 넣는다)."""
    app = get_settings().app
    if body.admin_code is not None and len(body.admin_code.strip()) < 4:
        raise HTTPException(400, "관리자 코드는 4글자 이상이어야 합니다.")
    if body.access_code and len(body.access_code.strip()) < 4:
        raise HTTPException(400, "접근 코드는 4글자 이상이어야 합니다(없애려면 비워 두세요).")
    if app.isolate_projects == "auto":  # auto 는 코드 유무로 정해진다 — 켜 둔 동안 코드를 바꿔도 지금 상태를 그대로 둔다
        app.isolate_projects = "true" if workspace.enabled() else "false"
    try:
        if body.access_code is not None:
            envfile.set_value("APP_ACCESS_CODE", body.access_code)
            app.access_code = body.access_code.strip()
        if body.admin_code is not None:
            envfile.set_value("APP_ADMIN_CODE", body.admin_code)
            app.admin_code = body.admin_code.strip()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    resp = JSONResponse({"ok": True})
    secure = request.url.scheme == "https"
    # 코드를 바꾼 사람은 다시 넣지 않게 새 코드의 쿠키를 준다
    if body.admin_code is not None:
        resp.set_cookie(auth.ADMIN_COOKIE, auth.admin_token(), httponly=True, samesite="lax", max_age=60 * 60 * 12, secure=secure)
    if body.access_code:
        resp.set_cookie(auth.COOKIE, auth.token(app.access_code), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 14, secure=secure)
    return resp


@router.get("/roadmap")
def roadmap():
    return load_roadmap()


class ChecksIn(BaseModel):
    names: list[str] = []


@router.get("/checks")
def list_checks():
    return [{"id": k, "title": t} for k, (t, _) in CHECKS.items()]


@router.post("/checks")
def checks(body: ChecksIn, db: Session = Depends(get_db)):
    return run_checks(db, body.names or None)


@router.get("/system")
def system(db: Session = Depends(get_db)):
    s = get_settings()
    emb = get_embedder()
    model_id = emb.model_id
    total_chunks = db.scalar(select(func.count(Chunk.id))) or 0
    current = db.scalar(select(func.count(Chunk.id)).where(Chunk.embed_model == model_id, Chunk.embedding.is_not(None))) if model_id else 0
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "database": db_info(),
        "embedding": {
            "active": emb.key, "label": emb.profile.label, "provider": emb.profile.provider,
            "model_id": model_id, "dim": emb.profile.dim, "status": emb.status(),
        },
        "offline": s.app.offline,
        "llm": {"active": llm.active_key(), "label": s.llm.profiles[llm.active_key()].label or llm.active_key(),
                "name": llm.model_label(f"{llm.active_key()}:{llm.model_name(llm.active_key())}"),
                "status": llm.get_llm().status()},
        "counts": {
            "projects": db.scalar(select(func.count(Project.id))) or 0,
            "documents": db.scalar(select(func.count(Document.id))) or 0,
            "chunks": total_chunks,
            "vectors_current": current or 0,
            "pii": db.scalar(select(func.count(PIIFinding.id))) or 0,
        },
        "access_code": bool(s.app.access_code),
        "job": job_out(active_job(db, None)),
    }


def _busy(db: Session) -> bool:
    return bool(db.scalar(select(Job.id).where(Job.status.in_(("queued", "running"))).limit(1)))


def _start_embed_job(db: Session, full: bool = False) -> Job:
    """모든 프로젝트에서 지금 모델의 벡터가 없는 청크를 계산한다(모델이 없으면 먼저 내려받음)."""
    def run(s: Session, prog):
        if full:
            reset_embeddings(s)
        done, note = embed_project(s, None, prog)
        return {"embedded": done, "message": f"벡터 {done}개 계산" + (f" · {note}" if note else "")}

    if _busy(db):
        raise JobBusy("처리 중인 작업이 있습니다. 끝난 뒤 다시 시도하세요.")
    return start_job(db, None, "embed", run, "벡터 계산 대기 중")


@router.post("/reembed")
def reembed(full: bool = False, db: Session = Depends(get_db)):
    """활성 임베딩 모델 벡터가 없는 청크를 계산한다. full=true 면 모든 벡터를 지우고 처음부터 만든다."""
    if not get_embedder().enabled:
        raise HTTPException(400, "임베딩 미사용 설정입니다.")
    try:
        job = _start_embed_job(db, full)
    except JobBusy as e:
        raise HTTPException(409, str(e))
    return {"job": job_out(job)}


# ───────────────────────── 임베딩 모델 고르기 ─────────────────────────

def _embedding_state(db: Session) -> dict:
    total = db.scalar(select(func.count(Chunk.id))) or 0
    emb = get_embedder()
    have = db.scalar(select(func.count(Chunk.id)).where(Chunk.embed_model == emb.model_id,
                                                        Chunk.embedding.is_not(None))) if emb.model_id else 0
    out = embed_catalog(total)
    out["vectors_current"] = have or 0
    out["job"] = job_out(db.scalar(select(Job).where(*running_exclusive()).order_by(Job.id.desc())))
    return out


@router.get("/embedding")
def embedding_catalog(db: Session = Depends(get_db)):
    """모델 목록 + 이 PC 메모리에 맞는지(여유·빠듯함·부족) + 추천 + 이 PC 실측."""
    return _embedding_state(db)


class EmbeddingIn(BaseModel):
    key: str | None = None   # None 이면 설정 파일(EMBED_ACTIVE) 기본값으로 되돌린다
    rebuild: bool = True     # 바꾼 뒤 벡터를 계산한다(모델이 없으면 먼저 내려받음)


@router.put("/embedding")
def choose_embedding(body: EmbeddingIn, db: Session = Depends(get_db)):
    settings = get_settings()
    if body.key is not None and body.key not in settings.embedding.profiles:
        raise HTTPException(400, f"없는 모델입니다: {body.key}")
    if _busy(db):
        raise HTTPException(409, "처리 중인 작업이 끝난 뒤 모델을 바꾸세요.")
    target = body.key or settings.embedding.active
    row = next(r for r in embed_catalog()["profiles"] if r["key"] == target)
    if not row["available"]:
        raise HTTPException(400, row["reason"])
    try:
        emb = set_active(body.key)
    except EmbeddingError as e:
        raise HTTPException(400, str(e))
    job = _start_embed_job(db) if body.rebuild and emb.enabled else None
    out = _embedding_state(db)
    out["started"] = job_out(job)
    return out


@router.post("/embedding/eval")
def embedding_eval(db: Session = Depends(get_db)):
    """데모 자료로 지금 모델의 의미 검색 품질을 시험한다(질문 18개)."""
    emb = get_embedder()
    if not emb.enabled:
        raise HTTPException(400, "임베딩을 쓰지 않는 설정입니다.")
    demo = demo_project(db)
    if demo is None:
        raise HTTPException(404, "데모 프로젝트가 없습니다([데모 다시 불러오기] 후 시험하세요).")
    missing = db.scalar(select(func.count(Chunk.id)).where(
        Chunk.project_id == demo.id, (Chunk.embedding.is_(None)) | (Chunk.embed_model != emb.model_id))) or 0
    if missing:
        raise HTTPException(409, f"데모 자료에 지금 모델의 벡터가 {missing}개 모자랍니다. 벡터 계산이 끝난 뒤 시험하세요.")
    try:
        return run_eval(db, demo.id, emb)
    except (ValueError, EmbeddingError) as e:
        raise HTTPException(400, str(e))


@router.delete("/embedding/{key}/files")
def delete_model_files(key: str):
    """내려받은 모델 파일을 지워 디스크를 비운다(지금 쓰는 모델은 지울 수 없다)."""
    profile = get_settings().embedding.profiles.get(key)
    if profile is None or profile.provider != "onnx":
        raise HTTPException(404, "이 PC 에 내려받는 모델이 아닙니다.")
    if key == active_key():
        raise HTTPException(400, "지금 쓰는 모델은 지울 수 없습니다.")
    shutil.rmtree(OnnxEmbedder(key, profile).dir, ignore_errors=True)
    return {"ok": True}


# ───────────────────────── 기술 스택 · 참고 자료 · 기능 적용 현황 ─────────────────────────

@router.get("/catalog")
def catalog_list(db: Session = Depends(get_db)):
    return catalog.list_all(db)


class CatalogIn(BaseModel):
    kind: str = ""
    parent: str = ""
    title: str | None = None
    category: str | None = None
    status: str | None = None
    data: dict | None = None


def _catalog_row(db: Session, item_id: str) -> CatalogItem:
    row = db.get(CatalogItem, item_id)
    if row is None:
        raise HTTPException(404, "항목을 찾을 수 없습니다.")
    return row


_URL_FIELDS = {"url", "links"}


def _clean_data(data: dict | None) -> dict | None:
    """화면에서 보낸 내용 필드는 글자(또는 글자 목록)만 받는다. 주소는 http(s) 만 받는다(javascript: 등 차단)."""
    if data is None:
        return None
    out: dict = {}
    for k, v in data.items():
        if not isinstance(k, str) or len(k) > 40:
            continue
        if isinstance(v, str):
            v = v.strip()[:4000]
        elif isinstance(v, list):
            v = [str(x).strip()[:500] for x in v[:30]]
        else:
            continue
        if k in _URL_FIELDS:
            bad = [u for u in (v if isinstance(v, list) else [v]) if u and not u.lower().startswith(("http://", "https://"))]
            if bad:
                raise HTTPException(400, f"주소는 http:// 또는 https:// 로 시작해야 합니다: {bad[0][:80]}")
        out[k] = v
    return out


@router.post("/catalog")
def catalog_create(body: CatalogIn, db: Session = Depends(get_db)):
    try:
        row = catalog.create(db, body.kind, body.title or "", parent=body.parent, category=body.category or "",
                             status=body.status or "", data=_clean_data(body.data))
    except catalog.CatalogError as e:
        raise HTTPException(400, str(e))
    return catalog.item_out(row)


@router.patch("/catalog/{item_id}")
def catalog_update(item_id: str, body: CatalogIn, db: Session = Depends(get_db)):
    try:
        row = catalog.update(db, _catalog_row(db, item_id), title=body.title, category=body.category,
                             status=body.status, data=_clean_data(body.data))
    except catalog.CatalogError as e:
        raise HTTPException(400, str(e))
    return catalog.item_out(row)


@router.post("/catalog/{item_id}/reset")
def catalog_reset(item_id: str, db: Session = Depends(get_db)):
    try:
        return catalog.item_out(catalog.reset(db, _catalog_row(db, item_id)))
    except catalog.CatalogError as e:
        raise HTTPException(400, str(e))


@router.delete("/catalog/{item_id}")
def catalog_delete(item_id: str, db: Session = Depends(get_db)):
    try:
        catalog.delete(db, _catalog_row(db, item_id))
    except catalog.CatalogError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/demo/reset")
def reset_demo(db: Session = Depends(get_db)):
    """데모 프로젝트를 지우고 모의데이터와 스냅샷에서 다시 불러온다."""
    current = demo_project(db)
    if current and active_job(db, current.id):
        raise HTTPException(409, "데모 자료를 처리하는 중입니다. 끝난 뒤 다시 시도하세요.")
    p = load_demo(db, force=True)
    if p is None:
        raise HTTPException(404, "모의데이터 폴더(demo/mock_data)가 없습니다.")
    return {"project_id": p.id}
