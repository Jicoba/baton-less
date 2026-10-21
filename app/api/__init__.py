"""HTTP API (/api/...). 화면(web/)은 이 API 만 사용한다."""
from fastapi import APIRouter

from . import admin, pii, projects, search

router = APIRouter(prefix="/api")
router.include_router(projects.router)
router.include_router(search.router)
router.include_router(pii.router)
router.include_router(admin.router)
