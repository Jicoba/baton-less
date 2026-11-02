"""AI 기능을 지금 쓸 수 있는지 판정한다 — 쓸 수 있는 AI 가 없으면 화면은 그 기능을 '제한'으로 표시하고 막는다.

AI 가 꼭 있어야 하는 기능(FEATURES)만 여기에 적는다. 규칙으로 도는 기능(규칙 초안 · 날짜·연락망·예산 추출 · 검색 · 달력 ·
개인정보 · 내려받기)은 AI 와 상관없이 늘 쓸 수 있다.

모델마다 '쓸 수 있음'의 뜻:
  - 상용 API(Claude · ChatGPT · Gemini): API 키가 있고 오프라인 모드가 아님(키가 맞는지는 [연결 시험]으로 확인)
  - 내 PC LLM 서버 · 로컬 서버(Ollama 등): 서버가 응답하고 고른 모델이 서버에 있음(짧게 캐시)
  - 이 PC 모델(ONNX): 모델 파일이 있거나 내려받을 수 있음(오프라인이면 파일이 있어야 함)
기능은 기능별 AI → (없으면) 지금 쓰는 AI → 폴백 순서 중 하나라도 쓸 수 있으면 쓸 수 있다.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

from ..settings import get_settings

# 기능 키 → (화면 이름, 기능별 AI 키(llm.TASKS), AI 가 없을 때 대신 쓸 수 있는 것)
FEATURES: dict[str, tuple[str, str, str]] = {
    "classify": ("자료 분류(AI 보정)", "classify", "규칙 분류는 그대로 동작합니다(경로·서식·공문 요소로 판정)."),
    "summary": ("문서 요약", "summary", "추출 원문·마크다운으로 직접 읽을 수 있습니다."),
    "draft": ("인수인계서 초안 다듬기(AI)", "draft", "규칙 초안(날짜·연락처·예산·역할을 원문 그대로 정리)은 만들 수 있습니다."),
    "review": ("초안 AI 검토", "review", "규칙 대조(숫자·날짜·이름이 근거에 있는지)는 쓸 수 있습니다."),
    "qa": ("질의응답 AI 답변", "qa", "질문과 가장 가까운 근거 문장 찾기는 쓸 수 있습니다."),
    "manual": ("업무매뉴얼 AI 작성", "manual", "규칙 매뉴얼(시기별 할 일·꼭 챙길 점 정리)은 만들 수 있습니다."),
}


NO_AI = "AI 를 고르지 않았습니다"


def _why(tried: list[ModelState]) -> str:
    """못 쓰는 이유: 모델마다 '이름: 이유'. AI 를 아예 고르지 않았으면 한마디로."""
    if all(t.kind == "none" for t in tried):
        return NO_AI
    return "; ".join(f"{t.label}: {t.reason}" for t in tried if t.kind != "none")


class AIRequired(Exception):
    """AI 가 꼭 필요한 기능을 쓸 수 있는 AI 없이 요청했다 — API 는 409 로 알린다."""

    def __init__(self, feature: str, reason: str):
        label, _, alt = FEATURES.get(feature, (feature, feature, ""))
        super().__init__(f"{label} 기능은 쓸 수 있는 AI 가 연결되어야 합니다 — {reason.rstrip('. ')}. [AI 설정]에서 AI 를 연결하세요."
                         + (f" {alt}" if alt else ""))
        self.feature = feature
        self.reason = reason


@dataclass
class ModelState:
    key: str
    label: str
    kind: str
    available: bool
    reason: str


def model_state(key: str) -> ModelState:
    """프로필 하나를 지금 쓸 수 있는지."""
    from . import get_llm
    from .local import LocalLLM
    from .openai_compat import OpenAILLM

    prof = get_settings().llm.profiles.get(key)
    if prof is None:
        return ModelState(key, key, "none", False, "config.yaml 에 없는 모델")
    label = prof.label or key
    if prof.provider == "none":
        return ModelState(key, label, "none", False, NO_AI)
    m = get_llm(key)
    st = m.status()
    if isinstance(m, LocalLLM):
        if st["state"] in ("ready", "missing"):
            return ModelState(key, label, prof.kind, True, st.get("message") or "사용 가능")
        return ModelState(key, label, prof.kind, False, st.get("message") or st["state"])
    if st["state"] != "ready":
        return ModelState(key, label, prof.kind, False, st.get("message") or st["state"])
    if isinstance(m, OpenAILLM) and prof.kind == "server":
        ok, msg = m.ping()
        return ModelState(key, label, prof.kind, ok, msg if ok else f"서버 응답 없음 — {msg}")
    return ModelState(key, label, prof.kind, True, st.get("message") or "사용 가능")


def warm_pings() -> None:
    """LLM 서버 프로필들의 응답 확인을 한꺼번에(병렬로) 해 둔다 — 하나씩 물으면 꺼진 서버마다 기다림이 쌓인다.
    결과는 ping 캐시(PING_TTL)에 남아 뒤따르는 model_state 가 바로 쓴다."""
    from . import get_llm
    from .openai_compat import OpenAILLM

    servers = []
    for key, prof in get_settings().llm.profiles.items():
        if prof.kind != "server" or prof.provider == "none":
            continue
        m = get_llm(key)
        if isinstance(m, OpenAILLM) and m.status()["state"] == "ready":
            servers.append(m)
    if len(servers) > 1:
        with ThreadPoolExecutor(len(servers)) as ex:
            list(ex.map(lambda m: m.ping(), servers))


def resolve(feature: str, profile: str | None = None) -> tuple[ModelState | None, list[ModelState]]:
    """기능에 쓸 모델: (쓸 수 있는 첫 모델 | None, 살펴본 모델들). profile 을 주면 그 모델부터."""
    from . import chain, task_key

    task = FEATURES.get(feature, (feature, feature, ""))[1]
    start = profile or task_key(task)
    tried: list[ModelState] = []
    for key in chain(start):
        st = model_state(key)
        tried.append(st)
        if st.available:
            return st, tried
    return None, tried


def require(feature: str, profile: str | None = None) -> ModelState:
    """AI 가 꼭 필요한 요청 앞에서 부른다. 쓸 수 있는 모델이 없으면 AIRequired."""
    st, tried = resolve(feature, profile)
    if st is None:
        raise AIRequired(feature, _why(tried))
    return st


def capabilities() -> dict:
    """화면용: 기능별 쓸 수 있는지 · 쓸 모델(name: '모델 · 도는 곳') · 못 쓰는 이유 · 대안. any: AI 기능을 하나라도 쓸 수 있나."""
    from . import model_label, model_name

    warm_pings()
    out: dict[str, dict] = {}
    for feature, (label, _task, alt) in FEATURES.items():
        st, tried = resolve(feature)
        out[feature] = {
            "label": label, "available": st is not None, "alternative": alt,
            "model": asdict(st) | {"name": model_label(f"{st.key}:{model_name(st.key)}")} if st else None,
            "reason": "" if st else _why(tried),
        }
    blocked = [v["label"] for v in out.values() if not v["available"]]
    return {"any": len(blocked) < len(out), "all": not blocked, "blocked": blocked, "features": out,
            "offline": get_settings().app.offline}
