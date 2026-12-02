"""직접 띄운 OpenAI 호환 LLM 서버 어댑터 — /chat/completions (httpx).

  - Baton LLM 서버(llm-server/) · Ollama · vLLM · LM Studio · llama.cpp server
base_url 만 바꾸면 되고, 이 PC 의 서버는 키가 없어도 된다. 서버 프로필(server: true)은 external: auto 로 두어
주소가 이 PC 면 원문 그대로, 다른 PC 면 개인정보를 가명처리해 보낸다(app/llm/__init__.py generate).
외부 상용 AI API 는 잇지 않는다.
"""
from __future__ import annotations

import threading
import time
from urllib.parse import urlsplit

import httpx

from ..settings import FROZEN, HOME_DIR, ROOT_DIR, is_same_pc_url
from .base import LLM, LLMError, LLMResponse, check_shape, parse_json, schema_instruction


LLM_SERVER_PORTS = range(8100, 8110)  # Baton LLM 서버가 자동으로 고르는 번호(llm-server/server/__main__.py)
# 같은 PC 의 LLM 서버가 남기는 번호 파일(실행 파일 하나로 켜면 자료 폴더의 llm-server/data — server_proc.DATA_DIR 와 같은 곳)
LLM_SERVER_PORT_FILE = (HOME_DIR if FROZEN else ROOT_DIR) / "llm-server" / "data" / "port"


def _error_body(resp: httpx.Response) -> tuple[str, str]:
    """오류 응답에서 (메시지, 오류 코드). 보통 {"error": {...}}, 서버에 따라 [{"error": {...}}] 목록으로 준다."""
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:300], ""
    if isinstance(body, list):
        body = body[0] if body else {}
    err = body.get("error", body) if isinstance(body, dict) else body
    if isinstance(err, dict):
        return str(err.get("message") or "")[:500], str(err.get("code") or err.get("status") or err.get("type") or "")
    return str(err)[:500], ""


def _raise_for(resp: httpx.Response, who: str) -> None:
    if resp.status_code < 400:
        return
    detail, code = _error_body(resp)
    if resp.status_code == 401:
        raise LLMError(f"{who} 인증 실패(서버 키 확인 — 다른 PC 의 서버는 그 서버가 만든 키가 필요합니다). {detail}".strip())
    if resp.status_code == 404:
        raise LLMError(f"{who}: 모델 또는 주소를 찾을 수 없습니다. {detail}")
    if resp.status_code == 429:
        raise LLMError(f"{who}: 호출 한도를 넘었습니다. 잠시 후 다시 시도하세요. {detail}")
    raise LLMError(f"{who} 오류({resp.status_code}): {detail}")


PING_TTL = 20.0  # 서버 응답 확인 결과를 이만큼(초) 재사용한다(화면이 자주 물어도 서버를 두드리지 않게)
# 이 PC 의 서버는 켜져 있으면 바로 붙는다 — 꺼진 서버를 2초씩 기다리지 않게 연결만 짧게 본다(Windows 는 거절도 늦게 알려 줌)
SAME_PC_CONNECT = 0.5
_ping_cache: dict[str, tuple[float, bool, str]] = {}
_ping_lock = threading.Lock()


class OpenAILLM(LLM):
    @property
    def who(self) -> str:
        return f"LLM 서버({self.profile.base_url})"

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.profile.api_key}"} if self.profile.api_key else {}

    def status(self) -> dict:
        # 직접 띄운 서버는 다른 PC 에 있어도 오프라인 모드에서 쓴다(폐쇄망의 기관 GPU 서버). 연결은 ping 으로 확인한다.
        if not self.profile.base_url:
            return {"state": "error", "message": "LLM 서버 주소(base_url)가 없습니다."}
        where = "이 PC" if not self.profile.external else "다른 PC"
        return {"state": "ready", "message": f"{where}의 LLM 서버 {self.profile.base_url} (연결은 호출할 때 확인)"}

    def list_models(self, timeout: float | httpx.Timeout = 5.0) -> list[dict]:
        """서버가 제공하는 모델 목록(GET /models). 내 PC LLM 서버는 적합성(fit)·용량 같은 덧붙인 정보도 준다."""
        url = self.profile.base_url.rstrip("/") + "/models"
        try:
            resp = httpx.get(url, headers=self._headers(), timeout=timeout)
        except httpx.HTTPError as e:
            raise LLMError(f"{self.who}에 연결할 수 없습니다: {e}") from e
        _raise_for(resp, self.who)
        rows = resp.json().get("data") or []
        return [r for r in rows if isinstance(r, dict) and r.get("id")]

    def follow_server_port(self) -> None:
        """이 PC 의 Baton LLM 서버는 8100 번을 쓰고 있으면 다음 번호로 켜지고 그 번호를 파일에 남긴다 — 주소를 따라간다.
        다른 PC 의 서버나 번호를 직접 정한 주소(8100~8109 밖)는 건드리지 않는다."""
        url = urlsplit(self.profile.base_url)
        if not self.profile.server or not is_same_pc_url(self.profile.base_url) or url.port not in LLM_SERVER_PORTS:
            return
        try:
            port = int(LLM_SERVER_PORT_FILE.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return
        if port != url.port and port in LLM_SERVER_PORTS:
            self.profile.base_url = url._replace(netloc=f"{url.hostname}:{port}").geturl()

    def ping(self, force: bool = False) -> tuple[bool, str]:
        """로컬·내 PC 서버가 응답하는지(모델 목록을 받아 본다). 결과는 PING_TTL 초 동안 재사용한다."""
        self.follow_server_port()
        key = f"{self.profile.base_url}|{self.profile.api_key[-6:]}"
        now = time.monotonic()
        with _ping_lock:
            hit = _ping_cache.get(key)
        if hit and not force and now - hit[0] < PING_TTL:
            return hit[1], hit[2]
        try:
            same_pc = is_same_pc_url(self.profile.base_url)
            ids = [r["id"] for r in self.list_models(timeout=httpx.Timeout(2.0, connect=SAME_PC_CONNECT if same_pc else 2.0))]
            ok = True
            msg = f"응답함 · 모델 {len(ids)}개"
            if self.profile.model and ids and self.profile.model not in ids:
                ok, msg = False, f"서버에 '{self.profile.model}' 모델이 없습니다(있는 모델: {', '.join(ids[:5])})"
        except LLMError as e:
            ok, msg = False, str(e)
        with _ping_lock:
            _ping_cache[key] = (now, ok, msg)
        return ok, msg

    def generate(self, messages, system="", schema=None, max_tokens=None) -> LLMResponse:
        st = self.status()
        if st["state"] != "ready":
            raise LLMError(st["message"])
        self.follow_server_port()
        who = self.who
        mode = self.profile.json_mode if schema is not None else "none"
        sys_text = system + (schema_instruction(schema) if schema is not None and mode != "json_schema" else "")
        body: dict = {
            "model": self.profile.model,
            "messages": ([{"role": "system", "content": sys_text}] if sys_text else [])
                        + [{"role": m["role"], "content": m["content"]} for m in messages],
        }
        body["max_tokens"] = max_tokens or self.profile.max_tokens
        if self.profile.reasoning_effort:
            body["reasoning_effort"] = self.profile.reasoning_effort
        if self.profile.temperature is not None:
            body["temperature"] = self.profile.temperature
        if mode == "json_schema":
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "output", "schema": schema}}
        elif mode == "json_object":
            body["response_format"] = {"type": "json_object"}

        headers = self._headers()
        url = self.profile.base_url.rstrip("/") + "/chat/completions"
        started = time.perf_counter()
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=httpx.Timeout(self.timeout, connect=10))
        except httpx.HTTPError as e:
            raise LLMError(f"{who}에 연결할 수 없습니다: {e}") from e
        _raise_for(resp, who)
        try:
            payload = resp.json()
        except ValueError as e:
            raise LLMError(f"{who}: JSON 이 아닌 응답입니다: {resp.text[:200]}") from e
        try:
            choice = payload["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"응답 형식을 알 수 없습니다: {str(payload)[:200]}") from e
        if choice.get("finish_reason") == "content_filter":
            raise LLMError("모델이 요청 처리를 거절했습니다(콘텐츠 필터).")
        data = None
        if schema is not None:
            if choice.get("finish_reason") == "length":
                raise LLMError("응답이 출력 한도에서 잘렸습니다.")
            data = check_shape(parse_json(text), schema)
        usage = payload.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}  # 앞부분이 같으면 저절로 캐시에 맞는다(vLLM 등 알려 주는 서버만)
        return LLMResponse(
            text=text, data=data, model=payload.get("model") or self.profile.model,
            input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
            cached_tokens=details.get("cached_tokens") or 0,
            stop_reason=choice.get("finish_reason"), elapsed_ms=int((time.perf_counter() - started) * 1000),
        )
