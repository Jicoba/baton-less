@echo off
chcp 65001 >nul
title Baton-less
cd /d "%~dp0"
rem ─────────────────────────────────────────────────────────────
rem  Baton-less 실행(Windows) — 더블클릭하거나 명령 창에서:
rem    run.bat          이 PC 에서만 씀. NVIDIA GPU 가 있으면 GPU 판 런타임으로 실행(이 PC 내장 모델이 약 7배 빠름)
rem    run.bat lan      같은 망의 다른 PC 에서도 접속(창에 http://내부IP:8000 주소가 뜸)
rem    run.bat cpu      GPU 가 있어도 CPU 로(GPU 판 런타임 약 2GB 를 받지 않음)
rem    옵션은 함께 써도 되고(run.bat lan cpu), 그 밖의 인수는 baton 에 그대로 넘깁니다(예: run.bat --port 8080).
rem  같은 망 공용으로 쓸 때는 .env 에 APP_ACCESS_CODE(접근 코드)와 ISOLATE_PROJECTS=false(같은 프로젝트 함께 보기)를 정하세요.
rem ─────────────────────────────────────────────────────────────
setlocal
set "GPU_PKG=onnxruntime-gpu[cuda,cudnn]==1.31.0"
set "DEVICE=auto"
set "HOST_ARGS="
set "EXTRA="
:args
if "%~1"=="" goto args_done
if /i "%~1"=="lan" (set "HOST_ARGS=--host 0.0.0.0") else if /i "%~1"=="cpu" (set "DEVICE=cpu") else if /i "%~1"=="gpu" (set "DEVICE=gpu") else set "EXTRA=%EXTRA% %1"
shift
goto args
:args_done

echo.
echo   Baton-less 업무 인수인계 도우미를 시작합니다.
echo   처음 한 번은 실행 도구(uv)와 파이썬 패키지를 내려받느라 몇 분 걸립니다(인터넷 필요).
echo   준비되면 브라우저가 열립니다. 끝내려면 이 창에서 Ctrl+C (다른 창에서는 uv run baton stop).
echo   켜져 있는지 확인: uv run baton status
echo.
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul || call :install_uv
where uv >nul 2>nul || goto no_uv

if "%DEVICE%"=="auto" (
  set "DEVICE=cpu"
  nvidia-smi -L >nul 2>nul && set "DEVICE=gpu"
)
set "WITH="
if not "%DEVICE%"=="gpu" goto run
echo   NVIDIA GPU 로 실행합니다 - 이 PC 내장 모델(Gemma·EXAONE)이 CPU 보다 약 7배 빠릅니다.
echo   처음 한 번은 GPU 판 런타임(약 2GB)을 내려받습니다. GPU 없이 쓰려면: run.bat cpu
echo.
uv run --with "%GPU_PKG%" python -c "import onnxruntime" && set WITH=--with "%GPU_PKG%"
if not defined WITH echo   [안내] GPU 판 런타임을 준비하지 못해 CPU 로 실행합니다. 기능은 같고 이 PC 내장 모델만 느립니다.

:run
uv run %WITH% baton --open %HOST_ARGS% %EXTRA%
if errorlevel 1 pause
exit /b

:install_uv
echo   [준비] uv 설치 중 ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
exit /b

:no_uv
echo.
echo   uv 를 설치하지 못했습니다. https://docs.astral.sh/uv/ 에서 설치한 뒤 다시 실행하세요.
pause
exit /b 1
