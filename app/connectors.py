"""[7단계] 문서시스템 연계: 폴더를 올리는 대신 기관 문서관리시스템(업무관리시스템 · 기록물 시스템) API 에서 자료를 가져온다.

가져온 파일은 폴더 투입과 같은 길(원본 보관 → 추출 → 개인정보 → 청크 → 벡터)로 처리하고, 문서번호 · 생산부서 · 생산일자 ·
기록물철을 문서 정보(meta 의 source_*)로 남겨 출처에 함께 보인다.

  mock : 모의 시스템(demo/docsys_mock.json + 합성 모의데이터) — 연계 흐름 시연용
  http : REST API — 목록 GET {base_url}/documents?q=…  ·  파일 GET {base_url}/documents/{id}/file
         (응답 목록 항목: id · title · doc_no · dept · drafter · date · folder · kind · filename)
기관마다 다른 API 는 이 형식으로 맞추는 얇은 어댑터만 더하면 된다(config.yaml 의 connectors).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

import httpx
from sqlalchemy.orm import Session

from .ingest import Registered, register_file
from .settings import ROOT_DIR, ConnectorCfg, get_settings

MOCK_CATALOG = ROOT_DIR / "demo" / "docsys_mock.json"
MOCK_FILES = ROOT_DIR / "demo" / "mock_data"
REFERENCE_KINDS = ("지침", "규정", "훈령", "예규", "고시", "법령", "매뉴얼")


class ConnectorError(Exception):
    pass


@dataclass
class RemoteDoc:
    id: str
    title: str
    filename: str
    doc_no: str = ""
    dept: str = ""
    drafter: str = ""
    date: str = ""
    folder: str = ""
    kind: str = ""

    def rel_path(self, system: str) -> str:
        """투입 경로: 시스템 이름/기록물철/파일 이름(폴더 투입과 같은 출처 표시가 되게)."""
        return "/".join(p.replace("/", "_") for p in (system, self.folder or "기록물", self.filename) if p)


class Connector:
    def __init__(self, key: str, cfg: ConnectorCfg):
        self.key, self.cfg = key, cfg

    @property
    def system(self) -> str:
        return self.cfg.label or self.key

    def status(self) -> dict:
        return {"state": "ready", "message": "사용 가능"}

    def list(self, q: str = "") -> list[RemoteDoc]:
        raise NotImplementedError

    def fetch(self, doc: RemoteDoc) -> bytes:
        raise NotImplementedError


def _match(d: RemoteDoc, q: str) -> bool:
    return not q or all(w.lower() in f"{d.title} {d.doc_no} {d.dept} {d.folder} {d.kind}".lower() for w in q.split())


class MockConnector(Connector):
    """모의 문서관리시스템: 목록은 demo/docsys_mock.json, 파일은 합성 모의데이터."""

    def _catalog(self) -> dict:
        if not MOCK_CATALOG.exists():
            raise ConnectorError("모의 문서시스템 목록(demo/docsys_mock.json)이 없습니다.")
        return json.loads(MOCK_CATALOG.read_text(encoding="utf-8"))

    @property
    def system(self) -> str:
        return self.cfg.label or self._catalog().get("system", self.key)

    def list(self, q: str = "") -> list[RemoteDoc]:
        docs = [RemoteDoc(**{k: v for k, v in d.items() if k != "file"}, filename=PurePosixPath(d["file"]).name)
                for d in self._catalog()["documents"]]
        return [d for d in docs if _match(d, q)]

    def fetch(self, doc: RemoteDoc) -> bytes:
        entry = next((d for d in self._catalog()["documents"] if d["id"] == doc.id), None)
        path = (MOCK_FILES / entry["file"]).resolve() if entry else None
        if path is None or not path.is_relative_to(MOCK_FILES.resolve()) or not path.is_file():
            raise ConnectorError(f"파일을 찾을 수 없습니다: {doc.id}")
        return path.read_bytes()


class HttpConnector(Connector):
    """REST API 문서시스템(기관 시스템에 맞춰 base_url · 키만 바꾼다)."""

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.cfg.api_key}"} if self.cfg.api_key else {}

    def status(self) -> dict:
        if not self.cfg.base_url:
            return {"state": "off", "message": "연결 주소가 없습니다(.env 의 DOCSYS_BASE_URL)."}
        return {"state": "ready", "message": self.cfg.base_url}

    def _get(self, path: str, **params) -> httpx.Response:
        if not self.cfg.base_url:
            raise ConnectorError("문서시스템 연결 주소가 없습니다(.env 의 DOCSYS_BASE_URL).")
        try:
            r = httpx.get(self.cfg.base_url.rstrip("/") + path, params=params or None, headers=self._headers(), timeout=60)
        except httpx.HTTPError as e:
            raise ConnectorError(f"문서시스템에 연결할 수 없습니다: {e}") from e
        if r.status_code >= 400:
            raise ConnectorError(f"문서시스템 오류({r.status_code})")
        return r

    def list(self, q: str = "") -> list[RemoteDoc]:
        fields = RemoteDoc.__dataclass_fields__
        items = self._get("/documents", q=q).json()
        items = items.get("documents", items) if isinstance(items, dict) else items
        return [RemoteDoc(**{k: str(v) for k, v in d.items() if k in fields}) for d in items if d.get("id") and d.get("filename")]

    def fetch(self, doc: RemoteDoc) -> bytes:
        return self._get(f"/documents/{doc.id}/file").content


PROVIDERS = {"mock": MockConnector, "http": HttpConnector}


def get(key: str) -> Connector:
    cfg = get_settings().connectors.get(key)
    if cfg is None or cfg.provider not in PROVIDERS:
        raise ConnectorError(f"config.yaml 에 없는 문서시스템입니다: {key}")
    return PROVIDERS[cfg.provider](key, cfg)


def available() -> list[dict]:
    out = []
    for key, cfg in get_settings().connectors.items():
        c = get(key)
        try:
            system = c.system
        except ConnectorError:
            system = cfg.label or key
        out.append({"key": key, "label": system, "provider": cfg.provider, "status": c.status()})
    return out


def import_documents(db: Session, project_id: int, key: str, ids: list[str]) -> Registered:
    """고른 문서를 내려받아 프로젝트에 등록한다(처리는 호출한 쪽에서 /process 와 같은 작업으로 시작)."""
    c = get(key)
    wanted = set(ids)
    docs = [d for d in c.list() if d.id in wanted]
    if not docs:
        raise ConnectorError("가져올 문서를 찾지 못했습니다.")
    summary = Registered()
    settings = get_settings()
    for d in docs:
        doc = register_file(db, project_id, d.rel_path(c.system), c.fetch(d), settings, summary)
        if doc is None:
            continue
        source = {f"source_{k}": v for k, v in asdict(d).items() if v and k not in ("filename",)}
        meta = {**(doc.meta or {}), **source, "source_system": c.system}
        if d.kind:  # 문서시스템이 알려 준 종류로 성격을 정한다(지침·규정은 참고자료)
            meta.update(kind="reference" if d.kind in REFERENCE_KINDS else "official", kind_by="source",
                        kind_reason=f"문서시스템 분류: {d.kind}")
        doc.meta = meta
    db.commit()
    return summary
