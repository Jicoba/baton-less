"""원문 미리보기 · 기능 시험실 · 초안 AI 검토 · 기능별 AI 선택.

미리보기: 형식마다 원본 모양 HTML(CSP·스크립트 없음), 위치 id 가 추출기 번호와 같음, 개인정보 가리기, 올린 글의 HTML 이스케이프.
AI 경로는 app.llm.generate 를 가짜로 바꾼다(외부 API 를 부르지 않는다).
"""
import re

import pytest

from app import llm, preview
from app.extract import EXTRACTORS
from tests.conftest import MOCK, wait_job

FOLDER = MOCK / "가온시_디지털교육_업무폴더"


class _Seg:
    def __init__(self, i, s):
        self.ord, self.kind, self.loc, self.label, self.text = i, s.kind, s.loc, s.label, s.text


def _render(path, masker=None):
    data = path.read_bytes()
    ext = path.suffix.lower().lstrip(".")
    res = EXTRACTORS[ext](data, path.name)
    html = preview.render(ext, path.name, data, lambda: [_Seg(i, s) for i, s in enumerate(res.segments)], res.meta, masker)
    return html, res


@pytest.mark.parametrize("name", ["2026_디지털AI역량강화_교육_추진계획.hwpx", "하반기_교육장_대관_협조요청.hwpx",
                                  "2026_상반기_교육_결과보고.docx", "2026_교육예산_집행현황.xlsx", "상반기_만족도조사_결과.csv",
                                  "2026_디지털역량팀_업무분장_및_비상연락망.hwp"])
def test_preview_anchors_match_extractor(name):
    """출처 위치(문단·표 행·시트 행)마다 미리보기에 같은 번호의 요소가 있다 — 출처에서 열면 그 위치로 간다."""
    path = next(FOLDER.rglob(name))
    html, res = _render(path)
    assert html.startswith("<!doctype html>") and "<script" not in html.lower()
    ids = set(re.findall(r'id="([^"]+)"', html))
    sheets = res.meta.get("sheets") or []
    for s in res.segments:
        loc = s.loc
        if "sheet" in loc and "row" in loc:
            want = f"x{max(0, sheets.index(loc['sheet']) if loc['sheet'] in sheets else 0)}-r-{loc['row']}"
        elif "table" in loc and "row" in loc:
            want = f"t-{loc['table']}-r-{loc['row']}"
        elif "para" in loc:
            want = f"p-{loc['para']}"
        else:
            continue
        assert want in ids, (name, s.label, want)


def test_preview_hwpx_keeps_table_structure():
    html, _ = _render(next(FOLDER.rglob("2026_디지털AI역량강화_교육_추진계획.hwpx")))
    assert "<table" in html and "<colgroup>" in html and "border-left:" in html  # 칸 너비·테두리
    assert "한글(HWPX) 미리보기" in html


def test_preview_xlsx_grid_and_mask(client, project):
    docs = client.get(f"/api/projects/{project}/documents").json()
    hwp = next(d for d in docs if d["ext"] == "hwp")
    r = client.get(f"/api/documents/{hwp['id']}/preview")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "script-src" not in r.headers["content-security-policy"] and "default-src 'none'" in r.headers["content-security-policy"]
    masked = client.get(f"/api/documents/{hwp['id']}/preview?deid=true").text
    assert 'class="pii"' in masked and "010-0" not in masked.split("</style>", 1)[1].replace("010-****", "")
    xlsx = next(d for d in docs if d["filename"] == "2026_교육예산_집행현황.xlsx")
    grid = client.get(f"/api/documents/{xlsx['id']}/preview").text
    assert 'class="grid"' in grid and 'id="x0-r-4"' in grid and '<a href="#x1">' in grid  # 시트 탭


def test_preview_escapes_uploaded_markup():
    """올린 파일의 글은 HTML 로 해석하지 않는다(CSV 칸에 스크립트를 넣어도 글자로 보임)."""
    data = 'a,b\n"<script>alert(1)</script>","<img src=x onerror=alert(2)>"\n'.encode()
    html = preview.render("csv", "x.csv", data, lambda: [])
    assert "<script>" not in html and "&lt;script&gt;" in html and "<img src=x" not in html
    assert preview.image_uri(b"<svg/>", "svg") is None and preview.image_uri(b"\x89PNG", "png").startswith("data:image/png")


def test_task_routing(client, monkeypatch):
    """기능별 AI: 화면 선택 > 설정 파일 > 지금 쓰는 AI."""
    r = client.put("/api/settings/ai/task", json={"task": "qa", "key": "gemma3-1b"})
    assert r.status_code == 200, r.text
    assert llm.task_key("qa") == "gemma3-1b" and llm.task_source("qa") == "screen" and llm.task_key("draft") == llm.active_key()
    assert client.get("/api/ai/options").json()["tasks"]["qa"] == "gemma3-1b"
    client.put("/api/settings/ai/task", json={"task": "qa", "key": None})
    assert llm.task_key("qa") == llm.active_key()
    assert client.put("/api/settings/ai/task", json={"task": "nope", "key": "none"}).status_code == 400


def _ensure_draft(client, pid):
    if not client.get(f"/api/projects/{pid}/handover/head").json()["exists"]:
        r = client.post(f"/api/projects/{pid}/handover/generate", json={"profile": "none"})
        assert wait_job(client, r.json()["job"]["id"])["status"] == "done"


def _lab(client, pid, **body):
    r = client.post(f"/api/projects/{pid}/lab/run", json=body)
    assert r.status_code == 200, r.text
    job = wait_job(client, r.json()["job"]["id"])
    assert job["status"] == "done", job
    return job["result"]


def test_lab_runs_without_saving(client, project, monkeypatch):
    """시험실: 규칙 + 가짜 AI 를 나란히 — 시간·토큰·보낸 글을 모으고, 인수인계서·질문 기록은 그대로."""
    _ensure_draft(client, project)
    before = client.get(f"/api/projects/{project}/handover/head").json()
    qa_before = len(client.get(f"/api/projects/{project}/qa").json())
    real = llm.generate

    def fake_generate(prompt=None, *, system="", schema=None, profile=None, task="", project_id=None, **kw):
        if profile != "claude":
            return real(prompt, system=system, schema=schema, profile=profile, task=task, project_id=project_id, **kw)
        res = llm.LLMResult(text="대관은 10월 31일까지 확정합니다 [E1]", data={"answer": "대관은 10월 31일까지 확정합니다 [E1]",
                            "evidence": ["E1"], "found": True}, profile="claude", model="fake", kind="api", external=True,
                            elapsed_ms=1200, input_tokens=900, output_tokens=30, sent=[system, prompt])
        llm._captured(res, task)
        return res

    monkeypatch.setattr(llm, "generate", fake_generate)
    out = _lab(client, project, feature="qa", profiles=["none", "claude"], question="대강당 대관은 언제까지 확정해야 하나요?")
    rules, ai = out["runs"]
    assert rules["device"] == "규칙" and rules["output"]["mode"] == "rules" and rules["ai"]["calls"] == 0
    assert ai["device"] == "외부 API" and ai["output"]["mode"] == "llm" and ai["ai"]["calls"] == 1
    assert ai["ai"]["tokens_per_s"] == 25.0 and ai["calls"][0]["sent"]
    assert len(client.get(f"/api/projects/{project}/qa").json()) == qa_before  # 질문 기록에 남기지 않음

    out = _lab(client, project, feature="draft", profiles=["none"], section="issues")
    assert out["runs"][0]["output"]["items"] and out["runs"][0]["score"] is None  # 데모가 아니면 채점하지 않음
    out = _lab(client, project, feature="manual", profiles=["none"], level="new")
    assert out["runs"][0]["output"]["first_week"]
    assert client.get(f"/api/projects/{project}/handover/head").json()["version_no"] == before["version_no"]
    info = client.get(f"/api/projects/{project}/lab").json()
    assert info["runs"] and set(info["features"]) == {"draft", "review", "qa", "manual"}
    assert client.post(f"/api/projects/{project}/lab/run", json={"feature": "qa", "profiles": ["none"]}).status_code == 400


def test_review_rules_and_ai(client, project, monkeypatch):
    """초안 AI 검토: 규칙은 출처에 없는 값을 찾고, AI 판정·고칠 문장을 붙인다(고칠 문장의 근거 없는 값은 표시). 저장하지 않는다."""
    _ensure_draft(client, project)
    version = client.get(f"/api/projects/{project}/handover/head").json()["version_no"]

    def fake_generate(prompt=None, *, system="", schema=None, profile=None, task="", **kw):
        assert task == "초안 검토" and "[항목 I1]" in prompt and schema is not None
        data = {"items": [{"id": "I1", "verdict": "partial", "reason": "기한이 다름", "fix": "예산 99999999원 확보"},
                          {"id": "I2", "verdict": "ok", "reason": "근거와 같음", "fix": ""}]}
        return llm.LLMResult(text="{}", data=data, profile="claude", model="fake", kind="api", external=True)

    monkeypatch.setattr(llm, "generate", fake_generate)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # 쓸 수 있는 AI 로 판정되게(호출은 가짜)
    r = client.post(f"/api/projects/{project}/handover/review", json={"section": "issues", "profile": "claude"})
    job = wait_job(client, r.json()["job"]["id"])
    assert job["status"] == "done", job
    rv = job["result"]["review"]
    first = rv["items"][0]
    assert rv["mode"] == "llm" and first["ai"]["verdict"] == "partial" and "99999999" in first["ai"]["fix_unverified"]
    assert all(it["section"] == "issues" for it in rv["items"]) and sum(rv["counts"].values()) == len(rv["items"])
    r = client.post(f"/api/projects/{project}/handover/review", json={"section": "", "profile": "none"})
    rules = wait_job(client, r.json()["job"]["id"])["result"]["review"]
    assert rules["mode"] == "rules" and all(it["ai"] is None for it in rules["items"])
    assert client.get(f"/api/projects/{project}/handover/head").json()["version_no"] == version


def test_review_parses_small_model_lines():
    from app.handover.review import _parse_lines

    rows = _parse_lines("I1 | 맞음 | 날짜가 같음 |\n잡음\n[I2] | 일부 | 기한 다름 | 10월 31일까지 확정\nI3: 없음")
    assert [(r["id"], r["verdict"]) for r in rows] == [("I1", "ok"), ("I2", "partial"), ("I3", "unsupported")]
    assert rows[1]["fix"] == "10월 31일까지 확정"


def test_lan_addresses_are_private_ipv4():
    from app.__main__ import lan_addresses

    for ip in lan_addresses():
        assert re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip) and not ip.startswith("127.")
