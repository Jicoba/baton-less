"""임베딩 모델 고르기 도우미: 이 PC 의 메모리(RAM)와 모델 특징을 맞대어 '여유 · 빠듯 · 부족'과 추천을 계산한다.

일반 업무용 PC(노트북)는 RAM 8GB~32GB 이고 8GB·16GB 가 가장 많다. 모델마다 권장 PC 메모리(min_ram_gb)와
불러와 계산할 때 더 쓰는 메모리(ram_mb, 측정 PC 실측)를 config.yaml 에 적어 두고, 지금 남은 메모리와 비교한다.
이 PC 에서 실제로 써 본 모델은 실측값(불러올 때 늘어난 메모리·초당 청크·검색 품질 시험)도 함께 보여 준다.
"""
from __future__ import annotations

import time
from pathlib import Path

import httpx

from . import state
from .embed import MEASURE_PREFIX, OnnxEmbedder, active_key, get_embedder
from .embed_eval import EVAL_PREFIX
from .settings import EmbeddingProfile, get_settings

FIT = {"ok": "여유", "tight": "빠듯함", "no": "부족", "na": "해당 없음"}
_server_cache: dict[str, tuple[float, dict]] = {}


def _cgroup_limit() -> int:
    """컨테이너(Docker·Cloud Run)의 메모리 한도. 없으면 0."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(path).read_text().strip()
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 1 << 50:
            return int(raw)
    return 0


def memory() -> dict:
    """이 프로그램이 실행 중인 컴퓨터의 메모리. 웹 배포면 서버, 내 PC 에서 실행하면 내 PC 다."""
    import psutil

    vm = psutil.virtual_memory()
    total, available = vm.total, vm.available
    limit = _cgroup_limit()
    if limit and limit < total:  # 컨테이너 안이면 한도를 기준으로 본다
        used = psutil.Process().memory_info().rss
        total, available = limit, max(min(available, limit - used), 0)
    total_gb = total / 2**30
    # 운영체제가 일부를 쓰므로 8GB PC 는 7.x GB, 16GB 는 15.x GB 로 보인다.
    pc_class = 8 if total_gb <= 9.5 else 16 if total_gb <= 17.5 else 32
    return {
        "total_gb": round(total_gb, 1), "available_gb": round(available / 2**30, 1), "pc_class": pc_class,
        "process_mb": round(psutil.Process().memory_info().rss / 2**20), "container": bool(limit),
        "cpu": {"physical": psutil.cpu_count(logical=False) or 0, "logical": psutil.cpu_count() or 0},
    }


def _server_check(profile: EmbeddingProfile) -> dict:
    """Ollama 같은 로컬 서버가 켜져 있고 모델이 받아져 있는지(30초 동안 결과를 재사용)."""
    url = profile.base_url.rstrip("/") + "/models"
    cached = _server_cache.get(url)
    if cached and time.time() - cached[0] < 30:
        models = cached[1]
    else:
        try:
            resp = httpx.get(url, timeout=1.0)
            models = {"ok": resp.status_code < 400, "ids": [m.get("id", "") for m in resp.json().get("data", [])]}
        except (httpx.HTTPError, ValueError):
            models = {"ok": False, "ids": []}
        _server_cache[url] = (time.time(), models)
    if not models["ok"]:
        return {"available": False, "reason": f"{profile.base_url} 에 연결할 수 없습니다(Ollama 실행 필요)."}
    names = {i.split(":")[0] for i in models["ids"]} | set(models["ids"])
    if profile.model not in names and profile.model.split(":")[0] not in names:
        return {"available": False, "reason": f"모델이 없습니다. `ollama pull {profile.model}` 로 받으세요."}
    return {"available": True, "reason": ""}


def _fit(profile: EmbeddingProfile, need_mb: int, mem: dict, reclaim_mb: int) -> tuple[str, str]:
    avail = mem["available_gb"] * 1024 + reclaim_mb
    min_gb = profile.info.min_ram_gb or 8
    if need_mb <= avail * 0.6 and mem["pc_class"] >= min_gb:
        return "ok", f"남은 메모리로 충분합니다(약 {need_mb:,}MB 사용)."
    if need_mb <= avail * 0.9:
        why = f"{min_gb}GB 이상 PC 권장" if mem["pc_class"] < min_gb else "남은 메모리가 넉넉하지 않음"
        return "tight", f"{why} — 다른 프로그램을 닫고 쓰세요(약 {need_mb:,}MB 사용)."
    return "no", f"남은 메모리({avail:,.0f}MB)가 부족합니다(약 {need_mb:,}MB 필요)."


def catalog(total_chunks: int = 0) -> dict:
    settings = get_settings()
    mem = memory()
    current = active_key()
    offline = settings.app.offline
    measures = state.values_with_prefix(MEASURE_PREFIX)
    evals = state.values_with_prefix(EVAL_PREFIX)
    # 지금 불러 둔 모델은 다른 모델로 바꾸면 내려가므로 그만큼 메모리가 생긴다.
    cur = get_embedder(current)
    reclaim = int(cur.measure.get("load_mb") or cur.profile.info.ram_mb or 0) if cur.loaded else 0

    rows = []
    for key, p in settings.embedding.profiles.items():
        kind = p.kind
        row = {
            "key": key, "label": p.label, "provider": p.provider, "kind": kind, "active": key == current,
            "default": key == settings.embedding.active, "dim": p.dim, "max_tokens": p.max_tokens if kind == "local" else 0,
            "external": p.external, "info": p.info.model_dump(), "measure": measures.get(key) or {},
            "eval": evals.get(key) or {}, "available": True, "reason": "", "downloaded": False, "disk_mb": 0,
        }
        if kind == "local":
            emb = OnnxEmbedder(key, p) if key != current else get_embedder(key)
            row["downloaded"] = emb.is_downloaded()
            row["disk_mb"] = round(emb.downloaded_mb())
            row["status"] = emb.status()
            if offline and not row["downloaded"]:
                row.update(available=False, reason="오프라인 모드: 모델 파일이 이 PC 에 없습니다.")
            need = 0 if (key == current and emb.loaded) else int(p.info.ram_mb or 500)
            row["fit"], row["fit_reason"] = _fit(p, need, mem, reclaim if key != current else 0) if need else (
                "ok", "지금 쓰는 모델(이미 불러옴)")
            rate = (row["measure"].get("rate") or p.info.bench.get("rate") or 0)
            row["eta_s"] = round(total_chunks / rate) if rate and total_chunks else None
        elif kind == "server":
            row.update(_server_check(p))
            row["fit"], row["fit_reason"] = "na", "Ollama 가 따로 메모리를 씁니다(GPU 가 있으면 빠름)."
        elif kind == "api":
            if offline:
                row.update(available=False, reason="오프라인 모드에서는 외부 API 를 쓰지 않습니다.")
            elif p.api_key_env and not p.api_key:
                row.update(available=False, reason=f".env 에 {p.api_key_env} 를 넣어야 합니다.")
            row["fit"], row["fit_reason"] = "na", "외부 서비스에서 계산(이 PC 메모리를 거의 쓰지 않음). 개인정보는 가려서 보냅니다."
        else:
            row["fit"], row["fit_reason"] = "na", "의미 검색 없이 키워드 검색만 씁니다."
        rows.append(row)

    # 추천: 이 PC 에서 '여유'인 로컬 모델 가운데 품질이 가장 높은 것(같으면 한국어 특화·가벼운 것)
    local_ok = [r for r in rows if r["kind"] == "local" and r["available"] and r["fit"] == "ok"]
    pick = max(local_ok, key=lambda r: (r["info"]["quality"], r["info"]["korean"], -r["info"]["ram_mb"]), default=None)
    if pick is None:
        light = [r for r in rows if r["kind"] == "local" and r["available"] and r["fit"] == "tight"]
        pick = min(light, key=lambda r: r["info"]["ram_mb"], default=None)
    for r in rows:
        r["recommended"] = pick is not None and r["key"] == pick["key"]
    return {
        "memory": mem, "active": current, "config_default": settings.embedding.active,
        "overridden": current != settings.embedding.active, "offline": offline,
        "recommended": pick["key"] if pick else None, "total_chunks": total_chunks, "fit_labels": FIT, "profiles": rows,
        "bench_note": settings.embedding.bench_note,
    }
