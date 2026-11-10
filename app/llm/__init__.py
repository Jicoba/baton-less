"""LLM 연결 계층 — 설정만 바꿔 상용 API(Claude·ChatGPT)와 오픈모델(Gemma·EXAONE)을 갈아 끼운다.

  base.py           공통 인터페이스(generate) · 오류 · JSON 해석
  claude.py         Claude (Anthropic API, 공식 SDK)
  openai_compat.py  ChatGPT (OpenAI API) · Gemini(OpenAI 호환 엔드포인트) · 내 PC LLM 서버(llm-server/) · Ollama · vLLM
  local.py          오픈모델을 이 PC 에서 직접 실행(ONNX Runtime — 별도 설치 없이 모델 파일만 자동으로 받음)
  capabilities.py   AI 기능을 지금 쓸 수 있는지(키·서버 응답·모델 파일) — 없으면 화면이 그 기능을 '제한'으로 막는다

업무 코드는 generate() 만 부른다. 여기서
  1. 쓸 모델을 고른다: 관리자 화면 선택 > config.yaml(.env 의 LLM_ACTIVE). 실패하면 llm.fallback 을 차례로 시도
  2. 외부(상용) 모델이면 개인정보를 [인물1] 같은 가명으로 바꿔 보내고 응답에서 되돌린다(pii.llm_restore_types)
  3. 호출 기록(llm_calls)을 남기고 외부 API 시간당 상한(llm.calls_per_hour)을 지킨다
  4. 상용 API 는 같은 요청의 응답을 저장해 다시 보내지 않는다(cache.py)
AI 를 쓸 수 없으면 LLMUnavailable 을 던진다 — 호출한 쪽은 규칙 기반 결과를 쓴다(설계 원칙: AI 없이도 동작).
"""
from __future__ import annotations

import contextvars
import datetime as dt
import logging
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .. import state
from ..settings import LLMProfile, get_settings, is_same_pc_url
from . import cache as response_cache
from .base import LLM, LLMError, LLMResponse, LLMUnavailable, Message, NoneLLM
from .claude import ClaudeLLM
from .local import MEASURE_PREFIX, LocalLLM
from .openai_compat import OpenAILLM

__all__ = ["LLM", "LLMError", "LLMResponse", "LLMResult", "LLMUnavailable", "Message", "TASKS", "active_key", "capture",
           "estimate_cost", "generate", "get_llm", "no_cache", "pool_map", "set_active", "set_task", "task_key", "usage_since"]

log = logging.getLogger(__name__)
ACTIVE_KEY = "llm.active"  # app_settings: 관리자 화면에서 고른 모델
TASK_PREFIX = "llm.task."  # app_settings: 화면에서 고른 기능별 모델
TASKS = {"draft": "인수인계서 초안", "review": "초안 AI 검토", "qa": "질의응답", "manual": "업무매뉴얼",
         "summary": "문서 요약", "classify": "자료 분류(AI 보정)", "facts": "사실표(초안 1차 정리)"}
LIGHT_TASKS = {"summary", "classify", "facts"}  # 많이 읽고 짧게 쓰는 일: 따로 정하지 않으면 지금 쓰는 AI 의 경량 짝이 맡는다
PROVIDERS: dict[str, type[LLM]] = {"none": NoneLLM, "anthropic": ClaudeLLM, "openai": OpenAILLM, "local": LocalLLM}
PII_NOTICE = ("\n\n[개인정보 보호] 입력의 [인물1]·[휴대전화1] 같은 표시는 개인정보를 가린 가명입니다. "
              "표시를 바꾸지 말고 필요한 곳에 그대로 옮겨 쓰세요.")

_cache: dict[str, LLM] = {}
_cache_lock = threading.Lock()
_override: dict[str, str | None] = {"key": None}
_task_override: dict[str, str] = {}
_capture = contextvars.ContextVar("llm_capture", default=None)
_no_cache = contextvars.ContextVar("llm_no_cache", default=False)


# ───────────────────────── 모델 고르기 ─────────────────────────

def active_key() -> str:
    """지금 쓰는 모델: 관리자 화면에서 고른 값이 있으면 그것, 없으면 config.yaml(LLM_ACTIVE)."""
    profiles = get_settings().llm.profiles
    chosen = _override["key"]
    return chosen if chosen in profiles else get_settings().llm.active


def load_override() -> None:
    """앱 시작 때 DB 에 저장된 화면 선택(지금 쓰는 AI · 기능별 AI)을 읽는다."""
    try:
        _override["key"] = state.get_value(ACTIVE_KEY)
        _task_override.clear()
        _task_override.update({k: v for k, v in state.values_with_prefix(TASK_PREFIX).items() if k in TASKS and v})
    except Exception as e:  # noqa: BLE001 — DB 를 아직 쓸 수 없으면 설정 파일 값을 쓴다
        log.warning("LLM 모델 선택을 읽지 못했습니다: %s", e)


def task_key(task: str) -> str:
    """기능별 모델: 화면에서 고른 값 > config.yaml 의 llm.tasks > 지금 쓰는 AI(active).
    CPU 로 느린 기능(초안·매뉴얼)만 GPU·상용 API 로 돌리고 나머지는 이 PC 모델로 두는 식으로 나눠 쓴다."""
    profiles = get_settings().llm.profiles
    for key in (_task_override.get(task), (get_settings().llm.tasks or {}).get(task)):
        if key and key in profiles:
            return key
    active = active_key()
    light = profiles[active].light if task in LIGHT_TASKS else ""
    return light if light in profiles else active


def task_source(task: str) -> str:
    """기능별 모델을 어디서 정했는지: screen | config | light(지금 쓰는 AI 의 경량 짝) | active"""
    profiles = get_settings().llm.profiles
    if _task_override.get(task) in profiles:
        return "screen"
    if (get_settings().llm.tasks or {}).get(task) in profiles:
        return "config"
    return "light" if task_key(task) != active_key() else "active"


def set_task(task: str, key: str | None) -> None:
    """화면에서 기능별 모델을 고른다(None·빈 값이면 설정 파일 → 지금 쓰는 AI 를 따른다)."""
    if task not in TASKS:
        raise LLMError(f"알 수 없는 기능입니다: {task}")
    if key and key not in get_settings().llm.profiles:
        raise LLMError(f"config.yaml 에 없는 LLM 프로필입니다: {key}")
    state.set_value(TASK_PREFIX + task, key or None)
    if key:
        _task_override[task] = key
    else:
        _task_override.pop(task, None)


def follow_active() -> list[str]:
    """기능별 AI 를 모두 지금 쓰는 AI 에 맞춘다(바뀐 기능 목록을 돌려준다). 화면에서 고른 값은 지우고,
    설정 파일(llm.tasks)로 정한 기능은 화면 값으로 덮는다 — 'AI 없이'를 골랐는데 따로 정한 기능만 AI 로 도는 일이 없게."""
    s = get_settings()
    profiles, active = s.llm.profiles, active_key()
    changed = []
    for task in TASKS:
        before = task_key(task)
        if (s.llm.tasks or {}).get(task) in profiles:
            light = profiles[active].light if task in LIGHT_TASKS else ""
            set_task(task, light if light in profiles else active)
        elif task in _task_override:
            set_task(task, None)
        if task_key(task) != before:
            changed.append(task)
    return changed


def set_active(key: str | None) -> LLM:
    """화면에서 모델을 바꾼다(None 이면 설정 파일 기본값으로). 다른 이 PC 모델은 메모리에서 내린다."""
    if key is not None and key not in get_settings().llm.profiles:
        raise LLMError(f"config.yaml 에 없는 LLM 프로필입니다: {key}")
    state.set_value(ACTIVE_KEY, key)
    _override["key"] = key
    new_key = active_key()
    keep = {new_key, *get_settings().llm.fallback}
    with _cache_lock:
        for k, llm in _cache.items():
            if k not in keep and llm.loaded:
                llm.unload()
    return get_llm(new_key)


def get_llm(key: str | None = None) -> LLM:
    """프로필 이름으로 어댑터를 만든다(프로세스 안에서 한 번만 — 이 PC 모델은 한 번 불러 계속 쓴다)."""
    settings = get_settings()
    key = key or active_key()
    with _cache_lock:
        if key not in _cache:
            profile = settings.llm.profiles.get(key)
            if profile is None:
                raise LLMError(f"config.yaml 에 없는 LLM 프로필입니다: {key}")
            cls = PROVIDERS.get(profile.provider)
            if cls is None:
                raise LLMError(f"알 수 없는 LLM provider: {profile.provider}")
            _cache[key] = cls(key, profile, settings.llm.timeout_sec)
            if profile.provider == "local":
                try:
                    _cache[key].measure = dict(state.get_value(MEASURE_PREFIX + key) or {})
                except Exception:  # noqa: BLE001 — DB 없이 쓰는 경우
                    pass
        return _cache[key]


def reset_clients(env_name: str) -> None:
    """API 키를 바꾸면 그 키를 쓰는 어댑터를 새로 만든다(만들 때 읽은 키를 버린다)."""
    with _cache_lock:
        for k in [k for k, m in _cache.items() if m.profile.api_key_env == env_name]:
            _cache.pop(k)


def update_profile(key: str, **fields) -> None:
    """화면에서 바꾼 서버 주소·모델을 실행 중인 프로필에 바로 반영한다(.env 저장은 부르는 쪽이 한다)."""
    prof = get_settings().llm.profiles.get(key)
    if prof is None:
        raise LLMError(f"config.yaml 에 없는 LLM 프로필입니다: {key}")
    for name, value in fields.items():
        setattr(prof, name, value)
    with _cache_lock:
        _cache.pop(key, None)


def place(prof) -> str:
    """모델이 도는 곳(화면 표시): 외부 API · 이 PC 바로 실행 · 이 PC LLM 서버 · 다른 PC LLM 서버.
    화면 묶음은 둘 — 외부 LLM API(kind api) 와 LLM 서버(kind server·local, 이 PC 바로 실행도 이 PC 에서 도는 LLM 서버로 본다)."""
    if prof.kind == "api":
        return "외부 API"
    if prof.kind == "local":
        return "이 PC 바로 실행"
    if prof.kind == "server":
        return "이 PC LLM 서버" if is_same_pc_url(prof.base_url) else "다른 PC LLM 서버"
    return "AI 없이"


def model_name(key: str) -> str:
    """사람이 알아볼 모델 이름: 서버·API 는 모델 ID(qwen3.5:9b · claude-opus-5-5), 이 PC 바로 실행은 이름표(EXAONE 3.5 2.4B)."""
    prof = get_settings().llm.profiles.get(key)
    if prof is None:
        return key
    if prof.kind == "local":
        return (prof.label or key).split(" (")[0]
    return get_llm(key).model_name or prof.label or key


def model_label(ref: str) -> str:
    """기록에 남긴 'profile:model'(예: mypc:qwen3.5:9b)을 '모델 · 도는 곳'(qwen3.5:9b · 이 PC LLM 서버)으로."""
    key, _, model = (ref or "").partition(":")
    prof = get_settings().llm.profiles.get(key)
    if prof is None:
        return ref
    name = (prof.label or key).split(" (")[0] if prof.kind == "local" else (model or prof.model or key)
    return f"{name} · {place(prof)}"


def options() -> list[dict]:
    """초안·질의응답 화면에서 고를 수 있는 AI 목록(쓸 수 있는지 함께)."""
    out = []
    for key, prof in get_settings().llm.profiles.items():
        if prof.role == "light":  # 경량 짝은 사실표·요약·분류를 맡고, 초안·질의응답 AI 로 고르지 않는다
            continue
        st = get_llm(key).status()
        out.append({"key": key, "label": prof.label or key, "kind": prof.kind, "external": prof.external,
                    "place": place(prof), "model": model_name(key),
                    "ready": st["state"] in ("ready", "missing"), "state": st["state"], "message": st.get("message", ""),
                    "korean": prof.info.korean})
    return out


def prepare_in_background() -> None:
    """활성 모델이 이 PC 모델이면 앱 시작 때 미리 내려받아 불러 둔다(실패해도 앱은 동작)."""
    m = get_llm()
    if not isinstance(m, LocalLLM) or get_settings().app.offline and not m.is_downloaded():
        return

    def run():
        try:
            m.ensure_ready()
        except Exception as e:  # noqa: BLE001 — 네트워크가 막힌 환경 등
            log.warning("LLM 모델 준비 실패(%s): %s", m.key, e)
    threading.Thread(target=run, name="llm-prepare", daemon=True).start()


def chain(profile: str | None = None, fallback: bool = True) -> list[str]:
    """시도할 모델 순서: 지정한 모델(없으면 활성 모델) → fallback. 'none' 에서 멈춘다."""
    order: list[str] = []
    for key in [profile or active_key(), *(get_settings().llm.fallback if fallback else [])]:
        if key in order:
            continue
        order.append(key)
        if get_settings().llm.profiles.get(key) is None or get_settings().llm.profiles[key].provider == "none":
            break
    return order


# ───────────────────────── 호출 ─────────────────────────

@dataclass
class LLMResult:
    text: str
    data: dict | list | None
    profile: str
    model: str
    kind: str
    external: bool
    elapsed_ms: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int = 0                                  # 입력 중 프롬프트 캐시에서 읽은 토큰
    cache_write_tokens: int = 0                             # 입력 중 프롬프트 캐시에 쓴 토큰
    cost_usd: float | None = None                           # 어림 사용료(가격을 적은 모델만)
    pii_replaced: int = 0                                   # 가명으로 바꿔 보낸 개인정보 수(외부 모델)
    sent: list[str] = field(default_factory=list)           # 실제로 보낸 글(시스템 지시 + 대화, 확인용)
    attempts: list[dict] = field(default_factory=list)      # 앞서 실패한 모델과 사유
    extra: dict = field(default_factory=dict)

    @property
    def notice(self) -> str:
        errors = [f"{a['profile']}: {a['error']}" for a in self.attempts]
        return ("앞 모델이 실패해 다음 모델을 썼습니다 — " + "; ".join(errors)) if errors else ""


def _rules(project_id: int | None):
    """프로젝트에서 사람이 검토한 개인정보 규칙(놓친 값 추가 · 오탐 제외)도 가명처리에 반영한다."""
    if not project_id or not state.enabled():
        return [], set()
    from ..db import SessionLocal
    from ..pii.service import load_rules

    db = SessionLocal()
    try:
        return load_rules(db, project_id)
    finally:
        db.close()


def _project_names(project_id: int | None) -> frozenset[str]:
    if not project_id or not state.enabled():
        return frozenset()
    from ..db import SessionLocal
    from ..pii.service import project_names

    db = SessionLocal()
    try:
        return project_names(db, project_id)
    finally:
        db.close()


def estimate_cost(prof: LLMProfile, input_tokens: int | None, output_tokens: int | None, cached: int = 0, written: int = 0) -> float | None:
    """어림 사용료(달러). 가격을 적지 않은 모델(이 PC·LLM 서버)은 None."""
    p = prof.price
    if p is None:
        return None
    plain = max((input_tokens or 0) - cached - written, 0)
    return round((plain * p.input + cached * p.cache_read + written * p.cache_write + (output_tokens or 0) * p.output) / 1_000_000, 6)


def usage_since(project_id: int | None, after_id: int) -> dict:
    """호출 기록 묶음: 초안 한 번에 AI 를 몇 번 불렀고 어림 사용료가 얼마인지(화면·측정)."""
    from sqlalchemy import select

    from ..db import SessionLocal
    from ..models import LLMCall

    db = SessionLocal()
    try:
        rows = db.scalars(select(LLMCall).where(LLMCall.project_id == project_id, LLMCall.id > after_id, LLMCall.ok.is_(True))).all()
    finally:
        db.close()
    return {"calls": sum(not r.from_cache for r in rows), "reused": sum(r.from_cache for r in rows),
            "input_tokens": sum(r.input_tokens or 0 for r in rows), "output_tokens": sum(r.output_tokens or 0 for r in rows),
            "cached_tokens": sum(r.cached_tokens or 0 for r in rows), "cache_write_tokens": sum(r.cache_write_tokens or 0 for r in rows),
            "cost_usd": round(sum(r.cost_usd or 0 for r in rows), 4),
            "priced": any(r.cost_usd is not None for r in rows)}


def latest_call_id() -> int:
    from sqlalchemy import func, select

    from ..db import SessionLocal
    from ..models import LLMCall

    db = SessionLocal()
    try:
        return db.scalar(select(func.max(LLMCall.id))) or 0
    finally:
        db.close()


def _check_rate() -> None:
    limit = get_settings().llm.calls_per_hour
    if limit <= 0 or not state.enabled():
        return
    from sqlalchemy import func, select

    from ..db import SessionLocal
    from ..models import LLMCall

    db = SessionLocal()
    try:
        since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
        used = db.scalar(select(func.count(LLMCall.id)).where(LLMCall.external.is_(True), LLMCall.from_cache.is_(False),
                                                              LLMCall.at >= since)) or 0
    finally:
        db.close()
    if used >= limit:
        raise LLMError(f"외부 AI API 시간당 호출 한도({limit}회)에 닿았습니다. 잠시 후 다시 시도하세요.")


def _record(**row) -> None:
    if not state.enabled():
        return
    try:
        from ..db import SessionLocal
        from ..models import LLMCall

        db = SessionLocal()
        try:
            db.add(LLMCall(**row))
            db.commit()
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001 — 기록 실패가 기능을 막지 않게
        log.debug("LLM 호출 기록 실패: %s", e)


class no_cache:
    """이 블록 안에서는 저장한 응답을 쓰지 않고 AI 를 새로 부른다(화면의 '새로 받기')."""

    def __enter__(self) -> None:
        self._token = _no_cache.set(True)

    def __exit__(self, *exc) -> None:
        _no_cache.reset(self._token)


def pool_map(fn: Callable, items: Iterable, workers: int) -> list:
    """스레드 풀로 나눠 돌린다. capture · no_cache 가 일꾼 스레드까지 이어지게 호출 맥락을 함께 넘긴다."""
    work = [(contextvars.copy_context(), item) for item in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda w: w[0].run(fn, w[1]), work))


class capture:
    """기능 시험실용: 이 블록 안에서 부른 AI 호출(모델·시간·토큰·보낸 글·응답)을 모은다.
        with llm.capture() as calls: ...   → calls 는 dict 목록"""

    def __enter__(self) -> list[dict]:
        self.calls: list[dict] = []
        self._token = _capture.set(self.calls)
        return self.calls

    def __exit__(self, *exc) -> None:
        _capture.reset(self._token)


def _captured(r: LLMResult, task: str) -> None:
    box = _capture.get()
    if box is None:
        return
    box.append({"task": task, "profile": r.profile, "model": r.model, "kind": r.kind, "external": r.external, "ok": True,
                "elapsed_ms": r.elapsed_ms, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                "cached_tokens": r.cached_tokens, "cache_write_tokens": r.cache_write_tokens, "cost_usd": r.cost_usd,
                "pii_replaced": r.pii_replaced, "sent": r.sent, "text": r.text[:20000], "attempts": r.attempts,
                "device": r.extra.get("device", ""), "tokens_per_s": r.extra.get("tokens_per_s")})


def generate(prompt: str | None = None, *, messages: list[Message] | None = None, system: str = "",
             schema: dict | None = None, max_tokens: int | None = None, profile: str | None = None,
             task: str = "", project_id: int | None = None, fallback: bool = True) -> LLMResult:
    """모델에 묻는다. prompt(한 번 묻기) 또는 messages(대화)를 준다. schema 를 주면 JSON 으로 받아 result.data 에 둔다.
    profile 을 주면 그 모델로(fallback=False 면 그 모델만) 묻는다."""
    from ..pii.deidentify import Pseudonymizer
    from ..pii.service import detector

    msgs = messages if messages is not None else [{"role": "user", "content": prompt or ""}]
    attempts: list[dict] = []
    for key in chain(profile, fallback):
        llm = get_llm(key)
        if isinstance(llm, NoneLLM):
            break
        prof = llm.profile
        sys_text, send, pseudo = system, msgs, None
        try:
            stored = None
            cache_key = ""
            if prof.external:
                include, exclude = _rules(project_id)
                pseudo = Pseudonymizer(detector(broad=True), get_settings().pii.llm_restore_types, include, exclude, _project_names(project_id))
                texts = pseudo.apply_all([system, *(m["content"] for m in msgs)])
                # 안내는 늘 붙인다 — 개인정보 유무에 따라 시스템 지시가 달라지면 프롬프트 캐시가 맞지 않는다
                sys_text = texts[0] + PII_NOTICE
                send = [{"role": m["role"], "content": t} for m, t in zip(msgs, texts[1:])]
                if response_cache.enabled() and _capture.get() is None:  # 시험실은 실제 호출을 잰다
                    cache_key = response_cache.request_key(prof, sys_text, send, schema, max_tokens)
                    # '새로 받기'는 읽기만 건너뛴다 — 새 답을 저장해야 다음 번에 옛 답으로 돌아가지 않는다
                    stored = None if _no_cache.get() else response_cache.get(cache_key)
                if stored is None:
                    _check_rate()
            resp = stored or llm.generate(send, system=sys_text, schema=schema, max_tokens=max_tokens)
        except LLMUnavailable:
            continue
        except LLMError as e:
            log.warning("LLM 호출 실패(%s): %s", key, e)
            attempts.append({"profile": key, "error": str(e)})
            _record(profile=key, model=llm.model_name, task=task, project_id=project_id, external=prof.external,
                    ok=False, error=str(e)[:1000], pii_replaced=pseudo.count if pseudo else 0)
            continue
        if cache_key and stored is None:
            response_cache.put(cache_key, key, resp, project_id)
        text, data = resp.text, resp.data
        if pseudo:
            text, data = pseudo.restore(text), pseudo.restore_obj(data)
        replaced = pseudo.count if pseudo else 0
        cost = 0.0 if stored is not None else estimate_cost(prof, resp.input_tokens, resp.output_tokens, resp.cached_tokens, resp.cache_write_tokens)
        _record(profile=key, model=resp.model, task=task, project_id=project_id, external=prof.external, ok=True,
                input_tokens=resp.input_tokens, output_tokens=resp.output_tokens, elapsed_ms=resp.elapsed_ms,
                pii_replaced=replaced, cached_tokens=resp.cached_tokens, cache_write_tokens=resp.cache_write_tokens,
                cost_usd=cost, from_cache=stored is not None)
        result = LLMResult(
            text=text, data=data, profile=key, model=resp.model, kind=prof.kind, external=prof.external,
            elapsed_ms=resp.elapsed_ms, input_tokens=resp.input_tokens, output_tokens=resp.output_tokens,
            cached_tokens=resp.cached_tokens, cache_write_tokens=resp.cache_write_tokens, cost_usd=cost,
            pii_replaced=replaced, sent=[sys_text, *(m["content"] for m in send)], attempts=attempts, extra=resp.extra,
        )
        _captured(result, task)
        return result
    if (box := _capture.get()) is not None:
        box.extend({"task": task, "profile": a["profile"], "ok": False, "error": a["error"]} for a in attempts)
    if attempts:
        raise LLMError("AI 호출에 실패했습니다 — " + "; ".join(f"{a['profile']}: {a['error']}" for a in attempts))
    raise LLMUnavailable("AI 미사용 설정입니다(관리자 화면 [LLM 모델] 또는 .env 의 LLM_ACTIVE 에서 모델을 고르세요).")
