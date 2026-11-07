@echo off
rem Keeps everything uv needs (tool, python, packages) inside this folder's runtime\, so the folder can be copied to a PC without internet.
rem Also drops a .venv made somewhere else: it has paths baked in, and uv makes it again from runtime\.
rem Call it with the current directory at the project (the top folder or llm-server).
for %%i in ("%~dp0..") do set "BATON_ROOT=%%~fi"
set "RUNTIME=%BATON_ROOT%\runtime"
set "PATH=%RUNTIME%\tools;%USERPROFILE%\.local\bin;%PATH%"
set "UV_CACHE_DIR=%RUNTIME%\uv-cache"
set "UV_PYTHON_INSTALL_DIR=%RUNTIME%\python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_FROZEN=1"

if not exist ".venv\" exit /b 0
if not exist ".venv\Scripts\python.exe" goto drop
if not exist ".venv\baton_home.txt" goto unmarked
set "VENV_HOME="
set /p VENV_HOME=<".venv\baton_home.txt"
if not defined VENV_HOME goto drop
if /i %VENV_HOME%=="%CD%" exit /b 0
goto drop

:unmarked
".venv\Scripts\python.exe" -c "" >nul 2>nul && exit /b 0

:drop
rem The long-path form: a package has file names too long for the plain form in a deep folder
rmdir /s /q "\\?\%CD%\.venv" 2>nul
exit /b 0
