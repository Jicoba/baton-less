"""누가 들어올 수 있는지: 접근 코드 · 관리자 코드.

  일반 사용자  APP_ACCESS_CODE 를 정하면 모든 API 에 코드가 필요하다(운영자가 알려 준 사람만 들어온다).
               비어 있으면 코드 없이 쓴다 — 자기 PC 에서 혼자 켠 경우. 같은 망으로 여는 `run.bat lan` 은 코드를 만들어 준다.
  관리자       관리자 화면(/api/admin/*)은 읽기까지 늘 코드가 필요하다. 운영자 전용 — 메뉴에 없고 주소(/admin)로만 들어온다.
               APP_ADMIN_CODE 를 정하면 그 값, 비우면 내장 코드. 저장소는 접속자도 받을 수 있으므로 내장 코드는 해시만 둔다.
  AI 설정      모델·API 키를 바꾸는 요청(/api/llm · /api/settings/)은 관리자이거나 이 PC 에서 직접 연 브라우저만.
               자기 PC 주인은 .env 도 고칠 수 있으므로 자기 PC 에서 키를 넣을 때 코드를 묻지 않는다.

쿠키는 설치마다 다른 비밀값으로 서명한 코드의 해시다. 코드를 바꾸면 전에 들어온 사람은 다시 넣어야 하고, 쿠키로 코드를 맞혀 볼 수 없다
(그냥 해시면 틀림 횟수 제한을 거치지 않고 쿠키만 바꿔 가며 시험할 수 있고, 기본 코드의 쿠키는 누구나 계산할 수 있다).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import time
from urllib.parse import urlsplit

from fastapi import Request

from . import state
from .settings import get_settings

COOKIE = "baton_access"
ADMIN_COOKIE = "baton_admin"
_ADMIN_SALT = bytes.fromhex("7dca0d2314d4c951828146c2232e0d41")
ADMIN_DIGEST = "cda27d39df46bfe4baaa5e60d305efcd58c79874015ba90fc2eaf4236a9fdd5e15d976b1f91e835099c36c88ee585a29703020f9fc3bf9345248e4ce98a7c14e"
_LOOPBACK = {"127.0.0.1", "::1"}
_LOOPBACK_NAMES = {"127.0.0.1", "::1", "localhost"}
MAX_FAILS = 5     # 한 사람이 코드를 이만큼 틀리면
MAX_FAILS_ADDR = 50  # 한 주소(프록시 뒤면 모두가 같은 주소)에서 이만큼 틀리면
LOCK_SEC = 60     # 이 시간 동안 받지 않는다(코드를 차례로 넣어 보는 것을 막는다)
SECRET_KEY = "auth.secret"  # app_settings: 쿠키 서명용(서버 여러 대가 같은 값을 쓰도록 DB 에 둔다)
_fails: dict[str, tuple[int, float]] = {}
_secret = ""


def _signing_key() -> bytes:
    global _secret
    if not _secret:
        saved = state.get_value(SECRET_KEY) if state.enabled() else None
        _secret = saved or secrets.token_hex(32)
        if not saved and state.enabled():
            state.set_value(SECRET_KEY, _secret)
    return _secret.encode()


def token(code: str, kind: str = "baton") -> str:
    return hmac.new(_signing_key(), f"{kind}:{code}".encode(), hashlib.sha256).hexdigest()


def code_matches(given: str, code: str) -> bool:
    return hmac.compare_digest(given.encode(), code.encode())


def _digest(code: str) -> str:
    return hashlib.scrypt(code.encode(), salt=_ADMIN_SALT, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024).hex()


def admin_code_ok(given: str) -> bool:
    """넣은 코드가 맞는가: APP_ADMIN_CODE 를 정했으면 그 값, 아니면 내장 코드."""
    code = get_settings().app.admin_code
    return code_matches(given, code) if code else hmac.compare_digest(_digest(given), ADMIN_DIGEST)


def admin_token() -> str:
    return token(get_settings().app.admin_code or ADMIN_DIGEST, "admin")


def same_pc(request: Request) -> bool:
    """이 PC 의 브라우저가 127.0.0.1 로 직접 연 요청인가. 터널·프록시를 거치면 주소(Host)가 달라 여기에 들지 않는다."""
    client = request.client.host if request.client else ""
    if client not in _LOOPBACK or request.headers.get("x-forwarded-for"):
        return False
    return (request.url.hostname or "") in _LOOPBACK_NAMES


def cross_site(request: Request) -> bool:
    """다른 사이트의 페이지가 브라우저를 시켜 보낸 바꾸는 요청인가(CSRF). 이 PC 에서 코드 없이 쓰면 쿠키가 없어도 들어오므로
    아무 웹페이지나 127.0.0.1 로 파일 올리기·작업 시작을 보낼 수 있다. 브라우저는 POST·PUT·DELETE 에 Origin 을 붙이고,
    프로그램(baton stop · 시험 · curl)은 붙이지 않는다."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return request.headers.get("sec-fetch-site") == "cross-site"
    hosts = {h.split(",")[0].strip().lower() for h in (request.headers.get("host"), request.headers.get("x-forwarded-host")) if h}
    return urlsplit(origin).netloc.lower() not in hosts  # 'null'(sandbox 쪽)도 다른 곳으로 본다


def rebound(request: Request) -> bool:
    """이 PC 에만 열고(127.0.0.1) 코드 없이 쓰는데 도메인 이름으로 들어온 요청인가(DNS 리바인딩: 남의 사이트가 자기 이름을
    127.0.0.1 로 바꿔 화면처럼 자료를 읽는다). 이 PC 의 브라우저는 127.0.0.1·localhost 로 연다."""
    s = get_settings().app
    if s.access_code or s.host not in _LOOPBACK_NAMES:
        return False
    name = (request.url.hostname or "").lower().rstrip(".")
    if "." not in name or name in _LOOPBACK_NAMES or name.endswith(".localhost"):
        return False
    try:
        ipaddress.ip_address(name)
        return False
    except ValueError:
        return True


def has_access(request: Request) -> bool:
    code = get_settings().app.access_code
    return not code or request.cookies.get(COOKIE) == token(code)


def is_admin(request: Request) -> bool:
    return request.cookies.get(ADMIN_COOKIE) == admin_token()


def can_change_settings(request: Request) -> bool:
    """AI 설정(모델·API 키)을 바꿀 수 있는가: 관리자이거나 이 PC 에서 직접 연 브라우저."""
    return is_admin(request) or same_pc(request)


def _keys(request: Request) -> list[tuple[str, int]]:
    """틀림을 세는 곳: 사람별(프록시가 붙인 마지막 주소까지) · 주소별. 프록시 뒤에서는 모두의 주소가 같아, 주소로만 세면
    한 사람의 오타로 접속자 전원이 막힌다. 전달 헤더는 꾸밀 수 있으므로 주소별 상한을 함께 둔다."""
    addr = request.client.host if request.client else ""
    hop = (request.headers.get("x-forwarded-for") or "").rsplit(",", 1)[-1].strip()
    return [(f"{addr}|{hop}", MAX_FAILS), (addr, MAX_FAILS_ADDR)]


def locked_seconds(request: Request) -> int:
    """코드를 너무 많이 틀려 막혀 있으면 남은 초, 아니면 0."""
    left = max(_fails.get(key, (0, 0.0))[1] for key, _ in _keys(request)) - time.monotonic()
    return int(left) + 1 if left > 0 else 0


def note_failure(request: Request) -> None:
    if len(_fails) > 2000:  # 오래 켜 둔 공개 서버에서 끝없이 늘지 않게
        _fails.clear()
    for key, limit in _keys(request):
        count = _fails.get(key, (0, 0.0))[0] + 1
        _fails[key] = (0, time.monotonic() + LOCK_SEC) if count >= limit else (count, 0.0)


def note_success(request: Request) -> None:
    _fails.pop(_keys(request)[0][0], None)
