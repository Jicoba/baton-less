"""작성 규칙(스킬): SKILL.md 읽기 · 고르기 · AI 에게 줄 글(모델 크기별) · AI 없이 고쳐 쓰기 · 화면 API · 질의응답 · 내려받기."""
import pytest

from app import skills
from tests.conftest import wait_job

USER_SKILL = """---
name: 시험 기관 문서 규칙
description: 결과 보고를 쓸 때.
tasks: [export]
keywords: [결과보고]
fix: [gaejosik, short_year]
---
## 규칙
- 문장은 개조식으로 끝맺는다.
- 연도는 '26.처럼 줄여 쓴다.
## 예시
- 고치기 전: 2026년 교육을 운영합니다.
- 고친 뒤: '26년 교육을 운영함
"""


def _builtin() -> skills.Skill:
    return next(s for s in skills._builtin() if s.slug == "report-style")


def test_parse_skill_md():
    s = skills.parse(USER_SKILL)
    assert (s.name, s.tasks, s.keywords, s.fix) == ("시험 기관 문서 규칙", ["export"], ["결과보고"], ["gaejosik", "short_year"])
    assert s.rules() == ["문장은 개조식으로 끝맺는다.", "연도는 '26.처럼 줄여 쓴다."] and len(s.examples()) == 2
    assert skills.parse("# 제목만 있는 규칙\n- 한 줄").name == "제목만 있는 규칙"  # 머리말이 없으면 첫 제목
    for bad, msg in (("---\nname: [\n---\n- x", "머리말"), ("---\ndescription: 이름 없음\n---\n- x", "이름"),
                     ("---\nname: 빈 규칙\n---\n", "본문"), ("x" * (skills.MAX_TEXT + 1), "너무 깁니다")):
        with pytest.raises(skills.SkillError, match=msg):
            skills.parse(bad)
    # 모르는 기능·고쳐 쓰기 이름은 버린다
    s = skills.parse("---\nname: a\ntasks: [draft, nope]\nfix: [gaejosik, rm]\n---\n- r")
    assert s.tasks == ["draft"] and s.fix == ["gaejosik"]


def test_fixes_without_ai():
    s = _builtin()
    assert skills.fix("2026년 3월 15일까지 '개인정보 보호법' 제29조에 따라 점검합니다.", [s]) == "'26. 3. 15.까지 「개인정보 보호법」 제29조에 따라 점검함"
    g = skills.gaejosik
    assert g("교육을 운영합니다.") == "교육을 운영함" and g("예산은 48,000,000원입니다 [E3].") == "예산은 48,000,000원임 [E3]"
    assert g("회신 대기 중이다. 조치가 필요하다.") == "회신 대기 중임. 조치가 필요함" and g("담당자가 있습니다") == "담당자가 있음"
    assert g("- 매월 실적을 입력합니다\n- 결과를 보고한다.") == "- 매월 실적을 입력함\n- 결과를 보고함"
    assert g("바다.") == "바다." and g("확인 필요") == "확인 필요"  # 끝맺음이 아니면 그대로
    assert skills.short_year("2026_교육예산.xlsx · 2026년 · 2026. 3. 15.") == "2026_교육예산.xlsx · '26년 · '26. 3. 15."
    assert skills.date_dots("2026-11-05 회의, 3월 15일까지") == "2026. 11. 5. 회의, 3. 15.까지"
    assert skills.law_brackets('"공공기록물 관리에 관한 법률"제2조') == "「공공기록물 관리에 관한 법률」 제2조"
    assert skills.law_brackets("개인정보 보호법 제29조") == "개인정보 보호법 제29조"  # 따옴표 없는 이름은 시작을 알 수 없어 그대로
    assert g("진행 상황을 제시합니다. [E1]") == "진행 상황을 제시함 [E1]"  # 마침표 뒤에 붙인 근거 번호


def test_outline_turns_small_model_markdown_into_gaejosik():
    """작은 모델이 쓴 마크다운(## · **1. 제목** · * 목록 2칸/4칸 들여쓰기)을 Ⅰ. □ ○ - 로. 맨 처음 제목은 문서 제목."""
    md = "```json\n## 교육 운영 보고서\n\n**1. 개요**\n본문입니다.\n**2. 일정**\n* **기간:** 1~12월\n    * 상반기\n        * 3월\n1. **예산**\n   - 총액 48,000,000원"
    assert skills.outline(md).splitlines() == ["교육 운영 보고서", "", "Ⅰ. 개요", "본문입니다.", "Ⅱ. 일정", "□ 기간: 1~12월",
                                                "  ○ 상반기", "    - 3월", "Ⅲ. 예산", "□ 총액 48,000,000원"]
    assert skills.outline("교육을 운영합니다.") == "교육을 운영합니다."  # 마크다운이 없으면 그대로


def test_plain_answer_unwraps_json_from_small_models():
    """줄 글로 답할 자리에서 작은 모델이 {"answer": …} 로 감싸면(잘려 끝나도) 답 글만 쓴다."""
    from app.handover.qa import plain_text

    assert plain_text('```json\n{"answer": "짧은 답 [E2]", "evidence": ["E2"], "found": true}\n```') == "짧은 답 [E2]"
    assert plain_text('{"answer": "Ⅰ. 개요\n□ 목적: 보고함 [E1]",\n"evidence": ["[E1], [E2],') == "Ⅰ. 개요\n□ 목적: 보고함 [E1]"
    assert plain_text("그냥 답입니다 [E1]") == "그냥 답입니다 [E1]" and plain_text('{"answer": "잘린 답') == "잘린 답"


def test_pick_and_prompt_block_by_model_size():
    s = _builtin()
    assert skills.pick("qa", "이 자료로 보고서 초안을 작성해 주세요", [s]) == [s]
    assert skills.pick("qa", "대강당 예약은 언제?", [s]) == [] and skills.pick("export", "보고서", [s]) == []  # 내려받기는 tasks 로만
    u = skills.parse(USER_SKILL)
    assert skills.pick("qa", "결과 보고 써 줘", [u]) == [u]  # 띄어쓰기는 무시
    u.enabled = False
    assert skills.pick("export", "", [u]) == []
    small = skills.block([s], skills.BUDGETS["local"])
    assert len(small) <= skills.BUDGETS["local"] and small.startswith(skills.HEAD) and "예) " in small and "## 표" not in small
    big = skills.block([s], skills.BUDGETS["server"])
    assert "## 표" in big and s.description in big  # 큰 모델에는 본문 그대로
    assert skills.block([s], 0) == "" and skills.budget("none") == 0
    assert skills.budget("mypc") == skills.BUDGETS["server"] and skills.budget("gemma3-1b") == skills.BUDGETS["local"]
    sys, used = skills.system("기본 지시", "qa", "mypc", "보고서 초안")
    assert sys.startswith("기본 지시\n\n[작성 규칙]") and [x.slug for x in used] == ["report-style"]
    assert skills.system("기본 지시", "qa", "none", "보고서 초안")[0] == "기본 지시"  # AI 없음 — 지시에 붙일 것이 없다


def test_skills_api(client):
    got = client.get("/api/skills").json()
    assert any(s["slug"] == "report-style" and s["source"] == "builtin" for s in got["skills"]) and got["can_edit"]
    assert set(got["tasks"]) == {"draft", "manual", "qa", "export"} and "gaejosik" in got["fixes"] and "name:" in got["template"]

    made = client.post("/api/skills", json={"text": USER_SKILL})
    assert made.status_code == 200, made.text
    slug = made.json()["slug"]
    try:
        assert client.get(f"/api/skills/{slug}").json()["rule_lines"][0] == "문장은 개조식으로 끝맺는다."
        file = client.get(f"/api/skills/{slug}/file")
        assert file.status_code == 200 and "name: 시험 기관 문서 규칙" in file.text
        bad = client.post("/api/skills", json={"text": "---\nname: 공문서 보고서 작성 규칙\n---\n- x"})
        assert bad.status_code == 400 and "기본 규칙" in bad.json()["detail"]  # 기본 규칙 이름은 쓸 수 없다
        assert client.put("/api/skills/report-style", json={"text": "- x"}).status_code == 400
        assert client.delete("/api/skills/report-style").status_code == 400

        tried = client.post("/api/skills/try", json={"task": "export", "text": "2026년 교육을 운영합니다.", "size": "local"}).json()
        assert [s["slug"] for s in tried["used"]] == [slug] and tried["fixed"] == "'26년 교육을 운영함" and len(tried["prompt"]) <= 600

        off = client.put(f"/api/skills/{slug}", json={"enabled": False}).json()
        assert off["enabled"] is False
        assert client.post("/api/skills/try", json={"task": "export", "text": "x"}).json()["used"] == []
        edited = client.put(f"/api/skills/{slug}", json={"text": USER_SKILL.replace("결과 보고를 쓸 때.", "고친 설명.")}).json()
        assert edited["description"] == "고친 설명." and edited["slug"] == slug and edited["enabled"] is False
    finally:
        assert client.delete(f"/api/skills/{slug}").status_code == 200
    assert client.get(f"/api/skills/{slug}").status_code == 404


MEMO = """# 교육 운영 결과 메모
- 2026년 상반기 교육은 120명이 수료했습니다.
- 결과 보고는 과정이 끝난 뒤 2주 안에 기획예산과에 제출합니다.
- 하반기 교육은 11월 5일에 시작합니다.
"""


def test_qa_and_export_apply_skills(client):
    """AI 없이도: '보고서' 질문에는 작성 규칙을 쓰고(기록에 남음) 답의 끝맺음을 고친다. 내려받기 규칙은 문서에만 — 저장한 내용은 그대로.
    다른 시험의 공용 프로젝트를 건드리지 않게 따로 만든다."""
    pid = client.post("/api/projects", json={"name": "작성 규칙 시험"}).json()["id"]
    client.post(f"/api/projects/{pid}/files", files=[("files", ("결과_메모.md", MEMO.encode("utf-8"))), ("paths", (None, "결과_메모.md"))])
    assert wait_job(client, client.post(f"/api/projects/{pid}/process").json()["job"]["id"])["status"] == "done"

    a = client.post(f"/api/projects/{pid}/qa", json={"question": "이 자료로 교육 운영 결과 보고서 초안을 작성해 주세요", "profile": "none"}).json()
    assert a["trace"].get("skills") == ["report-style"]
    if a["found"]:
        assert not any(line.rstrip().endswith("니다.") for line in a["answer"].splitlines())
    plain = client.post(f"/api/projects/{pid}/qa", json={"question": "하반기 교육은 언제 시작하나요?", "profile": "none"}).json()
    assert "skills" not in plain["trace"]

    r = client.post(f"/api/projects/{pid}/handover/generate", json={"profile": "none"})
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    saved = client.get(f"/api/projects/{pid}/handover").json()
    text = next(it["text"] for s in saved["content"]["sections"] for it in s["items"] if it["text"].endswith("니다."))
    made = client.post("/api/skills", json={"text": USER_SKILL})
    slug = made.json()["slug"]
    try:
        md = client.get(f"/api/projects/{pid}/handover/export", params={"format": "md"}).text
        assert text not in md and skills.gaejosik(skills.short_year(text)) in md
        again = client.get(f"/api/projects/{pid}/handover").json()
        assert any(it["text"] == text for s in again["content"]["sections"] for it in s["items"])  # 저장한 글은 그대로
    finally:
        client.delete(f"/api/skills/{slug}")
        client.delete(f"/api/projects/{pid}")
