# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 묶음(폴더 하나: baton/baton.exe 와 그 옆의 라이브러리·자료). scripts/build_exe.py 가 부르고, 결과를 실행기에 붙여
# 실행 파일 하나(Baton-less.exe)로 만든다. 직접: uv run --with pyinstaller pyinstaller packaging/baton.spec
#
# 읽기만 하는 자료(config.yaml · web · demo · 사용안내.html · llm-server)는 baton.exe 옆에 저장소와 같은 자리로 넣는다
# (app/settings.py 의 ROOT_DIR). 저장소에 올린 파일만 넣는다(git ls-files) — 개발 PC 의 다른 파일이 섞이지 않게.
import ast
import os
import subprocess
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 — PyInstaller 가 넣어 주는 이름


def tracked(*paths: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *paths], cwd=ROOT, capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


def as_data(files: list[str]) -> list[tuple[str, str]]:
    return [(str(ROOT / f), str(Path(f).parent) or ".") for f in files]


# llm-server 는 소스 그대로 묶고 실행 때 경로에 더해 불러온다(그 안의 web · catalog.yaml 을 llm-server/ 에서 찾게).
# 그래서 서버가 쓰는 패키지는 여기서 미리 묶음에 넣는다.
def server_imports() -> list[str]:
    names = set()
    for f in (ROOT / "llm-server" / "server").glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.add(node.module)
    return sorted(n for n in names if n.split(".")[0] != "server")


import pgserver  # noqa: E402

datas = as_data(tracked("config.yaml", "web", "demo", "사용안내.html", "LICENSE", "NOTICE",
                        "app/skills/builtin", "app/handover/lexicon.json",
                        "llm-server/server", "llm-server/web", "llm-server/catalog.yaml", "llm-server/.env.example"))
datas.append((str(Path(pgserver.__file__).parent / "pginstall"), "pgserver/pginstall"))  # 내장 PostgreSQL 실행 파일 · pgvector
datas += copy_metadata("pgserver")  # app/db.py 가 판 번호를 읽는다
binaries = []
hiddenimports = collect_submodules("app") + collect_submodules("uvicorn") + server_imports()

for pkg in ("hwpx", "docx", "pdfminer", "pdfplumber", "pypdfium2", "pypdfium2_raw", "tokenizers", "psycopg",
            "psycopg_binary", "pgvector", "charset_normalizer", "truststore", "openpyxl"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# 관리자 화면 [기술 스택]이 판 번호를 읽는 패키지(없으면 빈칸으로 보일 뿐)
for pkg in ("fastapi", "uvicorn", "pydantic", "sqlalchemy", "psycopg", "pgvector", "onnxruntime", "tokenizers", "numpy",
            "httpx", "pdfplumber", "openpyxl", "python-docx", "python-hwpx", "pypdfium2", "pillow", "psutil", "onnx"):
    try:
        datas += copy_metadata(pkg)
    except Exception:  # noqa: BLE001 — 메타데이터가 없는 패키지는 건너뜀
        pass

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "baton_entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # 쓰지 않는 무거운 것(시험·개발 도구, GUI)
    excludes=["tkinter", "pytest", "reportlab", "matplotlib", "IPython", "torch", "tensorflow"],
    noarchive=False,
)
# Visual C++ 런타임은 이 PC 의 System32 판(최신)으로 넣는다. PATH 에 있는 다른 프로그램(JDK 등)의 옛 msvcp140.dll 이 들어가면
# onnxruntime(VS 2022 17.10+ 로 빌드)이 std::mutex 에서 접근 위반(0xC0000005)으로 죽는다 — 실측. scripts/build_exe.py 가 판을 확인한다.
VC_RUNTIME = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll", "vcruntime140.dll",
              "vcruntime140_1.dll", "concrt140.dll")
SYSTEM32 = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"
a.binaries = [b for b in a.binaries if Path(b[0]).name.lower() not in VC_RUNTIME or Path(b[0]).parent != Path(".")]
a.binaries += [(name, str(SYSTEM32 / name), "BINARY") for name in VC_RUNTIME if (SYSTEM32 / name).exists()]

pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="baton",
    console=True,
    contents_directory=".",  # 묶음을 baton.exe 옆에 바로(_internal 없이) — 풀었을 때 경로를 짧게(Windows 260자 제한)
    icon=str(ROOT / "build" / "baton.ico") if (ROOT / "build" / "baton.ico").exists() else None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="baton", upx=False)  # noqa: F821
