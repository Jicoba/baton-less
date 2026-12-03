"""이 PC 사양: GPU(nvidia-smi) VRAM · RAM. 모델 적합성 판정에 쓴다(10초 동안 결과 재사용)."""
from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field

import psutil

_cache: dict = {"at": 0.0, "value": None}
TTL = 10.0


@dataclass
class GPU:
    name: str
    total_gb: float
    used_gb: float

    @property
    def free_gb(self) -> float:
        return round(max(self.total_gb - self.used_gb, 0.0), 2)


@dataclass
class Hardware:
    gpus: list[GPU] = field(default_factory=list)
    ram_total_gb: float = 0.0
    ram_free_gb: float = 0.0
    cpu_count: int = 0

    @property
    def vram_total_gb(self) -> float:
        return round(sum(g.total_gb for g in self.gpus), 2)

    @property
    def vram_free_gb(self) -> float:
        return round(sum(g.free_gb for g in self.gpus), 2)

    def out(self) -> dict:
        return {"gpus": [asdict(g) | {"free_gb": g.free_gb} for g in self.gpus], "vram_total_gb": self.vram_total_gb,
                "vram_free_gb": self.vram_free_gb, "ram_total_gb": self.ram_total_gb, "ram_free_gb": self.ram_free_gb,
                "cpu_count": self.cpu_count}


def _nvidia() -> list[GPU]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5, check=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout  # 창 없이 켠 서버에서 콘솔 창이 깜빡이지 않게
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 3:
            try:
                gpus.append(GPU(parts[0], round(float(parts[1]) / 1024, 2), round(float(parts[2]) / 1024, 2)))
            except ValueError:
                continue
    return gpus


def detect(force: bool = False) -> Hardware:
    now = time.monotonic()
    if not force and _cache["value"] is not None and now - _cache["at"] < TTL:
        return _cache["value"]
    vm = psutil.virtual_memory()
    hw = Hardware(_nvidia(), round(vm.total / 1024**3, 1), round(vm.available / 1024**3, 1), psutil.cpu_count() or 0)
    _cache.update(at=now, value=hw)
    return hw
