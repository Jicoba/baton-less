"""모델 카탈로그(catalog.yaml)와 이 PC 적합성 판정.

필요 메모리 = 모델 파일(가중치) + 문맥 KV 캐시 + 여유(OVERHEAD_GB).
  gpu     : 필요 ≤ VRAM × GPU_MARGIN            → 전부 GPU 에 올라감(빠름)
  partial : 필요 ≤ VRAM + (RAM − RAM_RESERVE) × RAM_SHARE → 일부를 CPU·RAM 이 맡음(느림)
  no      : 그 밖(메모리 부족) — 받기·불러오기·호출을 막는다
GPU 가 없으면 VRAM 0 으로 계산한다(전부 CPU — 'partial'). 불러온 뒤에는 Ollama 의 실제 VRAM 사용량으로 덮어쓴다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from .hardware import Hardware

OVERHEAD_GB = 0.7
GPU_MARGIN = 0.95  # 16GB 카드에 GPT-OSS 20B(13.8GB)가 8K 문맥으로 다 올라가는 것을 실측한 값에 맞춤
RAM_RESERVE = 8.0   # OS·브라우저·Baton-less 본체 몫
RAM_SHARE = 0.6
FIT_LABELS = {"gpu": "GPU 전부", "partial": "일부 CPU(느림)", "no": "메모리 부족", "unknown": "알 수 없음"}


@dataclass
class Entry:
    id: str
    label: str = ""
    family: str = ""
    gov: bool = False
    params_b: float = 0.0
    quant: str = ""
    size_gb: float = 0.0
    ctx: int = 0
    kv_gb_8k: float = 0.0
    think: str = "none"
    korean: int = 0
    recommended: bool = False
    license: str = ""
    note: str = ""
    in_catalog: bool = True
    extra: dict = field(default_factory=dict)

    def kv_gb(self, ctx: int) -> float:
        per_8k = self.kv_gb_8k or round(0.12 * (self.params_b or self.size_gb * 1.6), 2)  # 파라미터에 비례한 어림값
        return per_8k * ctx / 8192


@dataclass
class Fit:
    fit: str
    need_gb: float
    reason: str


class Catalog:
    def __init__(self, path: Path):
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        self.defaults = raw.get("defaults") or {}
        self.default_ctx = int(self.defaults.get("ctx") or 8192)
        self.keep_alive = str(self.defaults.get("keep_alive") or "30m")
        known = set(Entry.__dataclass_fields__)
        self.entries: dict[str, Entry] = {}
        for row in raw.get("models") or []:
            data = {k: v for k, v in row.items() if k in known}
            e = Entry(**data, extra={k: v for k, v in row.items() if k not in known})
            e.ctx = e.ctx or self.default_ctx
            self.entries[e.id] = e

    def get(self, model_id: str) -> Entry | None:
        return self.entries.get(model_id) or self.entries.get(_strip_latest(model_id))

    def entry_for(self, model_id: str, size_gb: float = 0.0, params_b: float = 0.0) -> Entry:
        """카탈로그에 없는(직접 받은) 모델도 크기로 판정할 수 있게 임시 항목을 만든다."""
        if e := self.get(model_id):
            return e
        return Entry(id=model_id, label=model_id, size_gb=size_gb, params_b=params_b, ctx=self.default_ctx, in_catalog=False,
                     note="카탈로그에 없는 모델(설치된 크기로 판정)")


def _strip_latest(model_id: str) -> str:
    return model_id[:-7] if model_id.endswith(":latest") else model_id


def judge(e: Entry, hw: Hardware, ctx: int | None = None) -> Fit:
    ctx = ctx or e.ctx
    if not e.size_gb:
        return Fit("unknown", 0.0, "모델 크기를 모릅니다.")
    need = round(e.size_gb + e.kv_gb(ctx) + OVERHEAD_GB, 1)
    vram = hw.vram_total_gb
    spare_ram = max(hw.ram_total_gb - RAM_RESERVE, 0.0) * RAM_SHARE
    if vram and need <= vram * GPU_MARGIN:
        return Fit("gpu", need, f"필요 {need}GB ≤ GPU {vram}GB — 전부 GPU 에서 실행")
    if need <= vram + spare_ram:
        where = f"GPU {vram}GB + RAM" if vram else "CPU·RAM(GPU 없음)"
        return Fit("partial", need, f"필요 {need}GB — {where} 로 나눠 실행(느림)")
    return Fit("no", need, f"필요 {need}GB > 쓸 수 있는 메모리(GPU {vram}GB + RAM 여유 {round(spare_ram, 1)}GB)")


def describe(e: Entry, hw: Hardware, installed: dict | None = None, running: dict | None = None) -> dict:
    """화면·/v1/models 용 모델 정보(적합성 포함). running 이 있으면 실제 VRAM 사용으로 판정을 덮어쓴다."""
    f = judge(e, hw)
    out = asdict(e) | {"fit": f.fit, "fit_label": FIT_LABELS[f.fit], "need_gb": f.need_gb, "fit_reason": f.reason,
                       "installed": installed is not None, "loaded": running is not None}
    out.pop("extra", None)
    if installed:
        out["installed_gb"] = round(installed.get("size", 0) / 1024**3, 2)
    if running:
        size, vram = running.get("size", 0), running.get("size_vram", 0)
        on_gpu = size and vram >= size * 0.98
        out.update(loaded_gb=round(size / 1024**3, 2), loaded_vram_gb=round(vram / 1024**3, 2),
                   measured_fit="gpu" if on_gpu else "partial", expires_at=running.get("expires_at"))
    return out
