"""화면 규칙: 폐쇄망(외부 주소 없음) · 다크 테마가 깨지지 않게 인라인 색 없음 · 두 테마가 같은 핵심 토큰을 정의한다."""
import re

from app.settings import ROOT_DIR

WEB = ROOT_DIR / "web"
CSS = (WEB / "css" / "style.css").read_text(encoding="utf-8")
CORE_TOKENS = ["--primary", "--link", "--accent", "--accent-ink", "--ink", "--canvas", "--parchment", "--solid", "--hairline", "--line", "--glass",
               "--ok", "--warn", "--fail", "--hl"]


def test_handover_model():
    """인수인계서 화면 계산(항목 글을 표·날짜·묶음으로 풀기)을 node 로 돌린다."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        return
    r = subprocess.run([node, str(ROOT_DIR / "tests" / "handover_check.mjs")], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr


def test_shell_is_offline():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert not re.search(r'(src|href)="(https?:)?//', html)
    assert "@import" not in CSS and "url(http" not in CSS
    for f in WEB.rglob("*.js"):
        assert not re.search(r"<script[^>]+src=|cdn\.|fonts\.googleapis", f.read_text(encoding="utf-8")), f.name


def test_no_inline_colors_in_screens():
    """인라인 색은 다크 테마에서 깨진다 — 토큰(var(--...))만 쓴다."""
    bad = []
    for f in (WEB / "js").rglob("*.js"):
        for m in re.finditer(r'style="[^"]*"', f.read_text(encoding="utf-8")):
            if re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", m.group(0)):
                bad.append(f"{f.name}: {m.group(0)[:80]}")
    assert not bad, bad


def test_both_themes_define_core_tokens():
    light = CSS[CSS.index(":root {"):CSS.index(":root[data-theme=\"dark\"]")]
    dark = CSS[CSS.index(":root[data-theme=\"dark\"]"):CSS.index("* { box-sizing")]
    for token in CORE_TOKENS:
        assert f"{token}:" in light, token
        assert f"{token}:" in dark, token


def test_shell_elements_exist_for_app_js():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "js" / "app.js").read_text(encoding="utf-8")
    for el in re.findall(r'\$\("#([\w-]+)"\)', app):
        if el in {"gate-code", "gate-form", "ai-strip-close"}:  # 그때그때 그리는 요소
            continue
        assert f'id="{el}"' in html, el


def test_windows_paths_in_screen_text_are_escaped():
    r"""화면 글의 윈도 경로(llm-server\run.bat)는 JS 문자열에서 역슬래시를 두 번 쓴다 — '\r' 은 줄바꿈 문자라 'un.bat' 으로 보인다."""
    import re
    from pathlib import Path

    bad = re.compile(r"(?<!\\)\\(?:run|stop)\.bat")
    hits = [f"{p}:{i}" for p in Path("web/js").rglob("*.js")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if bad.search(line)]
    assert not hits, hits
