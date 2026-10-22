"""임베딩 모델 측정: 이 PC 에서 모델별 메모리·속도·검색 적중률을 잰다(config.yaml 의 info.ram_mb·bench 근거).

모델마다 새 프로세스에서 재서 서로의 메모리가 섞이지 않게 한다. 모델 파일은 data/models 에 받는다(앱과 같이 씀).
  · 메모리: 모델을 불러올 때 늘어난 메모리(load_mb)와 계산 중 최대 사용량(peak_mb, 프로세스 전체)
  · 속도: 데모 자료 청크를 계산하는 속도(초당 청크)
  · 데모 질의: app/embed_eval.py 의 질문 18개(데모 스냅샷 청크 대상, 벡터만)
  · --corpus 폴더(선택): queries.json([{"query","expect"}]) + corpus/<id>.md 로 문서 단위 top-1·top-3·MRR
    (예: 사례5 Docufinder 의 harness/search-quality — 공공문서 50건·질의 44개. 저장소에 넣지 않고 측정에만 쓴다)

사용법:  uv run python scripts/bench_embeddings.py [프로필 ...] [--corpus 폴더]
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _peak_mb() -> float:
    import psutil

    info = psutil.Process().memory_info()
    if hasattr(info, "peak_wset"):  # Windows
        return info.peak_wset / 2**20
    import resource  # Linux·macOS

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 2**20 if sys.platform == "darwin" else peak / 1024


def _demo_texts() -> list[str]:
    snap = json.loads(gzip.decompress((ROOT / "demo" / "snapshot.json.gz").read_bytes()))
    out = []
    for doc in snap["documents"]:
        title = doc.get("title") or Path(doc["rel_path"]).stem
        for ch in doc["chunks"]:
            out.append((f"{title} | {ch['heading']}\n{ch['text']}".strip(), ch["text"]))
    return out


def _corpus_docs(folder: Path, chunk_chars: int = 400) -> tuple[list[tuple[str, str]], list[dict]]:
    """마크다운 문서를 문단 단위로 400자 안에서 묶는다(앱의 청크 규칙과 비슷하게). 반환: [(문서 id, 임베딩 글)]."""
    import re

    chunks = []
    for md in sorted((folder / "corpus").glob("*.md")):
        text = md.read_text(encoding="utf-8")
        text = re.sub(r"</tr>|<br\s*/?>", "\n", text)  # HTML 표는 행 단위 글로 펼친다
        text = re.sub(r"<[^>]+>", " ", text)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
        lines = [ln for ln in lines if ln]
        title = next((ln.lstrip("# ") for ln in lines if ln.startswith("#")), lines[0] if lines else md.stem)[:80]
        buf = ""
        for ln in lines:
            if buf and len(buf) + len(ln) > chunk_chars:
                chunks.append((md.stem, f"{title}\n{buf}"))
                buf = ""
            buf = f"{buf}\n{ln}" if buf else ln[:chunk_chars * 2]
        if buf:
            chunks.append((md.stem, f"{title}\n{buf}"))
    queries = json.loads((folder / "queries.json").read_text(encoding="utf-8"))
    return chunks, queries


def measure_one(key: str, corpus: Path | None) -> dict:
    import numpy as np

    from app import state
    from app.embed import OnnxEmbedder, process_rss_mb
    from app.embed_eval import QUERIES, score
    from app.settings import get_settings

    state.disable()
    profile = get_settings().embedding.profiles[key]
    emb = OnnxEmbedder(key, profile, get_settings().embedding.batch_size)
    t0 = time.perf_counter()
    if not emb.is_downloaded():
        emb.download(lambda p, m: print(f"\r  {m:<70}", end="", file=sys.stderr, flush=True))
        print(file=sys.stderr)
    download_s = time.perf_counter() - t0
    base = process_rss_mb()
    emb.ensure_ready()
    loaded = process_rss_mb()

    demo = _demo_texts()
    texts = [t for t, _ in demo]
    emb.embed_documents(texts[:4])  # 첫 계산 준비(측정에서 뺀다)
    t0 = time.perf_counter()
    dvecs = np.array(emb.embed_documents(texts))
    rate = len(texts) / (time.perf_counter() - t0)
    qvecs = np.array([emb.embed_query(q) for q, _ in QUERIES])
    order = np.argsort(-(qvecs @ dvecs.T), axis=1)
    demo_score = score([[demo[j][1] for j in row[:10]] for row in order])

    out = {"key": key, "download_mb": round(emb.downloaded_mb()), "download_s": round(download_s, 1),
           "load_mb": round(loaded - base), "load_s": emb.measure.get("load_s"), "rate": round(rate, 1),
           "dim": int(dvecs.shape[1]), "demo": {k: v for k, v in demo_score.items() if k != "misses"},
           "demo_misses": demo_score["misses"]}
    if corpus:
        chunks, queries = _corpus_docs(corpus)
        t0 = time.perf_counter()
        cvecs = np.array(emb.embed_documents([t for _, t in chunks]))
        out["corpus_rate"] = round(len(chunks) / (time.perf_counter() - t0), 1)
        doc_ids = [d for d, _ in chunks]
        top1 = top3 = 0
        rr = 0.0
        for q in queries:
            sims = cvecs @ np.array(emb.embed_query(q["query"]))
            best: dict[str, float] = {}
            for d, s in zip(doc_ids, sims):
                best[d] = max(best.get(d, -1.0), float(s))
            ranking = sorted(best, key=best.get, reverse=True)
            r = ranking.index(q["expect"]) if q["expect"] in ranking else 99
            top1 += r == 0
            top3 += r < 3
            rr += 1 / (r + 1) if r < 10 else 0
        n = len(queries)
        out["corpus"] = {"n": n, "chunks": len(chunks), "top1": round(top1 / n, 3), "top3": round(top3 / n, 3),
                         "mrr": round(rr / n, 3)}
    out["peak_mb"] = round(_peak_mb() - base)
    return out


def main() -> None:
    from app.settings import get_settings

    ap = argparse.ArgumentParser()
    ap.add_argument("keys", nargs="*", help="잴 프로필(비우면 onnx 프로필 전부)")
    ap.add_argument("--corpus", type=Path, default=None, help="queries.json + corpus/*.md 가 있는 폴더")
    ap.add_argument("--one", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.one:
        print(json.dumps(measure_one(args.one, args.corpus), ensure_ascii=False))
        return

    profiles = get_settings().embedding.profiles
    keys = args.keys or [k for k, p in profiles.items() if p.provider == "onnx"]
    import psutil

    print(f"# {platform.processor() or platform.machine()} · 코어 {psutil.cpu_count(False)}/{psutil.cpu_count()} · "
          f"RAM {psutil.virtual_memory().total / 2**30:.0f}GB · {platform.system()} {platform.release()}")
    results = []
    for key in keys:
        cmd = [sys.executable, __file__, "--one", key] + (["--corpus", str(args.corpus)] if args.corpus else [])
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if proc.returncode != 0:
            print(f"{key}: 실패\n{proc.stderr[-1500:]}")
            continue
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        results.append(r)
        c = r.get("corpus", {})
        print(f"{key:<14} 받기 {r['download_mb']:>5}MB · 불러올 때 +{r['load_mb']:>5}MB · 최대 +{r['peak_mb']:>5}MB · "
              f"초당 {r['rate']:>6} 청크 · 데모 1위 {r['demo']['hit1']:.0%} 3위 {r['demo']['hit3']:.0%} MRR {r['demo']['mrr']:.2f}"
              + (f" · 공공문서 1위 {c['top1']:.0%} 3위 {c['top3']:.0%} MRR {c['mrr']:.2f}" if c else ""), flush=True)
    out = ROOT / "data" / "bench_embeddings.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: {out}")


if __name__ == "__main__":
    main()
