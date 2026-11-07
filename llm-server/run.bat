@echo off
chcp 65001 >nul
title Baton LLM server
cd /d "%~dp0"
set "MSG=%~dp0..\scripts\launcher_messages.txt"
call :say llm_start
set "PATH=%USERPROFILE%\.local\bin;%LOCALAPPDATA%\Programs\Ollama;%PATH%"
if not exist "..\offline\bundle.txt" goto no_bundle
set "PATH=%~dp0..\offline\tools;%PATH%"
set "UV_CACHE_DIR=%~dp0..\offline\uv-cache"
set "UV_PYTHON_INSTALL_DIR=%~dp0..\offline\python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_PYTHON_DOWNLOADS=never"
set "UV_OFFLINE=1"
set "UV_FROZEN=1"
:no_bundle
if exist ".venv\" if not exist ".venv\Scripts\python.exe" rmdir /s /q ".venv"
where ollama >nul 2>nul || call :say llm_no_ollama
if "%OLLAMA_MODELS%"=="" call :say llm_models
powershell -NoProfile -Command "try { Invoke-RestMethod -TimeoutSec 2 http://127.0.0.1:11434/api/version | Out-Null; exit 0 } catch { exit 1 }" >nul 2>nul && goto ollama_ready
where ollama >nul 2>nul || goto ollama_ready
call :say llm_ollama_on
start "" /min ollama serve
timeout /t 3 >nul
:ollama_ready
where uv >nul 2>nul && goto have_uv
curl.exe -s -m 4 --ssl-no-revoke -o NUL -I https://astral.sh/ || goto no_net
call :say uv_install
powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
:have_uv
if not exist .env if exist .env.example copy .env.example .env >nul
if defined UV_OFFLINE goto start_server
curl.exe -s -m 4 --ssl-no-revoke -o NUL -I https://pypi.org/simple/ && goto start_server
if not exist ".venv\Scripts\python.exe" goto no_net
set "UV_OFFLINE=1"
set "UV_FROZEN=1"
:start_server
set "OPEN="
if "%~1"=="" set "OPEN=--open"
if /i "%~1"=="lan" set "OPEN=--open"
uv run baton-llm %* %OPEN%
if errorlevel 1 pause
exit /b

:no_net
call :say llm_no_net
pause
exit /b 1

:say
for /f "usebackq tokens=1* delims=|" %%a in ("%MSG%") do if "%%a"=="%~1" echo(%%b
exit /b 0
