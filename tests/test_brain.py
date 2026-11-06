"""[S13] Brain(지식 그래프): 폐쇄망·읽기 전용 규칙을 지키고, 기존 API 응답만으로 그래프가 만들어지며, 실제 데이터에 없는 관계를 만들지 않는다."""
import json
import re
import shutil
import subprocess
from email.message import EmailMessage

import pytest

from app.settings import ROOT_DIR

from .conftest import wait_job

PAGES = ROOT_DIR / "web" / "js" / "pages"
BRAIN_FILES = sorted(PAGES.glob("brain*.js"))
NODE = shutil.which("node")


def _node_major() -> int:
    out = subprocess.run([NODE, "--version"], capture_output=True, text=True, check=True).stdout
    return int(re.match(r"v(\d+)", out).group(1))


needs_node = pytest.mark.skipif(NODE is None or _node_major() < 22, reason="화면 모듈을 돌리려면 Node 22 이상이 필요합니다(없으면 건너뜀)")


def test_brain_is_routed():
    app_js = (ROOT_DIR / "web/js/app.js").read_text(encoding="utf-8")
    assert '"./pages/brain.js"' in app_js
    assert "brainPage" in app_js and r"\/brain$/" in app_js
    assert '["/brain", "Brain", "brain"]' in app_js  # 프로젝트 메뉴(GROUPS)
    assert 'sideLink("/brain", "Brain", "brain"' in app_js  # 사이드바 맨 위(전체 프로젝트)


def test_brain_is_offline_and_read_only():
    assert len(BRAIN_FILES) == 5
    for f in BRAIN_FILES:
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"https?://|//cdn|@import|<script|new WebSocket", text), f.name  # 외부 요청 없음
        assert not re.search(r"\bfetch\(|XMLHttpRequest", text), f.name  # API 호출은 api.js 만
        assert not re.search(r"api\.(post|put|patch|del|send|upload)\b", text), f.name  # 서버 자료를 바꾸지 않는다
        assert "console." not in text, f.name  # 문서 내용을 콘솔에 남기지 않는다
    css = (ROOT_DIR / "web/css/style.css").read_text(encoding="utf-8")
    assert "url(http" not in css and "@import" not in css


def test_inspector_shows_masked_body_only():
    text = (PAGES / "brain_inspector.js").read_text(encoding="utf-8")
    assert "deid=true" in text  # 본문은 가린 글
    assert "s.deid_text" in text and "s.text)" not in text.replace("(s.deid_text || s.text || \"\")", "")
    assert "phones" not in text and "emails" not in text  # 관계자 연락처를 그리지 않는다


def _eml(attachment: str) -> bytes:
    m = EmailMessage()
    m["Subject"] = "자료 보냅니다"
    m["From"] = "a@example.kr"
    m["To"] = "b@example.kr"
    m["Date"] = "Mon, 12 Oct 2026 09:10:00 +0900"
    m.set_content("첨부 자료를 확인해 주세요.")
    m.add_attachment("내용".encode(), maintype="text", subtype="plain", filename=attachment)
    return m.as_bytes()


PLAN = """2026년 교육 추진계획
□ 사업 개요
공무원 디지털 교육을 운영한다. 담당: 가온시 디지털혁신과 홍길동 주무관(031-8000-1234)
□ 추진 일정
3. 15. 교육생 모집 공고
6. 30. 상반기 결과보고 제출
□ 현안
위탁운영사 계약 회신 대기 중, 11월 말까지 조치 필요
"""


@pytest.fixture(scope="module")
def graph(client, tmp_path_factory):
    """작은 자료 묶음을 실제 API 로 올려 처리·초안까지 만들고, 화면과 같은 API 응답으로 그래프를 계산한다."""
    pid = client.post("/api/projects", json={"name": "그래프 시험"}).json()["id"]
    same = "같은 내용의 사본입니다. 교육 운영 자료.".encode()
    files = {
        "업무폴더/01_계획/교육계획.txt": PLAN.encode(),
        "업무폴더/01_계획/교육계획_초안.txt": (PLAN + "\n초안입니다.").encode(),  # 이름만 비슷한 문서
        "업무폴더/02_메일/자료 송부.eml": _eml("교육계획.txt"),                    # 첨부 이름이 자료와 일치
        "업무폴더/03_사본/참고.txt": same,
        "업무폴더/04_사본/참고.txt": same,                                        # 이름·크기가 같은 파일
        "업무폴더/99_기타/그림.bmpx": b"x",                                        # 제외 파일
    }
    r = client.post(f"/api/projects/{pid}/files",
                    files=[("files", (k.rsplit("/", 1)[-1], v)) for k, v in files.items()] + [("paths", (None, k)) for k in files])
    assert r.status_code == 200, r.text
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"
    r = client.post(f"/api/projects/{pid}/handover/generate", json={"profile": "none"})
    assert r.status_code == 200, r.text
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    project = client.get(f"/api/projects/{pid}").json()
    kinds = client.get(f"/api/projects/{pid}/kinds").json()["labels"]
    documents = client.get(f"/api/projects/{pid}/documents").json()
    handover = client.get(f"/api/projects/{pid}/handover").json()
    data = [{"project": project, "documents": documents, "handover": handover, "kindLabels": kinds}]
    if NODE is None or _node_major() < 22:
        return {"data": data, "documents": documents, "handover": handover, "pid": pid, "g": None}
    path = tmp_path_factory.mktemp("brain") / "input.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    run = subprocess.run([NODE, str(ROOT_DIR / "tests" / "brain_check.mjs"), str(path)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert run.returncode == 0, run.stderr
    return {"data": data, "documents": documents, "handover": handover, "pid": pid, "g": json.loads(run.stdout)}


def test_existing_api_gives_what_the_graph_reads(graph):
    """화면이 읽는 필드가 기존 API 에 있다(필드를 바꾸면 이 시험이 알려 준다)."""
    p = graph["data"][0]["project"]
    assert {"id", "name", "description", "is_demo", "stats", "handover", "job", "created_at"} <= set(p)
    assert {"documents", "done", "skipped", "failed", "chunks", "pii"} <= set(p["stats"])
    d = graph["documents"][0]
    assert {"id", "rel_path", "filename", "ext", "format", "size", "status", "error", "meta", "title", "segment_count", "pii_count", "processed_at", "created_at"} <= set(d)
    h = graph["handover"]
    assert h["exists"] and {"status_label", "version_no", "flag_labels", "content"} <= set(h)
    item = next(it for s in h["content"]["sections"] for it in s["items"] if it.get("citations"))
    assert {"id", "text", "flags", "review", "data", "citations"} <= set(item)
    assert {"document_id", "label", "quote"} <= set(item["citations"][0])


@needs_node
def test_nodes_come_from_real_data(graph):
    g = graph["g"]
    ids = {n["id"]: n for n in g["nodes"]}
    types = {n["type"] for n in g["nodes"]}
    assert {"project", "folder", "document", "topic"} <= types
    docs = [n for n in g["nodes"] if n["type"] == "document"]
    assert {n["id"] for n in docs} == {f"d:{d['id']}" for d in graph["documents"]}
    # 모두 같은 첫 폴더 아래이므로 그 층은 줄인다
    assert not any(n["label"] == "업무폴더" for n in g["nodes"])
    # 목록 장(연락망·문서 목록·폴더)은 주제가 아니다
    assert not any(n["id"].endswith((":contacts", ":documents", ":folders")) for n in g["nodes"] if n["type"] == "topic")
    # 누락 표시 항목은 노드가 아니다
    missing = {it["id"] for s in graph["handover"]["content"]["sections"] for it in s["items"] if "missing" in it.get("flags", [])}
    assert not any(n["id"].rsplit(":", 1)[-1] in missing for n in g["nodes"] if n["type"] == "task")
    # 관계자 노드에 전화·메일이 없다
    for n in g["nodes"]:
        if n["type"] == "person":
            assert not re.search(r"\d{2,3}-\d{3,4}-\d{4}|@", f"{n['label']} {n['full']}"), n
    assert all(e["a"] in ids and e["b"] in ids for e in g["edges"])


@needs_node
def test_relations_have_evidence(graph):
    g = graph["g"]
    by_name = {d["filename"]: d["id"] for d in graph["documents"]}
    by_path = {d["rel_path"]: d["id"] for d in graph["documents"]}
    edges = g["edges"]

    # 언급: 인수인계서 출처에 실제로 있는 문서만
    cited = {c["document_id"] for s in graph["handover"]["content"]["sections"] for it in s["items"] for c in it.get("citations", []) if c.get("document_id")}
    for e in edges:
        if e["rel"] == "mentions" and e["b"].startswith("d:"):
            assert int(e["b"][2:]) in cited, e

    # 참조: 메일 첨부 이름이 자료와 정확히 일치할 때
    refs = [e for e in edges if e["rel"] == "references"]
    assert [(e["a"], e["b"]) for e in refs] == [(f"d:{by_name['자료 송부.eml']}", f"d:{by_name['교육계획.txt']}")]

    # 연관: 이름·크기가 같은 파일
    copies = {f"d:{by_path['업무폴더/03_사본/참고.txt']}", f"d:{by_path['업무폴더/04_사본/참고.txt']}"}
    same = [e for e in edges if e["rel"] == "related_to" and {e["a"], e["b"]} == copies]
    assert len(same) == 1 and "이름·크기" in same[0]["reason"]

    # 이름만 비슷한 문서는 관계선을 긋지 않는다(같은 항목의 근거로 2번 이상 쓰인 경우는 그 이유를 적는다)
    a, b = f"d:{by_name['교육계획.txt']}", f"d:{by_name['교육계획_초안.txt']}"
    for e in edges:
        if {e["a"], e["b"]} == {a, b}:
            assert e["rel"] == "related_to" and "함께 쓰임" in e["reason"] and e["weight"] >= 2, e


@needs_node
def test_layout_is_stable_and_does_not_overlap(graph):
    g = graph["g"]
    for name in ("core", "full"):
        view = g[name]
        assert view["same"], name           # 같은 데이터·같은 필터면 같은 자리
        assert view["overlaps"] == [], name  # 노드·컨테이너가 겹치지 않는다
        assert view["dangling"] == 0, name   # 선의 끝이 안 보이는 일이 없다
        assert view["placed"], name
    assert g["full"]["nodes"] > g["core"]["nodes"]
    assert g["focus"]["same"] and g["focus"]["overlaps"] == [] and g["focus"]["nodes"] >= 2
    assert g["noDocFilter"] == 0
    assert g["firstDoc"] in g["search"]
    links = g["links"]  # 문서의 연결은 유형별로 나뉜다(원문 화면의 연결 패널·Brain 상세가 함께 쓴다)
    assert set(links["topics"]) <= {"topic"} and set(links["tasks"]) <= {"task"} and set(links["persons"]) <= {"person"} and set(links["related"]) <= {"document"}
    assert links["topics"] or links["tasks"] or links["persons"]


@needs_node
def test_big_folder_collapses(graph):
    big = graph["g"]["big"]
    assert big["autoCollapsed"] > 0 and big["docs"] <= 240  # 보이는 문서를 줄인다
    assert big["ms"] < 3000                                  # 큰 자료도 멈추지 않는다
    assert big["width"] < 12000                              # 폴더가 많아도 한 화면에 담을 수 있는 크기
