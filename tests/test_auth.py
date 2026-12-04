"""누가 들어올 수 있는지: 관리자 화면은 늘 코드 · 일반 사용자는 코드를 정하면 코드 · AI 설정은 관리자 또는 이 PC 브라우저."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import auth, envfile
from app.main import app
from app.settings import get_settings


@pytest.fixture
def anon(client):
    """관리자로 들어오지 않은 다른 PC 의 브라우저(client 픽스처가 앱을 켜 둔다)."""
    auth._fails.clear()
    return TestClient(app)


@pytest.fixture
def here(client):
    """이 PC 에서 127.0.0.1 로 직접 연 브라우저."""
    auth._fails.clear()
    return TestClient(app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8000")


@pytest.fixture
def access_code(monkeypatch):
    monkeypatch.setattr(get_settings().app, "access_code", "함께쓸코드")
    yield "함께쓸코드"


def test_admin_screen_needs_code_even_on_this_pc(anon, here):
    for c in (anon, here):
        r = c.get("/api/admin/system")
        assert r.status_code == 403 and r.json()["code"] == "admin_required"
        assert c.get("/api/session").json()["admin"] is False


def test_admin_login_and_logout(anon):
    assert anon.post("/api/session/admin", json={"code": "틀림"}).status_code == 401
    assert anon.post("/api/session/admin", json={"code": "admin"}).status_code == 200
    assert anon.get("/api/admin/system").status_code == 200 and anon.get("/api/session").json()["admin"] is True
    assert anon.delete("/api/session/admin").status_code == 200
    assert anon.get("/api/admin/system").status_code == 403


def test_builtin_code_when_env_is_empty(anon, monkeypatch):
    """APP_ADMIN_CODE 가 비어도 열리지 않고 내장 코드만 받는다(admin 같은 값은 안 된다)."""
    monkeypatch.setattr(get_settings().app, "admin_code", "")
    monkeypatch.setattr(auth, "ADMIN_DIGEST", auth._digest("합성-운영자코드"))
    assert anon.get("/api/admin/system").status_code == 403
    for wrong in ("", "admin"):
        assert anon.post("/api/session/admin", json={"code": wrong}).status_code == 401
    assert anon.get("/api/admin/system").status_code == 403
    assert anon.post("/api/session/admin", json={"code": "합성-운영자코드"}).status_code == 200
    assert anon.get("/api/admin/system").status_code == 200


def test_admin_screen_opens_only_by_address(anon):
    """일반 사용자 화면에는 들어가는 길이 없고, 주소 /admin 으로만 들어간다."""
    r = anon.get("/admin", follow_redirects=False)
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    web = Path(__file__).parents[1] / "web" / "js"
    shell = (web / "app.js").read_text(encoding="utf-8")
    assert 'sideLink("/admin"' not in shell and 'href="/admin' not in shell
    assert "관리자" not in (web / "pages" / "settings.js").read_text(encoding="utf-8")
    for guide in ("tours.js", "pages/guide.js"):  # 사용 안내 · 따라 하기에도 관리자 화면을 알리지 않는다
        assert "관리자" not in (web / guide).read_text(encoding="utf-8"), guide


def test_status_bar_works_without_admin(anon):
    s = anon.get("/api/status").json()
    assert set(s) == {"embedding", "llm", "offline", "job", "prepare"}  # 시스템 정보(DB·경로 등)는 주지 않는다


def test_guessing_codes_gets_locked(anon):
    for _ in range(auth.MAX_FAILS):
        assert anon.post("/api/session/admin", json={"code": "틀림"}).status_code == 401
    r = anon.post("/api/session/admin", json={"code": "admin"})  # 맞는 코드도 잠시 받지 않는다
    assert r.status_code == 429 and "초 뒤" in r.json()["detail"]
    auth._fails.clear()
    assert anon.post("/api/session/admin", json={"code": "admin"}).status_code == 200


def test_access_code_blocks_everything_until_entered(anon, here, access_code):
    for c in (anon, here):  # 코드를 정하면 이 PC 브라우저도 넣는다(터널이 127.0.0.1 로 들어와도 뚫리지 않게)
        assert c.get("/api/projects").status_code == 401
        assert c.get("/api/health").status_code == 200  # 켜져 있는지 확인은 통과
        s = c.get("/api/session").json()
        assert s["required"] and not s["ok"]
    assert anon.post("/api/session", json={"code": "다른코드"}).status_code == 401
    assert anon.post("/api/session", json={"code": access_code}).status_code == 200
    assert anon.get("/api/projects").status_code == 200
    assert anon.get("/api/admin/system").status_code == 403  # 일반 코드로 관리자 화면까지 열리지 않는다


def test_same_pc_owner_changes_ai_settings_without_code(anon, here):
    """자기 PC 에서 API 키를 넣을 때 코드를 묻지 않는다. 다른 PC 는 관리자여야 한다."""
    assert here.get("/api/settings/ai").json()["can_edit"] is True
    assert anon.get("/api/settings/ai").json()["can_edit"] is False
    assert anon.post("/api/llm/active", json={"key": "none"}).status_code == 403
    anon.post("/api/session/admin", json={"code": "admin"})
    assert anon.get("/api/settings/ai").json()["can_edit"] is True


def test_tunnel_is_not_this_pc(client, monkeypatch):
    """터널·프록시는 127.0.0.1 에서 들어오지만 주소(Host)가 다르거나 전달 헤더가 있다 — 이 PC 로 보지 않는다.
    코드 없이 이 PC 에만 연 앱은 도메인 이름으로 받지 않고(auth.rebound), 코드를 정하면 들어오되 AI 설정은 못 바꾼다."""
    monkeypatch.setattr(get_settings().app, "host", "127.0.0.1")
    tunnel = TestClient(app, client=("127.0.0.1", 50000), base_url="https://baton.example.com")
    assert tunnel.get("/api/settings/ai").status_code == 403
    monkeypatch.setattr(get_settings().app, "access_code", "함께쓸코드")
    tunnel.post("/api/session", json={"code": "함께쓸코드"})
    assert tunnel.get("/api/settings/ai").json()["can_edit"] is False
    monkeypatch.setattr(get_settings().app, "access_code", "")
    proxied = TestClient(app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8000", headers={"x-forwarded-for": "203.0.113.9"})
    assert proxied.get("/api/settings/ai").json()["can_edit"] is False


def test_owner_keeps_own_projects_when_code_is_set(client, here, anon, access_code):
    """코드를 정해도 이 PC 주인은 코드 없이 쓰던 프로젝트가 그대로 보이고, 다른 PC 는 자기 작업공간만 본다."""
    here.post("/api/session", json={"code": access_code})
    made = here.post("/api/projects", json={"name": "주인 프로젝트"}).json()["id"]
    try:
        assert made in {p["id"] for p in here.get("/api/projects").json()}
        anon.post("/api/session", json={"code": access_code})
        assert made not in {p["id"] for p in anon.get("/api/projects").json()}
    finally:
        here.delete(f"/api/projects/{made}")


def test_change_codes_from_admin_screen(client, monkeypatch, tmp_path):
    """바꾸면 .env 에 쓰고 바로 적용 — 바꾼 사람은 그대로, 다른 사람은 다시 넣는다."""
    monkeypatch.setattr(envfile, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("APP_ADMIN_CODE", "admin")  # set_value 가 환경변수도 바꾼다 — 시험이 끝나면 되돌린다
    monkeypatch.setenv("APP_ACCESS_CODE", "")
    monkeypatch.setattr(get_settings().app, "admin_code", "admin")
    monkeypatch.setattr(get_settings().app, "access_code", "")
    auth._fails.clear()
    me = TestClient(app)
    me.post("/api/session/admin", json={"code": "admin"})
    assert me.get("/api/admin/access").json() == {"access_code": ""}
    assert me.put("/api/admin/access", json={"admin_code": "abc"}).status_code == 400
    assert me.put("/api/admin/access", json={"admin_code": "새코드1234", "access_code": "모두의코드"}).status_code == 200
    assert me.get("/api/admin/access").json() == {"access_code": "모두의코드"}
    other = TestClient(app)
    assert other.get("/api/projects").status_code == 401
    assert "APP_ACCESS_CODE=모두의코드" in envfile.ENV_PATH.read_text(encoding="utf-8")
    me.put("/api/admin/access", json={"access_code": ""})
    assert other.get("/api/projects").status_code == 200


def test_cookie_cannot_be_computed_from_a_guess(anon):
    """그냥 해시면 틀림 횟수 제한을 거치지 않고 쿠키로 코드를 맞혀 볼 수 있다."""
    import hashlib

    anon.cookies.set(auth.ADMIN_COOKIE, hashlib.sha256(b"admin:admin").hexdigest())
    assert anon.get("/api/admin/system").status_code == 403


def test_one_person_behind_a_proxy_does_not_lock_out_everyone(client):
    """프록시 뒤에서는 주소가 모두 같다 — 한 사람의 오타로 다른 사람까지 막히지 않는다. 그래도 주소별 상한은 있다."""
    auth._fails.clear()
    typo = TestClient(app, headers={"x-forwarded-for": "198.51.100.1"})
    visitor = TestClient(app, headers={"x-forwarded-for": "198.51.100.2"})
    for _ in range(auth.MAX_FAILS):
        assert typo.post("/api/session/admin", json={"code": "틀림"}).status_code == 401
    assert typo.post("/api/session/admin", json={"code": "admin"}).status_code == 429
    assert visitor.post("/api/session/admin", json={"code": "admin"}).status_code == 200
    auth._fails.clear()
    for i in range(auth.MAX_FAILS_ADDR):  # 전달 헤더를 바꿔 가며 시험해도
        TestClient(app, headers={"x-forwarded-for": f"203.0.113.{i}"}).post("/api/session/admin", json={"code": "틀림"})
    assert TestClient(app, headers={"x-forwarded-for": "203.0.113.200"}).post("/api/session/admin", json={"code": "admin"}).status_code == 429
    auth._fails.clear()


def test_changing_codes_does_not_change_who_sees_what(client, monkeypatch, tmp_path):
    """켜 둔 동안 코드를 비워도 작업공간 나누기가 풀려 다른 사람 자료가 보이지 않는다."""
    from app import workspace

    monkeypatch.setattr(envfile, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("APP_ACCESS_CODE", "")
    app_cfg = get_settings().app
    monkeypatch.setattr(app_cfg, "access_code", "공개서버코드")
    monkeypatch.setattr(app_cfg, "isolate_projects", "auto")
    auth._fails.clear()
    me = TestClient(app)
    me.post("/api/session", json={"code": "공개서버코드"})
    me.post("/api/session/admin", json={"code": "admin"})
    assert workspace.enabled()
    assert me.put("/api/admin/access", json={"access_code": ""}).status_code == 200
    assert workspace.enabled()  # 코드는 없어졌어도 나누기는 그대로


def test_other_site_cannot_send_changes(here):
    """코드 없이 쓰는 이 PC 의 앱에 다른 사이트의 페이지가 바꾸는 요청을 보내면 막는다(CSRF). 같은 주소의 화면·프로그램은 그대로."""
    evil = here.post("/api/projects", json={"name": "남의 사이트"}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    assert here.post("/api/projects", json={"name": "x"}, headers={"Origin": "null"}).status_code == 403
    assert here.get("/api/projects", headers={"Origin": "https://evil.example"}).status_code == 200  # 읽기는 브라우저가 응답을 막는다
    ok = here.post("/api/projects", json={"name": "같은 화면"}, headers={"Origin": "http://127.0.0.1:8000"})
    assert ok.status_code == 200
    here.delete(f"/api/projects/{ok.json()['id']}", headers={"Origin": "http://127.0.0.1:8000"})


def test_dns_rebinding_name_is_refused(client, monkeypatch):
    """이 PC 에만 열고 코드 없이 쓸 때, 127.0.0.1 로 바꿔 놓은 남의 도메인으로 들어온 요청은 읽기도 막는다."""
    monkeypatch.setattr(get_settings().app, "host", "127.0.0.1")
    monkeypatch.setattr(get_settings().app, "access_code", "")
    rebound = TestClient(app, client=("127.0.0.1", 50000), base_url="http://rebind.evil.example:8000")
    assert rebound.get("/api/projects").status_code == 403
    for base in ("http://127.0.0.1:8000", "http://localhost:8000", "http://testserver"):
        assert TestClient(app, client=("127.0.0.1", 50000), base_url=base).get("/api/projects").status_code == 200
    monkeypatch.setattr(get_settings().app, "host", "0.0.0.0")  # 같은 망·서버에 연 경우는 접근 코드가 지킨다
    assert rebound.get("/api/projects").status_code == 200


def test_security_headers(anon):
    r = anon.get("/api/health")
    assert r.headers["x-frame-options"] == "SAMEORIGIN" and r.headers["x-content-type-options"] == "nosniff"
