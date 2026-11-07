@echo off
chcp 65001 >nul
title Baton-less
cd /d "%~dp0"
if exist "pyproject.toml" goto start
echo.
echo   압축을 먼저 풀어 주세요. ZIP 파일을 마우스 오른쪽 단추로 눌러 [압축 풀기] 한 뒤,
echo   풀린 폴더 안의 run.bat 을 더블클릭하면 됩니다.
echo.
pause
exit /b 1

:start
rem Usage and all user-facing text: scripts\launcher_messages.txt (keep this file ASCII from here on, see tests/test_launch.py)
setlocal
set "MSG=%~dp0scripts\launcher_messages.txt"
set "GPU_PKG=onnxruntime-gpu[cuda,cudnn]==1.31.0"
set "DEVICE=auto"
set "HOST_ARGS="
set "EXTRA="
set "NET=auto"
set "FORCE_OFFLINE="
:args
if "%~1"=="" goto args_done
if /i "%~1"=="bundle" goto bundle
if /i "%~1"=="lan" (set "HOST_ARGS=--host 0.0.0.0") else if /i "%~1"=="cpu" (set "DEVICE=cpu") else if /i "%~1"=="gpu" (set "DEVICE=gpu") else if /i "%~1"=="online" (set "NET=1") else if /i "%~1"=="offline" (set "NET=0" & set "FORCE_OFFLINE=1") else set "EXTRA=%EXTRA% %1"
shift
goto args
:args_done

call :say start
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

rem A half-finished first install leaves a .venv that uv refuses to use
if exist ".venv\" if not exist ".venv\Scripts\python.exe" rmdir /s /q ".venv"

rem Proxy entered on an earlier run
if not exist "data\proxy.txt" goto no_saved_proxy
set /p "HTTPS_PROXY="<"data\proxy.txt"
set "HTTP_PROXY=%HTTPS_PROXY%"
:no_saved_proxy

rem Offline bundle: tool, python and packages live inside this folder
set "BUNDLE="
if not exist "offline\bundle.txt" goto no_bundle
set "BUNDLE=1"
set "PATH=%~dp0offline\tools;%PATH%"
set "UV_CACHE_DIR=%~dp0offline\uv-cache"
set "UV_PYTHON_INSTALL_DIR=%~dp0offline\python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_PYTHON_DOWNLOADS=never"
set "UV_OFFLINE=1"
set "UV_FROZEN=1"
:no_bundle

:check_net
if not "%NET%"=="auto" goto net_known
set "NET=0"
where curl.exe >nul 2>nul || set "NET=1"
if "%NET%"=="1" goto net_known
call :reachable https://pypi.org/simple/ && set "NET=1"
:net_known

rem The package index may be blocked while the AI API is open: decide the app's offline mode on those too
set "APP_ONLINE=1"
if "%NET%"=="1" goto app_net_known
set "APP_ONLINE=0"
if defined FORCE_OFFLINE goto app_net_known
call :reachable https://api.anthropic.com/ && set "APP_ONLINE=1"
if "%APP_ONLINE%"=="1" goto app_net_known
call :reachable https://huggingface.co/ && set "APP_ONLINE=1"
:app_net_known

if defined BUNDLE goto install_bundle
if exist ".venv\Scripts\python.exe" goto install_ready
if "%NET%"=="1" goto install_online
goto ask_offline

:install_bundle
if not exist ".venv\Scripts\python.exe" call :say install_bundle
uv sync
if errorlevel 1 goto failed
goto installed

:install_ready
if not "%NET%"=="0" goto install_online
set "UV_OFFLINE=1"
set "UV_FROZEN=1"
where uv >nul 2>nul || goto run_direct
uv sync >nul 2>nul || goto run_direct
goto installed

:install_online
if not exist ".venv\Scripts\python.exe" call :say install_online
where uv >nul 2>nul || call :install_uv
where uv >nul 2>nul || goto ask_offline
rem TLS-inspecting proxies fail the download: try once more with the Windows certificates
uv sync
if not errorlevel 1 goto installed
call :say retry_certs
set "UV_SYSTEM_CERTS=true"
uv sync
if errorlevel 1 goto failed

:installed
if "%APP_ONLINE%"=="1" goto app_mode_set
set "OFFLINE=true"
call :say offline_mode
:app_mode_set

if "%DEVICE%"=="auto" (
  set "DEVICE=cpu"
  nvidia-smi -L >nul 2>nul && set "DEVICE=gpu"
)
set "WITH="
if not "%DEVICE%"=="gpu" goto run
call :say gpu_on
if "%NET%"=="1" if not defined BUNDLE call :say gpu_download
echo.
uv run --with "%GPU_PKG%" python -c "import onnxruntime" >nul 2>nul && set WITH=--with "%GPU_PKG%"
if not defined WITH call :say gpu_fail

:run
uv run %WITH% baton --open %HOST_ARGS% %EXTRA%
if not errorlevel 1 exit /b
goto failed

:run_direct
rem No uv, or packages cannot be synced: start what is already installed
if "%APP_ONLINE%"=="0" set "OFFLINE=true"
".venv\Scripts\baton.exe" --open %HOST_ARGS% %EXTRA%
if not errorlevel 1 exit /b

:failed
call :say failed
pause >nul
exit /b 1

:ask_offline
call :say ask
choice /c 1234 /n
if errorlevel 4 exit /b 1
if errorlevel 3 goto offline_help
if errorlevel 2 goto retry_net
call :say proxy
set "PROXY="
set /p "PROXY=> "
if not defined PROXY goto ask_offline
set "HTTPS_PROXY=%PROXY%"
set "HTTP_PROXY=%PROXY%"
if not exist "data" mkdir "data"
>"data\proxy.txt" echo %PROXY%
:retry_net
set "NET=auto"
goto check_net

:offline_help
call :say offline_help
call :say close
pause >nul
exit /b 1

:bundle
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul || call :install_uv
where uv >nul 2>nul || goto failed
uv run python scripts\make_offline_bundle.py %2 %3 %4 %5 %6 %7 %8 %9
call :say close
pause >nul
exit /b

:say
for /f "usebackq tokens=1* delims=|" %%a in ("%MSG%") do if "%%a"=="%~1" echo(%%b
exit /b 0

:reachable
curl.exe -s -m 4 --ssl-no-revoke -o NUL -I "%~1"
exit /b %errorlevel%

:install_uv
call :say uv_install
set "UV_ZIP=%TEMP%\uv-0.13.4.zip"
curl.exe -fsSL -o "%UV_ZIP%" https://releases.astral.sh/github/uv/releases/download/0.13.4/uv-x86_64-pc-windows-msvc.zip && mkdir "%USERPROFILE%\.local\bin" 2>nul & tar -xf "%UV_ZIP%" -C "%USERPROFILE%\.local\bin" 2>nul && exit /b
powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
exit /b
