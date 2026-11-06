@echo off
chcp 65001 >nul
title Baton-less
cd /d "%~dp0"
if not exist "pyproject.toml" goto not_extracted
rem ─────────────────────────────────────────────────────────────
rem  Baton-less 실행(Windows) — 더블클릭하거나 명령 창에서:
rem    run.bat          이 PC 에서만 씀. NVIDIA GPU 가 있으면 GPU 판 런타임으로 실행(이 PC 내장 EXAONE 이 약 7배 빠름)
rem    run.bat lan      같은 망의 다른 PC 에서도 접속(창에 http://내부IP:8000 주소가 뜸)
rem    run.bat cpu      GPU 가 있어도 CPU 로(GPU 판 런타임 약 2GB 를 받지 않음)
rem    옵션은 함께 써도 되고(run.bat lan cpu), 그 밖의 인수는 baton 에 그대로 넘깁니다(예: run.bat --port 8080).
rem  끄기: 이 창을 닫거나(X) stop.bat 더블클릭.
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
echo   처음 한 번은 필요한 파일을 내려받느라 몇 분 걸립니다(인터넷 필요). 영어 글자가 지나가도 정상입니다.
echo   준비되면 브라우저가 저절로 열립니다. 다 쓰면 이 창을 닫으세요(X).
echo.
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul || call :install_uv
where uv >nul 2>nul || goto no_uv

rem 기관의 TLS 검사 프록시 뒤에서는 내려받기가 인증서 오류로 실패한다 — 한 번 더 Windows 인증서로 시도한다
uv sync
if not errorlevel 1 goto synced
echo   [안내] 내려받지 못해 Windows 인증서를 써서 한 번 더 시도합니다.
set "UV_SYSTEM_CERTS=true"
uv sync
if errorlevel 1 goto failed
:synced

if "%DEVICE%"=="auto" (
  set "DEVICE=cpu"
  nvidia-smi -L >nul 2>nul && set "DEVICE=gpu"
)
set "WITH="
if not "%DEVICE%"=="gpu" goto run
echo   NVIDIA GPU 로 실행합니다 - 이 PC 내장 모델이 CPU 보다 빠릅니다(EXAONE 약 7배).
echo   처음 한 번은 GPU 판 런타임(약 2GB)을 내려받습니다. GPU 없이 쓰려면: run.bat cpu
echo.
uv run --with "%GPU_PKG%" python -c "import onnxruntime" && set WITH=--with "%GPU_PKG%"
if not defined WITH echo   [안내] GPU 판 런타임을 준비하지 못해 CPU 로 실행합니다. 기능은 같고 이 PC 내장 모델만 느립니다.

:run
uv run %WITH% baton --open %HOST_ARGS% %EXTRA%
if not errorlevel 1 exit /b
:failed
echo.
echo   [켜지 못했습니다] 위 화면을 캡처해 담당자에게 보내 주세요.
echo   아무 키나 누르면 이 창이 닫힙니다.
pause >nul
exit /b 1

:not_extracted
echo.
echo   압축을 먼저 풀어 주세요. ZIP 파일을 마우스 오른쪽 단추로 눌러 [압축 풀기] 한 뒤,
echo   풀린 폴더 안의 run.bat 을 더블클릭하면 됩니다.
echo.
echo   아무 키나 누르면 이 창이 닫힙니다.
pause >nul
exit /b 1

:install_uv
echo   [준비] 실행 도구(uv) 내려받는 중 ...
set "UV_ZIP=%TEMP%\uv-0.13.4.zip"
curl.exe -fsSL -o "%UV_ZIP%" https://releases.astral.sh/github/uv/releases/download/0.13.4/uv-x86_64-pc-windows-msvc.zip && mkdir "%USERPROFILE%\.local\bin" 2>nul & tar -xf "%UV_ZIP%" -C "%USERPROFILE%\.local\bin" 2>nul && exit /b
powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
exit /b

:no_uv
echo.
echo   [켜지 못했습니다] 실행 도구(uv)를 내려받지 못했습니다. 기관 보안 설정이 막는 것으로 보입니다.
echo   전산 담당자에게 이 주소의 허용을 요청해 주세요: releases.astral.sh · github.com · pypi.org · files.pythonhosted.org · huggingface.co
echo   아무 키나 누르면 이 창이 닫힙니다.
pause >nul
exit /b 1
