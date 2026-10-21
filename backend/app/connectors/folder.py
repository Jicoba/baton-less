"""서버 폴더 커넥터: 컨테이너에 읽기 전용(:ro)으로 연결한 업무 폴더를 통째로 가져온다."""
from __future__ import annotations

from pathlib import Path

from ..config import get_settings
from ..services.storage import IncomingFile, OriginalStore, is_excluded
from .base import Connector, ConnectorError


class FolderConnector(Connector):
    name = "folder"
    label = "서버 폴더(읽기 전용)"
    description = "서버에 연결된 업무 폴더를 하위 폴더까지 읽습니다. 원본은 수정·이동·삭제하지 않습니다."
    source_name = "folder"

    @property
    def root(self) -> Path:
        return get_settings().resolve_path(get_settings().app.folder_connector_root)

    def _resolve(self, rel: str) -> Path:
        root = self.root.resolve()
        target = (root / rel).resolve() if rel else root
        if root != target and root not in target.parents:
            raise ConnectorError("허용된 폴더 밖은 읽을 수 없습니다.")
        if not target.exists():
            raise ConnectorError(f"폴더가 없습니다: {rel or '/'}")
        return target

    def browse(self, path: str = "") -> dict:
        target = self._resolve(path)
        entries = []
        for p in sorted(target.iterdir(), key=lambda x: (x.is_file(), x.name)):
            if p.name.startswith("."):
                continue
            rel = p.relative_to(self.root.resolve()).as_posix()
            if p.is_dir():
                count = sum(1 for f in p.rglob("*") if f.is_file())
                entries.append({"name": p.name, "path": rel, "type": "dir", "files": count})
            else:
                entries.append({"name": p.name, "path": rel, "type": "file", "size": p.stat().st_size})
        return {"path": path, "root_label": str(self.root.name), "entries": entries}

    def fetch(self, path: str, params: dict, store: OriginalStore) -> list[IncomingFile]:
        target = self._resolve(path)
        settings = get_settings()
        base = target if target.is_dir() else target.parent
        files = [target] if target.is_file() else sorted(f for f in target.rglob("*") if f.is_file())
        out = []
        prefix = base.name
        for f in files:
            rel = f"{prefix}/{f.relative_to(base).as_posix()}"
            if is_excluded(rel, settings) or f.stat().st_size > settings.app.max_file_mb * 1024 * 1024:
                continue
            out.append(store.put_file(rel, f))
        if not out:
            raise ConnectorError("가져올 파일이 없습니다.")
        return out
