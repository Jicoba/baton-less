"""개인정보 탐지 결과 · 검토 규칙 · 비식별 방식 · 비식별본 내려받기 API."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..jobs import active_job
from ..models import Document, PIIFinding, PIIRule, Project, Segment
from ..pii import METHODS, PRIORITY, TYPE_LABELS, PIIMatch, mask_value
from ..pii.service import Context, deidentified_file, detect_project, export_project_zip, grouped_values, project_policy
from .common import download, get_document_or_404, get_project_or_404

router = APIRouter()


def _summary(db: Session, project: Project) -> dict:
    pid = project.id
    by_type = dict(db.execute(select(PIIFinding.pii_type, func.count()).where(PIIFinding.project_id == pid)
                              .group_by(PIIFinding.pii_type)).all())
    by_doc = db.execute(select(Document.id, Document.rel_path, Document.ext, Document.pii_count)
                        .where(Document.project_id == pid, Document.status == "done")
                        .order_by(Document.pii_count.desc(), Document.rel_path)).all()
    rules = db.scalars(select(PIIRule).where(PIIRule.project_id == pid).order_by(PIIRule.id.desc())).all()
    return {
        "total": sum(by_type.values()),
        "types": [{"type": t, "label": TYPE_LABELS[t], "count": by_type.get(t, 0)} for t in PRIORITY],
        "documents": [{"id": d.id, "rel_path": d.rel_path, "ext": d.ext, "count": d.pii_count} for d in by_doc],
        "values": grouped_values(db, pid),
        "rules": [{"id": r.id, "type": r.pii_type, "label": TYPE_LABELS.get(r.pii_type, r.pii_type), "value": r.value,
                   "masked": mask_value(PIIMatch(r.pii_type, 0, len(r.value), r.value)), "action": r.action,
                   "created_at": r.created_at} for r in rules],
        "policy": project_policy(project),
        "methods": METHODS,
    }


@router.get("/projects/{pid}/pii")
def pii_summary(pid: int, db: Session = Depends(get_db)):
    return _summary(db, get_project_or_404(db, pid))


class RuleIn(BaseModel):
    action: str                  # exclude(개인정보 아님) | include(개인정보로 지정)
    finding_id: int | None = None  # 탐지 목록에서 고를 때
    pii_type: str = ""           # 직접 입력할 때
    value: str = ""


@router.post("/projects/{pid}/pii/rules")
def add_rule(pid: int, body: RuleIn, db: Session = Depends(get_db)):
    """검토 결과를 규칙으로 저장하고 프로젝트 전체를 다시 탐지한다."""
    project = get_project_or_404(db, pid)
    if body.action not in ("exclude", "include"):
        raise HTTPException(400, "action 은 exclude 또는 include 입니다.")
    if active_job(db, pid):
        raise HTTPException(409, "자료 처리가 끝난 뒤 검토하세요.")
    pii_type, value = body.pii_type, body.value.strip()
    if body.finding_id:
        f = db.get(PIIFinding, body.finding_id)
        if f is None or f.project_id != pid:
            raise HTTPException(404, "탐지 결과를 찾을 수 없습니다.")
        seg = db.get(Segment, f.segment_id)
        pii_type, value = f.pii_type, seg.text[f.start:f.end]
    if pii_type not in TYPE_LABELS:
        raise HTTPException(400, "개인정보 유형을 고르세요.")
    if not (1 < len(value) <= 300):
        raise HTTPException(400, "값을 2~300자로 입력하세요.")
    rule = db.scalar(select(PIIRule).where(PIIRule.project_id == pid, PIIRule.pii_type == pii_type, PIIRule.value == value))
    if rule is None:
        db.add(PIIRule(project_id=pid, pii_type=pii_type, value=value, action=body.action))
    else:
        rule.action = body.action
    db.commit()
    detect_project(db, pid)
    return _summary(db, project)


@router.delete("/projects/{pid}/pii/rules/{rule_id}")
def delete_rule(pid: int, rule_id: int, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    rule = db.get(PIIRule, rule_id)
    if rule is None or rule.project_id != pid:
        raise HTTPException(404, "규칙을 찾을 수 없습니다.")
    db.delete(rule)
    db.commit()
    detect_project(db, pid)
    return _summary(db, project)


class PolicyIn(BaseModel):
    policy: dict[str, str]


@router.put("/projects/{pid}/pii/policy")
def set_policy(pid: int, body: PolicyIn, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    bad = {k: v for k, v in body.policy.items() if k not in TYPE_LABELS or v not in METHODS}
    if bad:
        raise HTTPException(400, f"알 수 없는 유형 또는 방식: {bad}")
    project.pii_policy = dict(body.policy)
    db.commit()
    return _summary(db, project)


@router.post("/projects/{pid}/pii/redetect")
def redetect(pid: int, db: Session = Depends(get_db)):
    project = get_project_or_404(db, pid)
    detect_project(db, pid)
    return _summary(db, project)


@router.get("/documents/{did}/deidentified")
def download_deidentified(did: int, inline: bool = False, db: Session = Depends(get_db)):
    """문서 하나의 비식별본(엑셀·CSV 는 같은 형식, 그 밖은 텍스트). inline=true 면 PDF 를 브라우저에서 바로 연다(미리보기)."""
    doc = get_document_or_404(db, did)
    if doc.status != "done":
        raise HTTPException(400, "처리가 끝난 문서만 내려받을 수 있습니다.")
    name, data, media = deidentified_file(db, doc, Context(db, db.get(Project, doc.project_id)))
    if inline and media == "application/pdf":
        return Response(data, media_type=media, headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"})
    return download(data, name.rsplit("/", 1)[-1], media)


@router.get("/projects/{pid}/pii/export")
def export_zip(pid: int, db: Session = Depends(get_db)):
    """프로젝트 전체 비식별본 + 처리 보고서(ZIP)."""
    project = get_project_or_404(db, pid)
    data = export_project_zip(db, project)
    return download(data, f"비식별본_{project.name}_{dt.date.today():%Y%m%d}.zip", "application/zip")
