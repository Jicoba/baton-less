"""상용 API 응답 저장: 같은 요청(모델·설정·보낸 글·형식이 모두 같음)을 다시 보내지 않는다.

같은 자료로 초안을 다시 만들거나 여러 사람이 데모로 시험해도 사용료가 다시 들지 않는다. 프롬프트 캐싱(입력만 싸지고 5분이면
사라짐)과 달리 출력까지 공짜고 며칠 간다. 가명처리한 글로 키를 만들고 가명처리된 응답을 저장하므로, 저장소에 원래 이름·연락처가
남지 않는다(꺼낼 때 그 요청의 가명표로 되돌린다). 프로젝트를 지우면 함께 지워진다.

기능 시험실·측정은 실제 호출을 재야 하므로 쓰지 않는다(llm.capture 안 · llm.no_cache 안).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging

from sqlalchemy import delete

from .. import state
from ..settings import LLMProfile, get_settings
from .base import LLMResponse, Message

log = logging.getLogger(__name__)


def request_key(prof: LLMProfile, system: str, messages: list[Message], schema: dict | None, max_tokens: int | None) -> str:
    """응답을 바꿀 수 있는 값을 모두 넣는다(모델을 바꾸거나 effort 를 고치면 새로 부른다)."""
    body = {"provider": prof.provider, "base_url": prof.base_url, "model": prof.model, "effort": prof.effort,
            "reasoning_effort": prof.reasoning_effort, "temperature": prof.temperature, "json_mode": prof.json_mode, "system": system, "messages": messages, "schema": schema,
            "max_tokens": max_tokens or prof.max_tokens}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def enabled() -> bool:
    return get_settings().llm.response_cache_hours > 0 and state.enabled()


def get(key: str) -> LLMResponse | None:
    from ..db import SessionLocal
    from ..models import LLMCache

    db = SessionLocal()
    try:
        row = db.get(LLMCache, key)
        if row is None:
            return None
        age = dt.datetime.now(dt.timezone.utc) - row.at
        if age > dt.timedelta(hours=get_settings().llm.response_cache_hours):
            db.delete(row)
            db.commit()
            return None
        return LLMResponse(text=row.text, data=row.data, model=row.model, input_tokens=0, output_tokens=0, elapsed_ms=0,
                           extra={"response_cache": True, "saved_input": row.input_tokens, "saved_output": row.output_tokens})
    except Exception as e:  # noqa: BLE001 — 저장소 문제가 AI 호출을 막지 않게
        log.debug("응답 저장소 읽기 실패: %s", e)
        return None
    finally:
        db.close()


def put(key: str, profile: str, resp: LLMResponse, project_id: int | None) -> None:
    from ..db import SessionLocal
    from ..models import LLMCache

    db = SessionLocal()
    try:
        db.merge(LLMCache(key=key, profile=profile, model=resp.model, text=resp.text, data=resp.data, project_id=project_id,
                          input_tokens=resp.input_tokens or 0, output_tokens=resp.output_tokens or 0,
                          at=dt.datetime.now(dt.timezone.utc)))
        db.commit()
    except Exception as e:  # noqa: BLE001
        log.debug("응답 저장소 쓰기 실패: %s", e)
    finally:
        db.close()


def sweep() -> int:
    """앱을 켤 때 보관 시간이 지난 응답을 지운다."""
    if not enabled():
        return 0
    from ..db import SessionLocal
    from ..models import LLMCache

    db = SessionLocal()
    try:
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=get_settings().llm.response_cache_hours)
        n = db.execute(delete(LLMCache).where(LLMCache.at < cutoff)).rowcount or 0
        db.commit()
        return n
    finally:
        db.close()
