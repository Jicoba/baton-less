#!/bin/sh
# Baton-less 실행(macOS · Linux): uv 가 없으면 설치하고, 실행한 뒤 브라우저를 연다.  사용: sh run.sh
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "[준비] uv(파이썬 실행 도구) 설치 중 ..."
  installer="$(mktemp)"
  curl -LsSf -o "$installer" https://astral.sh/uv/0.13.4/install.sh
  sh "$installer"
  rm -f "$installer"
fi
echo "Baton-less 를 시작합니다. 처음 한 번은 패키지를 내려받느라 몇 분 걸립니다. 끝내려면 Ctrl+C."
exec uv run baton --open "$@"
