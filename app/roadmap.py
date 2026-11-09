"""관리자 화면: 자가 점검과 구현 단계표(DEV_DOCS_DIR/roadmap.yaml — 있을 때만).

자가 점검은 실제 기능을 작게 돌려 본다(모의데이터 추출, 검색, 개인정보 탐지 등).
결과: ok(통과) | warn(동작하지만 확인 필요) | fail(실패) | skip(점검할 수 없음)
"""
from __future__ import annotations

import io
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import yaml
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import catalog, extract
from .db import db_info
from .demo import MOCK_DIR, demo_project
from .embed import get_embedder
from .ingest import expand_zip
from .models import CatalogItem, Chunk, Document, DocumentFile, PIIFinding, Segment
from .pii import Deidentifier, PIIDetector
from .search import search
from .settings import ROOT_DIR, get_settings



def roadmap_path() -> Path | None:
    folder = get_settings().app.dev_docs_dir
    return ROOT_DIR / folder / "roadmap.yaml" if folder else None


def load_roadmap() -> dict:
    path = roadmap_path()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path and path.exists() else {"stages": []}
    total = done = 0
    counts = {"done": 0, "doing": 0, "ready": 0, "todo": 0}
    for stage in data.get("stages", []):
        items = stage.get("items", [])
        n_done = sum(1 for i in items if i.get("status") == "done")
        stage["done_count"], stage["total"] = n_done, len(items)
        stage["status"] = "done" if items and n_done == len(items) else (
            "doing" if n_done or any(i.get("status") == "doing" for i in items) else
            "ready" if any(i.get("status") == "ready" for i in items) else "todo")
        for item in items:
            item["status"] = item.get("status") if item.get("status") in counts else "todo"
            counts[item["status"]] += 1
            if item.get("done"):
                item["done"] = str(item["done"])
        total += len(items)
        done += n_done
    data["updated"] = str(data.get("updated", ""))
    data["summary"] = {"total": total, "done": done, "percent": round(100 * done / total) if total else 0,
                       "counts": counts}
    return data


@dataclass
class CheckResult:
    status: str
    message: str


def _mock_file(*exts: str):
    if not MOCK_DIR.exists():
        return None
    for p in sorted(MOCK_DIR.rglob("*")):
        # 스캔 공문은 글자 층이 없어 OCR 점검(check_ocr)에서 따로 본다
        if p.is_file() and p.suffix.lower().lstrip(".") in exts and not p.name.startswith("~$") and "스캔" not in p.name:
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


_PII_SAMPLE = ("담당자: 김민수 주무관(010-0234-5678, minsu.kim@example.go.kr). "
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
    leaked = [v for v in ("김민수", "0234-5678", "minsu.kim", "900101-1234568", "302-1234-5678-91") if v in out]
    if leaked or not again.startswith("[인물1]"):
        return CheckResult("fail", f"원래 값이 남았습니다: {leaked}" if leaked else f"가명이 일관되지 않습니다: {again}")
    return CheckResult("ok", out)


def check_catalog(db: Session) -> CheckResult:
    rows = db.scalars(select(CatalogItem)).all()
    kinds = {k: sum(1 for r in rows if r.kind == k) for k in ("stack", "ref", "feature")}
    ids = {r.id for r in rows}
    missing = [i["id"] for i in catalog.SEED if i["id"] not in ids]
    roadmap_refs = {ref for st in load_roadmap()["stages"] for it in st["items"] for ref in it.get("refs", [])}
    dangling = sorted(roadmap_refs - ids)
    orphans = [r.id for r in rows if r.kind == "feature" and r.parent not in ids]
    if missing or dangling or orphans:
        return CheckResult("fail", f"기본 항목 누락 {missing[:3]} · 단계표의 없는 참고 자료 {dangling[:3]} · 부모 없는 기능 {orphans[:3]}")
    done = sum(1 for r in rows if r.kind == "feature" and r.status == "done")
    return CheckResult("ok", f"기술 스택 {kinds['stack']} · 참고 자료 {kinds['ref']} · 사례 기능 {kinds['feature']}(완료 {done})")


def check_embed_catalog(db: Session) -> CheckResult:
    from .embed_catalog import catalog as embed_catalog

    cat = embed_catalog()
    mem = cat["memory"]
    local = [p for p in cat["profiles"] if p["kind"] == "local"]
    unpinned = [k for k, p in get_settings().embedding.profiles.items() if p.provider == "onnx" and not p.revision]
    if not mem["total_gb"] or not local or unpinned:
        return CheckResult("fail", f"메모리 {mem['total_gb']}GB · 로컬 모델 {len(local)}개 · 커밋 고정 안 된 모델 {unpinned}")
    fits = ", ".join(f"{p['key']} {cat['fit_labels'][p['fit']]}" for p in local)
    return CheckResult("ok", f"이 PC {mem['total_gb']}GB({mem['pc_class']}GB급, 남은 {mem['available_gb']}GB) · "
                             f"추천 {cat['recommended'] or '없음'} · {fits}")


def check_llm(db: Session) -> CheckResult:
    """LLM 설정(커밋 고정·대화 형식)과 지금 모델. 이 PC 모델이면 짧게 생성해 보고, 외부 API 는 비용 때문에 호출하지 않는다."""
    from . import llm
    from .llm.local import CHAT_FORMATS

    profiles = get_settings().llm.profiles
    bad = [k for k, p in profiles.items() if p.provider == "local" and (not p.revision or p.chat_format not in CHAT_FORMATS)]
    unknown = [k for k, p in profiles.items() if p.provider not in llm.PROVIDERS]
    if bad or unknown:
        return CheckResult("fail", f"커밋 고정·대화 형식이 없는 이 PC 모델 {bad} · 알 수 없는 provider {unknown}")
    key = llm.active_key()
    m = llm.get_llm(key)
    st = m.status()
    kinds = ", ".join(f"{k}({p.kind})" for k, p in profiles.items())
    if m.profile.provider == "none":
        return CheckResult("warn", f"AI 미사용 설정(LLM_ACTIVE=none) — 규칙 기반으로 동작합니다. 연결할 수 있는 모델: {kinds}")
    if st["state"] != "ready":
        return CheckResult("warn" if st["state"] in ("missing", "downloading") else "fail", f"{key}: {st['message']}")
    if m.profile.kind != "local":
        return CheckResult("ok", f"{key}({m.model_name}): {st['message']} — 실제 호출은 [LLM 모델]의 연결 시험에서(사용료)")
    r = llm.generate("1+1은? 숫자만 답하세요.", max_tokens=8, profile=key, task="자가 점검", fallback=False)
    return CheckResult("ok" if r.text else "fail",
                       f"{key} 응답 '{r.text[:20]}' · {r.elapsed_ms / 1000:.1f}초 · 초당 {r.extra.get('tokens_per_s', '-')}토큰")


def check_llm_pii(db: Session) -> CheckResult:
    """외부 LLM 으로 보내기 전 가명처리와 응답 복원(네트워크 없이 확인)."""
    from .pii import Pseudonymizer

    text = "담당자: 박지훈 주무관(010-0398-2264), 주민등록번호 900101-1234568. 박지훈에게 회신 요청."
    pseudo = Pseudonymizer(PIIDetector(get_settings().pii.enabled_types or None), ["PERSON", "MOBILE"])
    sent = pseudo.apply_all([text])[0]
    leaked = [v for v in ("박지훈", "010-0398-2264", "900101-1234568") if v in sent]
    back = pseudo.restore("[인물1] 주무관 [휴대전화1] · [주민번호1]")
    ok = not leaked and back.startswith("박지훈 주무관 010-0398-2264") and "1234568" not in back
    return CheckResult("ok" if ok else "fail", f"보낸 글: {sent} → 응답 복원: {back}" + (f" · 새어 나감 {leaked}" if leaked else ""))


def _demo_doc(db: Session, name_part: str, ext: str = "") -> Document | None:
    p = demo_project(db)
    if p is None:
        return None
    stmt = select(Document).where(Document.project_id == p.id, Document.status == "done",
                                  Document.rel_path.contains(name_part, autoescape=True))
    if ext:
        stmt = stmt.where(Document.ext == ext)
    return db.scalar(stmt.order_by(Document.rel_path))


def check_markdown(db: Session) -> CheckResult:
    from .export import markdown_file

    doc = _demo_doc(db, "추진계획", "hwpx")
    if doc is None:
        return CheckResult("skip", "데모 추진계획 문서가 없습니다.")
    name, text = markdown_file(db, doc)
    tables = text.count("\n|---")
    ok = tables >= 2 and "| 사업 기간 |" in text.replace("  ", " ")
    return CheckResult("ok" if ok else "fail", f"{name}: {len(text):,}자 · 표 {tables}개")


def check_search_ops(db: Session) -> CheckResult:
    p, skip = _demo(db)
    if skip:
        return skip
    res = search(db, p.id, '대관 "10. 31." 형식:hwpx -초안', get_embedder(), mode="keyword", limit=10)
    bad = [h.filename for h in res.hits if h.ext != "hwpx" or "10. 31." not in h.text or "초안" in h.text]
    if not res.hits or bad:
        return CheckResult("fail", f"결과 {len(res.hits)}개 · 조건에 맞지 않는 결과 {bad[:3]}")
    return CheckResult("ok", f"'대관 \"10. 31.\" 형식:hwpx -초안' → {len(res.hits)}개, 모두 HWPX·구문 포함 ({res.hits[0].filename})")


def check_compare(db: Session) -> CheckResult:
    from .diff import compare, segment_blocks

    final, draft = _demo_doc(db, "추진계획.hwpx"), _demo_doc(db, "추진계획(초안)")
    if final is None or draft is None:
        return CheckResult("skip", "데모에 추진계획 초안·최종본이 없습니다.")
    lb, lh = segment_blocks(db, draft)
    rb, rh = segment_blocks(db, final)
    res = compare(lb, rb, lh, rh)
    cells = [c for r in res["rows"] for c in r.get("cells", [])]
    c = res["counts"]
    ok = c["change"] >= 3 and c["insert"] >= 1 and cells
    return CheckResult("ok" if ok else "fail", f"초안 → 최종: 바뀜 {c['change']} · 더함 {c['insert']} · 빠짐 {c['delete']} · "
                                               f"바뀐 칸 {len(cells)} (예: {cells[0]['column'] if cells else '-'})")


def check_pii_pdf(db: Session) -> CheckResult:
    import io as _io

    import pdfplumber

    from .pii.pdf import redact_pdf

    path = _mock_file("pdf")
    if path is None:
        return CheckResult("skip", "모의데이터에 PDF 가 없습니다.")
    data = path.read_bytes()
    with pdfplumber.open(_io.BytesIO(data)) as pdf:
        text = pdf.pages[0].extract_text() or ""
    values = {v for v in ("김도윤", "031-8000-2287") if v in text}
    if not values:
        return CheckResult("skip", f"{path.name} 에 시험할 값이 없습니다.")
    out, info = redact_pdf(data, {1: values})
    with pdfplumber.open(_io.BytesIO(out)) as pdf:
        left = "".join(pg.extract_text() or "" for pg in pdf.pages)
    ok = info["boxes"] >= len(values) and not info["missing"] and not left.strip()
    return CheckResult("ok" if ok else "fail", f"{path.name}: 가린 자리 {info['boxes']}곳 · 남은 글자 층 {len(left.strip())}자 · "
                                               f"{len(out) / 1024:.0f}KB")


def check_hwpx_export(db: Session) -> CheckResult:
    from .export import Block, to_hwpx

    blocks = [Block("heading", "□ 시험"), Block("paragraph", "담당: [인물1] 주무관"),
              Block("table", rows=[["항목", "내용"], ["기간", "2026. 11. 16. ~ 11. 27."]], header=True)]
    data = to_hwpx(blocks, "HWPX 내보내기 시험")
    ex = extract.extract(data, "시험.hwpx")
    rows = [s for s in ex.result.segments if s.kind == "table_row"]
    ok = not ex.error and len(rows) == 2 and rows[1].loc.get("cells") == ["기간", "2026. 11. 16. ~ 11. 27."]
    return CheckResult("ok" if ok else "fail", f"만든 HWPX {len(data):,}바이트 → 다시 읽은 단위 {len(ex.result.segments)}개, 표 행 {len(rows)}개")


def check_handover(db: Session) -> CheckResult:
    """데모 자료로 규칙 초안을 만들어 본다(저장하지 않음): 섹션 · 출처 연결 비율 · 충돌 표시."""
    from .handover import draft

    p, skip = _demo(db)
    if skip:
        return skip
    t0 = time.time()
    results = draft.generate(db, p, {"task": "점검"}, profile="none")
    items = [it for r in results for it in r.items if "missing" not in it["flags"]]
    cited = sum(1 for it in items if it["citations"])
    conflicts = sum("conflict" in it["flags"] for it in items)
    ok = len(results) >= len(get_settings().handover.sections) and items and cited >= 0.9 * len(items)
    return CheckResult("ok" if ok else "fail", f"섹션 {len(results)}개 · 항목 {len(items)}개 · 출처 연결 {cited}개 "
                                               f"({100 * cited // max(len(items), 1)}%) · 충돌 표시 {conflicts}건 · {time.time() - t0:.1f}초")


def check_dates(db: Session) -> CheckResult:
    """날짜처럼 보이는 표현과 진짜 일정을 가른다."""
    from .handover.dates import find_dates

    tasks = lambda t: [d for d in find_dates(t) if d.month and not d.is_doc_date]  # noqa: E731
    false_dates = ["2/2", "개인정보보호법(시행 2024. 3. 15)", "Kanana (2.1~8B)", "3.5~4.5%", "공고 제2024-12-15호", "생년월일 1985. 3. 15."]
    real_dates = ["2026. 3. 15.(금)까지 제출", "3/15까지 회신", "3. 16.~3. 27. 교육", "매년 6월 성과평가"]
    wrong = [t for t in false_dates if tasks(t)] + [t for t in real_dates if not tasks(t)]
    return CheckResult("fail" if wrong else "ok", f"틀림: {wrong}" if wrong else f"오탐 {len(false_dates)}건 걸러짐 · 일정 {len(real_dates)}건 찾음")


def check_section_plan(db: Session) -> CheckResult:
    """데모 자료로 업무별 섹션을 추천해 본다(저장하지 않음). AI·인터넷 없이 계산한다."""
    from .handover import plan

    p, skip = _demo(db)
    if skip:
        return skip
    rec = plan.recommended(db, p)
    titles = {s.key: s.title for s in plan.catalog()}
    core = sum(s.core for s in plan.resolve(db, p))
    ok = core == len(get_settings().handover.sections) and len(rec) >= 1
    return CheckResult("ok" if ok else "fail", f"표준 서식 {core}개 + 추천 {len(rec)}개: {', '.join(titles[k] for k in rec) or '없음'}")


def check_quality(db: Session) -> CheckResult:
    """정답셋(app/handover/evaluate.py)으로 규칙 초안의 재현율·출처 일치·금지 값(민감정보·초안 문서 값)을 잰다(저장하지 않음)."""
    from .demo import DEMO_INFO
    from .handover import draft, evaluate

    p, skip = _demo(db)
    if skip:
        return skip
    t0 = time.time()
    results = draft.generate(db, p, DEMO_INFO, profile="none")
    sc = evaluate.score_draft({"sections": [{"key": r.key, "title": r.title, "items": r.items} for r in results]})
    ok = sc["recall"] >= 0.9 and sc["cite_ok"] >= 0.95 and not sc["leaked"] and not sc["stale"]
    missed = [r["id"] for r in sc["rows"] if not r["found"]]
    return CheckResult("ok" if ok else "warn",
                       f"정답 {len(sc['rows'])}개 중 재현율 {sc['recall']:.0%} · 출처 일치 {sc['cite_ok']:.0%} · 민감정보 {len(sc['leaked'])} · "
                       f"초안 문서 값 {len(sc['stale'])} · {time.time() - t0:.1f}초" + (f" · 놓침: {', '.join(missed[:4])}" if missed else ""))


def check_questions(db: Session) -> CheckResult:
    """데모 인수인계서의 빈 곳(누락·충돌·불확실·연락처)으로 전임자 질문함 질문이 만들어지는지(저장하지 않음)."""
    from .handover import questions, store

    p, skip = _demo(db)
    if skip:
        return skip
    h = store.get(db, p.id)
    if h is None:
        return CheckResult("warn", "데모 인수인계서가 아직 없습니다.")
    qs = questions.auto_questions(h.content)
    kinds: dict[str, int] = {}
    for q in qs:
        k = q["key"].split(":", 1)[0]
        kinds[k] = kinds.get(k, 0) + 1
    ok = kinds.get("conflict", 0) >= 1 and kinds.get("fixed", 0) >= 1
    return CheckResult("ok" if ok else "warn", " · ".join(f"{questions.KIND_LABELS.get(k, k)} {n}" for k, n in kinds.items()))


def check_preview(db: Session) -> CheckResult:
    """데모 문서(HWPX·엑셀·워드)의 원문 미리보기가 그려지고, 출처 위치 id 가 추출 단위와 맞는지."""
    from . import preview
    from .models import DocumentFile, Segment

    p, skip = _demo(db)
    if skip:
        return skip
    docs = db.scalars(select(Document).where(Document.project_id == p.id, Document.status == "done",
                                             Document.ext.in_(("hwpx", "xlsx", "docx")))).all()
    if not docs:
        return CheckResult("warn", "미리보기를 시험할 HWPX·엑셀·워드 문서가 없습니다.")
    missing, done = 0, []
    for d in docs:
        row = db.get(DocumentFile, d.id)
        segs = db.scalars(select(Segment).where(Segment.document_id == d.id).order_by(Segment.ord)).all()
        html = preview.render(d.ext, d.filename, row.data, lambda: segs, d.meta)
        sheets = (d.meta or {}).get("sheets") or []
        for s_ in segs:
            loc = s_.loc or {}
            want = (f"x{sheets.index(loc['sheet']) if loc.get('sheet') in sheets else 0}-r-{loc['row']}" if "sheet" in loc and "row" in loc
                    else f"t-{loc['table']}-r-{loc['row']}" if "table" in loc and "row" in loc
                    else f"p-{loc['para']}" if "para" in loc else "")
            missing += bool(want) and f'id="{want}"' not in html
        done.append(d.ext)
    return CheckResult("ok" if not missing else "warn", f"{len(done)}개 문서({', '.join(sorted(set(done)))}) · 위치 못 찾음 {missing}")


def check_review(db: Session) -> CheckResult:
    """데모 인수인계서를 규칙으로 검토(출처에 없는 값 찾기, 저장하지 않음)."""
    from .handover import review, store

    p, skip = _demo(db)
    if skip:
        return skip
    if store.get(db, p.id) is None:
        return CheckResult("warn", "데모 인수인계서가 아직 없습니다.")
    r = review.review(db, p, None, "none")
    c = r["counts"]
    return CheckResult("ok" if r["items"] else "warn", f"항목 {len(r['items'])} · 맞음 {c['ok']} · 일부 {c['partial']} · 출처 없음 {c['uncited']}")


def check_handover_store(db: Session) -> CheckResult:
    """데모 인수인계서의 버전 기록과 버전 비교."""
    from .handover import store

    p, skip = _demo(db)
    if skip:
        return skip
    h = store.get(db, p.id)
    if h is None:
        return CheckResult("warn", "데모 인수인계서가 아직 없습니다(앱을 다시 켜거나 데모를 다시 불러오세요).")
    first = store.revision(db, h, 1)
    d = store.diff(first.content, h.content) if first else {"summary": {}}
    return CheckResult("ok", f"{store.STATUS_LABELS.get(h.status, h.status)} v{h.version_no} · 버전 {h.version_no}개 · "
                             f"v1→지금 바뀜 {d['summary'].get('changed', 0)} · 추가 {d['summary'].get('added', 0)} · "
                             f"삭제 {d['summary'].get('removed', 0)}")


def check_qa(db: Session) -> CheckResult:
    """AI 없이(근거 발췌) 질의응답: 근거 번호와 출처가 붙는지."""
    from .handover import qa
    from .models import QALog

    p, skip = _demo(db)
    if skip:
        return skip
    a = qa.answer(db, p, "대강당 대관은 언제까지 확정해야 하나요?", profile="none")
    db.query(QALog).filter(QALog.id == a["id"]).delete()  # 점검 기록은 남기지 않는다
    db.commit()
    ok = a["found"] and a["citations"] and any("대관" in (c.get("quote") or "") for c in a["citations"])
    return CheckResult("ok" if ok else "fail", f"{a['mode']} · 근거 {len(a['citations'])}개 · 답 {len(a['answer'])}자")


def check_kinds(db: Session) -> CheckResult:
    from .handover.classify import ensure_kinds

    p, skip = _demo(db)
    if skip:
        return skip
    kinds = ensure_kinds(db, p.id)
    names = {d.filename: kinds.get(d.id) for d in db.scalars(select(Document).where(Document.project_id == p.id))}
    ok = names.get("업무_TODO.md") == "memo" and names.get("가온시_공무원_교육훈련_운영지침(발췌).pdf") == "reference"
    counts: dict[str, int] = {}
    for k in kinds.values():
        counts[k] = counts.get(k, 0) + 1
    return CheckResult("ok" if ok else "warn", " · ".join(f"{k} {n}" for k, n in sorted(counts.items())))


def check_verify(db: Session) -> CheckResult:
    """AI 문장 대조: 근거에 없는 날짜·금액(단위 환산)·이름을 잡는지."""
    from .handover.verify import unsupported_facts, unsupported_terms

    ev = ["강사료 | 예산(원): 18000000 | 집행(원): 7200000 · 대관 확정 10. 31.까지 · 담당 박지훈 주무관"]
    a = unsupported_facts("강사료 7200만원 집행, 대관은 10월 28일까지", ev)
    b = unsupported_facts("강사료 720만원 집행, 대관은 10월 31일까지", ev)
    c = unsupported_terms("담당 이HAELN 주무관", ev)
    ok = len(a) == 2 and not b and c
    return CheckResult("ok" if ok else "fail", f"틀린 값 {a} · 맞는 값 통과 {not b} · 깨진 이름 {c}")


def check_mock_pii(db: Session) -> CheckResult:
    """데모(합성) 자료의 휴대전화가 모두 배정되지 않는 010-0xxx 대역인지 본다(실제 번호가 섞이지 않게)."""
    p, skip = _demo(db)
    if skip:
        return skip
    rows = db.execute(select(Segment.text, PIIFinding.start, PIIFinding.end)
                      .join(PIIFinding, PIIFinding.segment_id == Segment.id)
                      .where(PIIFinding.project_id == p.id, PIIFinding.pii_type == "MOBILE")).all()
    phones = {"".join(ch for ch in t[a:b] if ch.isdigit()) for t, a, b in rows}
    bad = sorted(n for n in phones if not n.startswith("0100"))
    if bad:
        return CheckResult("fail", f"010-0xxx 대역 밖 휴대전화 {len(bad)}개: " + ", ".join(n[:3] + "-" + n[3:5] + "**" for n in bad))
    return CheckResult("ok" if phones else "warn", f"합성 휴대전화 {len(phones)}개 모두 010-0xxx 대역")


def check_original(db: Session) -> CheckResult:
    """원본 보호: 저장한 원본 바이트의 SHA-256 이 올릴 때 기록한 값과 같은지(처리 중 바뀌지 않았는지) DB 안에서 잰다."""
    rows = db.execute(select(Document.id, Document.sha256, func.encode(func.sha256(DocumentFile.data), "hex"))
                      .join(DocumentFile, DocumentFile.document_id == Document.id)).all()
    changed = [i for i, want, got in rows if want != got]
    if changed:
        return CheckResult("fail", f"원본 {len(rows)}개 중 {len(changed)}개가 등록 값과 다릅니다(문서 id {changed[:5]})")
    return CheckResult("ok" if rows else "warn", f"저장한 원본 {len(rows)}개 모두 올릴 때의 SHA-256 과 같음(수정·대체 없음)")


def check_ocr(db: Session) -> CheckResult:
    """모의 스캔 공문(글자 층 없는 PDF)을 OCR 로 읽어 날짜·시각·문서번호가 나오는지 본다."""
    from . import ocr

    st = ocr.status()
    if st["engine"] == "off":
        return CheckResult("skip", "OCR 이 꺼져 있습니다(AI 설정 → 이 PC 진단 · config.yaml ingest.ocr).")
    if not st["ready"]:
        return CheckResult("warn", f"OCR 모델이 아직 없습니다 — 처음 필요할 때 받습니다({st['engines'][st['engine']]['download_mb']}MB).")
    scan = next(MOCK_DIR.rglob("*스캔*.pdf"), None)
    if scan is None:
        return CheckResult("skip", "모의 스캔 PDF 가 없습니다.")
    t0 = time.time()
    ex = extract.extract(scan.read_bytes(), scan.name, ocr=ocr.read_lines)
    text = " ".join(s.text for s in ex.result.segments)
    missing = [w for w in ("대관", "2026", "17:00", "시설관리과-2215") if w not in text]
    msg = f"{st['engine']}({st['device']}) · {time.time() - t0:.1f}초 · {len(ex.result.segments)}문단"
    return CheckResult("fail" if missing else "ok", msg + (f" · 못 읽음: {', '.join(missing)}" if missing else ""))


def check_package(db: Session) -> CheckResult:
    """데모 프로젝트를 옮기기 파일로 내보내 원본 수·출처가 파일 경로로 바뀌었는지 본다(가져오기는 시험 test_package.py)."""
    import json

    from . import package

    p, skip = _demo(db)
    if skip:
        return skip
    buf = io.BytesIO()
    t0 = time.time()
    manifest = package.export_package(db, p, buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
        body = json.loads(zf.read("project.json"))
    h = body.get("handover") or {}
    cites = [c for s in (h.get("content") or {}).get("sections", []) for it in s["items"] for c in it["citations"]]
    bad = [c for c in cites if c.get("document_id") is not None or "_doc" not in c]
    c = manifest["counts"]
    msg = (f"{len(buf.getvalue()) / 1e6:.1f}MB · 원본 {c['originals']} · 검색 단위 {c['chunks']} · 출처 {len(cites)}개 · "
           f"{time.time() - t0:.1f}초")
    return CheckResult("fail" if bad else "ok", msg + (f" · 번호로 남은 출처 {len(bad)}" if bad else ""))


def check_brain(db: Session) -> CheckResult:
    """지식 그래프(Brain)의 선은 인수인계서 출처가 근거다: 출처가 프로젝트 문서를 가리키는지, 화면 파일에 외부 주소가 없는지 본다."""
    from .handover import store

    p, skip = _demo(db)
    if skip:
        return skip
    files = sorted((ROOT_DIR / "web" / "js" / "pages").glob("brain*.js"))
    external = [f.name for f in files if "http://" in (t := f.read_text(encoding="utf-8")) or "https://" in t]
    docs = set(db.scalars(select(Document.id).where(Document.project_id == p.id)))
    h = store.get(db, p.id)
    cites = [c for s in ((h.content if h else None) or {}).get("sections", []) for it in s.get("items", []) for c in it.get("citations") or []]
    broken = [c for c in cites if c.get("document_id") is not None and c["document_id"] not in docs]
    linked = {c["document_id"] for c in cites if c.get("document_id") in docs}
    state = "fail" if external or broken or not files else "ok"
    return CheckResult(state, f"화면 파일 {len(files)}개 · 문서 {len(docs)}개 중 {len(linked)}개가 출처로 연결"
                       + (f" · 끊어진 출처 {len(broken)}" if broken else "") + (f" · 외부 주소: {external}" if external else ""))


def check_versions(db: Session) -> CheckResult:
    """다른 모델이 쓴 문장 짝짓기를 합성 문장으로 재 본다(AI·DB 없이)."""
    from .handover import versions

    a = {"sections": [{"key": "t", "title": "업무", "generated_by": "rules", "items": [
        {"text": "강사 위촉 계약은 매년 2월까지 체결해야 함"}, {"text": "연수원 대강당 대관 신청은 연수 3주 전에 합니다"}]}]}
    b = {"sections": [{"key": "t", "title": "업무", "generated_by": "claude:claude-opus-5-5", "items": [
        {"text": "매년 2월까지 강사 위촉 계약을 체결합니다"}, {"text": "예산 집행 결과는 분기마다 보고합니다"}]}]}
    s = versions.compare(a, b)["summary"]
    ok = (s["changed"], s["only_a"], s["only_b"]) == (1, 1, 1)
    return CheckResult("ok" if ok else "fail", f"표현이 달라짐 {s['changed']} · 한쪽에만 {s['only_a'] + s['only_b']}")


CHECKS: dict[str, tuple[str, Callable[[Session], CheckResult]]] = {
    "versions": ("버전 비교 짝짓기", check_versions),
    "dates": ("일정 오탐 거르기", check_dates),
    "section_plan": ("섹션 구성 추천", check_section_plan),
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
    "pii_pdf": ("PDF 가림 비식별본", check_pii_pdf),
    "hwpx_export": ("HWPX 만들기", check_hwpx_export),
    "markdown": ("구조 보존 마크다운", check_markdown),
    "search_ops": ("검색 연산자", check_search_ops),
    "compare": ("문서 비교(신구대조)", check_compare),
    "embed_catalog": ("임베딩 모델 추천", check_embed_catalog),
    "llm": ("LLM 연결", check_llm),
    "quality": ("인수인계서 정답셋(규칙)", check_quality),
    "questions": ("전임자 질문함", check_questions),
    "llm_pii": ("외부 LLM 전송 가명처리", check_llm_pii),
    "handover": ("인수인계서 규칙 초안·출처", check_handover),
    "handover_store": ("인수인계서 버전·비교", check_handover_store),
    "verify": ("AI 문장 출처 대조", check_verify),
    "qa": ("질의응답(근거 발췌)", check_qa),
    "kinds": ("공식문서·개인메모 분류", check_kinds),
    "catalog": ("기술 스택·참고 자료 목록", check_catalog),
    "preview": ("원문 미리보기(위치 이동)", check_preview),
    "review": ("초안 검토(규칙 대조)", check_review),
    "mock_pii": ("모의데이터 합성 대역", check_mock_pii),
    "original": ("원본 보호(해시 일치)", check_original),
    "ocr": ("스캔 PDF·그림 OCR", check_ocr),
    "package": ("옮기기 파일 내보내기", check_package),
    "brain": ("지식 그래프 근거", check_brain),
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
