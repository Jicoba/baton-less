"""원본 보관소: 투입 파일을 해시 이름으로 복사해 두고 이후 읽기만 한다(원본 폴더는 건드리지 않음)."""
from __future__ import annotations

import fnmatch
import hashlib
import io
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..config import Settings


@dataclass
class IncomingFile:
    rel_path: str      # 사용자가 올린 폴더 기준 상대 경로 (출처 표시용)
    stored_path: Path  # 보관소 경로
    sha256: str
    size: int
    mtime: float | None = None


def safe_rel_path(name: str) -> str:
    """업로드 경로 정규화: 절대 경로·상위 폴더 이동(..)을 막는다."""
    parts = [p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", ".", "..", "/")]
    return "/".join(parts) or "unnamed"


def is_excluded(rel_path: str, settings: Settings) -> str:
    """제외 대상이면 사유를, 아니면 빈 문자열을 돌려준다."""
    parts = rel_path.split("/")
    for d in parts[:-1]:
        if d.lower() in {x.lower() for x in settings.ingest.exclude_dirs}:
            return f"제외 폴더({d})"
    name = parts[-1]
    for pat in settings.ingest.exclude_files:
        if fnmatch.fnmatch(name, pat):
            return "임시·시스템 파일"
    return ""


class OriginalStore:
    def __init__(self, settings: Settings, project_id: int):
        self.root = settings.storage_path / "originals" / str(project_id)
        self.root.mkdir(parents=True, exist_ok=True)

    def put_bytes(self, rel_path: str, data: bytes, mtime: float | None = None) -> IncomingFile:
        digest = hashlib.sha256(data).hexdigest()
        ext = Path(rel_path).suffix.lower()
        dest = self.root / f"{digest}{ext}"
        if not dest.exists():
            dest.write_bytes(data)
            dest.chmod(0o444)  # 보관 사본도 읽기 전용
        return IncomingFile(rel_path, dest, digest, len(data), mtime)

    def put_file(self, rel_path: str, src: Path) -> IncomingFile:
        h = hashlib.sha256()
        with src.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        digest = h.hexdigest()
        dest = self.root / f"{digest}{src.suffix.lower()}"
        if not dest.exists():
            shutil.copyfile(src, dest)  # 원본은 읽기만 한다
            dest.chmod(0o444)
        st = src.stat()
        return IncomingFile(rel_path, dest, digest, st.st_size, st.st_mtime)


def expand_zip(data: bytes, prefix: str = "") -> list[tuple[str, bytes, float | None]]:
    """ZIP 업로드를 (상대경로, 내용, 수정시각) 목록으로 푼다. 한글 파일명(CP949) 보정 포함."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if not info.flag_bits & 0x800:  # UTF-8 플래그가 없으면 CP949 로 다시 해석
                try:
                    name = info.filename.encode("cp437").decode("cp949")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            import datetime as dt
            mtime = dt.datetime(*info.date_time).timestamp() if info.date_time else None
            out.append((safe_rel_path(f"{prefix}/{name}" if prefix else name), zf.read(info), mtime))
    return out
