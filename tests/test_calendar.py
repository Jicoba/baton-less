"""업무 달력 화면: 계산(다음 마감 · D-day · 거르기)과 화면 규칙. 달력 API 자체는 test_handover.py."""
import re
import shutil
import subprocess

import pytest

from app.settings import ROOT_DIR

NODE = shutil.which("node")
PAGE = (ROOT_DIR / "web" / "js" / "pages" / "calendar.js").read_text(encoding="utf-8")


@pytest.mark.skipif(NODE is None, reason="node 가 없음")
def test_calendar_model():
    r = subprocess.run([NODE, str(ROOT_DIR / "tests" / "calendar_check.mjs")], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert "calendar ok" in r.stdout


def test_buttons_named_in_the_guide_stay():
    """사용 안내·구동안내서가 부르는 이름."""
    for label in ("내 달력에 넣기", "전임자: 인수인계서에서 고치기", "인쇄", "업무 달력"):
        assert label in PAGE, label


def test_styles_use_tokens_only():
    """다크 테마가 깨지지 않게: 달력 부분 CSS 에 고정 색을 쓰지 않는다(흰 글자·오늘 표시는 인디고 면 위)."""
    css = (ROOT_DIR / "web" / "css" / "style.css").read_text(encoding="utf-8")
    start, end = css.index("/* ── 업무 달력 ── */"), css.index("/* ── 업무 달력 끝 ── */")
    block = css[start:end]
    colors = [c for c in re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", block) if c.lower() not in ("#fff", "#ffffff")]
    assert not colors, colors


def test_key_handler_is_removed_when_leaving():
    assert 'document.addEventListener("keydown", onKey)' in PAGE and 'document.removeEventListener("keydown", onKey)' in PAGE
