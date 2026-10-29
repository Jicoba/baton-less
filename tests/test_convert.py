"""HWP → HWPX 변환: 내장 변환기 왕복(같은 추출 결과) · 처리 흐름(변환본으로 추출·미리보기·내려받기) · 실패 시 HWP 직접 추출."""
import io
import zipfile

import pytest

from app.convert import ConvertError, hwp_to_hwpx
from app.extract.hwp import extract_hwp
from app.extract.hwpx import extract_hwpx
from tests.conftest import MOCK

HWP = next(MOCK.rglob("*.hwp"))


def test_builtin_round_trip_keeps_segments_and_locations():
    data = HWP.read_bytes()
    conv = hwp_to_hwpx(data, "builtin")
    assert conv.method == "builtin" and conv.data[:2] == b"PK" and "구조" in conv.warnings[0]
    with zipfile.ZipFile(io.BytesIO(conv.data)) as z:
        assert any(n.startswith("Contents/section") for n in z.namelist())
    a, b = extract_hwp(data).segments, extract_hwpx(conv.data).segments
    assert len(a) == len(b) and len(a) > 5
    assert [(s.text, s.label, s.kind, s.loc.get("table"), s.loc.get("para")) for s in a] == \
           [(s.text, s.label, s.kind, s.loc.get("table"), s.loc.get("para")) for s in b]
    assert any(s.loc.get("table") for s in b)  # 표(칸 합치기 포함)도 옮겨졌다
    assert conv.meta.get("hwp_version")


def test_bad_hwp_raises():
    with pytest.raises(ConvertError):
        hwp_to_hwpx(b"not an hwp file", "builtin")
    with pytest.raises(ConvertError):
        hwp_to_hwpx(b"HWP Document File V3.00" + b"\0" * 64, "builtin")


def test_pipeline_uses_converted_hwpx(client, project, docs):
    d = docs[HWP.name]
    assert d["status"] == "done" and d["meta"]["converted"] == "hwpx" and d["meta"]["convert_method"] == "builtin"
    assert d["meta"]["format"] == "hwp" and any("구조" in w for w in d["warnings"])
    r = client.get(f"/api/documents/{d['id']}/hwpx")
    assert r.status_code == 200 and r.content[:2] == b"PK" and ".hwpx" in r.headers["content-disposition"]
    html = client.get(f"/api/documents/{d['id']}/preview").text
    assert 'id="p-1"' in html or "id='p-1'" in html  # HWPX 미리보기(출처 위치 id)
    assert client.get(f"/api/documents/{d['id']}/original").content == HWP.read_bytes()  # 원본은 그대로
    other = next(x for x in docs.values() if x["ext"] == "hwpx")
    assert client.get(f"/api/documents/{other['id']}/hwpx").status_code == 400


def test_convert_off_reads_hwp_directly(client, monkeypatch):
    from app.settings import get_settings
    from tests.conftest import wait_job

    monkeypatch.setattr(get_settings().ingest, "hwp_convert", "off")
    pid = client.post("/api/projects", json={"name": "HWP 직접"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/files", files=[("files", (HWP.name, HWP.read_bytes())), ("paths", (None, HWP.name))])
    assert r.status_code == 200
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"
    d = client.get(f"/api/projects/{pid}/documents").json()[0]
    assert d["status"] == "done" and "converted" not in d["meta"]
    client.delete(f"/api/projects/{pid}")
