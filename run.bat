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
call "%~dp0scripts\use_runtime.bat"

rem A package has very long file names: warn before a deep folder hits the Windows path limit
set "HERE=%~dp0"
if not "%HERE:~80,1%"=="" call :say path_long

rem Proxy entered on an earlier run
if not exist "data\proxy.txt" goto no_saved_proxy
set /p "HTTPS_PROXY="<"data\proxy.txt"
set "HTTP_PROXY=%HTTPS_PROXY%"
:no_saved_proxy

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

if exist "runtime\ready.txt" goto from_folder
if "%NET%"=="1" goto prepare
if exist ".venv\Scripts\python.exe" goto run_direct
goto ask_offline

:from_folder
rem Everything is in this folder already: no internet needed, whatever this PC can reach
set "UV_OFFLINE=1"
set "UV_PYTHON_DOWNLOADS=never"
if not exist ".venv\Scripts\python.exe" call :say install_folder
uv sync -q
if not errorlevel 1 goto installed
rem The package list changed since this folder was prepared (a newer version of the project)
set "UV_OFFLINE="
set "UV_PYTHON_DOWNLOADS="
if "%NET%"=="1" goto prepare
if exist ".venv\Scripts\baton.exe" goto run_direct
goto failed

:prepare
if not exist "runtime\ready.txt" call :say install_online
call :get_uv
where uv >nul 2>nul || goto ask_offline
rem TLS-inspecting proxies fail the download: try once more with the Windows certificates
uv sync
if not errorlevel 1 goto prepared
call :say retry_certs
set "UV_SYSTEM_CERTS=true"
uv sync
if errorlevel 1 goto failed
:prepared
rem The LLM server's packages too, so it also works in the copied folder
set "DROP_LLM_VENV=1"
if exist "llm-server\.venv\" set "DROP_LLM_VENV="
uv --directory llm-server sync -q
if defined DROP_LLM_VENV rmdir /s /q "\\?\%CD%\llm-server\.venv" 2>nul
>"runtime\ready.txt" echo ready

:installed
>".venv\baton_home.txt" echo "%CD%"
if "%NET%"=="1" set "UV_OFFLINE="
call :app_mode

set "BATON_DEVICE=%DEVICE%"
if "%DEVICE%"=="auto" (
  set "DEVICE=cpu"
  nvidia-smi -L >nul 2>nul && set "DEVICE=gpu"
)
set "WITH="
if not "%DEVICE%"=="gpu" goto run
call :say gpu_on
uv run --no-sync --with "%GPU_PKG%" python -c "import onnxruntime" >nul 2>nul && set WITH=--with "%GPU_PKG%"
if not defined WITH set "BATON_GPU=failed"

:run
uv run --no-sync %WITH% baton --open %HOST_ARGS% %EXTRA%
if not errorlevel 1 exit /b
goto failed

:run_direct
rem No uv, or packages cannot be synced: start what is already installed
call :app_mode
".venv\Scripts\baton.exe" --open %HOST_ARGS% %EXTRA%
if not errorlevel 1 exit /b

:failed
call :say failed
pause >nul
exit /b 1

:ask_offline
call :say ask
choice /c 123 /n
if errorlevel 3 exit /b 1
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

:bundle
call "%~dp0scripts\use_runtime.bat"
call :get_uv
where uv >nul 2>nul || goto failed
uv run python scripts\make_offline_bundle.py %2 %3 %4 %5 %6 %7 %8 %9
call :say close
pause >nul
exit /b

:app_mode
rem Tells the app what the launcher found: it shows this in the window and on the screen
set "OFFLINE=true"
set "BATON_NET=forced"
if defined FORCE_OFFLINE exit /b 0
set "OFFLINE="
set "BATON_NET=ok"
if "%NET%"=="1" exit /b 0
set "BATON_NET=partial"
if "%APP_ONLINE%"=="1" exit /b 0
set "OFFLINE=true"
set "BATON_NET=blocked"
exit /b 0

:say
for /f "usebackq tokens=1* delims=|" %%a in ("%MSG%") do if "%%a"=="%~1" echo(%%b
exit /b 0

:reachable
curl.exe -s -m 4 --ssl-no-revoke -o NUL -I "%~1"
exit /b %errorlevel%

:get_uv
if exist "runtime\tools\uv.exe" exit /b 0
if not exist "runtime\tools" mkdir "runtime\tools"
rem Already on this PC: keep a copy so the folder works alone (a launcher stub would not run from here, so test it)
for /f "delims=" %%p in ('where uv 2^>nul') do (
  copy /y "%%p" "runtime\tools\uv.exe" >nul 2>nul
  goto check_uv_copy
)
goto download_uv
:check_uv_copy
if not exist "runtime\tools\uv.exe" goto download_uv
"runtime\tools\uv.exe" --version >nul 2>nul && exit /b 0
del /q "runtime\tools\uv.exe" 2>nul
:download_uv
call :say uv_install
set "UV_ZIP=%TEMP%\uv-0.13.4.zip"
curl.exe -fsSL -o "%UV_ZIP%" https://releases.astral.sh/github/uv/releases/download/0.13.4/uv-x86_64-pc-windows-msvc.zip && tar -xf "%UV_ZIP%" -C "runtime\tools" 2>nul
if exist "runtime\tools\uv.exe" exit /b 0
powershell -NoProfile -ExecutionPolicy Bypass -Command "$env:UV_UNMANAGED_INSTALL = (Resolve-Path 'runtime\tools').Path; $f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
exit /b 0
