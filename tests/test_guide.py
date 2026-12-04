"""사용 안내(/guide · 따라 하기): 안내가 부르는 단추 이름과 비추는 요소가 실제 화면에 있고, 앱이 같은 화면 틀로 연다."""
import re
import shutil
import subprocess

from app.settings import ROOT_DIR

WEB = ROOT_DIR / "web"
TOURS = (WEB / "js" / "tours.js").read_text(encoding="utf-8")


def _screens(*skip: str) -> str:
    """화면 코드 전체(안내 자신은 빼고) + 앱 틀."""
    files = [p for p in (WEB / "js").rglob("*.js") if p.name not in skip]
    return "\n".join(p.read_text(encoding="utf-8") for p in files) + (WEB / "index.html").read_text(encoding="utf-8")


def test_tour_content_shape():
    """과정 · 장 · 단계 모양과 화면 주소(app.js 의 ROUTES)를 node 로 확인한다."""
    node = shutil.which("node")
    if not node:
        return
    r = subprocess.run([node, str(ROOT_DIR / "tests" / "tour_check.mjs")], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "tour ok" in r.stdout


def test_buttons_named_in_tours_exist_on_screen():
    """카드 글의 [이름] 은 화면의 단추 · 메뉴 이름이다. 이름을 바꾸면 안내도 고친다([인물1] 처럼 숫자로 끝나는 것은 가명 예시)."""
    strings = re.findall(r'"((?:[^"\\\n]|\\.)*)"', TOURS)  # 카드 글은 문자열 안에만 있다(목록 [ ] 과 구별)
    names = {n for s in strings for n in re.findall(r"\[([^\]]+)\]", s)}
    names = {n for n in names if not re.search(r"\d$", n) and not n.startswith("data-")}  # 선택자 [data-x='y'] 는 아래 시험에서
    assert len(names) > 25, names
    screens = _screens("tours.js", "tour.js", "guide.js")
    assert not sorted(n for n in names if n not in screens)


def test_tour_targets_exist_on_screen():
    """비추는 요소(#id · .class · [data-x='y'])가 화면 코드에 있다 — 화면을 고쳐 이름이 바뀌면 여기서 알려 준다."""
    screens = _screens("tours.js", "tour.js")
    sels = re.findall(r"(?:\bt|prep|leave): (\[[^\]]*\]|\"[^\"]*\")", TOURS)
    text = " ".join(sels)
    ids = set(re.findall(r"#([a-z][\w-]*)", text))
    classes = set(re.findall(r"\.([a-z][\w-]*)", text))
    attrs = set(re.findall(r"\[(data-[\w-]+)='([^'{]+)'\]", text))
    assert ids and classes and attrs
    assert not sorted(i for i in ids if f'id="{i}"' not in screens), "없는 id"
    assert not sorted(c for c in classes if not re.search(rf"[\"' ]{re.escape(c)}[\"' $]", screens)), "없는 class"
    missing = [f"{k}={v}" for k, v in attrs if k not in screens or not (f'"{v}"' in screens or f"'{v}'" in screens or f"= \"{v}\"" in screens)]
    assert not missing, missing


def test_guide_is_an_app_screen(client):
    """/guide 는 앱 화면(새로 고침 · 직접 입력도 된다). 폐쇄망에서도 바깥 주소를 부르지 않는다."""
    r = client.get("/guide")
    assert r.status_code == 200 and 'id="side-nav"' in r.text
    page = (WEB / "js" / "pages" / "guide.js").read_text(encoding="utf-8")
    assert "http://" not in page and "https://" not in page
    assert "한/글 문서 파일(.hwp) 공개 문서를 참고" in page  # 도움말에 두는 참고 문구
    app = (WEB / "js" / "app.js").read_text(encoding="utf-8")
    assert 'sideLink("/guide"' in app and 'href="/guide" target' not in app  # 새 창이 아니라 앱 안에서
