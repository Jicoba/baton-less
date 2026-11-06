"""Hugging Face 에서 모델 파일 내려받기 (임베딩 · LLM 공통).

받을 커밋(revision)을 고정해 개발 PC 에서 잰 파일과 같은 파일을 받는다. HF_ENDPOINT 로 미러 주소를 바꿀 수 있고,
오프라인 모드(OFFLINE=true)면 내려받지 않는다(모델 파일을 미리 넣어 둔다).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

import httpx

from .settings import get_settings

Progress = Callable[[float, str], None]


class DownloadError(Exception):
    pass


def _verify():
    """윈도는 Windows 인증서 저장소로 검증한다(기관의 TLS 검사 프록시 인증서가 거기 있다). 그 밖은 httpx 기본."""
    if sys.platform != "win32":
        return True
    import ssl

    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def file_url(repo: str, revision: str, name: str) -> str:
    endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
    return f"{endpoint}/{repo}/resolve/{revision or 'main'}/{name}"


def missing(files: dict[str, Path]) -> list[tuple[str, Path]]:
    return [(name, path) for name, path in files.items() if not (path.exists() and path.stat().st_size > 0)]


def download(repo: str, revision: str, files: dict[str, Path], progress: Progress | None = None,
             what: str = "모델") -> None:
    """files: 저장소 안 경로 → 이 PC 경로. 이미 있는 파일은 건너뛰고, 받는 중에는 .part 로 두었다가 바꾼다."""
    if get_settings().app.offline:
        folder = next(iter(files.values())).parent if files else ""
        raise DownloadError(f"오프라인 모드라 {what}을 내려받지 않습니다. 모델 파일을 {folder} 에 넣으세요.")
    todo = missing(files)
    for i, (name, path) in enumerate(todo):
        path.parent.mkdir(parents=True, exist_ok=True)
        url = file_url(repo, revision, name)
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(30, read=120), verify=_verify()) as resp:
                if resp.status_code >= 400:
                    raise DownloadError(f"{what} 파일을 내려받지 못했습니다({resp.status_code}): {url}")
                total = int(resp.headers.get("content-length") or 0)
                done = 0
                with tmp.open("wb") as f:
                    for block in resp.iter_bytes(1 << 20):
                        f.write(block)
                        done += len(block)
                        if progress:
                            frac = (i + (done / total if total else 0)) / len(todo)
                            progress(frac, f"{what} 내려받는 중: {Path(name).name} {done / 1e6:.0f}/{total / 1e6:.0f}MB")
            tmp.replace(path)
        except (httpx.HTTPError, OSError) as e:
            raise DownloadError(f"{what} 내려받기 실패: {e}") from e
