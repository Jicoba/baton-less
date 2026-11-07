#!/bin/sh
# Baton-less 실행(macOS · Linux): uv 가 없으면 설치하고, 실행한 뒤 브라우저를 연다.
#   sh run.sh          이 PC 에서만. Linux 에 NVIDIA GPU 가 있으면 GPU 판 런타임으로(이 PC 내장 EXAONE 이 약 7배 빠름)
#   sh run.sh lan      같은 망의 다른 PC 에서도 접속(주소와 접근 코드를 알려 줌)   sh run.sh cpu   GPU 가 있어도 CPU 로
#   sh run.sh online   인터넷이 되는데 오프라인으로 잘못 판단할 때    sh run.sh offline   인터넷을 쓰지 않음
#   sh run.sh bundle   인터넷이 없는 PC 로 옮길 오프라인 꾸러미 만들기
#   그 밖의 인수는 baton 에 그대로 넘긴다(예: sh run.sh --port 8080). 포트를 쓰고 있으면 다음 번호로 켜고 알린다.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
GPU_PKG="onnxruntime-gpu[cuda,cudnn]==1.31.0"
device=auto
net=auto
force_offline=
n=$#
while [ "$n" -gt 0 ]; do
  a="$1"; shift; n=$((n - 1))
  case "$a" in
    bundle) exec uv run python scripts/make_offline_bundle.py "$@" ;;
    lan) set -- "$@" --host 0.0.0.0 ;;
    cpu|gpu) device="$a" ;;
    online) net=1 ;;
    offline) net=0; force_offline=1 ;;
    *) set -- "$@" "$a" ;;
  esac
done
reachable() { curl -s -m 4 -o /dev/null -I "$1" >/dev/null 2>&1; }
if [ -f offline/bundle.txt ]; then  # 오프라인 꾸러미: 실행 도구·파이썬·패키지가 이 폴더 안에 있다
  export PATH="$PWD/offline/tools:$PATH" UV_CACHE_DIR="$PWD/offline/uv-cache" UV_PYTHON_INSTALL_DIR="$PWD/offline/python"
  export UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_DOWNLOADS=never UV_OFFLINE=1 UV_FROZEN=1
fi
if [ "$net" = auto ]; then
  if reachable https://pypi.org/simple/; then net=1; else net=0; fi
fi
if [ "$net" = 0 ]; then
  if [ ! -f offline/bundle.txt ] && [ ! -x .venv/bin/python ]; then
    echo "인터넷에 연결되지 않았고 실행 도구도 아직 없습니다. 인터넷이 되는 같은 종류의 PC 에서 'sh run.sh bundle' 로 만든"
    echo "오프라인 꾸러미를 옮겨 압축을 풀고 실행하세요. 기관 프록시를 쓰면 HTTPS_PROXY 를 정한 뒤 다시 실행하세요."
    exit 1
  fi
  export UV_OFFLINE=1 UV_FROZEN=1
  # 패키지 저장소가 막혀도 AI API 는 열려 있는 기관이 있다
  if [ -n "$force_offline" ] || ! { reachable https://api.anthropic.com/ || reachable https://huggingface.co/; }; then
    export OFFLINE=true
    echo "[안내] 인터넷에 연결되지 않아 오프라인으로 실행합니다(외부 AI API·모델 내려받기 없음). 잘못 판단했으면: sh run.sh online"
  fi
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "[준비] uv(파이썬 실행 도구) 설치 중 ..."
  installer="$(mktemp)"
  curl -LsSf -o "$installer" https://astral.sh/uv/0.13.4/install.sh
  sh "$installer"
  rm -f "$installer"
fi
echo "Baton-less 를 시작합니다. 처음 한 번은 패키지를 준비하느라 몇 분 걸립니다. 끝내려면 Ctrl+C."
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
