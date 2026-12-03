"""이 PC 진단: CPU·메모리·GPU·디스크를 보고 검색 모델·OCR·AI 연결을 권한다.

저장소에는 모델이 없고, run.bat 으로 처음 켜면 기본 모델을 이 폴더에 받는다(app/prepare.py). 나머지는 이 진단을 보고
사용자가 고를 때 받는다. 화면: [설정 → 이 PC].
"""
from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

from . import llm, ocr
from .embed_catalog import catalog as embed_catalog
from .embed_catalog import memory
from .llm.local import runtime_info
from .settings import get_settings

TIERS = {
    "basic": ("기본 PC", "GPU 없음 · 메모리 8GB 안팎 — 규칙 기능과 작은 모델만 이 PC 에서, 큰 글쓰기 AI 는 다른 PC 의 LLM 서버로"),
    "standard": ("표준 PC", "GPU 없음 · 메모리 16GB 이상 — 이 PC 에서 작은 LLM 도 돌릴 수 있지만 느림"),
    "gpu": ("고성능 PC", "NVIDIA GPU(8GB 이상) — 이 PC 의 LLM 서버로 7~12B 모델을 원문 그대로 돌릴 수 있음"),
}
_gpu: dict = {}


def gpu() -> dict | None:
    """NVIDIA GPU 이름·메모리(nvidia-smi). 없거나 드라이버가 없으면 None. 한 번만 확인한다."""
    if "v" not in _gpu:
        info = None
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=4, check=True,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip().splitlines()
            if out:
                name, mem = (x.strip() for x in out[0].rsplit(",", 1))
                info = {"name": name, "vram_gb": round(int(float(mem)) / 1024, 1), "count": len(out)}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        _gpu["v"] = info
    return _gpu["v"]


def cpu_name() -> str:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        if Path("/proc/cpuinfo").exists():
            for line in Path("/proc/cpuinfo").read_text(errors="ignore").splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _size_mb(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) // 2**20 if path.exists() else 0


def models_on_disk() -> dict:
    """받아 둔 모델 파일(검색 · 이 PC LLM · OCR)과 용량. 지우기는 관리자 [임베딩 모델]·AI 설정·아래 OCR 에서."""
    root = get_settings().models_path
    groups = {"llm": "이 PC LLM", "ocr": "OCR"}
    rows = []
    if root.exists():
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            subs = [s for s in sorted(d.iterdir()) if s.is_dir()] if d.name in groups else [d]
            for s in subs:
                rows.append({"group": groups.get(d.name, "검색 모델"), "name": s.name, "mb": _size_mb(s)})
    return {"path": str(root), "total_mb": sum(r["mb"] for r in rows), "items": [r for r in rows if r["mb"]]}


def _ai_pick(tier: str) -> tuple[str, str]:
    if tier == "gpu":
        return ("이 PC 의 LLM 서버", "GPU 가 있어 EXAONE 3.5 7.8B · Gemma 4 12B 를 이 PC 에서 원문 그대로 돌릴 수 있습니다"
                                  "(LLM 서버 → 이 PC 의 [서버 켜기], Ollama 필요).")
    if tier == "standard":
        return ("이 PC 바로 실행(또는 다른 PC 의 LLM 서버)", "이 PC 바로 실행(EXAONE 3.5 2.4B, 약 2GB)으로 자료가 밖으로 나가지 않게 씁니다(CPU 라 느림). "
                                                       "더 빠르고 정확하게 하려면 GPU 가 있는 다른 PC 의 LLM 서버에 연결하세요(개인정보는 가명처리해 보냄).")
    return ("다른 PC 의 LLM 서버", "이 PC 메모리로는 큰 글쓰기 AI 를 돌리기 어렵습니다(Gemma 3 1B 는 되지만 정확도가 낮음). "
                                 "GPU 가 있는 다른 PC 의 LLM 서버에 연결하세요(개인정보는 가명처리해 보냄). AI 없이도 규칙 초안·검색·달력·개인정보는 그대로 됩니다.")


def diagnose() -> dict:
    from . import prepare

    s = get_settings()
    mem, g = memory(), gpu()
    rt = runtime_info()
    data = s.data_path if s.data_path.exists() else s.data_path.parent
    free_gb = round(shutil.disk_usage(data).free / 2**30, 1)
    tier = "gpu" if g and g["vram_gb"] >= 8 else "standard" if mem["pc_class"] >= 16 else "basic"

    emb = embed_catalog()
    emb_rows = {r["key"]: r for r in emb["profiles"]}
    pick = emb["recommended"] or emb["active"]
    emb_ready = bool(emb_rows.get(emb["active"], {}).get("downloaded", True))

    o = ocr.status()
    ocr_pick = "accurate" if tier == "gpu" or (tier == "standard" and mem["cpu"]["logical"] >= 12) else "fast"
    ai_pick, ai_why = _ai_pick(tier)
    active_ai = llm.active_key()
    recs = [
        {"area": "search", "title": "검색 모델(임베딩)", "pick": emb_rows.get(pick, {}).get("label", pick),
         "now": emb_rows.get(emb["active"], {}).get("label", emb["active"]), "ok": emb["active"] == pick and emb_ready,
         "why": "자료를 의미로 찾는 모델 — 이 PC 메모리에 맞는 것 중 검색 품질이 가장 좋은 것",
         "where": "관리자 → 임베딩 모델"},
        {"area": "ocr", "title": "스캔 PDF·그림 글자 읽기(OCR)", "pick": ocr.CHOICES[ocr_pick], "pick_key": ocr_pick,
         "now": ocr.CHOICES[o["setting"]], "ok": o["engine"] == ocr_pick and (o["ready"] or o["setting"] == "auto"),
         "why": ("서버 검출 모델(88MB)로 작은 글씨·복잡한 배치에 강함" + (" — GPU 판 런타임이면 GPU 로" if tier == "gpu" else ""))
         if ocr_pick == "accurate" else "모바일 모델(18MB)로 쪽당 1초 안팎 — 업무 공문 스캔에 충분",
         "where": "아래 OCR"},
        {"area": "ai", "title": "글쓰기 AI(초안·질의응답)", "pick": ai_pick, "now": llm.model_label(active_ai) if active_ai != "none" else "없음",
         "ok": active_ai != "none", "why": ai_why, "where": "위 연결 방식"},
    ]
    return {
        "tier": tier, "tier_label": TIERS[tier][0], "tier_note": TIERS[tier][1],
        "cpu": {"name": cpu_name(), **mem["cpu"]}, "memory": {k: mem[k] for k in ("total_gb", "available_gb", "pc_class")},
        "gpu": g, "gpu_runtime": bool(rt.get("gpu_runtime")), "disk_free_gb": free_gb, "os": platform.platform(terse=True),
        "recommendations": recs, "models": models_on_disk(), "ocr": o, "offline": s.app.offline, "run": prepare.run_status(),
    }
