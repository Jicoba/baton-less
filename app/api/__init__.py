"""HTTP API (/api/...). 화면(web/)은 이 API 만 사용한다."""
from fastapi import APIRouter

from . import admin, ai, handover, lab, lexicon, llm, pii, projects, search, skills, system

router = APIRouter(prefix="/api")
router.include_router(projects.router)
router.include_router(search.router)
router.include_router(pii.router)
router.include_router(handover.router)
router.include_router(lab.router)
router.include_router(ai.router)
router.include_router(system.router)
router.include_router(llm.router)
router.include_router(admin.router)
router.include_router(lexicon.router)
router.include_router(skills.router)
router.include_router(admin.public)
