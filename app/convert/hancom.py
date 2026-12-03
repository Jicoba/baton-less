"""한컴오피스 한글(COM 자동화)로 HWP → HWPX 저장. Windows + 한글이 설치된 PC 에서만 쓴다(서식까지 그대로 옮긴다).

한글 자동화는 확인 창을 띄우고 멈추는 일이 있어 별도 PowerShell 프로세스로 돌리고, 결과 파일이 다 써지면(크기가 멈추면)
이번에 띄운 Hwp.exe 만 끝낸다(사용자가 열어 둔 한글은 건드리지 않는다). 한글 경로를 피하려고 영문 임시 폴더를 쓴다.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import ConvertError

_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW — 창 없이 켠 앱에서 콘솔 창이 깜빡이지 않게

_SCRIPT = r"""
param([string]$In, [string]$Out)
$hwp = New-Object -ComObject HWPFrame.HwpObject
try { $null = $hwp.RegisterModule("FilePathCheckDLL", "FilePathCheckerModule") } catch {}
$null = $hwp.Open($In, "HWP", "forceopen:true")
$null = $hwp.SaveAs($Out, "HWPX", "")
$hwp.Clear(1)
$hwp.Quit()
"""
_lock = threading.Lock()  # 한글 자동화는 한 번에 하나씩
_available: dict = {}
TIMEOUT = 60.0


def available() -> bool:
    """한컴오피스 한글 COM(HWPFrame.HwpObject)이 등록되어 있는지(한 번만 확인)."""
    if "v" not in _available:
        ok = False
        if sys.platform == "win32":
            try:
                import winreg

                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"HWPFrame.HwpObject\CLSID"):
                    ok = True
            except OSError:
                ok = False
        _available["v"] = ok
    return _available["v"]


def _hwp_pids() -> set[int]:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Hwp.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         encoding="cp949", errors="replace", creationflags=_NO_WINDOW).stdout
    return {int(line.split('","')[1]) for line in out.splitlines() if line.startswith('"Hwp.exe"')}


def convert(data: bytes, timeout: float = TIMEOUT) -> bytes:
    if not available():
        raise ConvertError("한컴오피스 한글이 설치되어 있지 않습니다.")
    with _lock:
        work = Path(tempfile.mkdtemp(prefix="hwp2hwpx_"))
        src, dst, script = work / "in.hwp", work / "out.hwpx", work / "conv.ps1"
        try:
            src.write_bytes(data)
            script.write_text(_SCRIPT, encoding="utf-8-sig")
            before = _hwp_pids()
            proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                                     "-In", str(src), "-Out", str(dst)], creationflags=_NO_WINDOW)
            try:
                deadline, last, stable = time.time() + timeout, -1, 0
                while time.time() < deadline and proc.poll() is None:
                    size = dst.stat().st_size if dst.exists() else -1
                    stable = stable + 1 if size > 0 and size == last else 0
                    if stable >= 4:
                        break
                    last = size
                    time.sleep(0.5)
            finally:
                if proc.poll() is None:
                    proc.kill()
                for pid in _hwp_pids() - before:
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=_NO_WINDOW)
            out = dst.read_bytes() if dst.exists() else b""
            if not out.startswith(b"PK"):
                raise ConvertError("한글이 HWPX 를 저장하지 못했습니다(시간 초과 또는 문서 오류).")
            return out
        finally:
            shutil.rmtree(work, ignore_errors=True)
