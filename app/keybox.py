"""제공 키: 운영자가 미리 넣어 둔 상용 API 키(Claude · ChatGPT · Gemini)를 암호화한 파일과, 그것을 여는 코드.

- 저장소에는 암호문(app/provided_keys.json)과 여는 코드(맨 위 제공키_코드.txt)가 있다. 코드를 아는 사람은 키를 꺼낼 수 있으므로
  저장소를 받는 사람에게만 열고, 기간이 끝나면 API 콘솔에서 키를 지운다.
- 사용자가 화면 [AI 설정]에 코드를 넣으면 .env 의 BATON_PROVIDED_CODE 에 저장하고, 앱이 켜질 때마다 열어
  키가 비어 있는 API 자리에만 이 실행의 환경변수로 둔다(키를 파일로 풀어 쓰지 않는다). 내 키를 넣으면 늘 내 키를 쓴다.
- 파일에 적힌 마지막 날(until, 한국 시각 그날까지)이 지나면 열지 않는다. until 은 암호의 인증 범위에 들어 있어 고칠 수 없다.
- no_credit: 운영자의 선불 크레딧이 떨어진 키 이름들(암호 밖의 안내용 표시). 그 API 는 제공 키로 부르지 않고 화면에 '크레딧 없음'으로 보인다.
  충전하면 파일에서 이름을 지운다(암호를 다시 만들 필요 없음). 내 키를 넣은 API 는 상관없다.
- 암호: scrypt(코드) → AES-256-GCM. 만들기·바꾸기: uv run python scripts/seal_keys.py (운영자 PC 의 .env 에서 읽음)
보내는 글은 내 키로 보낼 때와 똑같이 개인정보를 가명처리한다(app/llm generate).
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os

from .settings import ROOT_DIR

FILE = ROOT_DIR / "app" / "provided_keys.json"
CODE_ENV = "BATON_PROVIDED_CODE"
NAMES = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")
KST = dt.timezone(dt.timedelta(hours=9))
SCRYPT_N = 2 ** 15

_state: dict = {"keys": {}, "until": "", "error": ""}


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.b64decode(s.encode())


def normalize(code: str) -> str:
    """띄어쓰기 · 붙임표 · 대소문자는 가리지 않는다(메일에서 옮겨 적을 때)."""
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def _key(code: str, salt: bytes, n: int) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    return Scrypt(salt=salt, length=32, n=n, r=8, p=1).derive(normalize(code).encode())


def _aad(blob: dict) -> bytes:
    return json.dumps({"v": blob["v"], "until": blob["until"], "names": blob["names"]}, sort_keys=True).encode()


def seal(keys: dict[str, str], code: str, until: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    dt.date.fromisoformat(until)  # 날짜 모양 확인
    salt, nonce = os.urandom(16), os.urandom(12)
    blob = {"v": 1, "until": until, "names": sorted(keys), "kdf": "scrypt", "n": SCRYPT_N, "salt": _b64(salt), "nonce": _b64(nonce)}
    plain = json.dumps(keys).encode()
    blob["ct"] = _b64(AESGCM(_key(code, salt, SCRYPT_N)).encrypt(nonce, plain, _aad(blob)))
    return blob


def open_blob(blob: dict, code: str) -> dict[str, str]:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not normalize(code):
        raise ValueError("코드를 넣으세요.")
    try:
        key = _key(code, _unb64(blob["salt"]), int(blob["n"]))
        plain = AESGCM(key).decrypt(_unb64(blob["nonce"]), _unb64(blob["ct"]), _aad(blob))
    except (InvalidTag, KeyError, ValueError) as e:
        raise ValueError("코드가 맞지 않습니다(제공키_코드.txt 의 코드를 그대로 넣으세요).") from e
    return {k: v for k, v in json.loads(plain).items() if k in NAMES and v}


def _read() -> dict | None:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _expired(until: str) -> bool:
    try:
        return dt.datetime.now(KST).date() > dt.date.fromisoformat(until)
    except ValueError:
        return True


def in_use(name: str) -> bool:
    """이 API 가 지금 제공 키로 돌고 있는가(내 키를 넣었으면 아니다)."""
    keys = _state["keys"]
    return bool(name) and name in keys and os.environ.get(name) == keys[name]


def no_credit() -> list[str]:
    """운영자 크레딧이 떨어져 제공 키로는 쓸 수 없는 키 이름들(provided_keys.json 의 no_credit)."""
    names = (_read() or {}).get("no_credit") or []
    return [n for n in NAMES if n in names]


def usable_names() -> list[str]:
    """제공 키로 실제로 쓸 수 있는 키 이름들(파일에 들어 있고 크레딧이 남은 것)."""
    blob, dry = _read() or {}, set(no_credit())
    return [n for n in NAMES if n in (blob.get("names") or []) and n not in dry]


def info() -> dict:
    blob = _read()
    until = (blob or {}).get("until", "")
    days = None
    if until:
        try:
            days = (dt.date.fromisoformat(until) - dt.datetime.now(KST).date()).days
        except ValueError:
            pass
    return {"available": blob is not None, "until": until, "days_left": days, "expired": bool(until) and _expired(until),
            "unlocked": bool(_state["keys"]), "names": [n for n in NAMES if in_use(n)],
            "offered": list((blob or {}).get("names") or []), "no_credit": no_credit(), "usable": usable_names(),
            "error": _state["error"]}


def apply() -> list[str]:
    """앱이 켜질 때: .env 의 코드로 열어 비어 있는 키 자리만 채운다. 실패해도 앱은 그대로 켜진다(화면에 까닭)."""
    code = os.environ.get(CODE_ENV, "")
    blob = _read()
    _state["error"] = ""
    if not code or blob is None:
        return []
    if _expired(blob.get("until", "")):
        _state.update(keys={}, error=f"제공 키는 {blob.get('until')} 까지였습니다 — 내 API 키를 넣어 쓰세요.")
        return []
    try:
        keys = open_blob(blob, code)
    except ValueError as e:
        _state.update(keys={}, error=str(e))
        return []
    _state.update(keys=keys, until=blob["until"])
    filled = []
    for name, value in keys.items():
        if not os.environ.get(name) or os.environ.get(name) == value:
            os.environ[name] = value
            filled.append(name)
    return filled


def unlock(code: str) -> list[str]:
    """화면에서 코드를 넣었을 때: 맞는지 보고 .env 에 코드를 저장한 뒤 키 자리를 채운다."""
    from . import envfile

    blob = _read()
    if blob is None:
        raise ValueError("이 설치본에는 제공 키 파일이 없습니다.")
    if _expired(blob.get("until", "")):
        raise ValueError(f"제공 키는 {blob.get('until')} 까지였습니다 — 내 API 키를 넣어 쓰세요.")
    open_blob(blob, code)  # 틀리면 ValueError
    envfile.set_value(CODE_ENV, normalize(code))
    return apply()


def lock() -> list[str]:
    """제공 키 끄기: 코드를 지우고, 제공 키로 채웠던 자리를 비운다(내가 넣은 키는 그대로)."""
    from . import envfile

    names = [n for n in NAMES if in_use(n)]
    for n in names:
        os.environ.pop(n, None)
    _state.update(keys={}, error="")
    envfile.set_value(CODE_ENV, "")
    return names
