"""Hugging Face 에서 모델 파일 내려받기 (임베딩 · LLM 공통).

받을 커밋(revision)을 고정해 측정 PC 에서 잰 파일과 같은 파일을 받는다. HF_ENDPOINT 로 미러 주소를 바꿀 수 있고,
오프라인 모드(OFFLINE=true)면 내려받지 않는다(모델 파일을 미리 넣어 둔다).
"""
from __future__ import annotations

import os
import sys
import threading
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


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _file_lock(path: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(path), threading.Lock())


def missing(files: dict[str, Path]) -> list[tuple[str, Path]]:
    return [(name, path) for name, path in files.items() if not (path.exists() and path.stat().st_size > 0)]


def download(repo: str, revision: str, files: dict[str, Path], progress: Progress | None = None,
             what: str = "모델") -> None:
    """files: 저장소 안 경로 → 이 PC 경로. 이미 있는 파일은 건너뛰고, 받는 중에는 .part 로 두었다가 바꾼다."""
    if get_settings().app.offline:
        folder = next(iter(files.values())).parent if files else ""
        raise DownloadError(f"오프라인 모드라 {what}을 내려받지 않습니다. 모델 파일을 {folder} 에 넣으세요.")
    todo = missing(files)
    sizes = _sizes(repo, revision, todo) if progress else {}
    total, passed = sum(sizes.values()), 0
    for i, (name, path) in enumerate(todo):
        # 모델은 큰 파일 하나가 대부분이라 파일 수로 세면 진행률이 멈춘 듯 보인다 — 크기를 알면 크기로 센다
        start, share = (passed / total, sizes[name] / total) if total else (i / len(todo), 1 / len(todo))
        passed += sizes.get(name, 0)
        with _file_lock(path):  # 뒤에서 받는 중에 화면·처리가 같은 파일을 찾아도 한 번만 받는다
            if not missing({name: path}):
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            report = (lambda f, msg, start=start, share=share: progress(start + f * share, msg)) if progress else None
            _fetch(file_url(repo, revision, name), path, revision, report, what)


def _sizes(repo: str, revision: str, todo: list[tuple[str, Path]]) -> dict[str, int]:
    """받을 파일들의 크기. 하나라도 모르면 빈 값(파일 수로 센다)."""
    if len(todo) < 2:
        return {}
    out = {}
    try:
        for name, _ in todo:
            resp = httpx.head(file_url(repo, revision, name), follow_redirects=True, timeout=15, verify=_verify(),
                              headers={"Accept-Encoding": "identity"})
            out[name] = int(resp.headers.get("content-length") or 0) if resp.status_code < 400 else 0
    except (httpx.HTTPError, OSError, ValueError):
        return {}
    return out if all(out.values()) else {}


def _fetch(url: str, path: Path, revision: str, progress: Progress | None, what: str) -> None:
    """파일 하나 받기. 받다 끊긴 것은 이어 받는다 — 판(커밋)마다 .part 를 따로 두어 다른 판과 섞이지 않게 한다."""
    tmp = path.with_suffix(f"{path.suffix}.{(revision or 'main')[:12]}.part")
    have = tmp.stat().st_size if tmp.exists() else 0
    # 압축해서 받으면 받은 글자 수와 서버의 위치가 어긋나 이어 받을 수 없다
    headers = {"Accept-Encoding": "identity"} | ({"Range": f"bytes={have}-"} if have else {})
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(30, read=120), verify=_verify(), headers=headers) as resp:
            if resp.status_code == 416:
                size = resp.headers.get("content-range", "").rpartition("/")[2]
                if size.isdigit() and int(size) == have:  # 다 받고 이름만 못 바꾼 경우
                    tmp.replace(path)
                    return
                tmp.unlink(missing_ok=True)
                raise DownloadError(f"{what} 파일을 이어 받지 못했습니다. 다시 시도하세요: {url}")
            if resp.status_code >= 400:
                raise DownloadError(f"{what} 파일을 내려받지 못했습니다({resp.status_code}): {url}")
            resume = resp.status_code == 206
            if resume and not resp.headers.get("content-range", "").startswith(f"bytes {have}-"):
                tmp.unlink(missing_ok=True)
                raise DownloadError(f"{what} 파일을 이어 받지 못했습니다. 다시 시도하세요: {url}")
            done = have if resume else 0
            total = int(resp.headers.get("content-length") or 0) + done
            with tmp.open("ab" if resume else "wb") as f:
                for block in resp.iter_raw(1 << 20):
                    f.write(block)
                    done += len(block)
                    if progress:
                        progress(done / total if total else 0, f"{what} 내려받는 중: {path.name} {done / 1e6:.0f}/{total / 1e6:.0f}MB")
        if total and done != total:  # 끝까지 받지 못한 채 끊겼다 — 다음에 이어 받는다
            raise DownloadError(f"{what} 파일을 끝까지 받지 못했습니다. 다시 시도하세요: {url}")
        tmp.replace(path)
    except (httpx.HTTPError, OSError) as e:
        raise DownloadError(f"{what} 내려받기 실패: {e}") from e
