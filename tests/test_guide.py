"""사용 안내(tour.js · tours.js): 안내가 부르는 단추 이름과 비추는 요소가 실제 화면에 있고, [사용 안내]는 새 창 없이 지금 화면 위에서 열린다."""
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
    """과정 · 장 · 단계 종류 · 화면 주소(app.js 의 ROUTES) · 모든 화면의 [이 화면 익히기]를 node 로 확인한다."""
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
    screens = _screens("tours.js", "tour.js")
    assert not sorted(n for n in names if n not in screens)


def test_tour_targets_exist_on_screen():
    """비추는 요소(#id · .class · [data-x='y'])가 화면 코드에 있다 — 화면을 고쳐 이름이 바뀌면 여기서 알려 준다."""
    screens = _screens("tours.js", "tour.js")
    sels = re.findall(r"(?:\bt|prep|leave): (\[[^\]]*\]|\"[^\"]*\")", TOURS) + re.findall(r'const HEAD = ("[^"]*")', TOURS)
    text = " ".join(sels)
    ids = set(re.findall(r"#([a-z][\w-]*)", text))
    classes = set(re.findall(r"\.([a-z][\w-]*)", text))
    attrs = set(re.findall(r"\[(data-[\w-]+)='([^'{]+)'\]", text))
    assert ids and classes and attrs
    assert not sorted(i for i in ids if f'id="{i}"' not in screens), "없는 id"
    assert not sorted(c for c in classes if not re.search(rf"[\"' ]{re.escape(c)}[\"' $]", screens)), "없는 class"
    missing = [f"{k}={v}" for k, v in attrs if k not in screens or not (f'"{v}"' in screens or f"'{v}'" in screens or f"= \"{v}\"" in screens)]
    assert not missing, missing


def test_guide_opens_on_the_screen(client):
    """[사용 안내]는 새 창도 따로 떨어진 화면도 아니고, 지금 화면 위에 고르는 카드를 띄운다(data-open-guide).
    폐쇄망에서도 바깥 주소를 부르지 않고, 도움말에는 한/글 공개 문서 참고 문구를 둔다."""
    web_js = WEB / "js"
    app = (web_js / "app.js").read_text(encoding="utf-8")
    explain = (web_js / "explain.js").read_text(encoding="utf-8")
    tour = (web_js / "tour.js").read_text(encoding="utf-8")
    assert "data-open-guide" in app and "data-open-guide" in explain and "[data-open-guide]" in tour
    for f in web_js.rglob("*.js"):
        text = f.read_text(encoding="utf-8")
        assert 'href="/guide"' not in text and '"/guide"' not in text, f.name  # 예전 사용 안내 주소로 보내지 않는다
    assert client.get("/guide").status_code == 404
    assert "http://" not in tour and "https://" not in tour
    assert "한/글 문서 파일(.hwp) 공개 문서를 참고" in tour  # 도움말에 두는 참고 문구
