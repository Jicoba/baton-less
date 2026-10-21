"""자료 연계 커넥터 인터페이스.

업로드 외에 '서버 폴더(읽기 전용)'와 '문서시스템 API' 같은 외부 원천에서 자료를 가져오는 방법을 같은 형태로 붙인다.
정식 사업에서는 기관 문서관리시스템(예: 전자결재·기록관리 시스템) API 커넥터를 이 인터페이스로 구현하면 된다.
"""
from __future__ import annotations

from ..services.storage import IncomingFile, OriginalStore


class ConnectorError(Exception):
    pass


class Connector:
    name = "base"
    label = ""
    description = ""
    source_name = "api"

    def browse(self, path: str = "") -> dict:
        """선택 화면용 목록: {"path", "entries": [{"name", "type": "dir"|"file"|"doc", ...}]}"""
        raise NotImplementedError

    def fetch(self, path: str, params: dict, store: OriginalStore) -> list[IncomingFile]:
        """자료를 보관소로 복사하고 등록할 파일 목록을 돌려준다(원천은 수정하지 않는다)."""
        raise NotImplementedError


def _registry() -> dict[str, Connector]:
    from .docsys_mock import MockDocSystemConnector
    from .folder import FolderConnector
    return {c.name: c for c in (FolderConnector(), MockDocSystemConnector())}


def get_connector(name: str) -> Connector:
    reg = _registry()
    if name not in reg:
        raise ConnectorError(f"알 수 없는 커넥터: {name}")
    return reg[name]


def list_connectors() -> list[dict]:
    return [{"name": c.name, "label": c.label, "description": c.description} for c in _registry().values()]
