#!/bin/sh
# Baton-less 실행(macOS · Linux). 처음 한 번은 실행 도구 · 파이썬 · 패키지를 이 폴더의 runtime/ 안에 받고,
# 그 뒤로는 인터넷이 없어도, 폴더째 다른 PC 로 옮겨도 이 파일만 실행하면 켜진다.
#   sh run.sh          이 PC 에서만. Linux 에 NVIDIA GPU 가 있으면 GPU 판으로
#   sh run.sh lan      같은 망의 다른 PC 에서도 접속(주소와 접근 코드를 알려 줌)   sh run.sh cpu   GPU 가 있어도 CPU 로
#   sh run.sh online   인터넷이 되는데 오프라인으로 잘못 판단할 때    sh run.sh offline   인터넷을 쓰지 않음
#   sh run.sh bundle   개인 자료를 뺀 배포용 ZIP 만들기(전산 담당자용)
#   그 밖의 인수는 baton 에 그대로 넘긴다(예: sh run.sh --port 8080). 포트를 쓰고 있으면 다음 번호로 켜고 알린다.
set -e
cd "$(dirname "$0")"
here="$PWD"
export PATH="$here/runtime/tools:$HOME/.local/bin:$PATH"
export UV_CACHE_DIR="$here/runtime/uv-cache" UV_PYTHON_INSTALL_DIR="$here/runtime/python"
export UV_PYTHON_PREFERENCE=only-managed UV_FROZEN=1
GPU_PKG="onnxruntime-gpu[cuda,cudnn]==1.31.0"
device=auto
net=auto
force_offline=
do_bundle=
n=$#
while [ "$n" -gt 0 ]; do
  a="$1"; shift; n=$((n - 1))
  case "$a" in
    bundle) do_bundle=1 ;;
    lan) set -- "$@" --host 0.0.0.0 ;;
    cpu|gpu) device="$a" ;;
    online) net=1 ;;
    offline) net=0; force_offline=1 ;;
    *) set -- "$@" "$a" ;;
  esac
done

get_uv() {
  [ -x runtime/tools/uv ] && return 0
  mkdir -p runtime/tools
  if command -v uv >/dev/null 2>&1; then  # 이 PC 에 있으면 복사해 둔다 — 폴더만으로 켜지게(따로 못 도는 파일이면 받는다)
    if cp "$(command -v uv)" runtime/tools/uv 2>/dev/null && runtime/tools/uv --version >/dev/null 2>&1; then
      return 0
    fi
    rm -f runtime/tools/uv
  fi
  echo "  [준비] 실행 도구(uv) 내려받는 중 ..."
  installer="$(mktemp)"
  curl -LsSf -o "$installer" https://astral.sh/uv/0.13.4/install.sh
  UV_UNMANAGED_INSTALL="$here/runtime/tools" sh "$installer"
  rm -f "$installer"
}

if [ -n "$do_bundle" ]; then
  get_uv
  exec uv run python scripts/make_offline_bundle.py "$@"
fi

# 다른 곳에서 만든 .venv 는 경로가 박혀 있어 쓸 수 없다 — runtime/ 으로 다시 만든다
if [ -d .venv ]; then
  if [ -f .venv/baton_home.txt ]; then
    [ "$(cat .venv/baton_home.txt)" = "$here" ] || rm -rf .venv
  elif ! .venv/bin/python -c "" >/dev/null 2>&1; then
    rm -rf .venv
  fi
fi

reachable() { curl -s -m 4 -o /dev/null -I "$1" >/dev/null 2>&1; }
echo
echo "  Baton-less 업무 인수인계 도우미를 시작합니다. 준비되면 브라우저가 저절로 열립니다. 끝내려면 Ctrl+C."
echo
if [ "$net" = auto ]; then
  if reachable https://pypi.org/simple/; then net=1; else net=0; fi
fi
# 패키지 저장소가 막혀도 AI API 는 열려 있는 기관이 있다
export BATON_NET=ok
if [ "$net" = 0 ]; then
  export BATON_NET=blocked
  if [ -n "$force_offline" ]; then
    export OFFLINE=true BATON_NET=forced
  elif reachable https://api.anthropic.com/ || reachable https://huggingface.co/; then
    export BATON_NET=partial
  else
    export OFFLINE=true
  fi
fi

sync_ok=
if [ -f runtime/ready.txt ]; then
  [ -x .venv/bin/python ] || echo "  이 폴더에 받아 둔 파일로 준비합니다(인터넷이 없어도 됩니다). 이 PC 에서 처음이면 1~2분 걸립니다."
  if UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never uv sync -q; then sync_ok=1; fi
fi
if [ -z "$sync_ok" ]; then
  if [ "$net" = 0 ]; then
    if [ -x .venv/bin/python ]; then
      exec .venv/bin/baton --open "$@"
    fi
    echo "  이 폴더는 아직 준비되지 않았고, 이 PC 는 인터넷에 연결되어 있지 않습니다."
    echo "  인터넷이 되는 PC 에서 이 폴더의 run.sh 를 한 번 실행하고, 창에 [준비 끝] 이 나오면 폴더째 이 PC 로 복사해 다시 실행하세요."
    echo "  기관 프록시를 쓰면 HTTPS_PROXY 를 정한 뒤 다시 실행하세요."
    exit 1
  fi
  [ -f runtime/ready.txt ] || {
    echo "  처음 한 번만 실행에 필요한 파일을 이 폴더 안에 받습니다(몇 분 걸립니다)."
    echo "  다 받고 나면 인터넷이 없어도, 폴더째 다른 PC 로 옮겨도 이 파일만 실행하면 켜집니다."
    echo
  }
  get_uv
  uv sync
  had_llm_venv=; [ -d llm-server/.venv ] && had_llm_venv=1
  uv --directory llm-server sync -q || true  # LLM 서버 패키지도 폴더에 받아 둔다(못 받아도 앱은 켠다)
  [ -n "$had_llm_venv" ] || rm -rf llm-server/.venv
  echo ready > runtime/ready.txt
fi
printf '%s' "$here" > .venv/baton_home.txt
[ "$net" = 1 ] || export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never

export BATON_DEVICE="$device"
if [ "$device" = auto ]; then
  device=cpu
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then device=gpu; fi
fi
if [ "$device" = gpu ]; then
  echo "  NVIDIA GPU 를 찾았습니다. GPU 판 실행 도구를 준비합니다(아직 없으면 약 2GB 를 받습니다)."
  if uv run --no-sync --with "$GPU_PKG" python -c "import onnxruntime" >/dev/null 2>&1; then
    exec uv run --no-sync --with "$GPU_PKG" baton --open "$@"
  fi
  export BATON_GPU=failed
fi
exec uv run --no-sync baton --open "$@"
