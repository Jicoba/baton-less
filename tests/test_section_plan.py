"""섹션 구성: 표준 서식 + 자료에 맞춘 추천 + 직접 더한 섹션. AI·인터넷 없이 계산한다."""
import pytest

from app.db import SessionLocal
from app.handover import plan as section_plan
from app.handover.draft import mask_sensitive
from app.models import Project
from app.settings import get_settings
from tests.conftest import wait_job


def _reset_plan(pid: int) -> None:
    with SessionLocal() as db:
        db.get(Project, pid).section_plan = {}
        db.commit()


@pytest.fixture(autouse=True)
def clean_plan(project):
    """project 는 세션 전체가 함께 쓰니 시험마다 구성을 비운다."""
    _reset_plan(project)
    yield
    _reset_plan(project)


def _generate(client, pid, **body):
    r = client.post(f"/api/projects/{pid}/handover/generate", json={"profile": "none", **body})
    assert r.status_code == 200, r.text
    job = wait_job(client, r.json()["job"]["id"])
    assert job["status"] == "done", job
    return client.get(f"/api/projects/{pid}/handover").json()


def _keys(h):
    return [s["key"] for s in h["content"]["sections"]]


def test_empty_project_gets_standard_form_only(client):
    pid = client.post("/api/projects", json={"name": "빈 프로젝트"}).json()["id"]
    plan = client.get(f"/api/projects/{pid}/handover/plan").json()
    on = [s for s in plan["sections"] if s["on"]]
    assert [s["key"] for s in on] == [s.key for s in get_settings().handover.sections]
    assert not any(s["recommended"] for s in plan["sections"])


def test_recommendation_comes_from_documents_and_changes_the_draft(client, project):
    plan = client.get(f"/api/projects/{project}/handover/plan").json()
    rec = [s for s in plan["sections"] if s["recommended"]]
    assert rec and all(s["docs"] > 0 and s["samples"] and not s["core"] for s in rec)
    assert len(rec) <= 4
    h = _generate(client, project)
    keys = _keys(h)
    standard = [s.key for s in get_settings().handover.sections]
    # 표준 서식은 모두 그 순서로 들어가고, 근거가 있는 추천 섹션이 사이에 낀다
    assert [k for k in keys if k in standard] == standard
    extra = [k for k in keys if k not in standard]
    assert extra and set(extra) <= {s["key"] for s in rec}
    assert not any("missing" in it["flags"] for s in h["content"]["sections"] if s["key"] in extra for it in s["items"])
    assert h["section_info"]["schedule"]["group"] == "챙길 일"


def test_choosing_sections_is_kept_and_custom_section_uses_my_words(client, project):
    r = client.put(f"/api/projects/{project}/handover/plan",
                   json={"on": ["committee", "없는섹션"], "off": ["others"],
                         "custom": [{"title": "대관 관리", "keywords": ["대관"]}, {"title": "대관 관리", "keywords": ["중복"]}]})
    assert r.status_code == 200, r.text
    assert r.json()["chosen"]
    h = _generate(client, project)
    keys = _keys(h)
    assert "others" not in keys and "없는섹션" not in keys
    # 근거가 적어 추천하지 않은 섹션도 사람이 켜면 들어가고, 고르지 않은 추천은 저절로 켜지지 않는다
    assert keys.index("committee") == keys.index("roles") + 1
    assert not set(keys) & {"training", "reporting", "contracts"}
    custom = next(s for s in h["content"]["sections"] if s["title"] == "대관 관리")
    assert custom["items"] and any("대관" in it["text"] for it in custom["items"])
    assert sum(s["title"] == "대관 관리" for s in h["content"]["sections"]) == 1
    # 섹션 하나만 다시 만들어도 순서가 유지된다
    again = _generate(client, project, sections=["committee"])
    assert _keys(again) == keys


def test_all_off_is_refused(client, project):
    off = [s.key for s in get_settings().handover.sections]
    r = client.put(f"/api/projects/{project}/handover/plan", json={"on": [], "off": off, "custom": []})
    assert r.status_code == 400
    assert not client.get(f"/api/projects/{project}/handover/plan").json()["chosen"]


def test_human_edits_survive_when_recommendation_drops_a_section(client, project, monkeypatch):
    h = _generate(client, project)
    extra = next(k for k in _keys(h) if k not in {s.key for s in get_settings().handover.sections})
    sec = next(s for s in h["content"]["sections"] if s["key"] == extra)
    edited = dict(sec, items=[dict(sec["items"][0], text="직접 고친 문장", review="edited"), *sec["items"][1:]])
    r = client.put(f"/api/projects/{project}/handover", json={"sections": [edited], "author": "김도윤", "base_version": h["version_no"]})
    assert r.status_code == 200, r.text
    # 자료가 바뀌어 추천에서 빠져도 사람이 고친 내용은 남고, 고치지 않은 추천 섹션은 빠진다
    untouched = [k for k in _keys(h) if k not in {s.key for s in get_settings().handover.sections} and k != extra]
    monkeypatch.setattr(section_plan, "recommended", lambda db, project: [])
    after = _generate(client, project)
    assert extra in _keys(after) and not set(untouched) & set(_keys(after))
    kept = next(s for s in after["content"]["sections"] if s["key"] == extra)
    assert any(it["text"] == "직접 고친 문장" for it in kept["items"])
    # 사람이 고른 구성에서 뺐으면 고친 내용이 있어도 뺀다(버전 기록에는 남는다)
    client.put(f"/api/projects/{project}/handover/plan", json={"on": [], "off": [], "custom": []})
    assert extra not in _keys(_generate(client, project))


def test_plan_travels_with_the_package(client, project):
    client.put(f"/api/projects/{project}/handover/plan", json={"on": ["committee"], "off": ["others"], "custom": [{"title": "대관 관리", "keywords": ["대관"]}]})
    r = client.get(f"/api/projects/{project}/package")
    assert r.status_code == 200
    up = client.post("/api/projects/import-package", files={"file": ("인계.baton.zip", r.content, "application/zip")})
    assert up.status_code == 200, up.text
    out = up.json()
    if out["job"]:
        wait_job(client, out["job"]["id"])
    plan = client.get(f"/api/projects/{out['project']['id']}/handover/plan").json()
    on = {s["key"] for s in plan["sections"] if s["on"]}
    assert plan["chosen"] and "committee" in on and "others" not in on
    assert any(s["custom"] and s["title"] == "대관 관리" for s in plan["sections"])


def test_passwords_never_reach_the_handover():
    assert "example" not in mask_sensitive("서버 계정 admin / 비밀번호: example")
    assert "example" not in mask_sensitive("password=example")
    assert mask_sensitive("비밀번호는 담당자에게 문의") == "비밀번호는 담당자에게 문의"
    assert mask_sensitive("비밀번호 변경 주기 90일") == "비밀번호 변경 주기 90일"
    assert mask_sensitive("암호화 방식 AES256") == "암호화 방식 AES256"
    for text in ["관리자 비밀번호는 Example!234 입니다", "비밀번호 Example!234", "초기 비밀번호(Example!234)", "계정 admin 암호 Example1", "PW: admin / Example!234"]:
        assert "Example" not in mask_sensitive(text), text


def test_signals_do_not_match_inside_other_words():
    """'감사합니다'·'회계정산'으로 감사·계정 섹션을 추천하지 않는다."""
    words = {s.key: s.signals for s in get_settings().handover.optional_sections}
    assert not any(w in "자료 보내 주셔서 감사합니다. 회계정산 완료" for w in [*words["audit"], *words["systems"]])


def test_regenerating_a_removed_section_does_not_rebuild_everything(client, project):
    r = client.post(f"/api/projects/{project}/handover/generate", json={"profile": "none", "sections": ["custom-없는섹션"]})
    assert r.status_code == 400
