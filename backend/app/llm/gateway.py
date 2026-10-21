"""LLM 게이트웨이: 모든 AI 호출이 지나는 한 곳.

1. 프로필 순서대로 호출하고 실패하면 다음 프로필로(폴백). 'rules' 에 닿으면 None 을 돌려 규칙 결과를 쓰게 한다.
2. 외부(상용) 프로필이면 개인정보를 가명 토큰으로 바꿔 보내고, 응답의 토큰을 서버에서 되돌린다.
3. 같은 입력·같은 모델 응답은 캐시에서 재사용한다.
4. 시간당 호출 상한과 감사 로그(모델·토큰·가명처리 건수)를 관리한다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AuditLog, LLMCache
from ..pii import PIIDetector, Pseudonymizer
from ..services.runtime import llm_chain
from .base import LLMError, LLMUnavailable
from .registry import build_provider

log = logging.getLogger(__name__)

PII_NOTICE = (
    "\n\n[개인정보 보호] 입력의 ⟦인물_1⟧, ⟦전화_1⟧ 같은 토큰은 개인정보를 가린 표시입니다. "
    "토큰은 고치지 말고 필요한 곳에 그대로 옮겨 쓰세요."
)


class RateLimited(LLMError):
    pass


@dataclass
class LLMResult:
    data: dict | list | None
    text: str
    profile: str
    model: str
    cached: bool = False
    pii_replaced: int = 0
    attempts: list[dict] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def is_rules(self) -> bool:
        """AI 결과가 없어 규칙 기반 결과를 써야 하는 경우."""
        return self.profile == "rules"

    @property
    def notice(self) -> str:
        errors = [a["error"] for a in self.attempts if a.get("error")]
        return ("AI 호출 실패로 규칙 기반 결과를 사용했습니다: " + "; ".join(errors)) if errors else ""


def _cache_key(profile: str, model: str, system: str, user: str, schema: dict | None) -> str:
    raw = json.dumps([profile, model, system, user, schema], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _check_rate(db: Session) -> None:
    limit = get_settings().app.ai_calls_per_hour
    if limit <= 0:
        return
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
    used = db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "llm_call", AuditLog.at >= since))
    if used >= limit:
        raise RateLimited(f"시간당 AI 호출 한도({limit}회)에 도달했습니다. 잠시 후 다시 시도하세요.")


def call_llm(
    db: Session,
    task: str,
    system: str,
    user: str,
    schema: dict | None = None,
    project_id: int | None = None,
    profile: str | None = None,
    known_names: list[str] | None = None,
    max_tokens: int | None = None,
    use_cache: bool = True,
) -> LLMResult:
    """결과의 is_rules 가 참이면 AI 를 쓸 수 없는 상태(규칙 모드)이므로 호출한 쪽에서 규칙 결과를 쓴다."""
    s = get_settings()
    attempts: list[dict] = []
    for key in llm_chain(db, profile):
        prof = s.llm.profiles[key]
        if prof.provider == "none":
            attempts.append({"profile": key, "result": "rules"})
            _audit(db, "llm_skip", project_id, {"task": task, "attempts": attempts})
            return LLMResult(data=None, text="", profile="rules", model="rules", attempts=attempts)
        # 개인정보 처리 정책
        policy = s.pii.external_llm if prof.external else s.pii.local_llm
        pseudo = None
        sys_text, user_text = system, user
        if policy in ("pseudonymize", "mask"):
            pseudo = Pseudonymizer(PIIDetector(s.pii.enabled_types),
                                   restorable_types=s.pii.restorable_types if policy == "pseudonymize" else (),
                                   known_names=known_names or [])
            user_text = pseudo.apply(user)
            sys_text = system + PII_NOTICE

        ck = _cache_key(key, prof.model, sys_text, user_text, schema)
        if use_cache and (hit := db.get(LLMCache, ck)):
            data, text = hit.response.get("data"), hit.response.get("text", "")
            if pseudo:
                data, text = pseudo.restore_obj(data), pseudo.restore(text)
            return LLMResult(data=data, text=text, profile=key, model=hit.model, cached=True,
                             pii_replaced=pseudo.replaced_count if pseudo else 0, attempts=attempts)
        try:
            _check_rate(db)
            provider = build_provider(key, prof, s.llm.timeout_sec)
            resp = provider.generate(sys_text, user_text, json_schema=schema, max_tokens=max_tokens)
        except RateLimited:
            raise
        except LLMUnavailable:
            continue
        except LLMError as e:
            log.warning("LLM 호출 실패(%s): %s", key, e)
            attempts.append({"profile": key, "error": str(e)})
            _audit(db, "llm_error", project_id, {"task": task, "profile": key, "error": str(e)})
            continue

        _audit(db, "llm_call", project_id, {
            "task": task, "profile": key, "model": resp.model, "external": prof.external,
            "pii_policy": policy, "pii_replaced": pseudo.replaced_count if pseudo else 0,
            "input_tokens": resp.input_tokens, "output_tokens": resp.output_tokens, "elapsed_ms": resp.elapsed_ms,
        })
        if use_cache:
            db.merge(LLMCache(key=ck, profile=key, model=resp.model, response={"data": resp.data, "text": resp.text}))
            db.commit()
        data, text = resp.data, resp.text
        if pseudo:
            data, text = pseudo.restore_obj(data), pseudo.restore(text)
        attempts.append({"profile": key, "result": "ok"})
        return LLMResult(data=data, text=text, profile=key, model=resp.model, pii_replaced=pseudo.replaced_count if pseudo else 0,
                         attempts=attempts, input_tokens=resp.input_tokens, output_tokens=resp.output_tokens)
    # 모든 프로필 실패
    raise LLMError("사용 가능한 AI 모델이 없습니다: " + "; ".join(a.get("error", a.get("result", "")) for a in attempts))


def _audit(db: Session, action: str, project_id: int | None, detail: dict) -> None:
    db.add(AuditLog(action=action, project_id=project_id, detail=detail))
    db.commit()
