#!/bin/sh
# Baton LLM 서버 실행(macOS·Linux). 다른 PC 도 쓰게: sh run.sh lan (API 키가 없으면 만들어 주고 접속 주소를 보여 줌)
cd "$(dirname "$0")" || exit 1
root="$(cd .. && pwd)"
export PATH="$root/runtime/tools:$HOME/.local/bin:$PATH"
export UV_CACHE_DIR="$root/runtime/uv-cache" UV_PYTHON_INSTALL_DIR="$root/runtime/python" UV_PYTHON_PREFERENCE=only-managed UV_FROZEN=1
[ -f "$root/runtime/ready.txt" ] && export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never
# 다른 곳에서 만든 .venv 는 경로가 박혀 있어 쓸 수 없다
if [ -f .venv/baton_home.txt ] && [ "$(cat .venv/baton_home.txt)" != "$PWD" ]; then rm -rf .venv; fi
command -v ollama >/dev/null 2>&1 || echo "[주의] Ollama 가 없습니다: https://ollama.com/download"
if ! curl -s -m 2 http://127.0.0.1:11434/api/version >/dev/null 2>&1 && command -v ollama >/dev/null 2>&1; then
  echo "[준비] Ollama 엔진을 켭니다 ..."; (ollama serve >/dev/null 2>&1 &); sleep 3
fi
command -v uv >/dev/null 2>&1 || UV_UNMANAGED_INSTALL="$root/runtime/tools" sh -c 'curl -LsSf https://astral.sh/uv/0.13.4/install.sh | sh'
[ -f .env ] || cp .env.example .env
uv sync -q || exit 1
printf '%s' "$PWD" > .venv/baton_home.txt
open=""
case "${1:-}" in ""|lan) open="--open" ;; esac
exec uv run --no-sync baton-llm "$@" $open
