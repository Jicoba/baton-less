"""오프라인 꾸러미 만들기: 인터넷이 없는 PC 에서 압축만 풀고 run.bat 으로 켜지는 ZIP 하나를 만든다(run.bat bundle).

인터넷이 되는, 옮길 PC 와 같은 종류(Windows 64비트 등)의 PC 에서 실행한다. 꾸러미에 들어가는 것:
  저장소 파일(git 이 관리하는 것만 — .env · data · test_data · 개인 자료는 들어가지 않는다)
  offline/tools/    실행 도구 uv
  offline/python/   파이썬(.python-version)
  offline/uv-cache/ 패키지(앱 + LLM 서버) — 내장 PostgreSQL 포함
  data/models/      검색(임베딩) 모델 · OCR 모델(그리고 --llm 으로 고른 이 PC 모델)

사용법:
  run.bat bundle
  run.bat bundle --llm exaone3.5-2.4b --embed kure-v1   # 이 PC 에서 돌릴 AI 도 넣기(크기가 커진다)
  run.bat bundle --gpu                                  # NVIDIA GPU 판 런타임도 넣기(약 2GB 더)

Ollama(LLM 서버 엔진)와 그 모델은 설치 프로그램이 따로라 넣지 않는다 — 폐쇄망에서 큰 모델이 필요하면 설치 파일과 모델 폴더를 따로 옮긴다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GPU_PKG = "onnxruntime-gpu[cuda,cudnn]==1.31.0"
NEVER = (".env", "data/", "test_data/", "gitignore file/", "기본사항 정리.md", "offline/", "dist/")
DEV_ONLY = (".claude/", ".trail/", ".codebase-memory/", "llm-server/.codebase-memory/")


def tracked_files() -> list[str]:
    """git 이 관리하는 파일과 새 파일(무시 목록 제외). 비밀값·실제 업무자료는 무시 목록이라 여기에 들지 않는다."""
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, capture_output=True, check=True)
    files = [f for f in out.stdout.decode("utf-8").split("\0") if f]
    bad = [f for f in files if f == ".env" or f.startswith(NEVER[1:])]
    if bad:
        sys.exit(f"꾸러미에 넣으면 안 되는 파일이 저장소 목록에 있습니다: {bad[:5]}")
    return [f for f in files if not f.startswith(DEV_ONLY)]


def run(cmd: list[str], cwd: Path, env: dict) -> None:
    print("  $ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def long_path(path: Path) -> Path:
    """윈도 경로 제한(260자)을 넘겨 다룬다: 패키지에 이름이 아주 긴 파일이 있어(anthropic SDK) 깊은 폴더에서는 일반 경로로 지우거나 읽지 못한다.
    uv 는 만들 수 있으므로 반쯤 남은 가상환경이 되고, 받는 쪽 uv 가 이를 거부한다."""
    return Path("\\\\?\\" + str(path.resolve())) if sys.platform == "win32" else path


def remove_tree(path: Path) -> None:
    for _ in range(5):  # 방금 끝난 프로세스·백신이 잠깐 잡고 있을 수 있다
        shutil.rmtree(long_path(path), ignore_errors=True)
        if not long_path(path).exists():
            return
        time.sleep(1)
    sys.exit(f"지우지 못했습니다: {path}")


def size_mb(path: Path) -> int:
    return sum(f.stat().st_size for f in long_path(path).rglob("*") if f.is_file()) // 2**20


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="오프라인 꾸러미 만들기")
    ap.add_argument("--out", type=Path, default=ROOT / "dist", help="만들 곳(기본 dist/)")
    ap.add_argument("--embed", default="e5-small", help="넣을 임베딩 모델(기본 e5-small — 데모 벡터와 같은 모델)")
    ap.add_argument("--ocr", default="fast", choices=["fast", "accurate", "none"], help="넣을 OCR 모델")
    ap.add_argument("--llm", action="append", default=[], help="넣을 이 PC 모델(config.yaml 의 프로필, 여러 번 가능)")
    ap.add_argument("--gpu", action="store_true", help="NVIDIA GPU 판 런타임도 넣기(약 2GB)")
    ap.add_argument("--no-zip", action="store_true", help="ZIP 으로 묶지 않고 폴더만 만든다")
    args = ap.parse_args()

    uv = shutil.which("uv")
    if not uv:
        sys.exit("실행 도구 uv 를 찾지 못했습니다.")
    system = {"Windows": "win", "Darwin": "mac", "Linux": "linux"}.get(platform.system(), platform.system().lower())
    name = f"Baton-less-offline-{system}{'64' if platform.machine().endswith('64') else ''}"
    dest = args.out.resolve() / name
    if dest.exists():
        remove_tree(dest)
    dest.mkdir(parents=True)

    print(f"1/5 저장소 파일 복사 → {dest}", flush=True)
    files = tracked_files()
    for rel in files:
        src = ROOT / rel
        if src.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / rel)

    print("2/5 실행 도구 · 파이썬 · 패키지 모으기(몇 분 걸립니다)", flush=True)
    tools = dest / "offline" / "tools"
    tools.mkdir(parents=True)
    shutil.copy2(uv, tools / Path(uv).name)
    env = os.environ | {"UV_CACHE_DIR": str(dest / "offline" / "uv-cache"), "UV_PYTHON_INSTALL_DIR": str(dest / "offline" / "python"),
                        "UV_PYTHON_PREFERENCE": "only-managed", "UV_LINK_MODE": "copy", "UV_NO_PROGRESS": "1"}
    python_version = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    run([uv, "python", "install", python_version], dest, env)
    run([uv, "sync", "--frozen"], dest, env)
    run([uv, "sync", "--frozen"], dest / "llm-server", env)
    if args.gpu:
        run([uv, "run", "--frozen", "--with", GPU_PKG, "python", "-c", "import onnxruntime"], dest, env)

    print("3/5 모델 받기", flush=True)
    model_env = env | {"MODELS_DIR": str(dest / "data" / "models"), "DATA_DIR": str(dest / "data"), "LOAD_DEMO": "false"}
    baton = [uv, "run", "--frozen", "baton"]
    run([*baton, "download-model", args.embed], dest, model_env)
    if args.ocr != "none":
        code = f"from app import ocr; from app import state; state.disable(); ocr.download({args.ocr!r}); print('  OCR 모델 준비 완료')"
        run([uv, "run", "--frozen", "python", "-c", code], dest, model_env)
    for key in args.llm:
        run([*baton, "download-llm", key], dest, model_env)

    print("4/5 정리", flush=True)
    # 가상환경은 경로가 박혀 있어 옮길 수 없다 — 받는 쪽에서 꾸러미로 다시 만든다
    for leftover in (dest / ".venv", dest / "llm-server" / ".venv", dest / "data" / "pg"):
        remove_tree(leftover)
    if args.embed != "e5-small":  # 꾸러미에 든 모델을 쓰게 한다(받는 쪽은 내려받지 못한다)
        (dest / ".env").write_text(f"EMBED_ACTIVE={args.embed}\n", encoding="utf-8")
    (dest / "offline" / "bundle.txt").write_text(
        f"built={dt.datetime.now().isoformat(timespec='seconds')}\npython={python_version}\n"
        f"platform={platform.system()} {platform.machine()}\nembed={args.embed}\nocr={args.ocr}\nllm={','.join(args.llm)}\n",
        encoding="utf-8")

    total = size_mb(dest)
    print(f"  폴더 크기 {total:,}MB (패키지 {size_mb(dest / 'offline' / 'uv-cache'):,}MB · 파이썬 {size_mb(dest / 'offline' / 'python'):,}MB"
          f" · 모델 {size_mb(dest / 'data' / 'models'):,}MB)", flush=True)
    if args.no_zip:
        print(f"\n완료: {dest}\n이 폴더를 그대로 옮겨 run.bat 을 더블클릭하세요.")
        return

    print("5/5 ZIP 으로 묶기", flush=True)
    archive = dest.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
        root = long_path(dest.parent)
        for f in sorted(long_path(dest).rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(root).as_posix())
    remove_tree(dest)
    print(f"\n완료: {archive} ({archive.stat().st_size // 2**20:,}MB)\n"
          "이 ZIP 을 인터넷이 없는 PC 로 옮겨 바탕 화면처럼 짧은 위치에 압축을 풀고, 풀린 폴더의 run.bat 을 더블클릭하세요.\n"
          "(폴더가 너무 깊으면 윈도 경로 길이 제한에 걸립니다 — 위치는 80글자 안쪽으로)")


if __name__ == "__main__":
    main()
