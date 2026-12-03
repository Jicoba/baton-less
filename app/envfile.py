"""화면 [설정]에서 넣은 서버 키(다른 PC 의 LLM 서버 키)와 설정을 .env 에 저장한다(키는 .env 에만 둔다 — 저장소·DB 에 남기지 않는다).

저장하면 바로 이 프로세스의 환경변수에도 넣어, 앱을 다시 켜지 않아도 그 키로 호출한다.
화면에는 키 값을 돌려주지 않고 '설정됨 · 끝 4자리'만 보여 준다.
"""
from __future__ import annotations

import os
import re
import threading

from .settings import HOME_DIR, get_settings

ENV_PATH = HOME_DIR / ".env"  # 저장소 루트(실행 파일이면 실행기가 정한 자료 폴더)
_lock = threading.Lock()
_VALUE = re.compile(r"^[\x21-\x7e]{1,400}$")  # 공백·줄바꿈 없는 보이는 글자만(한글이 섞인 키는 HTTP 헤더를 만들다 죽는다)
_CODE_VALUE = re.compile(r"^\S{1,400}$")  # 접근 코드는 한글도 된다
CODE_NAMES = {"APP_ACCESS_CODE", "APP_ADMIN_CODE"}


def key_names() -> dict[str, list[str]]:
    """화면에서 넣을 수 있는 키 이름 → 그 키를 쓰는 모델 이름들(config.yaml 의 api_key_env)."""
    s = get_settings()
    out: dict[str, list[str]] = {}
    for prof in [*s.llm.profiles.values(), *s.embedding.profiles.values()]:
        if prof.api_key_env:
            out.setdefault(prof.api_key_env, []).append(prof.label or prof.api_key_env)
    return out


def masked(name: str) -> str:
    v = os.environ.get(name, "")
    return f"설정됨 · …{v[-4:]}" if len(v) >= 8 else ("설정됨" if v else "")


# 키가 아닌데 화면에서 바꿀 수 있는 설정(내 PC LLM 서버 주소·모델 · 접근 코드 · 관리자 코드 · 같은 망 공유). 값 형식은 화면 API 에서 따로 검사한다.
SETTING_NAMES = {"BATON_LLM_URL", "BATON_LLM_MODEL", "APP_ACCESS_CODE", "APP_ADMIN_CODE", "APP_HOST"}


def set_value(name: str, value: str) -> None:
    """name=value 를 .env 에 쓴다(있으면 바꾸고 없으면 덧붙임). 빈 값이면 지운다."""
    if name not in key_names() and name not in SETTING_NAMES:
        raise ValueError("config.yaml 에 없는 키 이름입니다.")
    value = (value or "").strip()
    if value and not (_CODE_VALUE if name in CODE_NAMES else _VALUE).match(value):
        raise ValueError("값 형식이 올바르지 않습니다(공백·줄바꿈 없이 붙여 넣으세요).")
    with _lock:
        lines = ENV_PATH.read_text(encoding="utf-8-sig").splitlines() if ENV_PATH.exists() else []
        pattern = re.compile(rf"^\s*{re.escape(name)}\s*=")
        out, done = [], False
        for line in lines:
            if pattern.match(line):
                if not done:
                    out.append(f"{name}={value}")
                    done = True
                continue
            out.append(line)
        if not done:
            out.append(f"{name}={value}")
        ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
        ENV_PATH.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")
        if value:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)
