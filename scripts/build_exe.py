"""실행 파일 하나(Baton-less.exe) 만들기 — Windows 에서. 받는 사람은 이 파일 하나만 실행하면 된다(저장소·파이썬·설치 불필요).
더블클릭하면 브라우저가 아니라 앱 창(Microsoft Edge WebView2)으로 열린다.

  uv run python scripts/build_exe.py            → dist/Baton-less.exe
  uv run python scripts/build_exe.py --check    → 만든 뒤 임시 자료 폴더로 앱 창을 켜서 응답을 확인하고 창을 닫아 끈다

1. PyInstaller 로 앱(서버)을 폴더 하나로 묶는다(packaging/baton.spec → build/pyinstaller/dist/baton/).
   PyInstaller 는 만들 때만 쓴다 — 프로젝트 의존성에 넣지 않고 `uv run --with` 로 부른다(부트로더 예외로 결과물의 라이선스 제약 없음).
2. 앱 창 구성 요소(Microsoft.Web.WebView2 SDK, BSD 형 라이선스)를 NuGet 에서 받아(판·해시 고정) 묶음의 shell\\ 에 넣는다.
3. 앱 창 실행기(packaging/desktop/*.cs)를 Windows 에 들어 있는 .NET Framework 의 csc.exe 로 만든다(따로 설치할 것 없음).
4. 실행기 끝에 묶음을 ZIP 으로 붙인다(오프셋은 파일 처음 기준 — 압축 해제 프로그램이 읽는 자기 풀림 형식과 같다).
   실행기는 처음 켤 때 그 ZIP 을 자료 폴더(실행 파일 옆 Baton-less-data)의 app\\<판>\\ 에 한 번 풀고 baton.exe 를 창 없이 켠다.

이 PC 모델(Gemma · EXAONE)·검색 모델은 넣지 않는다 — 처음 켤 때 자료 폴더로 받는다(app/prepare.py). GPU 판 런타임도 넣지 않는다(CPU 판).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
DESKTOP = ROOT / "packaging" / "desktop"
PYINSTALLER = "pyinstaller==6.22.3"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
BUILD_ENTRY = "baton-build.txt"  # packaging/desktop/Bundle.cs 의 BuildEntry 와 같게
# 앱 창 구성 요소: Microsoft.Web.WebView2(NuGet). 판과 내용 해시를 고정해 받는다(바꾸면 둘 다 고친다).
WEBVIEW2 = "1.0.4314.35"
WEBVIEW2_SHA256 = "90778deb1b77e36292828b4b5833c9255c27533f40e0ddd55891ae718944edc4"
WEBVIEW2_FILES = {  # 묶음 안 이름 ← 꾸러미 안 경로
    "Microsoft.Web.WebView2.Core.dll": "lib/net462/Microsoft.Web.WebView2.Core.dll",
    "Microsoft.Web.WebView2.WinForms.dll": "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
    "WebView2Loader.dll": "runtimes/win-x64/native/WebView2Loader.dll",
    "WebView2-LICENSE.txt": "LICENSE.txt",
}


def step(text: str) -> None:
    print(f"\n== {text}", flush=True)


def make_icon(path: Path) -> None:
    """화면의 favicon(web/favicon.svg)과 같은 모양의 아이콘을 그린다(저장소에 그림 파일을 두지 않는다).
    옆에 시작 화면용 그림(같은 이름 .png, 96px)도 만든다 — .NET Framework 는 PNG 로 담긴 아이콘 칸을 그림으로 바꾸지 못한다."""
    from PIL import Image, ImageDraw

    big = 256
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = big / 32
    d.rounded_rectangle([0, 0, big - 1, big - 1], radius=int(7 * s), fill=(29, 78, 137, 255))
    d.polygon([(7 * s, 21.5 * s), (19 * s, 9.5 * s), (23.2 * s, 13.7 * s), (11.2 * s, 25.7 * s)], fill=(255, 255, 255, 255))
    d.ellipse([21 * s - 2.1 * s, 11.6 * s - 2.1 * s, 21 * s + 2.1 * s, 11.6 * s + 2.1 * s], fill=(255, 255, 255, 255))
    d.ellipse([6 * s, 21 * s, 11 * s, 26 * s], fill=(127, 211, 200, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    img.resize((96, 96), Image.LANCZOS).save(path.with_suffix(".png"))


def pyinstaller() -> Path:
    work, dist = BUILD / "pyinstaller" / "work", BUILD / "pyinstaller" / "dist"
    uv, git = shutil.which("uv"), shutil.which("git")
    if not uv or not git:
        sys.exit("uv 와 git 이 있어야 합니다(묶을 파일은 git 에 올린 것만 — packaging/baton.spec).")
    # PATH 는 Windows 기본 폴더 + uv · git 만: PATH 에 있는 다른 프로그램(JDK 등)의 DLL 이 묶음에 섞이지 않게
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    env = dict(os.environ, PATH=os.pathsep.join([str(Path(uv).parent), str(Path(git).parent), str(windir / "System32"), str(windir)]))
    cmd = [uv, "run", "--with", PYINSTALLER, "pyinstaller", "--noconfirm", "--clean", "--log-level", "WARN",
           "--workpath", str(work), "--distpath", str(dist), str(ROOT / "packaging" / "baton.spec")]
    subprocess.run(cmd, cwd=ROOT, check=True, env=env)
    out = dist / "baton"
    if not (out / "baton.exe").exists():
        sys.exit("PyInstaller 묶음에 baton.exe 가 없습니다.")
    check_vc_runtime(out)
    return out


def check_vc_runtime(bundle: Path) -> None:
    """묶음의 Visual C++ 런타임이 14.40 이상인가 — 옛 판이면 onnxruntime 이 접근 위반으로 죽는다(packaging/baton.spec)."""
    import ctypes
    from ctypes import wintypes

    def version(path: Path) -> tuple[int, ...]:
        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(str(path), None)
        buf = ctypes.create_string_buffer(size)
        ver.GetFileVersionInfoW(str(path), 0, size, buf)
        ptr, n = ctypes.c_void_p(), wintypes.UINT()
        ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(n))
        ms, ls = ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD * 4)).contents[2:4]
        return ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF

    for name in ("msvcp140.dll", "vcruntime140.dll"):
        path = bundle / name
        if not path.exists():
            sys.exit(f"묶음에 {name} 이(가) 없습니다.")
        v = version(path)
        print(f"   {name} {'.'.join(map(str, v))}")
        if v < (14, 40):
            sys.exit(f"{name} 판({'.'.join(map(str, v))})이 낮습니다 — onnxruntime 이 죽습니다. System32 의 판을 확인하세요.")


def webview2() -> Path:
    """앱 창 구성 요소(WebView2 SDK)를 받아 build/webview2/ 에 푼다. 한 번 받으면 다시 받지 않는다(해시가 맞으면)."""
    out = BUILD / "webview2" / WEBVIEW2
    if all((out / name).exists() for name in WEBVIEW2_FILES):
        return out
    url = f"https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/{WEBVIEW2}"
    print(f"   받기: {url}")
    with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310 — 고정 주소(https)
        data = r.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != WEBVIEW2_SHA256:
        sys.exit(f"WebView2 꾸러미의 해시가 다릅니다({digest}) — 받은 파일을 쓰지 않습니다.")
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name, inside in WEBVIEW2_FILES.items():
            (out / name).write_bytes(z.read(inside))
    return out


def launcher(icon: Path, wv2: Path) -> Path:
    if not CSC.exists():
        sys.exit(f"csc.exe 가 없습니다({CSC}) — .NET Framework 4 가 들어 있는 Windows 에서 만드세요.")
    out = BUILD / "launcher.exe"
    sources = sorted(str(p) for p in DESKTOP.glob("*.cs"))
    cmd = [str(CSC), "/nologo", "/target:winexe", "/optimize+", "/codepage:65001", "/warnaserror+", f"/out:{out}",
           f"/win32icon:{icon}", f"/resource:{icon},app.ico", f"/resource:{icon.with_suffix('.png')},mark.png", f"/win32manifest:{DESKTOP / 'app.manifest'}",
           "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll", "/r:System.Web.Extensions.dll",
           "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
           f"/r:{wv2 / 'Microsoft.Web.WebView2.Core.dll'}", f"/r:{wv2 / 'Microsoft.Web.WebView2.WinForms.dll'}", *sources]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True)
    text = r.stdout.decode("cp949", errors="replace").strip()
    if r.returncode != 0:
        sys.exit(f"실행기를 만들지 못했습니다:\n{text}")
    return out


def add_shell(bundle: Path, wv2: Path) -> None:
    """앱 창 구성 요소를 묶음의 shell\\ 에 넣는다(실행기가 풀린 묶음에서 불러온다 — packaging/desktop/Program.cs)."""
    shell = bundle / "shell"
    shell.mkdir(exist_ok=True)
    for name in WEBVIEW2_FILES:
        shutil.copyfile(wv2 / name, shell / name)


def build_id(bundle: Path) -> str:
    """판: 앱 판 + 묶음 내용의 해시 — 내용이 같으면 다시 풀지 않고, 바뀌면 새 폴더에 푼다."""
    sys.path.insert(0, str(ROOT))
    from app import __version__

    h = hashlib.sha256()
    for f in sorted(p for p in bundle.rglob("*") if p.is_file()):
        h.update(f.relative_to(bundle).as_posix().encode())
        h.update(f.read_bytes())
    return f"{__version__}-{h.hexdigest()[:10]}"


def attach(launcher_exe: Path, bundle: Path, build: str) -> Path:
    DIST.mkdir(exist_ok=True)
    out = DIST / "Baton-less.exe"
    shutil.copyfile(launcher_exe, out)
    files = sorted(p for p in bundle.rglob("*") if p.is_file())
    longest = max(len(f.relative_to(bundle).as_posix()) for f in files)
    with zipfile.ZipFile(out, "a", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:  # 실행기 뒤에 덧붙인다
        z.writestr(BUILD_ENTRY, build)
        for f in files:
            z.write(f, f.relative_to(bundle).as_posix())
    print(f"   파일 {len(files):,}개 · 묶음 안 가장 긴 경로 {longest}자(자료 폴더 경로 + app\\{build}\\ 뒤에 붙음)")
    return out


def check(exe: Path) -> None:
    """임시 자료 폴더로 앱 창을 켜서 서버 응답·명령(status)을 확인하고, 창을 닫아(WM_CLOSE) 정상 종료까지 본다.
    개발 PC 의 data/ · .env 를 건드리지 않는다. 확인하는 동안 화면에 앱 창이 잠깐 뜬다."""
    import httpx

    home = Path(tempfile.mkdtemp(prefix="baton_exe_"))
    env = dict(os.environ, BATON_HOME=str(home), PREPARE_MODELS="false")
    for k in ("DATA_DIR", "MODELS_DIR", "DATABASE_URL", "LLM_ACTIVE", "EMBED_ACTIVE"):
        env.pop(k, None)
    print(f"   자료 폴더: {home}")
    t0 = time.time()
    p = subprocess.Popen([str(exe)], env=env, stdin=subprocess.DEVNULL)
    port_file = home / "data" / "window" / "port"
    try:
        port = ""
        for _ in range(480):
            if p.poll() is not None:
                sys.exit(f"실행 파일이 끝났습니다(종료 코드 {p.returncode}). 기록: {home / 'data' / 'logs'}")
            if not port and port_file.exists():
                port = port_file.read_text(encoding="utf-8").strip()
            if port:
                try:
                    r = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=2, trust_env=False)
                    if r.status_code == 200:
                        print(f"   응답({time.time() - t0:,.0f}초): {r.json()}")
                        break
                except httpx.HTTPError:
                    pass
            time.sleep(0.5)
        else:
            sys.exit("4분 안에 응답하지 않았습니다.")
        projects = httpx.get(f"http://127.0.0.1:{port}/api/projects", timeout=10, trust_env=False).json()
        print(f"   프로젝트 {len(projects)}개(데모 포함)")
        out = subprocess.run([str(exe), "status", "--port", port], env=env, capture_output=True, timeout=60)
        print("   명령(status): " + out.stdout.decode("utf-8", errors="replace").strip().splitlines()[-2:][0])
        time.sleep(3)  # 창이 화면을 다 그릴 때까지
        subprocess.run(["taskkill", "/PID", str(p.pid)], capture_output=True)  # 창 닫기(X 와 같다 — 서버도 정상 종료)
        p.wait(timeout=90)
        print(f"   창을 닫아 끝남(종료 코드 {p.returncode})")
        try:
            httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=2, trust_env=False)
            sys.exit("창을 닫았는데 서버가 아직 응답합니다.")
        except httpx.HTTPError:
            print("   서버도 꺼짐")
    finally:
        if p.poll() is None:
            p.kill()
    print(f"   자료 폴더 안: {sorted(x.name for x in home.iterdir())} · data: {sorted(x.name for x in (home / 'data').iterdir())}")
    shutil.rmtree(home, ignore_errors=True)  # 잘 끝나면 임시 자료 폴더를 지운다(실패하면 기록을 보게 남긴다)


def main() -> None:
    if sys.platform != "win32":
        sys.exit("Windows 에서 만듭니다(실행기는 .NET Framework 의 csc.exe 로 만듦).")
    for stream in (sys.stdout, sys.stderr):  # 콘솔(cp949)·파이프로 받을 때 한글·기호 때문에 멈추지 않게
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="만든 뒤 임시 자료 폴더로 앱 창을 켜서 응답을 확인")
    args = ap.parse_args()
    t0 = time.time()
    step("아이콘")
    icon = BUILD / "baton.ico"
    make_icon(icon)
    step(f"앱 창 구성 요소(WebView2 SDK {WEBVIEW2})")
    wv2 = webview2()
    step("앱 창 실행기 만들기(csc)")
    exe = launcher(icon, wv2)
    step("앱 묶기(PyInstaller — 몇 분)")
    bundle = pyinstaller()
    add_shell(bundle, wv2)
    step("실행기에 묶음 붙이기")
    build = build_id(bundle)
    out = attach(exe, bundle, build)
    print(f"\n완료: {out}  ({out.stat().st_size / 2**20:,.0f}MB · 판 {build} · {time.time() - t0:,.0f}초)")
    if args.check:
        step("켜서 확인")
        check(out)


if __name__ == "__main__":
    main()
