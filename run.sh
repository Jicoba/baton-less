#!/bin/sh
# Baton-less 실행(macOS · Linux): uv 가 없으면 설치하고, 실행한 뒤 브라우저를 연다.
#   sh run.sh          이 PC 에서만. Linux 에 NVIDIA GPU 가 있으면 GPU 판 런타임으로(이 PC 내장 EXAONE 이 약 7배 빠름)
#   sh run.sh lan      같은 망의 다른 PC 에서도 접속          sh run.sh cpu   GPU 가 있어도 CPU 로
#   그 밖의 인수는 baton 에 그대로 넘긴다(예: sh run.sh --port 8080)
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
GPU_PKG="onnxruntime-gpu[cuda,cudnn]==1.31.0"
device=auto
n=$#
while [ "$n" -gt 0 ]; do
  a="$1"; shift; n=$((n - 1))
  case "$a" in
    lan) set -- "$@" --host 0.0.0.0 ;;
    cpu|gpu) device="$a" ;;
    *) set -- "$@" "$a" ;;
  esac
done
if ! command -v uv >/dev/null 2>&1; then
  echo "[준비] uv(파이썬 실행 도구) 설치 중 ..."
  installer="$(mktemp)"
  curl -LsSf -o "$installer" https://astral.sh/uv/0.13.4/install.sh
  sh "$installer"
  rm -f "$installer"
fi
echo "Baton-less 를 시작합니다. 처음 한 번은 패키지를 내려받느라 몇 분 걸립니다. 끝내려면 Ctrl+C."
if [ "$device" = auto ]; then
  device=cpu
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then device=gpu; fi
fi
if [ "$device" = gpu ]; then
  echo "NVIDIA GPU 로 실행합니다(처음 한 번 GPU 판 런타임 약 2GB 내려받기). GPU 없이: sh run.sh cpu"
  if uv run --with "$GPU_PKG" python -c "import onnxruntime"; then
    exec uv run --with "$GPU_PKG" baton --open "$@"
  fi
  echo "[안내] GPU 판 런타임을 준비하지 못해 CPU 로 실행합니다."
fi
exec uv run baton --open "$@"
