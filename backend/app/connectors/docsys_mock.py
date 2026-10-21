"""문서시스템 API 연계(모의).

기관 전자문서시스템의 '문서함 조회 → 문서 본문·첨부 내려받기' API 를 가정한 커넥터다.
demo/docsys_mock/documents.json 을 API 응답처럼 읽어, 문서마다 본문을 공문 형식 텍스트로 만들고 첨부는 그대로 가져온다.
실제 연계 시에는 browse()/fetch() 안의 파일 읽기를 HTTP 호출로 바꾸면 된다.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..config import ROOT_DIR
from ..services.storage import IncomingFile, OriginalStore
from .base import Connector, ConnectorError

MOCK_DIR = ROOT_DIR / "demo" / "docsys_mock"


class MockDocSystemConnector(Connector):
    name = "docsys-mock"
    label = "문서시스템 API(모의)"
    description = "전자문서시스템 API 연계를 가정한 모의 커넥터입니다. 담당자 문서함의 공문과 첨부를 가져옵니다."
    source_name = "api"

    def _load(self) -> dict:
        f = MOCK_DIR / "documents.json"
        if not f.exists():
            raise ConnectorError("모의 문서시스템 데이터가 없습니다(demo/docsys_mock/documents.json).")
        return json.loads(f.read_text(encoding="utf-8"))

    def browse(self, path: str = "") -> dict:
        data = self._load()
        boxes = {}
        for doc in data["documents"]:
            boxes.setdefault(doc["box"], []).append(doc)
        if not path:
            return {"path": "", "root_label": data.get("system", "문서시스템"),
                    "entries": [{"name": b, "path": b, "type": "dir", "files": len(v)} for b, v in boxes.items()]}
        docs = boxes.get(path, [])
        return {"path": path, "root_label": data.get("system", "문서시스템"),
                "entries": [{"name": d["title"], "path": f"{path}/{d['doc_no']}", "type": "doc",
                             "doc_no": d["doc_no"], "date": d.get("date", "")} for d in docs]}

    def fetch(self, path: str, params: dict, store: OriginalStore) -> list[IncomingFile]:
        data = self._load()
        box, _, doc_no = path.partition("/")
        docs = [d for d in data["documents"] if (not box or d["box"] == box) and (not doc_no or d["doc_no"] == doc_no)]
        if not docs:
            raise ConnectorError("가져올 문서가 없습니다.")
        out = []
        for d in docs:
            body = "\n".join([
                f"문서번호: {d['doc_no']}",
                f"시행일자: {d.get('date', '')}",
                f"수신: {d.get('to', '내부결재')}",
                f"제목: {d['title']}",
                f"기안자: {d.get('drafter', '')}",
                "",
                d.get("body", ""),
            ])
            safe_title = "".join(ch for ch in d["title"] if ch not in '\\/:*?"<>|')[:60]
            rel = f"문서시스템/{d['box']}/{d['doc_no']}_{safe_title}.txt"
            out.append(store.put_bytes(rel, body.encode("utf-8")))
            for att in d.get("attachments", []):
                src = MOCK_DIR / att
                if src.exists():
                    out.append(store.put_file(f"문서시스템/{d['box']}/{d['doc_no']}_첨부/{Path(att).name}", src))
        return out
