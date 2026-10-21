"""관리자 화면: 구현 단계표(docs/roadmap.yaml)와 자가 점검.

자가 점검은 실제 기능을 작게 돌려 본다(모의데이터 추출, 검색, 개인정보 탐지 등).
결과: ok(통과) | warn(동작하지만 확인 필요) | fail(실패) | skip(점검할 수 없음)
"""
from __future__ import annotations

import io
import time
import zipfile
from dataclasses import dataclass
from typing import Callable

import yaml
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import extract
from .db import db_info
from .demo import MOCK_DIR, demo_project
from .embed import get_embedder
from .ingest import expand_zip
from .models import Chunk, Document
from .pii import Deidentifier, PIIDetector
from .search import search
from .settings import ROOT_DIR

ROADMAP = ROOT_DIR / "docs" / "roadmap.yaml"


def load_roadmap() -> dict:
    data = yaml.safe_load(ROADMAP.read_text(encoding="utf-8")) if ROADMAP.exists() else {"stages": []}
    total = done = 0
    for stage in data.get("stages", []):
        items = stage.get("items", [])
        n_done = sum(1 for i in items if i.get("status") == "done")
        stage["done_count"], stage["total"] = n_done, len(items)
        stage["status"] = "done" if items and n_done == len(items) else (
            "doing" if n_done or any(i.get("status") == "doing" for i in items) else "todo")
        for item in items:
            if item.get("done"):
                item["done"] = str(item["done"])
        total += len(items)
        done += n_done
    data["updated"] = str(data.get("updated", ""))
    data["summary"] = {"total": total, "done": done, "percent": round(100 * done / total) if total else 0}
    return data


@dataclass
class CheckResult:
    status: str
    message: str


def _mock_file(*exts: str):
    if not MOCK_DIR.exists():
        return None
    for p in sorted(MOCK_DIR.rglob("*")):
        if p.is_file() and p.suffix.lower().lstrip(".") in exts and not p.name.startswith("~$"):
            return p
    return None


def _extract_check(*exts: str) -> Callable[[Session], CheckResult]:
    def run(db: Session) -> CheckResult:
        path = _mock_file(*exts)
        if path is None:
            return CheckResult("skip", f"모의데이터에 {'/'.join(exts).upper()} 파일이 없습니다.")
        ex = extract.extract(path.read_bytes(), path.name)
        if ex.error:
            return CheckResult("fail", f"{path.name}: {ex.error}")
        kinds: dict[str, int] = {}
        for s in ex.result.segments:
            kinds[s.kind] = kinds.get(s.kind, 0) + 1
        names = {"paragraph": "문단", "table_row": "표 행", "sheet_row": "시트 행", "heading": "제목"}
        detail = ", ".join(f"{names.get(k, k)} {n}" for k, n in kinds.items())
        return CheckResult("ok", f"{path.name}: {detail} (예: {ex.result.segments[0].label})")
    return run


def check_db(db: Session) -> CheckResult:
    info = db_info()
    mode = {"embedded": "내장 PostgreSQL", "external": "외부 PostgreSQL"}.get(info["mode"], info["mode"])
    if not info["pgvector"]:
        return CheckResult("fail", f"{mode} {info['postgres']} — pgvector 확장이 없습니다.")
    dist = db.execute(text("SELECT '[1,0,0]'::vector <=> '[0,1,0]'::vector")).scalar()
    if abs(dist - 1.0) > 1e-6:
        return CheckResult("fail", f"코사인 거리 계산이 이상합니다({dist}).")
    return CheckResult("ok", f"{mode} {info['postgres']} · pgvector {info['pgvector']}")


class _CP949Info(zipfile.ZipInfo):
    """윈도 기본 압축처럼 UTF-8 표시 없이 CP949 바이트로 이름을 쓰는 ZIP 항목."""
    __slots__ = ()

    def _encodeFilenameFlags(self):
        return self.filename.encode("cp437"), self.flag_bits


def cp949_zip_entry(name: str) -> zipfile.ZipInfo:
    return _CP949Info(name.encode("cp949").decode("cp437"))


def check_zip(db: Session) -> CheckResult:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(cp949_zip_entry("업무폴더/회의록.txt"), "회의 내용")
        zf.writestr("업무폴더/../../밖으로.txt", "x")  # 상위 폴더로 빠져나가는 경로는 막아야 한다
    names = [n for n, _ in expand_zip(buf.getvalue(), "올린폴더")]
    ok = "올린폴더/업무폴더/회의록.txt" in names and all(".." not in n for n in names)
    return CheckResult("ok" if ok else "fail", f"ZIP 풀기: {', '.join(names)}")


def check_embed(db: Session) -> CheckResult:
    emb = get_embedder()
    if not emb.enabled:
        return CheckResult("warn", "임베딩 미사용 설정(EMBED_ACTIVE=none) — 키워드 검색만 동작합니다.")
    st = emb.status()
    if st["state"] in ("missing", "downloading", "error"):
        return CheckResult("warn" if st["state"] != "error" else "fail", f"{emb.key}: {st['message']}")
    t0 = time.time()
    q = emb.embed_query("강사료 지급 단가")
    docs = emb.embed_documents(["외부 강사 수당은 시간당 20만원으로 지급한다.", "교육장 냉난방기 점검 일정"])
    sims = [sum(a * b for a, b in zip(q, d)) for d in docs]
    dim_ok = not emb.profile.dim or len(q) == emb.profile.dim
    ok = dim_ok and sims[0] > sims[1]
    return CheckResult("ok" if ok else "fail",
                       f"{emb.key} · {len(q)}차원 · 관련 문장 {sims[0]:.3f} > 무관 문장 {sims[1]:.3f} · {time.time() - t0:.2f}초")


def _demo(db: Session):
    p = demo_project(db)
    if p is None:
        return None, CheckResult("skip", "데모 프로젝트가 없습니다(LOAD_DEMO=false 이거나 아직 불러오지 않음).")
    return p, None


def check_demo(db: Session) -> CheckResult:
    p, skip = _demo(db)
    if skip:
        return skip
    rows = dict(db.execute(select(Document.status, func.count()).where(Document.project_id == p.id)
                           .group_by(Document.status)).all())
    chunks = db.scalar(select(func.count(Chunk.id)).where(Chunk.project_id == p.id)) or 0
    vecs = db.scalar(select(func.count(Chunk.id)).where(Chunk.project_id == p.id, Chunk.embedding.is_not(None))) or 0
    msg = f"문서 {sum(rows.values())}개(처리 {rows.get('done', 0)} · 제외 {rows.get('skipped', 0)} · 실패 {rows.get('failed', 0)}) · 청크 {chunks} · 벡터 {vecs}"
    return CheckResult("ok" if rows.get("done") else "fail", msg)


def _search_check(mode: str, query: str, expect: str) -> Callable[[Session], CheckResult]:
    def run(db: Session) -> CheckResult:
        p, skip = _demo(db)
        if skip:
            return skip
        res = search(db, p.id, query, get_embedder(), mode=mode, limit=5)
        if res.notice and mode == "vector":
            return CheckResult("warn", res.notice)
        if not res.hits:
            return CheckResult("fail", f"'{query}' 검색 결과가 없습니다.")
        top = [h for h in res.hits[:3] if expect in h.rel_path]
        first = res.hits[0]
        status = "ok" if top else "warn"
        return CheckResult(status, f"'{query}' → 1위 {first.filename} · {first.label}"
                                   + ("" if top else f" (기대 문서 '{expect}'가 3위 안에 없음)"))
    return run


_PII_SAMPLE = ("담당자: 김민수 주무관(010-1234-5678, minsu.kim@example.go.kr). "
               "주민등록번호 900101-1234568, 환급 계좌 농협 302-1234-5678-91")


def check_pii_detect(db: Session) -> CheckResult:
    found = {m.type for m in PIIDetector().detect(_PII_SAMPLE)}
    expected = {"PERSON", "MOBILE", "EMAIL", "RRN", "ACCOUNT"}
    missing = expected - found
    if missing:
        return CheckResult("fail", f"찾지 못한 유형: {', '.join(sorted(missing))}")
    return CheckResult("ok", f"합성 문장에서 {len(found)}개 유형 탐지: {', '.join(sorted(found))}")


def check_pii_deid(db: Session) -> CheckResult:
    det = PIIDetector()
    deid = Deidentifier({"PERSON": "pseudonym", "MOBILE": "mask", "EMAIL": "mask", "RRN": "redact", "ACCOUNT": "redact"})
    out = deid.apply(_PII_SAMPLE, det.detect(_PII_SAMPLE))
    again = deid.apply("김민수 주무관", det.detect("김민수 주무관"))
    leaked = [v for v in ("김민수", "1234-5678", "minsu.kim", "900101-1234568", "302-1234-5678-91") if v in out]
    if leaked or not again.startswith("[인물1]"):
        return CheckResult("fail", f"원래 값이 남았습니다: {leaked}" if leaked else f"가명이 일관되지 않습니다: {again}")
    return CheckResult("ok", out)


CHECKS: dict[str, tuple[str, Callable[[Session], CheckResult]]] = {
    "db": ("DB · pgvector", check_db),
    "demo": ("데모 프로젝트", check_demo),
    "zip": ("ZIP · 한글 파일 이름", check_zip),
    "extract_hwp": ("HWP 추출", _extract_check("hwp")),
    "extract_hwpx": ("HWPX 추출", _extract_check("hwpx")),
    "extract_pdf": ("PDF 추출", _extract_check("pdf")),
    "extract_excel": ("엑셀 추출", _extract_check("xlsx", "xls")),
    "embed": ("임베딩 모델", check_embed),
    "search_keyword": ("키워드 검색", _search_check("keyword", "대관 신청", "대관")),
    "search_vector": ("벡터(의미) 검색", _search_check("vector", "강의실을 빌리는 일정은 언제까지 확정해야 하나", "대관")),
    "pii_detect": ("개인정보 탐지", check_pii_detect),
    "pii_deid": ("비식별화", check_pii_deid),
}


def run_checks(db: Session, names: list[str] | None = None) -> list[dict]:
    out = []
    for name, (title, fn) in CHECKS.items():
        if names and name not in names:
            continue
        t0 = time.time()
        try:
            r = fn(db)
        except Exception as e:  # 점검 자체가 실패해도 다른 점검은 계속한다.
            db.rollback()
            r = CheckResult("fail", f"{type(e).__name__}: {e}")
        out.append({"id": name, "title": title, "status": r.status, "message": r.message,
                    "ms": round((time.time() - t0) * 1000)})
    return out
