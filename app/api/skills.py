"""작성 규칙(스킬): SKILL.md 목록 · 올리기 · 고치기 · 켜고 끄기 · 내려받기 · 시험해 보기.

읽기는 누구나, 바꾸기는 AI 설정과 같이 관리자이거나 이 PC 에서 직접 연 브라우저만(규칙은 모든 프로젝트의 AI 답에 쓰인다).
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from .. import llm, skills
from ..auth import can_change_settings

router = APIRouter(prefix="/skills")


def _guard(request: Request) -> None:
    if not can_change_settings(request):
        raise HTTPException(403, "작성 규칙은 이 PC 에서 직접 연 화면이나 관리자만 바꿀 수 있습니다.")


def _or_404(slug: str) -> skills.Skill:
    sk = skills.get(slug)
    if sk is None:
        raise HTTPException(404, "작성 규칙을 찾지 못했습니다.")
    return sk


@router.get("")
def list_skills(request: Request):
    return {"skills": [s.out() for s in skills.all_skills()], "tasks": skills.TASKS,
            "fixes": {k: v[0] for k, v in skills.FIXES.items()}, "template": skills.TEMPLATE,
            "can_edit": can_change_settings(request)}


class SkillIn(BaseModel):
    text: str


@router.post("")
def create_skill(body: SkillIn, request: Request):
    _guard(request)
    try:
        return skills.save(body.text).out()
    except skills.SkillError as e:
        raise HTTPException(400, str(e))


@router.get("/{slug}")
def get_skill(slug: str):
    sk = _or_404(slug)
    return sk.out() | {"text": sk.text, "rule_lines": sk.rules(), "examples": sk.examples()}


class SkillPatch(BaseModel):
    text: str | None = None
    enabled: bool | None = None


@router.put("/{slug}")
def update_skill(slug: str, body: SkillPatch, request: Request):
    _guard(request)
    sk = _or_404(slug)
    if body.text is not None:
        if sk.source == "builtin":
            raise HTTPException(400, "기본 규칙은 고칠 수 없습니다. 내려받아 name 을 바꾼 뒤 새 규칙으로 올려 주세요.")
        try:
            skills.save(body.text, slug)  # 같은 자리에 저장한다(이름을 바꿔도 주소는 그대로)
        except skills.SkillError as e:
            raise HTTPException(400, str(e))
    if body.enabled is not None:
        skills.set_enabled(slug, body.enabled)
    return _or_404(slug).out()


@router.delete("/{slug}")
def delete_skill(slug: str, request: Request):
    _guard(request)
    sk = _or_404(slug)
    if sk.source == "builtin":
        raise HTTPException(400, "기본 규칙은 지울 수 없습니다. 끄기만 할 수 있습니다.")
    skills.delete(slug)
    return {"ok": True}


@router.get("/{slug}/file")
def download_skill(slug: str):
    sk = _or_404(slug)
    return Response(sk.text.encode("utf-8"), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(sk.slug)}-SKILL.md"})


class TryIn(BaseModel):
    text: str = ""            # 고쳐 쓰기를 해 볼 글
    task: str = "qa"          # draft | manual | qa | export
    query: str = ""           # 요청·질문(낱말로 규칙을 고른다)
    size: str = "api"         # 규칙 글 길이: api(외부 API) · server(문맥이 긴 LLM 서버) · server_small · local(이 PC 작은 모델)
    profile: str = ""         # 실제 프로필로 길이를 정할 때


@router.post("/try")
def try_skills(body: TryIn):
    """AI 를 부르지 않고 미리 본다: 이 요청에서 쓰일 규칙 · AI 에게 줄 규칙 글(모델 크기별) · 고쳐 쓴 글."""
    if body.task not in skills.TASKS:
        raise HTTPException(400, "기능을 고르세요.")
    used = skills.pick(body.task, body.query)
    limit = skills.budget(body.profile) if body.profile else skills.BUDGETS.get(body.size, skills.BUDGETS["api"])
    return {"used": [s.out() for s in used], "prompt": skills.block(used, limit), "limit": limit,
            "fixed": skills.fix(body.text[:20000], used) if body.text else "",
            "model": llm.model_label(f"{body.profile}:{llm.model_name(body.profile)}") if body.profile else ""}
