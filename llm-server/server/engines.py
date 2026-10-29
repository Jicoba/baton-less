"""모델 실행 엔진 어댑터 — 서버 앞단은 엔진을 몰라도 되게 같은 메서드를 제공한다(엔진 비종속).

  OllamaEngine        Ollama(기본). 네이티브 /api/chat 으로 문맥 길이(num_ctx)·JSON 스키마(format)·사고(think)를 정하고
                      응답을 OpenAI chat.completion 형식으로 바꾼다. 모델 받기·불러오기·내리기·지우기도 맡는다.
  OpenAICompatEngine  llama.cpp llama-server · vLLM · LM Studio 같은 OpenAI 호환 엔진(요청을 그대로 넘긴다).
"""
from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator

import httpx


class EngineError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def _now() -> int:
    return int(time.time())


def openai_to_ollama(body: dict, ctx: int, keep_alive: str, think: str = "none") -> dict:
    """OpenAI chat.completions 요청 → Ollama /api/chat 요청."""
    messages = []
    for m in body.get("messages") or []:
        content = m.get("content")
        if isinstance(content, list):  # [{"type": "text", "text": …}] 형식
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        messages.append({"role": m.get("role", "user"), "content": content or ""})
    options: dict = {"num_ctx": ctx}
    max_tokens = body.get("max_completion_tokens") or body.get("max_tokens")
    if max_tokens:
        options["num_predict"] = int(max_tokens)
    for src, dst in (("temperature", "temperature"), ("top_p", "top_p"), ("seed", "seed"),
                     ("frequency_penalty", "frequency_penalty"), ("presence_penalty", "presence_penalty")):
        if body.get(src) is not None:
            options[dst] = body[src]
    if body.get("stop"):
        options["stop"] = body["stop"] if isinstance(body["stop"], list) else [body["stop"]]
    out: dict = {"model": body["model"], "messages": messages, "stream": bool(body.get("stream")), "options": options,
                 "keep_alive": keep_alive}
    fmt = body.get("response_format") or {}
    if fmt.get("type") == "json_schema":
        out["format"] = (fmt.get("json_schema") or {}).get("schema") or "json"
    elif fmt.get("type") == "json_object":
        out["format"] = "json"
    effort = body.get("reasoning_effort")
    if think == "level":
        out["think"] = effort if effort in ("low", "medium", "high") else "low"
    elif think == "toggle":
        out["think"] = bool(effort) and effort not in ("none", "minimal")  # 기본은 끔(빠른 응답)
    return out


def _finish(done_reason: str | None) -> str:
    return "length" if done_reason == "length" else "stop"


def ollama_to_openai(data: dict, model: str) -> dict:
    """Ollama /api/chat 응답 → OpenAI chat.completion. 시간 정보는 x_timings 로 덧붙인다."""
    msg = data.get("message") or {}
    prompt, completion = data.get("prompt_eval_count") or 0, data.get("eval_count") or 0
    gen_ns = data.get("eval_duration") or 0
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:24]}", "object": "chat.completion", "created": _now(), "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": msg.get("content") or ""},
                     "finish_reason": _finish(data.get("done_reason"))}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion},
        "x_timings": {"load_ms": round((data.get("load_duration") or 0) / 1e6),
                      "prompt_ms": round((data.get("prompt_eval_duration") or 0) / 1e6),
                      "generate_ms": round(gen_ns / 1e6),
                      "tokens_per_s": round(completion / (gen_ns / 1e9), 1) if gen_ns else None},
    }


class OllamaEngine:
    name = "ollama"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: float = 600.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport: httpx.AsyncBaseTransport | None = None  # 시험에서 가짜 응답을 끼운다
        self._caps: dict[str, set[str]] = {}

    async def capabilities(self, model: str) -> set[str]:
        """모델이 지원하는 기능(completion · thinking · tools …). 사고 모델은 think 를 정해 보내야 본문이 비지 않는다."""
        if model not in self._caps:
            try:
                async with self._client(15) as c:
                    r = await c.post("/api/show", json={"model": model})
                self._caps[model] = set(r.json().get("capabilities") or []) if r.status_code == 200 else set()
            except (httpx.HTTPError, ValueError):
                return set()
        return self._caps[model]

    async def think_mode(self, model: str, declared: str) -> str:
        """카탈로그에 적은 사고 방식이 없으면 모델 정보로 정한다(사고 모델은 기본으로 끈다 — 빠른 응답·출력 한도 보호)."""
        if declared != "none":
            return declared
        return "toggle" if "thinking" in await self.capabilities(model) else "none"

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=httpx.Timeout(timeout or self.timeout, connect=5),
                                 transport=self.transport)

    async def _get(self, path: str) -> dict:
        try:
            async with self._client(10) as c:
                r = await c.get(path)
        except httpx.HTTPError as e:
            raise EngineError(f"Ollama({self.base_url})에 연결할 수 없습니다 — Ollama 가 켜져 있는지 확인하세요: {e}", 503) from e
        if r.status_code >= 400:
            raise EngineError(f"Ollama 오류({r.status_code}): {r.text[:200]}")
        return r.json()

    async def version(self) -> str:
        return (await self._get("/api/version")).get("version", "")

    async def installed(self) -> dict[str, dict]:
        return {m["name"]: m for m in (await self._get("/api/tags")).get("models") or []}

    async def running(self) -> dict[str, dict]:
        return {m["name"]: m for m in (await self._get("/api/ps")).get("models") or []}

    async def chat(self, body: dict, ctx: int, keep_alive: str, think: str = "none") -> dict:
        req = openai_to_ollama({**body, "stream": False}, ctx, keep_alive, think)
        try:
            async with self._client() as c:
                r = await c.post("/api/chat", json=req)
        except httpx.TimeoutException as e:
            raise EngineError("모델 응답 시간이 초과되었습니다.", 504) from e
        except httpx.HTTPError as e:
            raise EngineError(f"Ollama 에 연결할 수 없습니다: {e}", 503) from e
        if r.status_code == 404:
            raise EngineError(f"Ollama 에 '{body['model']}' 모델이 없습니다(먼저 받으세요).", 404)
        if r.status_code >= 400:
            raise EngineError(f"Ollama 오류({r.status_code}): {r.text[:300]}")
        return ollama_to_openai(r.json(), body["model"])

    async def chat_stream(self, body: dict, ctx: int, keep_alive: str, think: str = "none") -> AsyncIterator[str]:
        """OpenAI 스트리밍(SSE) 조각을 만든다: data: {chat.completion.chunk} … data: [DONE]"""
        req = openai_to_ollama({**body, "stream": True}, ctx, keep_alive, think)
        cid, model = f"chatcmpl-{uuid.uuid4().hex[:24]}", body["model"]

        def chunk(delta: dict, finish: str | None = None, usage: dict | None = None) -> str:
            row = {"id": cid, "object": "chat.completion.chunk", "created": _now(), "model": model,
                   "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            if usage:
                row["usage"] = usage
            return f"data: {json.dumps(row, ensure_ascii=False)}\n\n"

        try:
            async with self._client() as c, c.stream("POST", "/api/chat", json=req) as r:
                if r.status_code >= 400:
                    raise EngineError(f"Ollama 오류({r.status_code}): {(await r.aread())[:300]!r}", r.status_code)
                yield chunk({"role": "assistant", "content": ""})
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if text := (data.get("message") or {}).get("content"):
                        yield chunk({"content": text})
                    if data.get("done"):
                        p, g = data.get("prompt_eval_count") or 0, data.get("eval_count") or 0
                        yield chunk({}, _finish(data.get("done_reason")),
                                    {"prompt_tokens": p, "completion_tokens": g, "total_tokens": p + g})
        except httpx.HTTPError as e:
            raise EngineError(f"Ollama 에 연결할 수 없습니다: {e}", 503) from e
        yield "data: [DONE]\n\n"

    async def pull(self, model: str) -> AsyncIterator[dict]:
        """모델 받기 진행 상황: {"status", "completed", "total"} …"""
        async with self._client(None) as c, c.stream("POST", "/api/pull", json={"model": model, "stream": True}) as r:
            if r.status_code >= 400:
                raise EngineError(f"모델 받기 실패({r.status_code}): {(await r.aread())[:300]!r}", r.status_code)
            async for line in r.aiter_lines():
                if line.strip():
                    row = json.loads(line)
                    if row.get("error"):
                        raise EngineError(f"모델 받기 실패: {row['error']}")
                    yield row

    async def load(self, model: str, ctx: int, keep_alive: str) -> dict:
        """모델을 GPU·메모리에 미리 올린다(첫 요청 지연을 없앤다)."""
        async with self._client() as c:
            r = await c.post("/api/generate", json={"model": model, "prompt": "", "keep_alive": keep_alive,
                                                     "options": {"num_ctx": ctx}})
        if r.status_code >= 400:
            raise EngineError(f"불러오기 실패({r.status_code}): {r.text[:300]}", r.status_code)
        return r.json()

    async def unload(self, model: str) -> None:
        async with self._client(60) as c:
            await c.post("/api/generate", json={"model": model, "prompt": "", "keep_alive": 0})

    async def delete(self, model: str) -> None:
        async with self._client(60) as c:
            r = await c.request("DELETE", "/api/delete", json={"model": model})
        if r.status_code >= 400:
            raise EngineError(f"지우기 실패({r.status_code}): {r.text[:200]}", r.status_code)


class OpenAICompatEngine:
    """llama-server · vLLM · LM Studio 등. 모델 관리는 그 엔진에서 하고, 여기서는 목록·호출만 넘긴다."""
    name = "openai"

    def __init__(self, base_url: str, api_key: str = "", timeout: float = 600.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.transport: httpx.AsyncBaseTransport | None = None

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        return httpx.AsyncClient(base_url=self.base_url, headers=headers, transport=self.transport,
                                 timeout=httpx.Timeout(timeout or self.timeout, connect=5))

    async def version(self) -> str:
        return "openai-compatible"

    async def think_mode(self, model: str, declared: str) -> str:
        return declared

    async def installed(self) -> dict[str, dict]:
        try:
            async with self._client(10) as c:
                r = await c.get("/models")
        except httpx.HTTPError as e:
            raise EngineError(f"엔진({self.base_url})에 연결할 수 없습니다: {e}", 503) from e
        return {m["id"]: {"name": m["id"], "size": 0} for m in r.json().get("data") or []}

    async def running(self) -> dict[str, dict]:
        return {}

    async def chat(self, body: dict, ctx: int, keep_alive: str, think: str = "none") -> dict:
        async with self._client() as c:
            r = await c.post("/chat/completions", json={**body, "stream": False})
        if r.status_code >= 400:
            raise EngineError(f"엔진 오류({r.status_code}): {r.text[:300]}", r.status_code)
        return r.json()

    async def chat_stream(self, body: dict, ctx: int, keep_alive: str, think: str = "none") -> AsyncIterator[str]:
        async with self._client() as c, c.stream("POST", "/chat/completions", json={**body, "stream": True}) as r:
            async for line in r.aiter_lines():
                if line.strip():
                    yield line + "\n\n"

    async def pull(self, model: str):
        raise EngineError("이 엔진은 모델 받기를 지원하지 않습니다(엔진에서 직접 받으세요).", 400)
        yield {}  # pragma: no cover

    async def load(self, model: str, ctx: int, keep_alive: str) -> dict:
        return {}

    async def unload(self, model: str) -> None:
        return None

    async def delete(self, model: str) -> None:
        raise EngineError("이 엔진은 모델 지우기를 지원하지 않습니다.", 400)
