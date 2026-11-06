"""[S12] 사용 안내(사용안내.html): 안내서의 버튼 이름이 실제 화면에 있고, 앱이 같은 파일을 보여 준다."""
import re

from app.settings import ROOT_DIR

GUIDE = ROOT_DIR / "사용안내.html"
WINDOWS_BUTTONS = {"압축 풀기", "추가 정보", "실행"}  # 앱이 아니라 윈도 화면의 버튼


def test_guide_buttons_exist_on_screen():
    names = set(re.findall(r'<b class="btn">\[([^\]]+)\]</b>', GUIDE.read_text(encoding="utf-8"))) - WINDOWS_BUTTONS
    assert len(names) > 20
    screens = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT_DIR / "web/js").rglob("*.js"))
    assert not sorted(n for n in names if n not in screens)


def test_guide_is_served(client):
    r = client.get("/guide")
    assert r.status_code == 200 and "이어받는 분(후임자)" in r.text
    assert 'src="http' not in r.text and 'href="http' not in r.text  # 폐쇄망에서도 그대로 보인다
